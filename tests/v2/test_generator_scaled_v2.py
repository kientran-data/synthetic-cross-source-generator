"""Unit & cross-source integrity tests for the V2 memory-bounded streaming generator."""

from __future__ import annotations

import csv
import gzip
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
GEN_SCRIPTS = str(REPO_ROOT / "generator" / "scripts")
if GEN_SCRIPTS not in sys.path:
    sys.path.insert(0, GEN_SCRIPTS)

import generate_scaled as gs  # noqa: E402


def test_exact_population_planning_at_10m_scale() -> None:
    plan = gs.plan_population(10_000_000, 10_000_000, 10_000_000, 10_000_000)
    assert plan["b_persons"] + plan["bhxh_two_period"] == 10_000_000
    assert plan["t_one"] + 2 * plan["t_two"] + 3 * plan["t_three"] == 10_000_000
    assert plan["t_one"] + plan["t_two"] + plan["t_three"] == plan["t_persons"]
    regions = [
        plan["only_btv"],
        plan["only_bt"],
        plan["only_bv"],
        plan["only_tv"],
        plan["only_b"],
        plan["only_t"],
        plan["only_v"],
        plan["none"],
    ]
    assert all(r >= 0 for r in regions)
    assert sum(regions) == plan["total_persons"]


def test_bijective_permutation_no_collisions() -> None:
    mod = 10_000
    mult = gs.coprime_multiplier(mod, 42)
    seen = {gs.permute_bijective(i, mod, mult, 17) for i in range(mod)}
    assert len(seen) == mod


def test_streaming_generation_exact_counts_and_cross_source_consistency(tmp_path: Path) -> None:
    manifest = gs.generate_datasets(
        ref_dir=REPO_ROOT / "generator" / "data" / "reference",
        output_dir=tmp_path,
        target_bhxh=500,
        target_telecom=500,
        target_vehicle=500,
        target_camera=500,
        seed=99,
        use_gzip=True,
        progress_every=0,
    )
    val = gs.validate_generated_output(manifest)
    for ds in ("bhxh", "telecom", "vehicle", "camera"):
        assert val[ds]["row_count"] == 500
        assert val[ds]["gt_leakage"] is False
        assert val[ds]["unique_keys"] == 500

    # Cross-source consistency check: BHXH ∩ Telecom identity parity + Camera ⊂ Vehicle plates
    def _read_gz(key: str) -> list[dict[str, str]]:
        with gzip.open(manifest["datasets"][key]["path"], "rt", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    bhxh_rows = _read_gz("bhxh")
    tel_rows = _read_gz("telecom")
    veh_rows = _read_gz("vehicle")
    cam_rows = _read_gz("camera")

    bhxh_by_cccd = {r["identity_document_number"]: r for r in bhxh_rows}
    tel_by_cccd = {r["identity_document_number"]: r for r in tel_rows}
    overlap_cccds = set(bhxh_by_cccd) & set(tel_by_cccd)
    assert len(overlap_cccds) > 50  # Realistic overlap preserved
    for cccd in overlap_cccds:
        assert bhxh_by_cccd[cccd]["full_name"] == tel_by_cccd[cccd]["full_name"]
        assert bhxh_by_cccd[cccd]["date_of_birth"] == tel_by_cccd[cccd]["date_of_birth"]
        assert bhxh_by_cccd[cccd]["gender"] == tel_by_cccd[cccd]["gender"]
        assert bhxh_by_cccd[cccd]["residence_province"] == tel_by_cccd[cccd]["residence_province"]
        assert bhxh_by_cccd[cccd]["residence_address_new"] == tel_by_cccd[cccd]["residence_address_new"]

    veh_plates = {r["plate_number"] for r in veh_rows}
    assert len(veh_plates) == 500
    for c in cam_rows:
        assert c["detected_plate_number"] in veh_plates
