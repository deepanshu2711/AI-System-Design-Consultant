from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from app.schema._validators import _reject_blank_or_placeholder


def _normalize_table_key(name: str) -> str:
    """Plural-tolerant lookup key, e.g. "User" and "Users" both -> "user"."""
    key = name.strip().lower()
    if key.endswith("es"):
        return key[:-2]
    if key.endswith("s"):
        return key[:-1]
    return key


class Column(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    data_type: str = Field(min_length=1, max_length=150)
    # e.g., ["NOT NULL", "DEFAULT NOW()"]
    constraints: list[str] = Field(default_factory=list, max_length=5)
    description: str = Field(min_length=1, max_length=400)

    _check_text = field_validator("name","data_type","description")(_reject_blank_or_placeholder)


class Index(BaseModel):
    reasoning: str = Field(min_length=1, max_length=400)
    name: str = Field(min_length=1, max_length=150)
    columns: list[str] = Field(min_length=1,max_length=5)
    # "btree", "hash", "gin", "gist"
    index_type: str = Field(min_length=1, max_length=150)

    _check_text = field_validator("name","index_type","reasoning")(_reject_blank_or_placeholder)

class Relationship(BaseModel):
    from_table: str = Field(min_length=1, max_length=150)
    to_table: str = Field(min_length=1, max_length=150)
    relationship_type: Literal["one-to-one", "one-to-many", "many-to-many"]
    description: str = Field(min_length=1, max_length=400)


class TableInput(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1, max_length=400)
    columns: list[Column] = Field(min_length=1,max_length=12)
    indexes: list[Index] = Field(max_length=4)
    rows_basis: Literal["per_user", "per_user_per_day", "total_per_month"]
    rows: float = Field(gt=0)
    partition_key: str = Field(min_length=1, max_length=150)

    _check_text = field_validator(
        "name", "description")(_reject_blank_or_placeholder)

class DatabaseInputs(BaseModel):
    """What the model decides. It does no math.

    The model writes fields in this order, so tables come before the
    relationships and queries that refer to them.
    """
    reasoning: str = Field(min_length=1, max_length=600)
    database_type: str = Field(min_length=1, max_length=150)
    confidence: Literal["high", "low"]
    tables: list[TableInput] = Field(min_length=2, max_length=8)
    relationships: list[Relationship] = Field(max_length=12)
    sample_queries: list[str] = Field(min_length=1, max_length=4)

class Table(BaseModel):
    name: str
    columns: list[Column]
    indexes: list[Index]
    description: str
    # e.g., "~10M rows/year"
    estimated_row_count: str

class DatabaseDesign(BaseModel):
    """What the rest of the graph uses. Built in Python."""
    # "PostgreSQL", "MongoDB", "DynamoDB", etc.
    database_type: str
    reasoning: str
    confidence: Literal["high", "low"]
    partitioning_strategy: str
    sample_queries: list[str]
    tables: list[Table]
    relationships: list[Relationship]
