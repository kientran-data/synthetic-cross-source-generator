"""Command-line interface for the independent OUT Consumer."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

from .batch_consumer import (
    BatchDownloadError,
    download_all_batches,
    download_batch,
    get_batch_metadata,
    list_batches,
)
from .config import OutSettings
from .gateway_client import GatewayClientError, NodeGatewayClient
from .persistence import PersistenceError, initialize_out_schema, persist_batch_csv, persist_query_export
from .query_consumer import QueryExportError, export_bhxh_query, export_camera_query

LOGGER = logging.getLogger("out_consumer")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    LOGGER.setLevel(level)
    # Prevent httpx/httpcore from logging raw request URLs and query strings at INFO level.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m out_consumer",
        description="OUT Consumer CLI — retrieve BHXH, Camera, Telecom, and Vehicle data exclusively via NODE Gateway.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. health
    sub.add_parser("health", help="Inspect NODE Gateway readiness (GET /health).")

    # 2. query {bhxh, camera}
    q_parser = sub.add_parser("query", help="Retrieve paginated query datasets through NODE Gateway.")
    q_sub = q_parser.add_subparsers(dest="dataset", required=True)

    bhxh_p = q_sub.add_parser("bhxh", help="Export BHXH records to local JSONL.")
    bhxh_p.add_argument("--from-date", dest="from_date", default=None)
    bhxh_p.add_argument("--to-date", dest="to_date", default=None)
    bhxh_p.add_argument("--province", dest="province", default=None)
    bhxh_p.add_argument("--page-size", dest="page_size", type=int, default=100)
    bhxh_p.add_argument("--persist", action="store_true", help="Also persist completed export into OUT PostgreSQL.")

    cam_p = q_sub.add_parser("camera", help="Export Camera observation records to local JSONL.")
    cam_p.add_argument("--camera-id", dest="camera_id", default=None)
    cam_p.add_argument("--road-name", dest="road_name", default=None)
    cam_p.add_argument("--observed-at-from", dest="observed_at_from", default=None)
    cam_p.add_argument("--observed-at-to", dest="observed_at_to", default=None)
    cam_p.add_argument("--page-size", dest="page_size", type=int, default=100)
    cam_p.add_argument("--persist", action="store_true", help="Also persist completed export into OUT PostgreSQL.")

    # 3. batches {list, metadata, download}
    b_parser = sub.add_parser("batches", help="List, inspect, or stream-download Telecom/Vehicle CSV batches via NODE.")
    b_sub = b_parser.add_subparsers(dest="batch_cmd", required=True)

    bl_p = b_sub.add_parser("list", help="List published batches for a dataset.")
    bl_p.add_argument("--dataset", required=True, choices=("telecom", "vehicle"))
    bl_p.add_argument("--page-size", dest="page_size", type=int, default=50)
    bl_p.add_argument("--continuation-token", dest="continuation_token", default=None)
    bl_p.add_argument("--all-pages", dest="all_pages", action="store_true")

    bm_p = b_sub.add_parser("metadata", help="Fetch published metadata manifest for one batch.")
    bm_p.add_argument("--dataset", required=True, choices=("telecom", "vehicle"))
    bm_p.add_argument("--batch-id", dest="batch_id", required=True)

    bd_p = b_sub.add_parser("download", help="Stream-download and verify SHA-256 for one or all batches.")
    bd_p.add_argument("--dataset", required=True, choices=("telecom", "vehicle"))
    target_grp = bd_p.add_mutually_exclusive_group(required=True)
    target_grp.add_argument("--batch-id", dest="batch_id", default=None)
    target_grp.add_argument("--all", dest="download_all", action="store_true")
    bd_p.add_argument("--persist", action="store_true", help="Also persist verified CSV batch into OUT PostgreSQL.")

    # 4. persist (explicit standalone import of already-downloaded/exported local artifacts)
    p_parser = sub.add_parser("persist", help="Import an already-verified local export or batch into OUT PostgreSQL.")
    p_parser.add_argument("--dataset", required=True, choices=("bhxh", "camera", "telecom", "vehicle"))
    id_grp = p_parser.add_mutually_exclusive_group(required=True)
    id_grp.add_argument("--run-id", dest="run_id", default=None, help="UUID run_id for bhxh/camera JSONL export.")
    id_grp.add_argument("--batch-id", dest="batch_id", default=None, help="UUID batch_id for telecom/vehicle CSV batch.")

    # 5. init-db (explicit OUT PostgreSQL schema initialization)
    sub.add_parser("init-db", help="Initialize and validate the independent OUT PostgreSQL schema.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    need_token = args.command in {"query", "batches"}
    need_db = args.command in {"persist", "init-db"} or bool(getattr(args, "persist", False))

    try:
        settings = OutSettings.from_env(
            require_gateway_token=need_token,
            require_persistence=need_db,
        )
    except ValueError as exc:
        print(f"ERROR [out_consumer] Configuration error: {exc}", file=sys.stderr)
        return 2

    _configure_logging(settings.log_level)

    try:
        if args.command == "init-db":
            assert settings.db is not None
            initialize_out_schema(settings.db)
            print(json.dumps({"status": "ok", "action": "init-db"}, indent=2))
            return 0

        if args.command == "persist":
            if args.dataset in {"bhxh", "camera"}:
                if not args.run_id:
                    print("ERROR [out_consumer] --run-id is required for bhxh/camera persistence", file=sys.stderr)
                    return 2
                res = persist_query_export(settings, dataset=args.dataset, run_id=args.run_id)
            else:
                if not args.batch_id:
                    print("ERROR [out_consumer] --batch-id is required for telecom/vehicle persistence", file=sys.stderr)
                    return 2
                res = persist_batch_csv(settings, dataset=args.dataset, batch_id=args.batch_id)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        with NodeGatewayClient(settings) as client:
            if args.command == "health":
                status_code, payload = client.check_health()
                print(json.dumps({"http_status": status_code, **payload}, ensure_ascii=False, indent=2))
                return 0 if status_code == 200 else 1

            if args.command == "query":
                if args.dataset == "bhxh":
                    manifest, _ = export_bhxh_query(
                        client,
                        settings,
                        from_date=args.from_date,
                        to_date=args.to_date,
                        province=args.province,
                        page_size=args.page_size,
                    )
                else:
                    manifest, _ = export_camera_query(
                        client,
                        settings,
                        camera_id=args.camera_id,
                        road_name=args.road_name,
                        observed_at_from=args.observed_at_from,
                        observed_at_to=args.observed_at_to,
                        page_size=args.page_size,
                    )
                output: dict[str, Any] = {"export": manifest}
                if args.persist:
                    output["persistence"] = persist_query_export(
                        settings, dataset=args.dataset, run_id=str(manifest["run_id"])
                    )
                print(json.dumps(output, ensure_ascii=False, indent=2))
                return 0

            if args.command == "batches":
                if args.batch_cmd == "list":
                    res = list_batches(
                        client,
                        settings,
                        dataset=args.dataset,
                        page_size=args.page_size,
                        continuation_token=args.continuation_token,
                        all_pages=args.all_pages,
                    )
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 0

                if args.batch_cmd == "metadata":
                    res = get_batch_metadata(client, settings, dataset=args.dataset, batch_id=args.batch_id)
                    print(json.dumps(res, ensure_ascii=False, indent=2))
                    return 0

                if args.batch_cmd == "download":
                    if args.download_all:
                        manifests = download_all_batches(client, settings, dataset=args.dataset)
                        persisted = (
                            [
                                persist_batch_csv(settings, dataset=args.dataset, batch_id=str(m["batch_id"]))
                                for m in manifests
                            ]
                            if args.persist
                            else []
                        )
                        out: dict[str, Any] = {"downloaded": manifests}
                        if args.persist:
                            out["persistence"] = persisted
                        print(json.dumps(out, ensure_ascii=False, indent=2))
                        return 0

                    manifest, _ = download_batch(client, settings, dataset=args.dataset, batch_id=args.batch_id)
                    out = {"download": manifest}
                    if args.persist:
                        out["persistence"] = persist_batch_csv(
                            settings, dataset=args.dataset, batch_id=str(manifest["batch_id"])
                        )
                    print(json.dumps(out, ensure_ascii=False, indent=2))
                    return 0

    except (GatewayClientError, QueryExportError, BatchDownloadError, PersistenceError) as exc:
        LOGGER.error("Operation failed error_code=%s message=%s", exc.error_code, str(exc))
        print(
            json.dumps({"status": "error", "code": exc.error_code, "message": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        LOGGER.error("Unexpected OUT consumer error (%s)", type(exc).__name__)
        print(
            json.dumps(
                {"status": "error", "code": "INTERNAL_ERROR", "message": "Unexpected OUT consumer error"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    return 0
