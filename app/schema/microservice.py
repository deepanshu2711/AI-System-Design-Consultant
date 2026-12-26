from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder


class ServiceInput(BaseModel):
    # e.g. "PostService"
    name: str = Field(min_length=1, max_length=150)
    responsibility: str = Field(min_length=1, max_length=300)
    # tables from the database design, empty for workers with no data
    owns_tables: list[str] = Field(max_length=8)

    _check_text = field_validator(
        "name", "responsibility")(_reject_blank_or_placeholder)


class CallInput(BaseModel):
    from_service: str = Field(min_length=1, max_length=150)
    to_service: str = Field(min_length=1, max_length=150)
    needs_answer: bool
    reason: str = Field(min_length=1, max_length=300)

    _check_text = field_validator("reason")(_reject_blank_or_placeholder)


class MicroserviceInputs(BaseModel):
    """What the model decides. Services come before the calls between them."""
    decomposition_rationale: str = Field(min_length=1, max_length=500)
    services: list[ServiceInput] = Field(min_length=1, max_length=8)
    calls: list[CallInput] = Field(max_length=12)

    _check_text = field_validator(
        "decomposition_rationale")(_reject_blank_or_placeholder)


class ServiceDefinition(BaseModel):
    name: str
    responsibility: str
    owns_data: list[str]


class ServiceCommunication(BaseModel):
    from_service: str
    to_service: str
    pattern: Literal["sync_rest", "async_queue", "async_event"]
    reason: str


class MicroserviceDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    services: list[ServiceDefinition]
    communications: list[ServiceCommunication]
    decomposition_rationale: str
    shared_concerns: str
