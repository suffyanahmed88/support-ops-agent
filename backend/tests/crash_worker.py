"""A worker process that dies in the middle of a refund. Started by test_refunds.py.

``os._exit`` ends the process at once: no exception handlers, no rollback, no clean-up.
"""

import asyncio
import os
import sys

from support_ops.config import Settings
from support_ops.db.session import Database
from support_ops.llm.scripted import Script, ScriptedProvider, call, say
from support_ops.main import build_worker
from support_ops.payments.gateway import RefundReceipt, RefundRequest
from support_ops.payments.sandbox import SandboxGateway

EXIT_CODE = 42
REFUND_SCRIPT = [
    call(("issue_refund", {"order_number": "org-a-1", "amount_cents": 1_500, "reason": "Broken"})),
    say("Refunded."),
]


class DyingGateway(SandboxGateway):
    """Kills the process just before or just after the provider moves the money."""

    async def refund(self, request: RefundRequest) -> RefundReceipt:
        if sys.argv[1] == "after":
            await super().refund(request)
        os._exit(EXIT_CODE)


async def main() -> None:
    settings = Settings(_env_file=None)
    db = Database(settings.database_url)
    provider = ScriptedProvider([Script("", REFUND_SCRIPT)], fallback=[])
    await build_worker(db, settings, provider, DyingGateway(db)).run_until_idle()


if __name__ == "__main__":
    asyncio.run(main())
