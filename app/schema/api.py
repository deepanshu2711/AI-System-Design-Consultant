from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder


class EndpointInput(BaseModel):
    description: str = Field(min_length=1, max_length=400)
    action: Literal["list", "get", "create", "update", "delete", "action", "redirect"]
    # e.g. "/posts/{post_id}"
    path: str = Field(min_length=1, max_length=150)
    # a table from the database design, or "none"
    source_table: str = Field(min_length=1, max_length=150)
    access: Literal["public", "logged in", "owner only"]
    input_fields: list[str] = Field(max_length=10)
    output_fields: list[str] = Field(max_length=12)

    _check_text = field_validator(
        "description", "path")(_reject_blank_or_placeholder)


class ApiInputs(BaseModel):
    """What the model decides. It writes no JSON examples."""
    reasoning: str = Field(min_length=1, max_length=500)
    needs_realtime: bool
    confidence: Literal["high", "low"]
    endpoints: list[EndpointInput] = Field(min_length=1, max_length=10)

    _check_text = field_validator("reasoning")(_reject_blank_or_placeholder)


class ApiParameter(BaseModel):
    name: str
    location: Literal["path", "query", "body"]
    data_type: str
    required: bool
    description: str


class ApiResponse(BaseModel):
    status_code: int
    description: str
    example_body: str


class ApiEndpoint(BaseModel):
    method: Literal["GET", "POST", "PATCH", "DELETE"]
    path: str
    description: str
    request_body_example: str | None
    requires_auth: bool
    rate_limit_notes: str
    source_table: str | None
    parameters: list[ApiParameter]
    responses: list[ApiResponse]


class ApiDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    api_style: Literal["REST", "REST + WebSocket"]
    reasoning: str
    confidence: Literal["high", "low"]
    base_path: str
    versioning_strategy: str
    auth_strategy: str
    pagination_strategy: str
    error_format: str
    endpoints: list[ApiEndpoint]
