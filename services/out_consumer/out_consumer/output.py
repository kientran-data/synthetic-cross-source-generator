"""Safe local output paths, incremental hashing, and atomic artifact finalization for OUT."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

SAFE_DATASETS = frozenset({"bhxh", "camera", "telecom", "vehicle"})
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
HASH_CHUNK_BYTES = 256 * 1024


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe_artifact_dir(base_dir: Path, dataset: str, artifact_id: str) -> Path:
    """Resolve and validate out_data/<dataset>/<uuid>/ preventing any path traversal."""
    if dataset not in SAFE_DATASETS:
        raise ValueError(f"Unsupported dataset directory: {dataset}")
    if not UUID_RE.fullmatch(artifact_id):
        raise ValueError("Artifact identifier must be a lowercase UUID")

    root = base_dir.resolve()
    target = (root / dataset / artifact_id).resolve()
    if root not in target.parents:
        raise ValueError("Artifact path escapes configured OUT_DATA_DIR")
    return target


def compute_file_sha256_and_size(path: Path) -> tuple[str, int]:
    """Stream-compute raw-byte SHA-256 and exact file size."""
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as fp:
        while True:
            chunk = fp.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            hasher.update(chunk)
    return hasher.hexdigest(), total


def atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write UTF-8 JSON via a sibling .part file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(target_path.suffix + ".part")
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        with tmp_path.open("wb") as fp:
            fp.write(data)
            fp.flush()
        tmp_path.replace(target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
