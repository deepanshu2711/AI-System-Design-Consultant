import re

from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.microservice_expert.v1 import MICROSERVICE_EXPERT_SYSTEM_PROMPT
from app.schema.api import ApiDesign
from app.schema.database import DatabaseDesign
from app.schema.microservice import (
    MicroserviceDesign, MicroserviceInputs, ServiceCommunication, ServiceDefinition,
)
from app.schema.queue import QueueDesign
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

llm = build_llm(num_predict=2048, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", MICROSERVICE_EXPERT_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Peak requests per second: {peak_rps}\n\n"
     "Database tables:\n{tables}\n\n"
     "API endpoints:\n{endpoints}\n\n"
     "Background jobs:\n{jobs}\n\n"
     "Split the system into services."),
])


def _key(name: str) -> str:
    """Same key for "PostService", "Post Service" and "posts"."""
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return re.sub(r"services?$", "", key).rstrip("s") or key


def _endpoint_summary(api: ApiDesign) -> str:
    return "\n".join(
        f"- {e.method} {e.path} ({e.source_table or 'no table'}): {e.description}"
        for e in api.endpoints
    )


def _job_summary(queue: QueueDesign) -> str:
    return "\n".join(
        f"- {t.name}: {t.producer} -> {t.consumer}" for t in queue.topics
    ) or "none"


def _async_pattern(queue: QueueDesign) -> str:
    """Use the broker the queue expert chose."""
    if queue.broker_type == "none":
        return "sync_rest"  # there is no queue to send it through
    return "async_event" if queue.broker_type == "log-based-streaming" else "async_queue"


def build_microservices(
    inputs: MicroserviceInputs,
    database: DatabaseDesign,
    api: ApiDesign,
    queue: QueueDesign,
) -> MicroserviceDesign:
    notes = []

    # Each table gets one owner, the first service that claims it.
    unowned = {t.name.strip().lower(): t.name for t in database.tables}
    services: dict[str, ServiceDefinition] = {}
    for s in inputs.services:
        if _key(s.name) in services:
            continue
        claimed = dict.fromkeys(t.strip().lower() for t in s.owns_tables)
        services[_key(s.name)] = ServiceDefinition(
            name=s.name,
            responsibility=s.responsibility,
            owns_data=[unowned.pop(t) for t in claimed if t in unowned],
        )

    # With one service, it owns everything.
    if len(services) == 1:
        only = next(iter(services.values()))
        only.owns_data = [t.name for t in database.tables]
    elif unowned:
        notes.append(f"Tables that still need an owner: {', '.join(unowned.values())}.")

    # Fix near-misses like "Post Service" vs "PostService", drop unknown services.
    calls: dict[tuple[str, str, str], ServiceCommunication] = {}
    unknown = 0
    for c in inputs.calls:
        source, target = services.get(_key(c.from_service)), services.get(_key(c.to_service))
        if not source or not target:
            unknown += 1
            continue
        if source is target:
            continue
        pattern = "sync_rest" if c.needs_answer else _async_pattern(queue)
        calls.setdefault((source.name, target.name, pattern), ServiceCommunication(
            from_service=source.name, to_service=target.name,
            pattern=pattern, reason=c.reason))
    if unknown:
        notes.append(f"Left out {unknown} connection(s) to services that are not in the list.")

    has_auth = any(e.requires_auth for e in api.endpoints)
    if len(services) == 1:
        shared = "one service, so login, logging and config live inside the app"
    else:
        shared = (
            f"an API gateway {'checks the login token, ' if has_auth else ''}applies rate "
            "limits and routes requests. Every service sends logs and traces to one place, "
            "and reads its config from the environment")

    return MicroserviceDesign(
        services=list(services.values()),
        communications=list(calls.values()),
        decomposition_rationale=" ".join([inputs.decomposition_rationale, *notes]),
        shared_concerns=shared,
    )


@timed_node("microservice_expert_agent")
@catch_agent_errors("microservice_expert_agent")
async def microservice_expert_agent(state: DesignState):
    # The supervisor only routes here once all of these exist.
    requirements = state["clarified_requirements"]
    traffic = state["traffic_estimates"]
    database = state["database_design"]
    api = state["api_design"]
    queue = state["queue_expert"]
    assert requirements is not None and traffic is not None
    assert database is not None and api is not None and queue is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        peak_rps=f"{traffic.peak_rps:,.2f}",
        tables=table_summary(database),
        endpoints=_endpoint_summary(api),
        jobs=_job_summary(queue),
    )
    # NOTE: the model picks the services, build_microservices checks and connects them
    inputs = await invoke_structured(llm, MicroserviceInputs, messages)

    return Command(
        goto="supervisor",
        update={"microservice_design": build_microservices(inputs, database, api, queue)},
    )
