import re

from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.storage_expert.v1 import STORAGE_EXPERT_SYSTEM_PROMPT
from app.schema.capacity import CapacityPlan
from app.schema.storage import BucketInput, StorageBucket, StorageDesign, StorageInputs
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

SECONDS_PER_DAY = 86_400

llm = build_llm(num_predict=1024, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", STORAGE_EXPERT_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Database tables:\n{tables}\n\n"
     "Design the file storage."),
])


def _bucket_name(name: str) -> str:
    """Bucket names only allow lowercase letters, digits and dashes."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "files"


def _file_tb_per_year(traffic: TrafficEstimate, plan: CapacityPlan) -> float:
    """The capacity plan's storage, without extra copies and database rows.

    Object storage keeps its own copies, so they are not counted here.
    """
    write_share = int(traffic.read_write_ratio.split(":")[1]) / 100
    writes_per_day = traffic.avg_rps * SECONDS_PER_DAY * write_share
    # 1 TB = 1,000,000,000 KB
    rows_tb = writes_per_day * traffic.avg_request_size_kb * 365 / 1_000_000_000
    return max(0.0, plan.storage_per_year_tb / plan.replication_factor - rows_tb)


def _size(tb: float) -> str:
    if tb >= 1_000:
        return f"{tb / 1_000:,.1f} PB"
    if tb >= 1:
        return f"{tb:,.1f} TB"
    return f"{tb * 1_000:,.1f} GB"


def _lifecycle(bucket: BucketInput) -> tuple[str, str]:
    """Storage class and lifecycle rule."""
    if bucket.keep == "30 days":
        return "standard", "delete after 30 days"

    steps = []
    storage_class = "standard"
    if bucket.old_files == "rarely opened":
        storage_class = "standard, then infrequent access"
        steps.append("move to infrequent access after 90 days")
    elif bucket.old_files == "almost never opened":
        storage_class = "standard, then archive"
        steps.append("move to archive after 30 days")

    steps.append("delete after 1 year" if bucket.keep == "1 year"
                 else "keep until the user deletes it" if bucket.written_by == "users"
                 else "keep forever")
    return storage_class, ", ".join(steps)


def _build_bucket(bucket: BucketInput) -> StorageBucket:
    storage_class, lifecycle = _lifecycle(bucket)
    writer = ("users upload with a signed URL" if bucket.written_by == "users"
              else "written by background workers")
    reader = ("anyone can read through the CDN" if bucket.access == "public"
              else "private, read with a signed URL that expires")
    return StorageBucket(
        name=_bucket_name(bucket.name),
        content_type=bucket.content_type,
        storage_class=storage_class,
        access_pattern=f"{writer}, {reader}",
        lifecycle_policy=lifecycle,
    )


def build_storage(
    inputs: StorageInputs, traffic: TrafficEstimate, plan: CapacityPlan
) -> StorageDesign:
    buckets = list({_bucket_name(b.name): b for b in inputs.buckets}.values())

    if not buckets:
        return StorageDesign(
            needed=False,
            storage_provider="none",
            buckets=[],
            total_estimated_storage_tb_year=0,
            reasoning=inputs.reasoning,
            confidence=inputs.confidence,
        )

    tb = _file_tb_per_year(traffic, plan)
    uploads = (
        " Users upload straight to storage, so large files never pass through the "
        "API servers." if any(b.written_by == "users" for b in buckets) else "")

    return StorageDesign(
        needed=True,
        storage_provider=inputs.storage_provider,
        buckets=[_build_bucket(b) for b in buckets],
        total_estimated_storage_tb_year=round(tb, 4),
        reasoning=(
            f"{inputs.reasoning} About {_size(tb)} of new files per year, before "
            f"any are deleted.{uploads}"
        ),
        confidence=inputs.confidence,
    )


@timed_node("storage_expert_agent")
@catch_agent_errors("storage_expert_agent")
async def storage_expert_agent(state: DesignState):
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
    # NOTE: the model picks the buckets, build_storage does the math
    inputs = await invoke_structured(llm, StorageInputs, messages)

    return Command(
        goto="supervisor",
        update={"storage_design": build_storage(inputs, traffic, plan)},
    )
