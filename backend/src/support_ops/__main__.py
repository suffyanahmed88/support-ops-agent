"""Command line: ``python -m support_ops api``."""

import argparse

import uvicorn

from support_ops.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="support_ops")
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="serve the HTTP API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8100)
    arguments = parser.parse_args()

    # Our middleware writes the access log, with request identifiers.
    uvicorn.run(
        create_app(), host=arguments.host, port=arguments.port, log_config=None, access_log=False
    )


if __name__ == "__main__":
    main()
