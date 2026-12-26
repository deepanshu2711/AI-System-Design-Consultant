from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.cache_expert.v1 import CACHE_EXPERT_SYSTEM_PROMPT
from app.schema.cache import CacheDesign, CachedItem, CacheInputs
from app.schema.database import DatabaseDesign
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.review_feedback import revision_notice
from app.utils.timing import timed_node

MEMORY_OVERHEAD = 1.3    # keys, pointers and fragmentation use about 30% extra
VALUE_SIZE_KB = {"tiny": 0.5, "small": 2, "medium": 20, "large": 200}
SINGLE_NODE_MAX_GB = 25  # above this, split the cache across nodes

llm = build_llm(num_predict=2048, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", CACHE_EXPERT_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Traffic estimates:\n{traffic_estimates}\n\n"
     "Database tables:\n{tables}\n\n"
     "Design the cache."),
])


def _table_summary(database: DatabaseDesign) -> str:
    """Only what the cache needs, so the prompt stays short."""
    return "\n".join(
        f"- {t.name} ({t.estimated_row_count}): {', '.join(c.name for c in t.columns)}"
        for t in database.tables
    )


def build_cache(
    inputs: CacheInputs, traffic: TrafficEstimate, database: DatabaseDesign
) -> CacheDesign:
    items = inputs.cached_items

    # 1 GB = 1,000,000 KB. Assumes every key is in memory at once, the worst case.
    total_kb = sum(
        VALUE_SIZE_KB[i.value_size] * i.keys * (traffic.dau if i.keys_basis == "per_active_user" else 1)
        for i in items
    )
    memory_gb = max(0.1, round(total_kb / 1_000_000 * MEMORY_OVERHEAD, 1))
    distributed = memory_gb > SINGLE_NODE_MAX_GB

    engine = inputs.cache_engine
    if distributed and engine == "Redis":
        engine = "Redis Cluster"

    # The overall write strategy and consistency follow from the items.
    updates = [i.invalidation == "update on write" for i in items]
    strategy = ("write-through" if all(updates)
                else "mixed" if any(updates) else "cache-aside")

    stale = [f"{i.name} up to {i.ttl_seconds}s old"
             for i in items if i.invalidation == "ttl only"]
    consistency = (f"eventual ({', '.join(stale)})" if stale
                   else "read-after-write (every item is deleted or updated on write)")

    read_share = int(traffic.read_write_ratio.split(":")[0]) / 100
    peak_reads = traffic.peak_rps * read_share
    db_reads = peak_reads * (100 - inputs.hit_ratio_percent) / 100

    known = {t.name.strip().lower() for t in database.tables} | {"none"}
    all_known = all(i.source_table.strip().lower() in known for i in items)

    first = items[0]
    return CacheDesign(
        cache_type="distributed" if distributed else "single-node",
        cache_engine=engine,
        reasoning=(
            f"{inputs.reasoning} Needs up to {memory_gb:,.1f} GB of memory. "
            f"At a {inputs.hit_ratio_percent}% hit ratio, peak database reads drop "
            f"from {peak_reads:,.0f} to {db_reads:,.0f} RPS."
        ),
        confidence=inputs.confidence if all_known else "low",
        consistency_model=consistency,
        cache_hit_ratio_target=f"{inputs.hit_ratio_percent}%",
        hot_key_risk_notes=inputs.hot_key_risk_notes,
        cache_aside_vs_write_through=strategy,
        estimated_memory_gb=memory_gb,
        sample_access_pattern=(
            f"GET {first.cache_key_pattern} -> miss -> load from database -> "
            f"SET with {first.ttl_seconds}s TTL"
        ),
        cached_items=[
            CachedItem(
                name=i.name,
                source_table=i.source_table,
                cache_key_pattern=i.cache_key_pattern,
                ttl_seconds=i.ttl_seconds,
                eviction_policy=inputs.eviction_policy,
                invalidation_strategy=i.invalidation,
                reasoning=i.reasoning,
            )
            for i in items
        ],
    )


@timed_node("cache_expert_agent")
@catch_agent_errors("cache_expert_agent")
async def cache_expert_agent(state: DesignState):
    # The supervisor only routes here once all of these exist.
    requirements = state["clarified_requirements"]
    traffic = state["traffic_estimates"]
    database = state["database_design"]
    assert requirements is not None and traffic is not None and database is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        traffic_estimates=traffic,
        tables=_table_summary(database),
    )

    # On a review round, show the model the design it is being asked to fix.
    previous = state.get("cache_design")
    notice = revision_notice(state, "cache_expert_agent")
    if previous and notice:
        messages += [
            HumanMessage(f"Your previous design:\n{previous.model_dump_json()}"),
            notice,
        ]

    # NOTE: the model picks what to cache, build_cache does the math
    inputs = await invoke_structured(llm, CacheInputs, messages)

    return Command(
        goto="supervisor",
        update={"cache_design": build_cache(inputs, traffic, database)},
    )
