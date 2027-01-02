from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command
from app.prompts.traffic_estimator.v1 import TRAFFIC_ESTIMATOR_SYSTEM_PROMPT
from app.schema.error import make_agent_error
from app.schema.traffic import TrafficEstimate, TrafficInputs
from app.state.desgin_state import DesignState
from app.tools.calculator import calculator
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import llm
from app.utils.timing import timed_node
from app.utils.constants import MAX_TOOL_ITERATIONS

SECONDS_PER_DAY = 86_400
DAYS_PER_PERIOD = {"day": 1, "month": 30}


format_instructions = PydanticOutputParser(
    pydantic_object=TrafficEstimate).get_format_instructions()
llm_with_tools = llm.bind_tools([calculator])
llm_with_structure = llm.with_structured_output(TrafficEstimate)

prompt = ChatPromptTemplate.from_messages([
    ("system", TRAFFIC_ESTIMATOR_SYSTEM_PROMPT),
    ("human",
     "User's own answers:\n{user_clarifications}\n\n"
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Choose the traffic inputs."),
    ])

def build_estimate(inputs: TrafficInputs) -> TrafficEstimate:
    dau = max(1, round(inputs.dau_millions * 1_000_000))
    mau = max(1, round(inputs.mau_millions * 1_000_000))

    days = DAYS_PER_PERIOD.get(inputs.stated_total_period)
    if days and inputs.stated_total_requests > 0:
        requests_per_day = inputs.stated_total_requests / days
        source = (f"{inputs.stated_total_requests:,.0f} requests per "
                  f"{inputs.stated_total_period}")
    else:
        requests_per_day = dau * inputs.requests_per_user_per_day
        source = f"{dau:,} DAU x {inputs.requests_per_user_per_day:g} requests per day"

    avg_rps = requests_per_day / SECONDS_PER_DAY
    peak_rps = avg_rps * inputs.peak_factor

    return TrafficEstimate(
        dau=dau,
        mau=mau,
        avg_rps=round(avg_rps, 4),
        peak_rps=round(peak_rps, 4),
        read_write_ratio=f"{inputs.read_percent}:{100 - inputs.read_percent}",
        avg_request_size_kb=inputs.avg_request_size_kb,
        avg_response_size_kb=inputs.avg_response_size_kb,
        reasoning=(
            f"{source} = {avg_rps:,.2f} average RPS. "
            f"Peak is {inputs.peak_factor:g}x average = {peak_rps:,.2f} RPS. "
            f"Assumptions: {inputs.assumptions}"
        ),
    )


@timed_node("traffic_estimator_agent")
@catch_agent_errors("traffic_estimator_agent")
async def traffic_estimator_agent(state: DesignState):
    clarified_requirements = state["clarified_requirements"]
    messages = prompt.format_messages(
        user_clarifications=state["user_clarifications"],
        clarified_requirements=clarified_requirements
    )
    #NOTE: this is what model decides
    inputs = await invoke_structured(llm,TrafficInputs,messages)

    return Command(
        goto="supervisor",
        update={"traffic_estimates": build_estimate(inputs)},
    )

#FIXED
#The calculator result was never used directly
#it was slow taking 3-5 llm calls per run , reasoning made it 12 calls and then 502
