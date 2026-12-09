"""CLI for manual operator batch CSV publication."""

from __future__ import annotations

import argparse
import json
import sys

from .config import UploaderSettings
from .uploader import BatchPublishError, BatchValidationError, publish_batch


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m batch_uploader",
        description="Operator-controlled batch CSV uploader for Telecom and Vehicle datasets.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upload", help="Validate and publish an approved source CSV batch.")
    up.add_argument(
        "--dataset",
        required=True,
        choices=("telecom", "vehicle"),
        help="Approved dataset identifier to publish (telecom or vehicle).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "upload":
        parser.error("Unsupported command")

    try:
        settings = UploaderSettings.from_env()
    except ValueError as exc:
        print(f"ERROR [batch_uploader] Configuration error: {exc}", file=sys.stderr)
        return 2

    try:
        manifest = publish_batch(settings, args.dataset)
    except (BatchValidationError, BatchPublishError) as exc:
        print(f"ERROR [batch_uploader] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERROR [batch_uploader] Unexpected upload failure ({type(exc).__name__})", file=sys.stderr)
        return 1

    # Output aggregate publication metadata only (never source rows or credentials).
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0
