"""CLI entry point for mcp-leapy."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

import uvicorn

from . import __version__
from .config import Settings
from .server import build_http_app, create_server


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mcp-leapy",
        description="MCP server for Leapmotor electric vehicles (B03X, B05, B10, C10, T03).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=None,
        help="MCP transport mode (overrides MCP_TRANSPORT env var).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind host for streamable-http transport (overrides MCP_HOST).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port for streamable-http transport (overrides MCP_PORT).",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        default=False,
        help="Run with simulated B10 vehicle telemetry (no credentials or certs required).",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
        help="Logging verbosity (logged to stderr so stdio JSON-RPC stays clean).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)

    # Always log to stderr so stdout remains strictly reserved for stdio JSON-RPC frames.
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    overrides: dict[str, object] = {}
    if args.transport is not None:
        overrides["mcp_transport"] = args.transport
    if args.host is not None:
        overrides["mcp_host"] = args.host
    if args.port is not None:
        overrides["mcp_port"] = args.port
    if args.mock:
        overrides["leapmotor_mock_mode"] = True

    settings = Settings(**overrides)  # type: ignore[arg-type]

    # Fail fast on missing live credentials/certs before accepting MCP requests
    try:
        settings.validate_live_credentials()
    except ValueError as exc:
        logging.getLogger(__name__).error("%s", exc)
        sys.exit(2)

    server = create_server(settings)

    if settings.mcp_transport == "stdio":
        server.run(transport="stdio")
    else:
        app = build_http_app(server, settings)
        uvicorn.run(
            app,
            host=settings.mcp_host,
            port=settings.mcp_port,
            log_level=args.log_level.lower(),
        )


if __name__ == "__main__":
    main()
