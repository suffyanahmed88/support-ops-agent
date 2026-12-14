"""Driving runs in tests without HTTP or background tasks."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, text

from support_ops.agent.worker import Worker
from support_ops.auth.principal import Principal
from support_ops.config import Settings
from support_ops.db.base import Base
from support_ops.db.models import Role, Run, RunEvent, Ticket, ToolCall
from support_ops.db.session import Database
from support_ops.llm.base import ModelProvider, ModelRequest, ModelResponse
from support_ops.llm.scripted import ScriptedProvider, Turn
from support_ops.main import build_worker
from support_ops.payments.gateway import PaymentGateway
from support_ops.payments.sandbox import SandboxGateway
from support_ops.services.runs import start_run

from .factories import Tenant


class RecordingProvider(ScriptedProvider):
    """Plays one script for every ticket and keeps the requests it received."""

    def __init__(self, turns: Sequence[Turn]) -> None:
        super().__init__([], turns)
        self.requests: list[ModelRequest] = []

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return await super().generate(request)


class Harness:
    def __init__(self, db: Database, tenant: Tenant, settings: Settings) -> None:
        self.db = db
        self.tenant = tenant
        self.settings = settings

    def principal(self, role: Role) -> Principal:
        user = self.tenant.users[role]
        return Principal(user_id=user.id, org_id=user.org_id, role=role)

    def worker(
        self, provider: ModelProvider, gateway: PaymentGateway | None = None, **changes: Any
    ) -> Worker:
        settings = self.settings.model_copy(update=changes)
        return build_worker(self.db, settings, provider, gateway or SandboxGateway(self.db))

    async def start(self, body: str = "My mug arrived broken.", **budgets: int) -> uuid.UUID:
        """Open a ticket and queue a run for it."""
        ticket = Ticket(
            id=uuid.uuid4(),
            org_id=self.tenant.org.id,
            customer_id=self.tenant.customer.id,
            created_by=self.tenant.users[Role.AGENT].id,
            subject="Help",
            body=body,
        )
        async with self.db.org_session(self.tenant.org.id) as session:
            session.add(ticket)
            await session.flush()
            run = await start_run(
                session,
                self.principal(Role.AGENT),
                ticket.id,
                provider="scripted",
                settings=self.settings.model_copy(update=budgets),
            )
        return run.id

    async def play(self, turns: Sequence[Turn], **options: Any) -> Run:
        """Start a run, drive it as far as it goes, and return it."""
        run_id = await self.start(**options)
        await self.worker(RecordingProvider(turns)).run_until_idle()
        return await self.run(run_id)

    async def run(self, run_id: uuid.UUID) -> Run:
        async with self.db.org_session(self.tenant.org.id) as session:
            return await session.get_one(Run, run_id)

    async def ticket(self, run: Run) -> Ticket:
        async with self.db.org_session(self.tenant.org.id) as session:
            return await session.get_one(Ticket, run.ticket_id)

    async def all[RowT: Base](self, model: type[RowT]) -> list[RowT]:
        async with self.db.org_session(self.tenant.org.id) as session:
            return list(await session.scalars(select(model)))

    async def calls(self, run_id: uuid.UUID) -> list[ToolCall]:
        async with self.db.org_session(self.tenant.org.id) as session:
            query = select(ToolCall).where(ToolCall.run_id == run_id).order_by(ToolCall.position)
            return list(await session.scalars(query))

    async def event_types(self, run_id: uuid.UUID) -> list[str]:
        async with self.db.org_session(self.tenant.org.id) as session:
            query = select(RunEvent.type).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
            return list(await session.scalars(query))

    async def expire_leases(self) -> None:
        """Let time pass: every worker that holds a lease now counts as dead."""
        async with self.db.org_session(self.tenant.org.id) as session:
            await session.execute(
                text(
                    "UPDATE runs SET lease_expires_at = now() - interval '1 second' "
                    "WHERE status = 'running'"
                )
            )
