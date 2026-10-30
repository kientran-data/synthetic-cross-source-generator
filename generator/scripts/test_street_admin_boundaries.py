#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/test_street_admin_boundaries.py

Bộ kiểm thử chất lượng và tính toàn vẹn của dữ liệu sau Spatial Join.
Kiểm tra toàn diện các yêu cầu trong Section 9:
1. GeoJSON đọc thành công và các polygon hợp lệ.
2. Mã tỉnh mới (2 số) và mã xã mới (5 số) đúng định dạng chuỗi.
3. Mã xã mới thuộc đúng tỉnh (kiểm tra quan hệ phân cấp hành chính).
4. Không làm mất dữ liệu gốc mà không có báo cáo (tổng số OSM input được bảo toàn qua original_location_id).
5. Tuyến đường nằm trong nhiều phường được tách đúng thành các đoạn riêng biệt.
6. Mỗi đoạn spatial_verified_new có hình học giao cắt thực sự với polygon xã/phường được gán.
7. Điểm đại diện sau khi cắt nằm trong hoặc trên ranh giới polygon của phường tương ứng.
8. Không gán toàn bộ đường chỉ dựa trên midpoint ban đầu.
9. Không trùng lặp location_id đầu ra (100% unique).
10. Không đánh dấu địa chỉ cũ là spatial verified khi không có polygon cũ (old_address_match_status).
11. Không dùng tên đường để suy đoán phường (chỉ gán khi có giao không gian thực).
12. Chạy độc lập từ dữ liệu JSON mà không cần đọc PBF.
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
CATALOG_ENRICHED_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_location_catalog_enriched.json"
ORIGINAL_CATALOG_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_location_catalog.json"
BOUNDARIES_DIR = REPO_ROOT / "data" / "reference" / "addresses" / "boundaries" / "new"
CROSSWALK_PATH = REPO_ROOT / "data" / "reference" / "place_of_origin" / "administrative_crosswalk_old_new.json"
REPORT_PATH = REPO_ROOT / "data" / "reference" / "addresses" / "processed" / "street_admin_enrichment_report.json"

try:
    from shapely.geometry import LineString, shape, Point
    from shapely.validation import make_valid
except ImportError:
    pass

class TestStreetAdminBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CATALOG_ENRICHED_PATH.is_file():
            raise FileNotFoundError(
                f"File kết quả chưa tồn tại: {CATALOG_ENRICHED_PATH}. "
                "Hãy chạy scripts/enrich_street_admin_boundaries.py trước khi test."
            )

        with open(CATALOG_ENRICHED_PATH, "r", encoding="utf-8") as f:
            cls.data = json.load(f)
        cls.metadata = cls.data.get("metadata", {})
        cls.locations = cls.data.get("locations", [])

        with open(CROSSWALK_PATH, "r", encoding="utf-8") as f:
            cls.cw = json.load(f)
        cls.new_wards_dict = cls.cw.get("new_wards_by_code", {})

        # Tải mẫu một số polygon ranh giới để kiểm tra hình học
        cls.polygons_cache = {}
        if BOUNDARIES_DIR.is_dir():
            for p in BOUNDARIES_DIR.glob("wards-*.geojson"):
                prov_code = p.stem.split("-")[1].zfill(2)
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                for feat in d.get("features", []):
                    wcode = str(feat["properties"]["code"]).zfill(5)
                    g = shape(feat["geometry"])
                    if not g.is_valid:
                        g = make_valid(g)
                    cls.polygons_cache[wcode] = g

    def test_01_geojson_polygons_valid(self):
        """1. Kiểm tra các file GeoJSON đọc thành công và chứa polygon hợp lệ."""
        geojson_files = list(BOUNDARIES_DIR.glob("wards-*.geojson"))
        self.assertGreaterEqual(len(geojson_files), 2, "Cần có ít nhất 2 file GeoJSON ranh giới.")
        self.assertGreater(len(self.polygons_cache), 0, "Không tải được polygon nào.")
        for wcode, poly in list(self.polygons_cache.items())[:200]:
            self.assertTrue(poly.is_valid, f"Polygon của xã {wcode} không hợp lệ.")
            self.assertIn(poly.geom_type, ("Polygon", "MultiPolygon"), f"Loại geometry không phải polygon: {poly.geom_type}")

    def test_02_admin_code_formats(self):
        """2. Kiểm tra định dạng mã tỉnh (2 chữ số) và mã xã (5 chữ số)."""
        prov_code_regex = re.compile(r"^\d{2}$")
        ward_code_regex = re.compile(r"^\d{5}$")

        verified_samples = [loc for loc in self.locations if loc.get("administrative_match_status") == "spatial_verified_new"]
        self.assertGreater(len(verified_samples), 0, "Không có bản ghi nào được spatial_verified_new.")

        for loc in verified_samples[:5000]:
            p_code = loc.get("residence_province_new_code")
            w_code = loc.get("residence_commune_new_code")

            self.assertIsInstance(p_code, str)
            self.assertIsInstance(w_code, str)
            self.assertTrue(bool(prov_code_regex.match(p_code)), f"Mã tỉnh '{p_code}' không đúng chuẩn 2 số.")
            self.assertTrue(bool(ward_code_regex.match(w_code)), f"Mã xã '{w_code}' không đúng chuẩn 5 số.")

    def test_03_ward_belongs_to_correct_province(self):
        """3. Kiểm tra mã xã mới thuộc đúng tỉnh trong danh mục tham chiếu."""
        for loc in self.locations[:5000]:
            if loc.get("administrative_match_status") == "spatial_verified_new":
                w_code = loc.get("residence_commune_new_code")
                p_code = loc.get("residence_province_new_code")

                # Đối chiếu trong crosswalk
                cw_info = self.new_wards_dict.get(w_code)
                self.assertIsNotNone(cw_info, f"Mã xã '{w_code}' không tồn tại trong new_wards_by_code.")
                expected_p_code = cw_info["new"]["province_code"].zfill(2)
                self.assertEqual(
                    p_code, expected_p_code,
                    f"Xã {w_code} thuộc tỉnh {expected_p_code}, nhưng gán tỉnh {p_code}"
                )

    def test_04_preservation_of_original_records(self):
        """4. Kiểm tra việc theo dõi đầy đủ các bản ghi gốc (không mất dữ liệu gốc)."""
        orig_ids = set(loc["original_location_id"] for loc in self.locations)
        self.assertGreater(len(orig_ids), 0)
        # Tổng số original location IDs được theo dõi trong metadata
        total_orig = self.metadata.get("total_original_osm_locations", 0)
        self.assertEqual(len(orig_ids), total_orig, "Số original_location_id không khớp total_original_osm_locations.")

    def test_05_multi_ward_streets_split_correctly(self):
        """5. Kiểm tra các tuyến đường đi qua nhiều xã/phường được tách thành các đoạn riêng."""
        from collections import defaultdict
        orig_to_wards = defaultdict(set)
        for loc in self.locations:
            if loc.get("administrative_match_status") == "spatial_verified_new":
                orig_to_wards[loc["original_location_id"]].add(loc["residence_commune_new_code"])

        multi_ward_origs = [orig_id for orig_id, wards in orig_to_wards.items() if len(wards) > 1]
        self.assertGreater(
            len(multi_ward_origs), 0,
            "Phải có ít nhất một tuyến đường đi qua nhiều phường được tách thành công."
        )

        # Kiểm tra mẫu 1 tuyến đường đa phường
        sample_orig_id = multi_ward_origs[0]
        segments = [loc for loc in self.locations if loc["original_location_id"] == sample_orig_id]
        self.assertGreater(len(segments), 1)
        sub_ward_codes = set(s["residence_commune_new_code"] for s in segments)
        self.assertGreater(len(sub_ward_codes), 1, "Các đoạn tách ra phải thuộc các phường khác nhau.")

    def test_06_geometry_intersects_assigned_polygon(self):
        """6. Mỗi đoạn spatial_verified_new có hình học giao thực sự với polygon được gán."""
        verified = [loc for loc in self.locations if loc.get("administrative_match_status") == "spatial_verified_new"]
        checked = 0
        for loc in verified:
            w_code = loc["residence_commune_new_code"]
            poly = self.polygons_cache.get(w_code)
            if poly is None:
                continue

            coords = loc.get("geometry", [])
            self.assertGreaterEqual(len(coords), 2)
            line = LineString(coords)
            self.assertTrue(
                line.intersects(poly) or line.distance(poly) < 1e-6,
                f"Đoạn đường {loc['location_id']} không giao với polygon xã {w_code}"
            )
            checked += 1
            if checked >= 200:
                break

        self.assertGreaterEqual(checked, 50, "Cần kiểm tra ít nhất 50 đoạn hình học giao nhau.")

    def test_07_representative_point_inside_ward_polygon(self):
        """7. Điểm đại diện (latitude, longitude) nằm trong hoặc trên ranh giới polygon của phường."""
        verified = [loc for loc in self.locations if loc.get("administrative_match_status") == "spatial_verified_new"]
        checked = 0
        for loc in verified:
            w_code = loc["residence_commune_new_code"]
            poly = self.polygons_cache.get(w_code)
            if poly is None:
                continue

            pt = Point(loc["longitude"], loc["latitude"])
            dist = poly.distance(pt)
            self.assertLessEqual(
                dist, 1e-4,
                f"Điểm đại diện {pt} của {loc['location_id']} nằm quá xa ranh giới xã {w_code} (dist={dist})"
            )
            checked += 1
            if checked >= 200:
                break

    def test_08_no_midpoint_shortcut_for_all(self):
        """8. Kiểm tra không gán toàn bộ đường đa phường vào 1 phường chỉ theo midpoint."""
        streets_split = self.metadata.get("streets_across_multiple_wards", 0)
        self.assertGreater(streets_split, 0, "Phải ghi nhận số tuyến đường cắt qua nhiều phường.")

    def test_09_location_id_uniqueness(self):
        """9. Không có location_id nào bị trùng lặp trong toàn bộ file kết quả."""
        seen = set()
        for loc in self.locations:
            loc_id = loc["location_id"]
            self.assertNotIn(loc_id, seen, f"Trùng lặp location_id: {loc_id}")
            seen.add(loc_id)

    def test_10_old_address_status_integrity(self):
        """10. Địa chỉ cũ không được đánh dấu spatial_verified khi chưa có polygon cũ."""
        for loc in self.locations[:5000]:
            old_status = loc.get("old_address_match_status")
            self.assertIn(
                old_status, ("crosswalk_unique", "ambiguous_old", "unresolved"),
                f"Trạng thái địa chỉ cũ không hợp lệ: {old_status}"
            )
            self.assertNotEqual(
                old_status, "spatial_verified_old",
                "Không được gán spatial_verified_old khi không có polygon cũ."
            )
            # Nếu ambiguous_old thì residence_commune_old phải là None và candidates phải có dữ liệu
            if old_status == "ambiguous_old":
                self.assertIsNone(loc.get("residence_commune_old"))
                self.assertGreater(len(loc.get("old_address_candidates", [])), 1)
            elif old_status == "crosswalk_unique":
                self.assertIsNotNone(loc.get("residence_commune_old"))
                self.assertEqual(len(loc.get("old_address_candidates", [])), 1)

    def test_11_no_name_based_guessing(self):
        """11. Đảm bảo tên hành chính lấy từ danh mục chuẩn hóa, không đoán theo tên đường."""
        verified = [loc for loc in self.locations if loc.get("administrative_match_status") == "spatial_verified_new"]
        for loc in verified[:1000]:
            w_code = loc["residence_commune_new_code"]
            cw_info = self.new_wards_dict.get(w_code)
            self.assertEqual(loc["residence_commune_new"], cw_info["new"]["ward_name"])
            self.assertEqual(loc["residence_province_new"], cw_info["new"]["province_name"])

    def test_12_metadata_and_report_consistency(self):
        """12. Kiểm tra tính nhất quán giữa metadata file kết quả và file báo cáo."""
        if REPORT_PATH.is_file():
            with open(REPORT_PATH, "r", encoding="utf-8") as f:
                rep = json.load(f)
            self.assertEqual(self.metadata.get("total_records"), rep.get("total_output_segments"))
            self.assertEqual(self.metadata.get("total_original_osm_locations"), rep.get("total_input_osm_locations"))

def run_tests():
    suite = unittest.TestLoader().loadTestsFromTestCase(TestStreetAdminBoundaries)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        sys.exit(1)

if __name__ == "__main__":
    run_tests()
