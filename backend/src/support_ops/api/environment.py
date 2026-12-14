"""What this installation is connected to, so that a client can say so."""

from fastapi import APIRouter
from pydantic import BaseModel

from support_ops.api.deps import StateDep, Viewer
from support_ops.llm.factory import SCRIPTED

router = APIRouter(prefix="/v1", tags=["environment"])


class EnvironmentResponse(BaseModel):
    # What new runs will use. Each step of a run records what it really used.
    model_provider: str
    # True when a script plays the model and no model is called.
    model_is_scripted: bool
    # True as long as the only payment gateway is the sandbox, which moves no money.
    payments_are_simulated: bool


@router.get("/environment")
async def environment(_: Viewer, state: StateDep) -> EnvironmentResponse:
    return EnvironmentResponse(
        model_provider=state.provider_name,
        model_is_scripted=state.provider_name == SCRIPTED,
        payments_are_simulated=True,
    )
