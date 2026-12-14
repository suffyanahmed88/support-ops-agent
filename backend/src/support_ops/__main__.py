"""Command line: ``python -m support_ops {api,worker,seed,openapi}``."""

import argparse
import asyncio
import json

import uvicorn

from support_ops.config import Settings, get_settings
from support_ops.main import create_app, open_database, run_worker
from support_ops.seed import DEMO_PASSWORD, SeedRefusedError, seed

MAX_CONNECTIONS = 500
MAX_WEBSOCKET_MESSAGE_BYTES = 8 * 1024


async def run_seed(settings: Settings) -> None:
    async with open_database(settings) as db:
        try:
            created = await seed(db, settings)
        except SeedRefusedError as error:
            raise SystemExit(str(error)) from error
    print("Demo data created." if created else "Demo data already exists.")
    print(
        f"Log in as admin, approver, approver2, agent or viewer @lantern.example: {DEMO_PASSWORD}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="support_ops")
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="serve the HTTP API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8100)
    commands.add_parser("worker", help="process runs without serving the API")
    commands.add_parser("seed", help="create fictional demo data (development only)")
    commands.add_parser("openapi", help="print the API description (needs no settings)")
    arguments = parser.parse_args()

    if arguments.command == "worker":
        asyncio.run(run_worker(get_settings()))
        return
    if arguments.command == "seed":
        asyncio.run(run_seed(get_settings()))
        return

    if arguments.command == "openapi":
        # Nothing is started, so the address of the database does not matter.
        settings = Settings(
            _env_file=None, environment="development", database_url="postgresql+asyncpg://unused"
        )
        print(json.dumps(create_app(settings).openapi(), indent=2))
        return

    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=arguments.host,
        port=arguments.port,
        # Our middleware writes the access log, with request identifiers.
        log_config=None,
        access_log=False,
        limit_concurrency=MAX_CONNECTIONS,
        timeout_graceful_shutdown=int(settings.shutdown_grace_seconds),
        # Clients only ever send one short message.
        ws_max_size=MAX_WEBSOCKET_MESSAGE_BYTES,
    )


if __name__ == "__main__":
    main()
