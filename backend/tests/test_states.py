import pytest

from support_ops.agent.states import (
    CALL_TRANSITIONS,
    RUN_TRANSITIONS,
    CallStatus,
    IllegalTransitionError,
    RunStatus,
)
from support_ops.db.models import Run, ToolCall


def test_every_status_has_an_entry() -> None:
    assert set(RUN_TRANSITIONS) == set(RunStatus)
    assert set(CALL_TRANSITIONS) == set(CallStatus)


def test_a_finished_run_cannot_start_again() -> None:
    run = Run(status=RunStatus.COMPLETED)

    with pytest.raises(IllegalTransitionError):
        run.move_to(RunStatus.RUNNING)


def test_a_held_action_cannot_run_without_a_decision() -> None:
    call = ToolCall(status=CallStatus.AWAITING_APPROVAL)

    for status in (CallStatus.EXECUTING, CallStatus.SUCCEEDED):
        with pytest.raises(IllegalTransitionError):
            call.move_to(status)
