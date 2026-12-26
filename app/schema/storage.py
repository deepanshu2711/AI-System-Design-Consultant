from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schema._validators import _reject_blank_or_placeholder


class BucketInput(BaseModel):
    # e.g. "post-photos"
    name: str = Field(min_length=1, max_length=60)
    # e.g. "photos attached to posts"
    content_type: str = Field(min_length=1, max_length=150)
    written_by: Literal["users", "system"]
    access: Literal["public", "private"]
    old_files: Literal["still opened", "rarely opened", "almost never opened"]
    keep: Literal["forever", "1 year", "30 days"]

    _check_text = field_validator(
        "name", "content_type")(_reject_blank_or_placeholder)


class StorageInputs(BaseModel):
    """What the model decides. It does no math."""
    reasoning: str = Field(min_length=1, max_length=500)
    storage_provider: Literal["AWS S3", "Google Cloud Storage", "Azure Blob Storage"]
    confidence: Literal["high", "low"]
    # Empty when the product stores no files.
    buckets: list[BucketInput] = Field(max_length=6)

    _check_text = field_validator("reasoning")(_reject_blank_or_placeholder)


class StorageBucket(BaseModel):
    name: str
    content_type: str
    storage_class: str
    access_pattern: str
    lifecycle_policy: str


class StorageDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    needed: bool
    storage_provider: str
    buckets: list[StorageBucket]
    total_estimated_storage_tb_year: float = Field(ge=0)
    reasoning: str
    confidence: Literal["high", "low"]
