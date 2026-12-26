import math

from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.queue_expert.v1 import QUEUE_EXPERT_SYSTEM_PROMPT
from app.schema.queue import QueueDesign, QueueInputs, QueueTopic, TopicInput
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.review_feedback import revision_notice
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

# What the model's words mean in numbers.
SHARE = {"rarely": 0.01, "sometimes": 0.1, "often": 0.5, "always": 1.0}
MESSAGES = {"one": 1, "few": 5, "many": 200}
SECONDS = {"fast": 0.01, "normal": 0.1, "slow": 3, "very slow": 60}

KAFKA_ABOVE_MSGS = 20_000  # per second, above this one RabbitMQ node struggles
TARGET_UTILIZATION = 0.7   # leave 30% headroom on every worker
MIN_WORKERS = 2            # one worker is a single point of failure
OUTAGE_SECONDS = 600       # size the backlog for a 10 minute outage

llm = build_llm(num_predict=2048, timeout=600, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", QUEUE_EXPERT_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Traffic estimates:\n{traffic_estimates}\n\n"
     "Database tables:\n{tables}\n\n"
     "Design the background work."),
])


def _peak_rate(topic: TopicInput, traffic: TrafficEstimate) -> float:
    """Messages per second at peak."""
    read, write = (int(n) / 100 for n in traffic.read_write_ratio.split(":"))
    requests = traffic.peak_rps * (read if topic.trigger == "read" else write)
    return requests * SHARE[topic.how_often] * MESSAGES[topic.fan_out]


def _workers(topic: TopicInput, rate: float) -> int:
    return max(MIN_WORKERS, math.ceil(rate * SECONDS[topic.work] / TARGET_UTILIZATION))


def _build_topic(topic: TopicInput) -> QueueTopic:
    if topic.delivery_guarantee == "at-least-once":
        retry = "5 retries with exponential backoff, then dead-letter"
        dead_letter = f"Move to {topic.name}-dlq and alert when it is not empty"
        note = " Messages can arrive twice, so the consumer must skip ids it has already handled."
    else:
        retry = "No retries"
        dead_letter = "None, a lost message is acceptable here"
        note = ""

    return QueueTopic(
        name=topic.name,
        producer=topic.producer,
        consumer=topic.consumer,
        message_schema=topic.message_schema,
        delivery_guarantee=topic.delivery_guarantee,
        ordering_requirement=topic.ordering_requirement,
        retry_policy=retry,
        dead_letter_strategy=dead_letter,
        reasoning=topic.reasoning + note,
    )


def build_queue(inputs: QueueInputs, traffic: TrafficEstimate) -> QueueDesign:
    # Drop repeated topics, they would be counted twice.
    topics = list({t.name.strip().lower(): t for t in inputs.topics}.values())

    if not topics:
        return QueueDesign(
            broker_type="none",
            broker_engine="no queue",
            reasoning=inputs.reasoning,
            confidence=inputs.confidence,
            backpressure_strategy="not needed",
            scaling_strategy="not needed",
            estimated_throughput_msgs_per_sec=0,
            estimated_queue_depth_notes="No queue",
            sample_flow="No background work",
            topics=[],
        )

    rates = [_peak_rate(t, traffic) for t in topics]
    peak = sum(rates)
    workers = ", ".join(
        f"{t.name} {_workers(t, rate):,}" for t, rate in zip(topics, rates))

    use_kafka = inputs.needs_replay or peak > KAFKA_ABOVE_MSGS
    why = ("messages must be replayed or shared" if inputs.needs_replay
           else f"peak is above {KAFKA_ABOVE_MSGS:,} messages per second" if use_kafka
           else "the load is small enough for a simple queue")

    first = topics[0]
    return QueueDesign(
        broker_type="log-based-streaming" if use_kafka else "message-queue",
        broker_engine="Kafka" if use_kafka else "RabbitMQ",
        reasoning=(
            f"{inputs.reasoning} About {peak:,.2f} messages per second at peak. "
            f"Broker chosen because {why}."
        ),
        confidence=inputs.confidence,
        backpressure_strategy=(
            "messages wait in the queue and more workers start when the backlog grows"),
        scaling_strategy=f"workers needed at peak: {workers}",
        estimated_throughput_msgs_per_sec=round(peak, 2),
        estimated_queue_depth_notes=(
            f"Close to empty normally. If workers stop for {OUTAGE_SECONDS // 60} "
            f"minutes at peak, up to {peak * OUTAGE_SECONDS:,.0f} messages wait."
        ),
        sample_flow=f"{first.producer} -> {first.name} -> {first.consumer}",
        topics=[_build_topic(t) for t in topics],
    )


@timed_node("queue_expert_agent")
@catch_agent_errors("queue_expert_agent")
async def queue_expert_agent(state: DesignState):
    # The supervisor only routes here once all of these exist.
    requirements = state["clarified_requirements"]
    traffic = state["traffic_estimates"]
    database = state["database_design"]
    assert requirements is not None and traffic is not None and database is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        traffic_estimates=traffic,
        tables=table_summary(database),
    )

    # On a review round, show the model the design it is being asked to fix.
    previous = state.get("queue_expert")
    notice = revision_notice(state, "queue_expert_agent")
    if previous and notice:
        messages += [
            HumanMessage(f"Your previous design:\n{previous.model_dump_json()}"),
            notice,
        ]

    # NOTE: the model picks the background work, build_queue does the math
    inputs = await invoke_structured(llm, QueueInputs, messages)

    return Command(
        goto="supervisor",
        update={"queue_expert": build_queue(inputs, traffic)},
    )
