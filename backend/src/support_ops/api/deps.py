"""Request dependencies."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from support_ops.config import Settings
from support_ops.db.session import Database


@dataclass(frozen=True)
class AppState:
    """Everything that lives as long as the application."""

    settings: Settings
    db: Database


def get_state(connection: HTTPConnection) -> AppState:
    state: AppState = connection.app.state.support_ops
    return state


StateDep = Annotated[AppState, Depends(get_state)]
