from typing import Literal
from pydantic import BaseModel, Field, model_validator


class TrafficInputs(BaseModel):
    """What the model decides. It does no math."""
    assumptions: str = Field(min_length=1, max_length=400)
    dau_millions: float = Field(gt=0)
    mau_millions: float = Field(gt=0)
    requests_per_user_per_day: float = Field(gt=0)
    stated_total_requests: float = Field(ge=0)
    stated_total_period: Literal["none", "day", "month"]
    peak_factor: float = Field(ge=1, le=10)
    read_percent: int = Field(ge=0, le=100)
    avg_request_size_kb: float = Field(gt=0)
    avg_response_size_kb: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_consistency(self):
        if self.dau_millions > self.mau_millions:
            raise ValueError("dau_millions cannot be greater than mau_millions")
        return self

class TrafficEstimate(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    dau: int = Field(gt=0)
    mau: int = Field(gt=0)
    peak_rps: float = Field(gt=0)
    avg_rps: float = Field(gt=0)
    read_write_ratio: str = Field(min_length=1)
    avg_request_size_kb: float = Field(gt=0)
    avg_response_size_kb: float = Field(gt=0)
    reasoning: str = Field(min_length=1)

