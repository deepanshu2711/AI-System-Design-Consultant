import re

from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.architecture_reviewer.v1 import ARCHITECTURE_REVIEWER_SYSTEM_PROMPT
from app.schema.error import make_agent_error
from app.schema.review import ReviewFeedback, ReviewInputs, ReviewIssues
from app.state.desgin_state import DesignState
from app.utils.constants import MAX_REVIEW_ITERATIONS
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

REVISE_NODE_FOR_TARGET = {
    "database_designer_agent": "revise_database_designer_agent",
    "cache_expert_agent": "revise_cache_expert_agent",
    "queue_expert_agent": "revise_queue_expert_agent",
    "api_designer_agent": "revise_api_designer_agent",
    "cdn_expert_agent": "revise_cdn_expert_agent",
}

llm = build_llm(num_predict=1024, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", ARCHITECTURE_REVIEWER_SYSTEM_PROMPT),
    ("human",
     "Functional requirements:\n{functional}\n\n"
     "Other requirements:\n{non_functional}\n\n"
     "Database tables:\n{tables}\n\n"
     "API endpoints:\n{endpoints}\n\n"
     "Cached items that can be old:\n{stale_items}\n\n"
     "Background jobs that can be lost:\n{lossy_jobs}\n\n"
     "Review the design."),
])


def _numbered(lines: list[str]) -> str:
    return "\n".join(f"{n}. {line}" for n, line in enumerate(lines, 1)) or "none"


def _pick(items: list, numbers: list[int]) -> list:
    """The items the model pointed at, ignoring numbers that don't exist."""
    return [items[n - 1] for n in dict.fromkeys(numbers) if 1 <= n <= len(items)]


def _stale_items(state: DesignState) -> list:
    return [i for i in state["cache_design"].cached_items
            if i.invalidation_strategy == "ttl only"]


def _lossy_jobs(state: DesignState) -> list:
    return [t for t in state["queue_expert"].topics
            if t.delivery_guarantee == "at-most-once"]


def _issue(target: str, severity: str, description: str, fix: str) -> ReviewIssues:
    return ReviewIssues(
        target=target, severity=severity, description=description, suggested_fix=fix)


def check_facts(state: DesignState) -> list[ReviewIssues]:
    """Conflicts that need no judgement, so no model is asked."""
    issues = []

    tables = [t.name for t in state["database_design"].tables]
    known = {name.strip().lower() for name in tables} | {"none"}
    for item in state["cache_design"].cached_items:
        if item.source_table.strip().lower() not in known:
            issues.append(_issue(
                "cache_expert_agent", "blocker",
                f"Cached item '{item.name}' uses table '{item.source_table}', which does not exist.",
                f"Use one of these tables: {', '.join(tables)}."))

    # A file that is private in storage must not be public on the CDN.
    storage, cdn = state.get("storage_design"), state.get("cdn_design")
    if storage and cdn:
        private = {re.sub(r"[^a-z0-9]", "", b.name.lower())
                   for b in storage.buckets if "private" in b.access_pattern}
        for content in cdn.cached_content_types:
            name = content.split(" (cached")[0]
            if (re.sub(r"[^a-z0-9]", "", name.lower()) in private
                    and "signed URLs" not in content):
                issues.append(_issue(
                    "cdn_expert_agent", "blocker",
                    f"'{name}' is private in storage but public on the CDN.",
                    f"Set access to 'private' for '{name}'."))
    return issues


def build_issues(inputs: ReviewInputs, state: DesignState) -> list[ReviewIssues]:
    """Turn the numbers the model picked into feedback for each agent."""
    functional = state["clarified_requirements"].functional_requirements
    issues = []

    # Only a problem when a user does it and nothing in the API fits.
    missing = _pick(functional, [
        c.number for c in inputs.requirement_checks
        if c.started_by == "user" and c.endpoint < 1])
    if missing:
        issues.append(_issue(
            "api_designer_agent", "blocker",
            f"No endpoint supports: {'; '.join(missing)}.",
            "Add an endpoint for each one and keep the endpoints that already work."))

    fresh = [i.name for i in _pick(_stale_items(state), inputs.items_that_must_be_fresh)]
    if fresh:
        issues.append(_issue(
            "cache_expert_agent", "blocker",
            f"These cached items can be old but must be fresh: {', '.join(fresh)}.",
            "Set invalidation to 'delete on write' or 'update on write' for them."))

    lost = [t.name for t in _pick(_lossy_jobs(state), inputs.jobs_that_must_not_be_lost)]
    if lost:
        issues.append(_issue(
            "queue_expert_agent", "blocker",
            f"These jobs can be lost but matter to users: {', '.join(lost)}.",
            "Set delivery_guarantee to 'at-least-once' for them."))

    # Only a warning: new tables would not reach the API, cache and services.
    unstored = _pick(functional, inputs.requirements_without_table)
    if unstored:
        issues.append(_issue(
            "database_designer_agent", "warning",
            f"No table seems to store the data for: {'; '.join(unstored)}.",
            "Check whether an existing table covers it, or add one."))
    return issues


def _summary(issues: list[ReviewIssues], reasoning: str, failed: bool) -> str:
    if failed:
        return f"Review incomplete. {reasoning}"
    if not issues:
        return f"No conflicts found. {reasoning}"
    blockers = sum(i.severity == "blocker" for i in issues)
    return f"{blockers} to fix, {len(issues) - blockers} to check. {reasoning}"


@timed_node("architecture_reviewer_agent")
async def architecture_reviewer_agent(state: DesignState):
    iterations = (state.get("review_iterations") or 0) + 1
    requirements = state["clarified_requirements"]

    messages = prompt.format_messages(
        functional=_numbered(requirements.functional_requirements),
        non_functional="\n".join(f"- {r}" for r in requirements.non_functional_requirements),
        tables=table_summary(state["database_design"]),
        endpoints=_numbered(
            [f"{e.method} {e.path}: {e.description}" for e in state["api_design"].endpoints]),
        stale_items=_numbered(
            [f"{i.name}, up to {i.ttl_seconds}s old" for i in _stale_items(state)]),
        lossy_jobs=_numbered(
            [f"{t.name}: {t.producer} -> {t.consumer}" for t in _lossy_jobs(state)]),
    )

    issues = check_facts(state)
    errors = []
    try:
        inputs = await invoke_structured(llm, ReviewInputs, messages)
        issues += build_issues(inputs, state)
        reasoning = inputs.reasoning
    except ValueError as exc:
        # A failed review must not throw away a finished design, so stop here.
        iterations = MAX_REVIEW_ITERATIONS
        reasoning = "The model's review failed, so only the automatic checks ran."
        errors = [make_agent_error(
            node="architecture_reviewer_agent", error_type=type(exc).__name__,
            message=str(exc), attempt_count=1)]

    blockers = [i for i in issues if i.severity == "blocker"]
    feedback = ReviewFeedback(
        approved=not blockers and not errors,
        summary=_summary(issues, reasoning, failed=bool(errors)),
        issues=issues,
    )
    update = {"review_feedback": feedback, "review_iterations": iterations}

    if feedback.approved or iterations >= MAX_REVIEW_ITERATIONS:
        return Command(
            goto="supervisor",
            graph=Command.PARENT,
            # Only what is listed here reaches the main graph, so the revised
            # designs must be passed up or they are lost.
            update=update | {"errors": errors} | {
                key: state.get(key) for key in (
                    "database_design", "cache_design", "queue_expert",
                    "api_design", "cdn_design")
            },
        )

    # Every agent with a blocker fixes its part at the same time.
    targets = dict.fromkeys(i.target for i in blockers)
    return Command(goto=[REVISE_NODE_FOR_TARGET[t] for t in targets], update=update)
