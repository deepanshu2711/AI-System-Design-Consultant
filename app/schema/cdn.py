from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder


class CdnContentInput(BaseModel):
    # e.g. "profile photos"
    name: str = Field(min_length=1, max_length=150)
    changes: Literal["never", "sometimes", "often"]
    access: Literal["public", "private"]
    popularity: Literal["low", "medium", "high"]

    _check_text = field_validator("name")(_reject_blank_or_placeholder)


class CdnInputs(BaseModel):
    """What the model decides. It does no math."""
    reasoning: str = Field(min_length=1, max_length=500)
    cdn_provider: Literal["CloudFront", "Cloudflare", "Fastly"]
    coverage: Literal["one country", "one region", "global"]
    # e.g. "India", or "worldwide"
    user_location: str = Field(min_length=1, max_length=150)
    confidence: Literal["high", "low"]
    # Empty when nothing is worth caching at the edge.
    content: list[CdnContentInput] = Field(max_length=6)

    _check_text = field_validator(
        "reasoning", "user_location")(_reject_blank_or_placeholder)


class CdnDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    needed: bool
    cdn_provider: str
    cached_content_types: list[str]
    cache_invalidation_strategy: str
    edge_locations_strategy: str
    reasoning: str
    confidence: Literal["high", "low"]
