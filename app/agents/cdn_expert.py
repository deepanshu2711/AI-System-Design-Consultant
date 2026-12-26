from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from langchain_core.messages import HumanMessage
from app.utils.review_feedback import revision_notice
from app.prompts.cdn_expert.v1 import CDN_EXPERT_SYSTEM_PROMPT
from app.schema.capacity import CapacityPlan
from app.schema.cdn import CdnContentInput, CdnDesign, CdnInputs
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

# What the model's words mean.
CACHE_TIME = {"never": "1 year", "sometimes": "1 day", "often": "1 minute"}
INVALIDATION = {
    "never": "give every upload a new URL, so it never needs a purge",
    "sometimes": "purge the URL when the file is replaced",
    "often": "let it expire after 1 minute",
}
HIT_RATIO = {"low": 0.3, "medium": 0.8, "high": 0.95}

llm = build_llm(num_predict=1024, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", CDN_EXPERT_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Database tables:\n{tables}\n\n"
     "Design the CDN."),
])


def _bandwidth(mbps: float) -> str:
    if mbps >= 1_000_000:
        return f"{mbps / 1_000_000:,.1f} Tbps"
    if mbps >= 1_000:
        return f"{mbps / 1_000:,.1f} Gbps"
    return f"{mbps:,.1f} Mbps"


def _describe(item: CdnContentInput) -> str:
    signed = ", signed URLs" if item.access == "private" else ""
    return f"{item.name} (cached {CACHE_TIME[item.changes]}{signed})"


def build_cdn(
    inputs: CdnInputs, traffic: TrafficEstimate, plan: CapacityPlan
) -> CdnDesign:
    content = list({c.name.strip().lower(): c for c in inputs.content}.values())

    if not content:
        return CdnDesign(
            needed=False,
            cdn_provider="none",
            cached_content_types=[],
            cache_invalidation_strategy="not needed",
            edge_locations_strategy="not needed",
            reasoning=inputs.reasoning,
            confidence=inputs.confidence,
        )

    # The capacity plan's bandwidth is API + media, and only media uses the CDN.
    api_mbps = traffic.peak_rps * traffic.avg_response_size_kb * 0.008
    media_mbps = max(0.0, plan.bandwidth_peak_mbps - api_mbps)
    hit_ratio = sum(HIT_RATIO[c.popularity] for c in content) / len(content)
    origin_mbps = media_mbps * (1 - hit_ratio)

    rules = [
        f"{', '.join(c.name for c in content if c.changes == change)}: {rule}"
        for change, rule in INVALIDATION.items()
        if any(c.changes == change for c in content)
    ]

    private = [c.name for c in content if c.access == "private"]
    security = (
        f" Private files ({', '.join(private)}) use signed URLs that expire."
        if private else "")

    if inputs.coverage == "global":
        edges = "Use edge locations worldwide, with one shared cache in front of file storage."
    else:
        edges = f"Use edge locations in and near {inputs.user_location}."

    return CdnDesign(
        needed=True,
        cdn_provider=inputs.cdn_provider,
        cached_content_types=[_describe(c) for c in content],
        cache_invalidation_strategy="; ".join(rules),
        edge_locations_strategy=edges,
        reasoning=(
            f"{inputs.reasoning} At a hit ratio of about {hit_ratio:.0%}, peak file "
            f"traffic from storage drops from {_bandwidth(media_mbps)} to "
            f"{_bandwidth(origin_mbps)}.{security}"
        ),
        confidence=inputs.confidence,
    )


@timed_node("cdn_expert_agent")
@catch_agent_errors("cdn_expert_agent")
async def cdn_expert_agent(state: DesignState):
    # The supervisor only routes here once all of these exist.
    requirements = state["clarified_requirements"]
    traffic = state["traffic_estimates"]
    plan = state["capacity_plan"]
    database = state["database_design"]
    assert requirements is not None and traffic is not None
    assert plan is not None and database is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        tables=table_summary(database),
    )
    # On a review round, show the model the design it is being asked to fix.
    previous = state.get("cdn_design")
    notice = revision_notice(state, "cdn_expert_agent")
    if previous and notice:
        messages += [
            HumanMessage(f"Your previous design:\n{previous.model_dump_json()}"),
            notice,
        ]

    # NOTE: the model picks the files, build_cdn does the math
    inputs = await invoke_structured(llm, CdnInputs, messages)

    return Command(
        goto="supervisor",
        update={"cdn_design": build_cdn(inputs, traffic, plan)},
    )
