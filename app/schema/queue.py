from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder

DeliveryGuarantee = Literal["at-most-once", "at-least-once"]
Ordering = Literal["none", "per-key"]


class TopicInput(BaseModel):
    reasoning: str = Field(min_length=1, max_length=400)
    # e.g. "video-transcoding-jobs"
    name: str = Field(min_length=1, max_length=150)
    producer: str = Field(min_length=1, max_length=150)
    consumer: str = Field(min_length=1, max_length=150)
    # e.g. "post_id, author_id, created_at"
    message_schema: str = Field(min_length=1, max_length=400)
    trigger: Literal["write", "read"]
    how_often: Literal["rarely", "sometimes", "often", "always"]
    fan_out: Literal["one", "few", "many"]
    work: Literal["fast", "normal", "slow", "very slow"]
    delivery_guarantee: DeliveryGuarantee
    ordering_requirement: Ordering

    _check_text = field_validator(
        "reasoning", "name", "producer", "consumer", "message_schema",
    )(_reject_blank_or_placeholder)


class QueueInputs(BaseModel):
    """What the model decides. It does no math."""
    reasoning: str = Field(min_length=1, max_length=500)
    needs_replay: bool
    confidence: Literal["high", "low"]
    # Empty when the product has no background work.
    topics: list[TopicInput] = Field(max_length=6)

    _check_text = field_validator("reasoning")(_reject_blank_or_placeholder)


class QueueTopic(BaseModel):
    name: str
    producer: str
    consumer: str
    message_schema: str
    delivery_guarantee: DeliveryGuarantee
    ordering_requirement: Ordering
    retry_policy: str
    dead_letter_strategy: str
    reasoning: str


class QueueDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    broker_type: Literal["none", "message-queue", "log-based-streaming"]
    broker_engine: str
    reasoning: str
    confidence: Literal["high", "low"]
    backpressure_strategy: str
    scaling_strategy: str
    estimated_throughput_msgs_per_sec: float = Field(ge=0)
    estimated_queue_depth_notes: str
    sample_flow: str
    topics: list[QueueTopic]
