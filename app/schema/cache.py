from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder

Invalidation = Literal["delete on write", "update on write", "ttl only"]
EvictionPolicy = Literal["LRU", "LFU"]


class CachedItemInput(BaseModel):
    reasoning: str = Field(min_length=1, max_length=400)
    name: str = Field(min_length=1, max_length=150)
    # a table from the database design, or "none" for things like sessions
    source_table: str = Field(min_length=1, max_length=150)
    # e.g. "feed:{user_id}"
    cache_key_pattern: str = Field(min_length=1, max_length=150)
    ttl_seconds: int = Field(gt=0, le=2_592_000)  # 30 days
    invalidation: Invalidation
    keys_basis: Literal["per_active_user", "total"]
    keys: float = Field(gt=0)
    value_size: Literal["tiny", "small", "medium", "large"]

    _check_text = field_validator(
        "reasoning", "name", "cache_key_pattern")(_reject_blank_or_placeholder)


class CacheInputs(BaseModel):
    """What the model decides. It does no math."""
    reasoning: str = Field(min_length=1, max_length=500)
    cache_engine: Literal["Redis", "Memcached"]
    eviction_policy: EvictionPolicy
    hit_ratio_percent: int = Field(ge=50, le=99)
    hot_key_risk_notes: str = Field(min_length=1, max_length=400)
    confidence: Literal["high", "low"]
    cached_items: list[CachedItemInput] = Field(min_length=1, max_length=6)

    _check_text = field_validator(
        "reasoning", "hot_key_risk_notes")(_reject_blank_or_placeholder)


class CachedItem(BaseModel):
    name: str
    source_table: str
    cache_key_pattern: str
    ttl_seconds: int
    eviction_policy: EvictionPolicy
    invalidation_strategy: Invalidation
    reasoning: str


class CacheDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    cache_type: Literal["single-node", "distributed"]
    cache_engine: str
    reasoning: str
    confidence: Literal["high", "low"]
    consistency_model: str
    cache_hit_ratio_target: str
    hot_key_risk_notes: str
    cache_aside_vs_write_through: Literal["cache-aside", "write-through", "mixed"]
    estimated_memory_gb: float = Field(gt=0)
    sample_access_pattern: str
    cached_items: list[CachedItem]
