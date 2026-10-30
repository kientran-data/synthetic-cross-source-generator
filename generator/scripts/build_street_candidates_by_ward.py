#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_street_candidates_by_ward.py

Tiền xử lý file danh mục đường đã làm giàu ranh giới không gian
(data/reference/addresses/processed/street_location_catalog_enriched.json, ~364 MB)
thành một danh mục rút gọn được lập chỉ mục theo mã xã/phường mới
(data/reference/addresses/processed/street_candidates_by_ward.json, ~40 MB).

Mục đích:
- Giúp generator nạp danh mục đường theo xã/phường chỉ trong 0.2 - 0.3 giây.
- Tiết kiệm RAM tối đa trong quá trình sinh dữ liệu synthetic.
- Chỉ giữ lại các trường cốt lõi cần thiết cho việc gán tên đường và tọa độ đại diện.
"""

from collections import defaultdict
import json
from pathlib import Path
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

def _find_repo_root():
    p = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd().resolve()
    while p != p.parent:
        if (p / "data").is_dir() and ((p / ".git").is_dir() or (p / "README.md").is_file()):
            return p
        p = p.parent
    return Path.cwd().resolve()

REPO_ROOT = _find_repo_root()
ENRICHED_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_location_catalog_enriched.json"
OUTPUT_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_candidates_by_ward.json"

def build_candidates_by_ward():
    t0 = time.time()
    print("=" * 80)
    print("TIỀN XỬ LÝ DANH MỤC ĐƯỜNG RÚT GỌN THEO XÃ/PHƯỜNG MỚI")
    print(f"File nguồn: {ENRICHED_PATH}")
    print(f"File đích:   {OUTPUT_PATH}")
    print("=" * 80)

    if not ENRICHED_PATH.is_file():
        raise FileNotFoundError(f"Không tìm thấy file nguồn: {ENRICHED_PATH}")

    with open(ENRICHED_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    locations = data.get("locations", [])
    by_ward = defaultdict(list)

    for loc in locations:
        if loc.get("administrative_match_status") == "spatial_verified_new":
            w_code = loc.get("residence_commune_new_code")
            if not w_code:
                continue

            by_ward[w_code].append({
                "location_id": loc["location_id"],
                "street_name": loc["street_name"],
                "street_name_normalized": loc["street_name_normalized"],
                "highway_type": loc["highway_type"],
                "house_number": loc.get("house_number"),
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "segment_length_m": loc.get("segment_length_m", 0.0)
            })

    total_candidates = sum(len(v) for v in by_ward.values())
    print(f"Tổng số xã/phường có đường hợp lệ: {len(by_ward):,}")
    print(f"Tổng số đoạn đường ứng viên đã lập chỉ mục: {total_candidates:,}")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = OUTPUT_PATH.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(by_ward, f, ensure_ascii=False)

    if OUTPUT_PATH.exists():
        OUTPUT_PATH.unlink()
    tmp_path.rename(OUTPUT_PATH)

    file_size_mb = OUTPUT_PATH.stat().st_size / (1024 * 1024)
    print(f"Đã xuất thành công: {OUTPUT_PATH.name} ({file_size_mb:.2f} MB) trong {time.time() - t0:.2f} giây.")

if __name__ == "__main__":
    build_candidates_by_ward()
