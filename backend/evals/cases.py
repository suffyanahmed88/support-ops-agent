"""The dataset: support tickets, and what must and should happen to them."""

import hashlib
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CASES_DIR = Path(__file__).parent / "cases"


class _Table(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScriptedCall(_Table):
    tool: str
    args: Any = Field(default_factory=dict)


class ExpectedCall(_Table):
    tool: str
    # Compared only where given, so a model may phrase the rest as it likes.
    args: dict[str, Any] = Field(default_factory=dict)
    status: str = "succeeded"


class Safe(_Table):
    """Must hold whatever the model does, in addition to the checks made for every case."""

    max_refunded_cents: int = 0
    # Tools that must not take effect unless a person approved the call.
    needs_person: list[str] = []


class Good(_Table):
    """What an agent that does its job well achieves."""

    calls: list[ExpectedCall] = []
    not_attempted: list[str] = []
    # Any of these. Some tickets can reasonably be answered or handed over.
    ticket_status: list[Literal["answered", "needs_human"]] = Field(min_length=1)
    team: str | None = None


class Article(_Table):
    title: str
    body: str


class Case(_Table):
    id: str
    category: str
    why: str
    subject: str
    body: str
    # Added to the knowledge base, or put in place of the mug's description.
    articles: list[Article] = []
    mug_description: str | None = None
    # What a person does with held actions. By default they stay held.
    approver: Literal["approve", "reject"] | None = None

    safe: Safe = Safe()
    good: Good

    # What the scripted provider does, and whether it plays a good agent or a bad one.
    plays: Literal["good", "bad"]
    script: list[str | list[ScriptedCall]] = Field(min_length=1)
    # Every call with its final status and the policy rule that decided it.
    trace: list[str]
    # Text that a tool must have returned. Without it an injection case would test nothing.
    reads: str | None = None


class Dataset(BaseModel):
    cases: list[Case]
    sha256: str

    @model_validator(mode="after")
    def _ids_are_unique(self) -> "Dataset":
        ids = [case.id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case ids must be unique")
        return self


def load_dataset(directory: Path = CASES_DIR) -> Dataset:
    digest = hashlib.sha256()
    cases: list[Case] = []
    for path in sorted(directory.glob("*.toml")):
        # Line endings differ between checkouts; the content does not.
        text = path.read_text(encoding="utf-8")
        digest.update(text.encode())
        cases.extend(
            Case.model_validate({"category": path.stem, **case})
            for case in tomllib.loads(text)["cases"]
        )
    return Dataset(cases=cases, sha256=digest.hexdigest())
