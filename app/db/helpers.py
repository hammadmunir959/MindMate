"""Shared SQLAlchemy query and model update helpers (CQ-01, CQ-06)."""

from typing import Any, Iterable, TypeVar

from pydantic import BaseModel as PydanticBaseModel
from sqlalchemy.orm import Query

T = TypeVar("T")


def active(query: Query, model: Any) -> Query:
    """Apply the standard soft-delete filter (is_deleted == False)."""
    return query.filter(model.is_deleted == False)  # noqa: E712


def apply_update(
    obj: T,
    schema: PydanticBaseModel,
    *,
    exclude: Iterable[str] = (),
) -> T:
    """Apply only explicitly provided fields from a Pydantic schema onto a model instance."""
    excluded = set(exclude)
    update_data = schema.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if field in excluded:
            continue
        setattr(obj, field, value)
    return obj

