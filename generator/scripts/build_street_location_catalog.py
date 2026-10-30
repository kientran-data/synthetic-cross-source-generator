#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_street_location_catalog.py

Trích xuất dữ liệu danh mục đường phố và địa chỉ từ OpenStreetMap PBF để sử dụng offline.
Đảm bảo:
1. Đọc OSM PBF theo cơ chế streaming (pyosmium SimpleHandler với locations=True),
   tận dụng index vị trí node trong C++ để đạt tốc độ cao và tối ưu RAM.
2. Trích xuất những OSM Way thuộc mạng đường giao thông có tên hợp lệ.
3. Chuẩn hóa tên đường tiếng Việt (bỏ dấu, chuyển thường, chuẩn hóa khoảng trắng).
4. Lưu tọa độ đại diện (midpoint) và GeoJSON geometry (LineString coordinates).
5. Phân cụm không gian (~1km grid cell) để loại bỏ các đoạn nhỏ trùng lặp của cùng một tuyến đường
   mà vẫn giữ nguyên các tuyến đường cùng tên ở các địa phương/quận huyện khác nhau.
6. Quản lý trạng thái địa giới hành chính (unresolved khi chưa có polygon ranh giới không gian).
7. Xuất ra file JSON tham chiếu ổn định, deterministic để tái sử dụng offline.
"""

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
import unicodedata
from typing import Dict, List, Optional, Set, Tuple

# Đảm bảo UTF-8 cho console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    import osmium
except ImportError:
    print("[ERROR] Thư viện 'osmium' (pyosmium) chưa được cài đặt.")
    print("Vui lòng cài đặt bằng: pip install osmium")
    sys.exit(1)

# Các loại đường giao thông hợp lệ (bỏ qua đường sông, đường sắt, công trình đang thi công)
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

# Các tag cần loại trừ hoàn toàn nếu xuất hiện
EXCLUDED_HIGHWAYS = {
    "construction", "proposed", "abandoned", "raceway", "corridor",
    "platform", "steps", "elevator", "rest_area"
}

def normalize_street_name(name: str) -> str:
    """
    Chuẩn hóa tên đường tiếng Việt:
    - Bỏ dấu thanh (NFD -> bỏ category Mn)
    - Chuyển 'đ'/'Đ' thành 'd'
    - Chuyển chữ thường
    - Chuẩn hóa khoảng trắng và dấu gạch nối
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFD", str(name)).lower().replace("đ", "d")
    unaccented = "".join(c for c in text if unicodedata.category(c) != "Mn")
    # Thay ký tự đặc biệt bằng khoảng trắng
    cleaned = "".join(c if (c.isalnum() or c.isspace()) else " " for c in unaccented)
    return " ".join(cleaned.split())

def check_spatial_boundary_data(repo_root: Path) -> Tuple[bool, str]:
    """
    Kiểm tra xem repository đã có dữ liệu polygon ranh giới xã/phường/tỉnh chưa.
    JSON danh mục tên xã/phường (ward.json) chỉ là metadata thuộc tính, KHÔNG phải polygon không gian.
    Chỉ công nhận file không gian nếu chứa geometry dạng Polygon hoặc MultiPolygon của ranh giới hành chính.
    """
    search_dirs = [
        repo_root / "data" / "reference" / "place_of_origin",
        repo_root / "data" / "reference" / "road_localtion",
        repo_root / "data" / "reference" / "boundaries"
    ]
    for d in search_dirs:
        if d.is_dir():
            for ext in ("*.geojson", "*.shp", "*.gpkg", "*.kml"):
                for p in d.rglob(ext):
                    # Bỏ qua các file geojson mô phỏng camera hoặc đoạn đường cục bộ (LineString)
                    if any(s in p.name.lower() for s in ("camera", "road", "segment")):
                        continue
                    if p.suffix.lower() == ".geojson":
                        try:
                            with p.open("r", encoding="utf-8") as f:
                                data = json.load(f)
                            for feat in data.get("features", [])[:5]:
                                if feat.get("geometry", {}).get("type") in ("Polygon", "MultiPolygon"):
                                    return True, str(p)
                        except Exception:
                            continue
                    else:
                        return True, str(p)
    return False, "Không tìm thấy file polygon ranh giới hành chính không gian (GeoJSON/Shapefile/GPKG Polygon)"

class OSMStreetWayExtractor(osmium.SimpleHandler):
    """
    Streaming handler đọc toàn bộ Way từ PBF:
    - Chỉ xử lý way có highway thuộc VALID_HIGHWAYS và có name hợp lệ.
    - C++ nội bộ lưu vị trí node (locations=True).
    - Thực hiện spatial grid clustering để deduplicate các đoạn nhỏ của cùng một đường.
    """
    def __init__(self, grid_size_deg: float = 0.01):
        super().__init__()
        self.grid_size = grid_size_deg
        self.ways_scanned = 0
        self.named_highways_extracted = 0
        self.unique_normalized_names: Set[str] = set()
        self.clusters: Dict[Tuple[str, int, int], dict] = {}
        self.records_with_housenumber = 0

    def way(self, w):
        self.ways_scanned += 1
        tags = w.tags

        # Kiểm tra tag highway
        if "highway" not in tags:
            return
        hw = tags["highway"]
        if hw not in VALID_HIGHWAYS or hw in EXCLUDED_HIGHWAYS:
            return

        # Loại bỏ nếu có tag đường sông, đường sắt
        if "waterway" in tags or ("railway" in tags and tags["railway"] != "no"):
            return

        # Kiểm tra tag name
        name = tags.get("name")
        if not name:
            return
        name = name.strip()
        if len(name) < 2:
            return

        # Lấy danh sách tọa độ các node thuộc Way
        coords: List[Tuple[float, float]] = []
        for n in w.nodes:
            if n.location.valid():
                coords.append((round(float(n.location.lon), 6), round(float(n.location.lat), 6)))

        if len(coords) < 2:
            return

        self.named_highways_extracted += 1
        norm_name = normalize_street_name(name)
        if not norm_name:
            return
        self.unique_normalized_names.add(norm_name)

        # Tính tọa độ đại diện (midpoint trên danh sách node)
        mid_idx = len(coords) // 2
        mid_lon, mid_lat = coords[mid_idx]

        # Kiểm tra tọa độ trong phạm vi lãnh thổ Việt Nam xấp xỉ
        if not (7.0 <= mid_lat <= 24.5 and 102.0 <= mid_lon <= 115.0):
            return

        # Lấy số nhà nếu way có sẵn tag addr:housenumber thật
        housenumber = tags.get("addr:housenumber")
        if housenumber:
            housenumber = housenumber.strip() or None

        # Tính grid cell index (~1km tương ứng 0.01 độ)
        grid_x = int(math.floor(mid_lon / self.grid_size))
        grid_y = int(math.floor(mid_lat / self.grid_size))
        cluster_key = (norm_name, grid_y, grid_x)

        existing = self.clusters.get(cluster_key)
        if existing is None:
            if housenumber:
                self.records_with_housenumber += 1
            self.clusters[cluster_key] = {
                "osm_way_id": int(w.id),
                "street_name": name,
                "street_name_normalized": norm_name,
                "highway_type": hw,
                "house_number": housenumber,
                "latitude": mid_lat,
                "longitude": mid_lon,
                "geometry": coords,
                "coord_count": len(coords)
            }
        else:
            # Nếu bản ghi hiện tại chưa có số nhà nhưng way mới có số nhà thật
            if housenumber and not existing["house_number"]:
                existing["house_number"] = housenumber
                self.records_with_housenumber += 1
            # Giữ way có số lượng node nhiều hơn (chi tiết hơn)
            if len(coords) > existing["coord_count"]:
                existing["osm_way_id"] = int(w.id)
                existing["street_name"] = name
                existing["highway_type"] = hw
                existing["latitude"] = mid_lat
                existing["longitude"] = mid_lon
                existing["geometry"] = coords
                existing["coord_count"] = len(coords)

def build_street_location_catalog(
    pbf_path: Path,
    output_path: Path,
    repo_root: Path,
    grid_size_deg: float = 0.01
) -> dict:
    """
    Quy trình xây dựng danh mục đường phố và xuất JSON:
    1. Quét PBF và trích xuất Way có tên.
    2. Sắp xếp deterministic.
    3. Gán mã định danh `LOCxxxxxx`.
    4. Ghi file an toàn (ghi vào .tmp rồi rename).
    5. Trả về thống kê kết quả.
    """
    t_start = time.time()
    print("=" * 80)
    print("BẮT ĐẦU XÂY DỰNG DANH MỤC TÊN ĐƯỜNG VÀ ĐỊA CHỈ TỪ OPENSTREETMAP")
    print(f"File OSM PBF nguồn: {pbf_path}")
    print(f"File đầu ra dự kiến: {output_path}")
    print("=" * 80)

    if not pbf_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file PBF: {pbf_path}")

    # 1. Kiểm tra polygon ranh giới không gian
    has_polygons, poly_msg = check_spatial_boundary_data(repo_root)
    print(f"[KIỂM TRA ĐỊA GIỚI] Có dữ liệu polygon ranh giới không gian: {has_polygons}")
    if not has_polygons:
        print(f"  -> Lưu ý: {poly_msg}")
        print("  -> Tuân thủ quy định: các trường hành chính sẽ để null và status='unresolved'.")
        print("  -> Tuyệt đối không tự suy đoán xã/phường bằng tên hoặc khoảng cách gần đúng.")

    # 2. Quét PBF streaming
    print("\n[BƯỚC 1/3] Đang đọc OSM PBF theo cơ chế streaming (pyosmium locations=True)...")
    extractor = OSMStreetWayExtractor(grid_size_deg=grid_size_deg)
    extractor.apply_file(str(pbf_path), locations=True)
    t_extract = time.time() - t_start
    print(f"  -> Đọc xong PBF trong {t_extract:.2f} giây.")
    print(f"  -> Tổng số OSM Ways đã quét: {extractor.ways_scanned:,}")
    print(f"  -> Tổng số đoạn đường có tên trích xuất: {extractor.named_highways_extracted:,}")
    print(f"  -> Tổng số tên đường chuẩn hóa duy nhất: {len(extractor.unique_normalized_names):,}")
    print(f"  -> Tổng số địa điểm sau spatial deduplication: {len(extractor.clusters):,}")

    # 3. Sắp xếp deterministic để đảm bảo tính ổn định khi chạy lại
    print("\n[BƯỚC 2/3] Sắp xếp deterministic và chuẩn hóa schema đầu ra...")
    raw_locations = list(extractor.clusters.values())
    raw_locations.sort(
        key=lambda x: (x["street_name_normalized"], x["latitude"], x["longitude"], x["osm_way_id"])
    )

    # 4. Gán location_id tuần tự và chuẩn hóa schema
    catalog_locations = []
    housenumber_count = 0
    for idx, loc in enumerate(raw_locations, start=1):
        loc_id = f"LOC{idx:06d}"
        hn = loc["house_number"]
        if hn:
            housenumber_count += 1
        
        entry = {
            "location_id": loc_id,
            "osm_way_id": loc["osm_way_id"],
            "street_name": loc["street_name"],
            "street_name_normalized": loc["street_name_normalized"],
            "highway_type": loc["highway_type"],
            "house_number": hn,
            "latitude": loc["latitude"],
            "longitude": loc["longitude"],
            "geometry": loc["geometry"],
            "residence_commune_old": None,
            "residence_district_old": None,
            "residence_province_old": None,
            "residence_commune_new": None,
            "residence_province_new": None,
            "administrative_match_status": "unresolved",
            "source": "OSM"
        }
        catalog_locations.append(entry)

    # 5. Metadata
    metadata = {
        "version": "1.0.0",
        "source": "OpenStreetMap",
        "source_file": pbf_path.name,
        "extraction_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_records": len(catalog_locations),
        "unique_street_names": len(extractor.unique_normalized_names),
        "administrative_boundary_status": "unresolved",
        "spatial_grid_size_deg": grid_size_deg,
        "notes": [
            "Chưa có dữ liệu ranh giới polygon không gian cho 34 tỉnh và 3.321 xã/phường.",
            "Tất cả các trường hành chính để null và đánh dấu 'unresolved' để tránh ngụy tạo dữ liệu.",
            "Phân cụm lưới không gian (~1km) giữ nguyên các đường cùng tên ở các địa phương khác nhau."
        ]
    }

    catalog_data = {
        "metadata": metadata,
        "locations": catalog_locations
    }

    # 6. Ghi file JSON an toàn (ghi ra file tmp trước rồi đổi tên)
    print("\n[BƯỚC 3/3] Ghi file JSON tham chiếu...")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".json.tmp")
    
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(catalog_data, f, ensure_ascii=False, indent=2)

    # Đổi tên file nguyên tử
    if output_path.exists():
        output_path.unlink()
    tmp_path.rename(output_path)

    t_total = time.time() - t_start
    file_size_mb = output_path.stat().st_size / (1024 * 1024)

    # Thống kê kết quả
    stats = {
        "osm_ways_scanned": extractor.ways_scanned,
        "named_highways_extracted": extractor.named_highways_extracted,
        "unique_street_names": len(extractor.unique_normalized_names),
        "candidate_locations": len(catalog_locations),
        "new_provinces_with_data": 0,
        "new_wards_with_data": 0,
        "fully_verified_addresses": 0,
        "new_only_verified_addresses": 0,
        "unresolved_addresses": len(catalog_locations),
        "records_with_real_house_numbers": housenumber_count,
        "processing_time_seconds": round(t_total, 2),
        "output_file_size_mb": round(file_size_mb, 2),
        "output_path": str(output_path)
    }

    # In báo cáo đầy đủ theo yêu cầu mục 10
    print("\n" + "=" * 80)
    print("BÁO CÁO THỐNG KÊ KẾT QUẢ TRÍCH XUẤT OSM (MỤC 10)")
    print("=" * 80)
    print(f"1. Tổng số OSM Ways đã đọc:                     {stats['osm_ways_scanned']:,}")
    print(f"2. Tổng số đoạn đường có tên được trích xuất:  {stats['named_highways_extracted']:,}")
    print(f"3. Tổng số tên đường khác nhau (chuẩn hóa):     {stats['unique_street_names']:,}")
    print(f"4. Tổng số địa điểm ứng viên (đã deduplicate): {stats['candidate_locations']:,}")
    print(f"5. Số tỉnh/thành mới có dữ liệu hành chính:     {stats['new_provinces_with_data']}")
    print(f"6. Số xã/phường mới có dữ liệu hành chính:      {stats['new_wards_with_data']}")
    print(f"7. Số bản ghi đã xác minh đầy đủ địa chỉ cũ/mới: {stats['fully_verified_addresses']}")
    print(f"8. Số bản ghi chỉ xác minh được địa chỉ mới:    {stats['new_only_verified_addresses']}")
    print(f"9. Số bản ghi chưa xác minh địa chỉ hành chính: {stats['unresolved_addresses']:,} (100%)")
    print(f"10. Số bản ghi có số nhà thật từ OSM:          {stats['records_with_real_house_numbers']}")
    print(f"11. Thời gian xử lý:                            {stats['processing_time_seconds']} giây")
    print(f"12. Dung lượng file JSON:                       {stats['output_file_size_mb']} MB")
    print("=" * 80)

    return stats

def main():
    def _find_repo_root():
    p = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd().resolve()
    while p != p.parent:
        if (p / "data").is_dir() and ((p / ".git").is_dir() or (p / "README.md").is_file()):
            return p
        p = p.parent
    return Path.cwd().resolve()

repo_root = _find_repo_root()
    default_pbf = repo_root / "data" / "reference" / "road_localtion" / "vietnam-261027.osm.pbf"
    default_output = repo_root / "data" / "reference" / "addresses" / "processed" / "street_location_catalog.json"

    parser = argparse.ArgumentParser(description="Trích xuất danh mục đường phố và địa chỉ từ OSM PBF.")
    parser.add_argument("--pbf-path", type=Path, default=default_pbf, help="Đường dẫn file OSM PBF")
    parser.add_argument("--output-path", type=Path, default=default_output, help="Đường dẫn file JSON đầu ra")
    parser.add_argument("--grid-size", type=float, default=0.01, help="Kích thước ô lưới không gian (độ)")

    args = parser.parse_args()
    build_street_location_catalog(
        pbf_path=args.pbf_path,
        output_path=args.output_path,
        repo_root=repo_root,
        grid_size_deg=args.grid_size
    )

if __name__ == "__main__":
    main()
