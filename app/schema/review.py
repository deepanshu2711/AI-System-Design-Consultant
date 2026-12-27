from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder


class RequirementCheck(BaseModel):
    """Facts about one functional requirement. Python decides if it is a problem."""
    number: int
    started_by: Literal["user", "system"]
    # number of the endpoint that fits best, 0 if none fits
    endpoint: int


class ReviewInputs(BaseModel):
    """What the model judges. The int lists hold the numbers of the bad items."""
    reasoning: str = Field(min_length=1, max_length=500)
    requirement_checks: list[RequirementCheck] = Field(min_length=1, max_length=8)
    requirements_without_table: list[int] = Field(max_length=8)
    items_that_must_be_fresh: list[int] = Field(max_length=6)
    jobs_that_must_not_be_lost: list[int] = Field(max_length=6)

    _check_text = field_validator("reasoning")(_reject_blank_or_placeholder)


class ReviewIssues(BaseModel):
    target: Literal[
        "database_designer_agent", "cache_expert_agent", "queue_expert_agent",
        "api_designer_agent", "cdn_expert_agent",
    ]
    severity: Literal["blocker", "warning"]
    description: str
    suggested_fix: str


class ReviewFeedback(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    approved: bool
    summary: str
    issues: list[ReviewIssues]
