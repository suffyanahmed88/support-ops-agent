"""The run and tool call state machines.

Every status change goes through ``check_transition``, so these tables are the complete
list of what can happen. docs/architecture.md draws the same tables.
"""

from collections.abc import Mapping
from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class CallStatus(StrEnum):
    PROPOSED = "proposed"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    # An external side effect was authorised and recorded, and its outcome is not known yet.
    EXECUTING = "executing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INVALID = "invalid"
    DENIED = "denied"
    REJECTED = "rejected"
    # The run ended before this call was looked at.
    SKIPPED = "skipped"
    # The run gave up on an external side effect that may or may not have happened.
    UNRESOLVED = "unresolved"


RUN_TRANSITIONS: Mapping[RunStatus, frozenset[RunStatus]] = {
    RunStatus.QUEUED: frozenset({RunStatus.RUNNING}),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.QUEUED,
            RunStatus.AWAITING_APPROVAL,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
        }
    ),
    RunStatus.AWAITING_APPROVAL: frozenset({RunStatus.QUEUED}),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
}

_EXECUTION_RESULTS = {
    CallStatus.SUCCEEDED,
    CallStatus.FAILED,
    CallStatus.DENIED,
    CallStatus.INVALID,
    CallStatus.EXECUTING,
    CallStatus.SKIPPED,
}

CALL_TRANSITIONS: Mapping[CallStatus, frozenset[CallStatus]] = {
    CallStatus.PROPOSED: frozenset({*_EXECUTION_RESULTS, CallStatus.AWAITING_APPROVAL}),
    CallStatus.AWAITING_APPROVAL: frozenset({CallStatus.APPROVED, CallStatus.REJECTED}),
    CallStatus.APPROVED: frozenset(_EXECUTION_RESULTS),
    CallStatus.EXECUTING: frozenset(
        {CallStatus.SUCCEEDED, CallStatus.FAILED, CallStatus.UNRESOLVED}
    ),
    CallStatus.SUCCEEDED: frozenset(),
    CallStatus.FAILED: frozenset(),
    CallStatus.INVALID: frozenset(),
    CallStatus.DENIED: frozenset(),
    CallStatus.REJECTED: frozenset(),
    CallStatus.SKIPPED: frozenset(),
    CallStatus.UNRESOLVED: frozenset(),
}

ACTIVE_RUN_STATUSES = frozenset(status for status in RunStatus if RUN_TRANSITIONS[status])
# Calls a running run still has to work on, in order.
OPEN_CALL_STATUSES = frozenset({CallStatus.PROPOSED, CallStatus.APPROVED, CallStatus.EXECUTING})


class IllegalTransitionError(RuntimeError):
    """A bug: the code attempted a transition that the tables do not allow."""


def check_transition[StatusT: StrEnum](
    table: Mapping[StatusT, frozenset[StatusT]], current: StatusT, target: StatusT
) -> StatusT:
    """Return ``target`` if it may follow ``current``."""
    if target not in table[current]:
        raise IllegalTransitionError(f"{type(current).__name__}: {current} -> {target}")
    return target
