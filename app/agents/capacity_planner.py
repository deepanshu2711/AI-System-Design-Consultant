import math

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.capacity_planner.v1 import CAPACITY_PLANNER_SYSTEM_PROMPT, MEDIA_RULES
from app.schema.capacity import CapacityInputs, CapacityPlan, MediaCapacityInputs
from app.schema.error import make_agent_error
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState
from app.tools.calculator import calculator
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.timing import timed_node
from app.utils.constants import MAX_TOOL_ITERATIONS

SECONDS_PER_DAY = 86_400
TARGET_UTILIZATION = 0.7 
MIN_NODES = 2

llm = build_llm(repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", "{system_prompt}"),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Traffic estimates:\n{traffic_estimates}\n\n"
     "Choose the capacity inputs."),
])

def build_plan(inputs: CapacityInputs, traffic: TrafficEstimate) -> CapacityPlan:

    write_share = int(traffic.read_write_ratio.split(":")[1]) / 100
    writes_per_day = traffic.avg_rps * SECONDS_PER_DAY * write_share
    data_gb = writes_per_day * traffic.avg_request_size_kb / 1_000_000

    api_mbps = traffic.avg_rps * traffic.avg_response_size_kb * 0.008

    media_gb = media_mbps = 0.0
    if isinstance(inputs, MediaCapacityInputs):
        uploads = traffic.dau * inputs.media_uploads_per_user_per_day
        views = traffic.dau * inputs.media_views_per_user_per_day
        media_gb = uploads * inputs.avg_media_size_mb / 1_000
        media_mbps = views * inputs.avg_media_size_mb * 8 / SECONDS_PER_DAY

    storage_gb = (data_gb + media_gb) * inputs.replication_factor
    avg_mbps = api_mbps + media_mbps
    peak_factor = traffic.peak_rps / traffic.avg_rps

    usable_rps = inputs.rps_per_node * TARGET_UTILIZATION
    nodes = max(MIN_NODES, math.ceil(traffic.peak_rps / usable_rps))
    return CapacityPlan(
        storage_per_day_gb=round(storage_gb, 4),
        storage_per_year_tb=round(storage_gb * 365 / 1_000, 4),
        replication_factor=inputs.replication_factor,
        bandwidth_peak_mbps=round(avg_mbps * peak_factor, 4),
        bandwidth_avg_mbps=round(avg_mbps, 4),
        estimated_compute_nodes=nodes,
        reasoning=(
            f"Storage: ({data_gb:,.2f} GB data + {media_gb:,.2f} GB media) per day "
            f"x {inputs.replication_factor} copies = {storage_gb:,.2f} GB per day. "
            f"Average bandwidth: {api_mbps:,.2f} Mbps API + {media_mbps:,.2f} Mbps "
            f"media (mostly served by the CDN). "
            f"Servers: {traffic.peak_rps:,.2f} peak RPS at {inputs.rps_per_node} RPS "
            f"each, {TARGET_UTILIZATION:.0%} loaded, minimum {MIN_NODES} = {nodes}. "
            f"Assumptions: {inputs.assumptions}"
        ),
        confidence=inputs.confidence,
    )

@timed_node("capacity_planner_agent")
@catch_agent_errors("capacity_planner_agent")
async def capacity_planner_agent(state: DesignState):
    requirements = state.get('clarified_requirements')
    traffic = state.get('traffic_estimates')

    assert requirements is not None and traffic is not None

    has_media = requirements.involves_media_content
    messages = prompt.format_messages(
        system_prompt=CAPACITY_PLANNER_SYSTEM_PROMPT + (MEDIA_RULES if has_media else ""),
        clarified_requirements=requirements,
        traffic_estimates=traffic,
    )

    inputs = await invoke_structured(
        llm, MediaCapacityInputs if has_media else CapacityInputs, messages)

    return Command(
        goto="supervisor",
        update={"capacity_plan": build_plan(inputs, traffic)},
    )

