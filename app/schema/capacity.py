from typing import Literal

from pydantic import BaseModel, Field


class CapacityInputs(BaseModel):
    """What the model decides. It does no math."""
    assumptions: str = Field(min_length=1, max_length=400)
    replication_factor: int = Field(ge=1, le=6)
    rps_per_node: int = Field(ge=50, le=5000)
    confidence: Literal["high", "low"]


class MediaCapacityInputs(CapacityInputs):
    """Used when the product stores photos, video, audio or files."""
    media_uploads_per_user_per_day: float = Field(gt=0, le=100)
    media_views_per_user_per_day: float = Field(gt=0, le=5000)
    avg_media_size_mb: float = Field(gt=0, le=10_000)


class CapacityPlan(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    storage_per_day_gb: float = Field(ge=0)
    storage_per_year_tb: float = Field(ge=0)
    replication_factor: int = Field(ge=1)
    bandwidth_peak_mbps: float = Field(ge=0)
    bandwidth_avg_mbps: float = Field(ge=0)
    estimated_compute_nodes: int = Field(ge=2)
    reasoning: str = Field(min_length=1)
    confidence: Literal["high", "low"]
