"""Keyset pagination, newest first. Page sizes are always capped."""

import uuid
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, select, tuple_
from sqlalchemy.orm import InstrumentedAttribute

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[uuid.UUID | None, Query(description="The `next` value of the previous page.")]


class Page[ItemT](BaseModel):
    items: list[ItemT]
    next: uuid.UUID | None


def older_than[CreatedT](
    created_at: InstrumentedAttribute[CreatedT],
    row_id: InstrumentedAttribute[uuid.UUID],
    cursor: uuid.UUID,
) -> ColumnElement[bool]:
    """Rows that sort after ``cursor`` when ordered by (created_at, id) descending."""
    table = created_at.class_
    position = select(table.created_at, table.id).where(table.id == cursor).scalar_subquery()
    return tuple_(created_at, row_id) < position
