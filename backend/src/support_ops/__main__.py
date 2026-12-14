"""Command line: ``python -m support_ops {api,worker}``."""

import argparse
import asyncio

import uvicorn

from support_ops.config import get_settings
from support_ops.main import create_app, run_worker

MAX_CONNECTIONS = 500
MAX_WEBSOCKET_MESSAGE_BYTES = 8 * 1024


def main() -> None:
    parser = argparse.ArgumentParser(prog="support_ops")
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="serve the HTTP API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8100)
    commands.add_parser("worker", help="process runs without serving the API")
    arguments = parser.parse_args()

    if arguments.command == "worker":
        asyncio.run(run_worker(get_settings()))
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
