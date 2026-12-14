"""Declarative base and column helpers shared by all models."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKey, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

type JsonObject = dict[str, Any]


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 (SQLAlchemy reads this class attribute)
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        JsonObject: JSONB,
    }


class OrgScoped:
    """Mixin for rows that belong to one organisation.

    Row-level security filters on ``org_id``. Foreign keys between these tables are
    composite, ``(org_id, parent_id)``, because PostgreSQL does not apply row-level
    security to foreign key checks: without the extra column a row could reference a
    parent that belongs to another organisation.
    """

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))


class CreatedAt:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


def str_enum(enum: type[StrEnum], name: str) -> Enum:
    """A text column with a CHECK constraint, which is easier to migrate than a native enum."""
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=40,
        values_callable=lambda members: [member.value for member in members],
    )
