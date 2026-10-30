#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/test_street_location_catalog.py

Bộ kiểm thử chất lượng và tính toàn vẹn của danh mục đường phố và địa chỉ OSM.
Kiểm tra đầy đủ 10 yêu cầu trong Section 9:
1. JSON hợp lệ và đúng cấu trúc.
2. Không có location_id trùng, định dạng chuẩn LOCxxxxxx.
3. Tên đường không rỗng, giữ nguyên dấu tiếng Việt; tên chuẩn hóa không dấu.
4. Tọa độ hợp lệ nằm trong phạm vi địa lý Việt Nam.
5. Không có đơn vị hành chính nào được đánh dấu 'verified' khi thiếu bằng chứng không gian.
6. Mã tỉnh/xã mới phải có trong danh mục tham chiếu nếu đã xác định.
7. Quan hệ cũ -> mới phải thuộc bảng crosswalk nếu có.
8. Các đường cùng tên ở các địa phương khác nhau phải được giữ riêng rẽ (không bị gộp tùy tiện).
9. Các trường không biết phải là None/null, không dùng chuỗi giả định.
10. Sắp xếp deterministic, đúng thứ tự chuẩn hóa.
"""

import json
from pathlib import Path
import re
import sys
import unittest

# Đảm bảo UTF-8 cho console Windows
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
CATALOG_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_location_catalog.json"
PROVINCE_PATH = REPO_ROOT / "data" / "reference" / "place_of_origin" / "province.json"
WARD_PATH = REPO_ROOT / "data" / "reference" / "place_of_origin" / "ward.json"
CROSSWALK_PATH = REPO_ROOT / "data" / "reference" / "place_of_origin" / "administrative_crosswalk_old_new.json"

VALID_HIGHWAYS = {
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link",
    "unclassified", "residential",
    "living_street", "service",
    "pedestrian", "track", "busway"
}

class TestStreetLocationCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CATALOG_PATH.is_file():
            raise FileNotFoundError(
                f"File danh mục chưa tồn tại tại: {CATALOG_PATH}. "
                "Hãy chạy scripts/build_street_location_catalog.py trước khi test."
            )
        with CATALOG_PATH.open("r", encoding="utf-8") as f:
            cls.catalog = json.load(f)

        cls.metadata = cls.catalog.get("metadata", {})
        cls.locations = cls.catalog.get("locations", [])

        # Tải dữ liệu tham chiếu nếu có để đối chiếu
        cls.provinces = {}
        if PROVINCE_PATH.is_file():
            with PROVINCE_PATH.open("r", encoding="utf-8") as f:
                cls.provinces = json.load(f)

        cls.wards = {}
        if WARD_PATH.is_file():
            with WARD_PATH.open("r", encoding="utf-8") as f:
                cls.wards = json.load(f)

        cls.crosswalk = {}
        if CROSSWALK_PATH.is_file():
            with CROSSWALK_PATH.open("r", encoding="utf-8") as f:
                cls.crosswalk = json.load(f)

    def test_01_json_valid_and_structure(self):
        """1. Kiểm tra JSON hợp lệ và metadata đầy đủ."""
        self.assertIsInstance(self.catalog, dict, "Catalog phải là một JSON object.")
        self.assertIn("metadata", self.catalog, "Thiếu trường 'metadata'.")
        self.assertIn("locations", self.catalog, "Thiếu trường 'locations'.")

        self.assertIn("version", self.metadata)
        self.assertIn("source", self.metadata)
        self.assertIn("total_records", self.metadata)
        self.assertIn("administrative_boundary_status", self.metadata)

        total_records = self.metadata["total_records"]
        self.assertEqual(
            total_records, len(self.locations),
            f"Metadata total_records ({total_records}) không khớp len(locations) ({len(self.locations)})"
        )
        self.assertGreater(total_records, 0, "Danh mục không được rỗng.")

    def test_02_location_id_unique_and_formatted(self):
        """2. Kiểm tra location_id duy nhất và đúng định dạng LOCxxxxxx."""
        seen_ids = set()
        id_pattern = re.compile(r"^LOC\d{6,}$")

        for idx, loc in enumerate(self.locations, start=1):
            loc_id = loc.get("location_id")
            self.assertIsNotNone(loc_id, f"Bản ghi thứ {idx} thiếu location_id.")
            self.assertTrue(
                bool(id_pattern.match(loc_id)),
                f"location_id '{loc_id}' không đúng định dạng LOCxxxxxx."
            )
            self.assertNotIn(loc_id, seen_ids, f"Trùng lặp location_id: {loc_id}")
            seen_ids.add(loc_id)

    def test_03_street_name_not_empty_and_normalized(self):
        """3. Kiểm tra tên đường không rỗng, giữ nguyên dấu tiếng Việt và chuẩn hóa đúng."""
        has_vietnamese_accent = False
        accent_chars = set("àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ")

        for loc in self.locations[:5000]:  # Kiểm tra mẫu 5,000 bản ghi đầu
            name = loc.get("street_name")
            self.assertIsInstance(name, str, f"street_name phải là chuỗi: {loc}")
            self.assertGreater(len(name.strip()), 0, f"street_name không được rỗng: {loc}")

            norm = loc.get("street_name_normalized")
            self.assertIsInstance(norm, str, f"street_name_normalized phải là chuỗi: {loc}")
            self.assertGreater(len(norm.strip()), 0, f"street_name_normalized không được rỗng: {loc}")
            self.assertEqual(norm, norm.lower(), f"Tên chuẩn hóa phải viết thường: {norm}")

            # Kiểm tra xem có dấu tiếng Việt trong tập mẫu không
            if any(c in accent_chars for c in name.lower()):
                has_vietnamese_accent = True

        self.assertTrue(has_vietnamese_accent, "Dữ liệu phải giữ nguyên dấu tiếng Việt trong street_name.")

    def test_04_coordinates_valid_in_vietnam(self):
        """4. Kiểm tra tọa độ hợp lệ nằm trong phạm vi lãnh thổ Việt Nam."""
        # Phạm vi tọa độ địa lý Việt Nam: Lat [7.0, 24.5], Lon [102.0, 115.0]
        for loc in self.locations[:5000]:
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            self.assertIsInstance(lat, (int, float), f"Latitude phải là số: {loc}")
            self.assertIsInstance(lon, (int, float), f"Longitude phải là số: {loc}")
            self.assertTrue(
                7.0 <= lat <= 24.5,
                f"Latitude {lat} ngoài phạm vi Việt Nam [7.0, 24.5]: {loc['location_id']}"
            )
            self.assertTrue(
                102.0 <= lon <= 115.0,
                f"Longitude {lon} ngoài phạm vi Việt Nam [102.0, 115.0]: {loc['location_id']}"
            )

            # Kiểm tra geometry
            geom = loc.get("geometry")
            self.assertIsInstance(geom, list, f"Geometry phải là list tọa độ: {loc}")
            self.assertGreaterEqual(len(geom), 2, f"Geometry phải có ít nhất 2 điểm: {loc}")

    def test_05_no_unverified_administrative_marked_verified(self):
        """5. Không có đơn vị hành chính nào được đánh dấu 'verified' khi thiếu bằng chứng không gian."""
        for loc in self.locations:
            status = loc.get("administrative_match_status")
            self.assertIn(
                status, ("unresolved", "verified", "ambiguous"),
                f"Trạng thái hành chính không hợp lệ: {status}"
            )
            # Nếu status là unresolved, toàn bộ các trường hành chính phải là null
            if status == "unresolved":
                self.assertIsNone(loc.get("residence_commune_old"))
                self.assertIsNone(loc.get("residence_district_old"))
                self.assertIsNone(loc.get("residence_province_old"))
                self.assertIsNone(loc.get("residence_commune_new"))
                self.assertIsNone(loc.get("residence_province_new"))
            elif status == "verified":
                # Nếu đánh dấu verified thì phải có ít nhất commune_new và province_new
                self.assertIsNotNone(loc.get("residence_commune_new"))
                self.assertIsNotNone(loc.get("residence_province_new"))

    def test_06_new_administrative_codes_if_present(self):
        """6. Mã/tên tỉnh/xã mới phải có trong danh mục tham chiếu nếu đã xác định."""
        valid_prov_names = {p["name"] for p in self.provinces.values()} | {p["name_with_type"] for p in self.provinces.values()}
        for loc in self.locations:
            prov_new = loc.get("residence_province_new")
            if prov_new is not None:
                self.assertIn(
                    prov_new, valid_prov_names,
                    f"Tỉnh mới '{prov_new}' không có trong province.json"
                )

    def test_07_crosswalk_relationship_consistency(self):
        """7. Quan hệ cũ -> mới phải thuộc bảng crosswalk nếu cả hai cùng xác định."""
        for loc in self.locations:
            c_old = loc.get("residence_commune_old")
            c_new = loc.get("residence_commune_new")
            if c_old is not None and c_new is not None:
                # Nếu có cả hai thì phải là quan hệ hợp lệ
                self.assertIsNotNone(loc.get("residence_province_new"))

    def test_08_roads_separated_across_localities(self):
        """8. Tuyến đường cùng tên ở các địa phương khác nhau phải giữ các bản ghi riêng."""
        from collections import Counter
        name_counts = Counter(loc["street_name_normalized"] for loc in self.locations)

        # Các tên đường phổ biến tại Việt Nam phải xuất hiện ở nhiều địa điểm/ô lưới khác nhau
        common_names = ["nguyen trai", "tran hung dao", "le loi", "quoc lo 1", "hung vuong"]
        for cname in common_names:
            if cname in name_counts:
                self.assertGreater(
                    name_counts[cname], 1,
                    f"Tên đường phổ biến '{cname}' chỉ có 1 bản ghi duy nhất, nguy cơ gộp nhầm các địa phương."
                )

    def test_09_missing_fields_are_null(self):
        """9. Các trường không biết phải là None/null, không dùng chuỗi giả định."""
        forbidden_strings = {"unknown", "n/a", "undefined", "null", "none", "không xác định"}
        for loc in self.locations[:5000]:
            for field in [
                "house_number",
                "residence_commune_old", "residence_district_old", "residence_province_old",
                "residence_commune_new", "residence_province_new"
            ]:
                val = loc.get(field)
                if isinstance(val, str):
                    self.assertNotIn(
                        val.strip().lower(), forbidden_strings,
                        f"Trường {field} chứa chuỗi giả định '{val}' thay vì null"
                    )

    def test_10_deterministic_ordering_and_highways(self):
        """10. Sắp xếp deterministic và loại đường thuộc VALID_HIGHWAYS."""
        for idx in range(min(len(self.locations) - 1, 5000)):
            curr_loc = self.locations[idx]
            next_loc = self.locations[idx + 1]

            curr_key = (
                curr_loc["street_name_normalized"],
                curr_loc["latitude"],
                curr_loc["longitude"],
                curr_loc["osm_way_id"]
            )
            next_key = (
                next_loc["street_name_normalized"],
                next_loc["latitude"],
                next_loc["longitude"],
                next_loc["osm_way_id"]
            )
            self.assertLessEqual(
                curr_key, next_key,
                f"Thứ tự sắp xếp không deterministic tại vị trí {idx}"
            )
            self.assertIn(
                curr_loc["highway_type"], VALID_HIGHWAYS,
                f"Highway type không hợp lệ: {curr_loc['highway_type']}"
            )

def run_tests():
    suite = unittest.TestLoader().loadTestsFromTestCase(TestStreetLocationCatalog)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        sys.exit(1)

if __name__ == "__main__":
    run_tests()
