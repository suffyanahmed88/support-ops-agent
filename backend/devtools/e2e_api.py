"""The API with fresh demo data in a scratch database, for the browser tests.

``python -m devtools.e2e_api`` is started by ``web/playwright.config.ts``.
"""

import asyncio
import os
import sys

APP_URL = "postgresql+asyncpg://supportops_app:supportops-app-dev@127.0.0.1:55433/supportops_e2e"
OWNER_URL = "postgresql+asyncpg://supportops:supportops-dev@127.0.0.1:55433/supportops_e2e"

# Before the application is imported, and stronger than anything in a local .env file.
os.environ |= {
    "SUPPORTOPS_ENVIRONMENT": "development",
    "SUPPORTOPS_DATABASE_URL": APP_URL,
    "SUPPORTOPS_MODEL_PROVIDER": "scripted",
    # One test after another creates tickets faster than people do.
    "SUPPORTOPS_TICKETS_PER_MINUTE": "1000",
    "SUPPORTOPS_CORS_ORIGINS": '["http://127.0.0.1:8101"]',
}

from devtools.scratch_database import recreate_and_migrate  # noqa: E402
from support_ops.__main__ import main, run_seed  # noqa: E402
from support_ops.config import Settings  # noqa: E402

if __name__ == "__main__":
    recreate_and_migrate(OWNER_URL)
    asyncio.run(run_seed(Settings()))
    sys.argv[1:] = ["api"]
    main()
