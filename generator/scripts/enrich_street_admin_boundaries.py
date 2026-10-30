#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/enrich_street_admin_boundaries.py

Thực hiện Spatial Join giữa danh mục đường OpenStreetMap (street_location_catalog.json)
và ranh giới polygon 3.321 xã/phường mới của 34 tỉnh/thành phố Việt Nam.

Đảm bảo:
1. Đọc và hợp nhất 34 file GeoJSON ranh giới xã/phường mới từ data/reference/addresses/boundaries/new/
2. Sử dụng Spatial Index (Shapely STRtree) và thư viện Shapely/GeoPandas để thực hiện phép giao
   hình học chính xác, hiệu năng cao (xử lý ~146.000 tuyến đường trong vài chục giây).
3. Tuyến đường nằm trọn trong 1 xã/phường được gán xã/phường đó.
4. Tuyến đường cắt qua ranh giới nhiều xã/phường được cắt thành các đoạn hình học riêng biệt
   tương ứng với từng xã/phường, giữ quan hệ với original_location_id và osm_way_id.
5. Tính điểm đại diện (midpoint trên đoạn cắt) nằm trên đoạn và nằm trong polygon xã/phường.
6. Chuẩn hóa mã tỉnh (2 ký tự), mã xã (5 ký tự) và tên đầy đủ theo danh mục chuẩn.
7. Đối chiếu thông tin hành chính cũ 3 cấp từ administrative_crosswalk_old_new.json:
   - Gán crosswalk_unique nếu xã mới chỉ có 1 xã cũ tương ứng duy nhất.
   - Gán ambiguous_old và lưu old_address_candidates nếu xã mới do nhiều xã cũ sáp nhập.
8. Xuất file kết quả:
   data/reference/addresses/processed/street_location_catalog_enriched.json
   và file báo cáo thống kê:
   data/reference/addresses/processed/street_admin_enrichment_report.json
"""

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Dict, List, Optional, Set, Tuple

# Đảm bảo UTF-8 cho console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    from shapely.geometry import LineString, MultiLineString, GeometryCollection, shape, Point
    from shapely.strtree import STRtree
    from shapely.validation import make_valid
except ImportError:
    print("[ERROR] Thư viện 'shapely' chưa được cài đặt. Vui lòng chạy: pip install shapely")
    sys.exit(1)

def haversine_length_meters(coords: List[List[float]]) -> float:
    """Tính chiều dài đường cong trắc địa (mét) từ danh sách tọa độ [lon, lat]."""
    if len(coords) < 2:
        return 0.0
    total_m = 0.0
    for i in range(len(coords) - 1):
        lon1, lat1 = coords[i]
        lon2, lat2 = coords[i + 1]
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlam = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
        total_m += 2.0 * 6371000.0 * math.asin(min(1.0, math.sqrt(a)))
    return round(total_m, 1)

def extract_linestrings(geom, min_length_deg: float = 1e-7) -> List[LineString]:
    """Tách các đối tượng LineString hợp lệ từ geometry giao nhau."""
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if geom.length >= min_length_deg else []
    elif isinstance(geom, MultiLineString):
        return [ls for ls in geom.geoms if ls.length >= min_length_deg]
    elif isinstance(geom, GeometryCollection):
        res = []
        for g in geom.geoms:
            res.extend(extract_linestrings(g, min_length_deg))
        return res
    return []

def load_ward_boundaries(boundaries_dir: Path, target_province_codes: Optional[Set[str]] = None):
    """
    Tải toàn bộ GeoJSON polygon xã/phường mới và xây dựng spatial index.
    """
    all_polys = []
    all_metadata = []
    loaded_files = 0

    geojson_files = sorted(boundaries_dir.glob("wards-*.geojson"))
    if not geojson_files:
        raise FileNotFoundError(f"Không tìm thấy file GeoJSON nào trong {boundaries_dir}")

    for p in geojson_files:
        prov_code = p.stem.split("-")[1].zfill(2)
        if target_province_codes and prov_code not in target_province_codes:
            continue

        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)

        features = data.get("features", [])
        for feat in features:
            g = shape(feat["geometry"])
            if not g.is_valid:
                g = make_valid(g)
            
            wcode = str(feat["properties"]["code"]).zfill(5)
            wname = feat["properties"]["name"]
            
            all_polys.append(g)
            all_metadata.append({
                "ward_code": wcode,
                "ward_name": wname,
                "province_code": prov_code
            })
        loaded_files += 1

    print(f"Đã tải {loaded_files} file GeoJSON ({len(all_polys):,} xã/phường). Đang dựng STRtree...")
    tree = STRtree(all_polys)
    return tree, all_polys, all_metadata, loaded_files

def enrich_street_catalog(
    catalog_path: Path,
    boundaries_dir: Path,
    crosswalk_path: Path,
    output_path: Path,
    report_path: Path,
    target_province_codes: Optional[Set[str]] = None
):
    t_start = time.time()
    print("=" * 80)
    print("BẮT ĐẦU SPATIAL JOIN DANH MỤC ĐƯỜNG VỚI RANH GIỚI XÃ/PHƯỜNG MỚI")
    print(f"Danh mục đường OSM: {catalog_path}")
    print(f"Thư mục ranh giới:  {boundaries_dir}")
    print(f"Bảng crosswalk:     {crosswalk_path}")
    print(f"File đầu ra:        {output_path}")
    print("=" * 80)

    # 1. Tải bảng tra cứu crosswalk
    with open(crosswalk_path, "r", encoding="utf-8") as f:
        cw_data = json.load(f)
    
    new_wards_dict = cw_data.get("new_wards_by_code", {})
    new_provs_list = cw_data.get("new_provinces", [])
    prov_name_by_code = {p["code"].zfill(2): p["name_with_type"] for p in new_provs_list}

    # 2. Tải GeoJSON và tạo spatial index
    tree, all_polys, all_metadata, loaded_files = load_ward_boundaries(boundaries_dir, target_province_codes)

    # 3. Đọc danh mục đường OSM
    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog_raw = json.load(f)

    raw_locations = catalog_raw.get("locations", [])
    total_input = len(raw_locations)
    print(f"Tổng số bản ghi đường OSM đầu vào: {total_input:,}")

    enriched_locations = []
    
    # Biến thống kê
    streets_in_single_ward = 0
    streets_across_multiple_wards = 0
    streets_unresolved = 0
    
    segments_spatial_verified = 0
    segments_ambiguous = 0
    segments_unresolved = 0
    segments_crosswalk_unique_old = 0
    segments_ambiguous_old = 0
    
    wards_with_streets = set()
    provinces_with_streets = set()

    for loc_idx, loc in enumerate(raw_locations, start=1):
        if loc_idx % 25000 == 0 or loc_idx == total_input:
            print(f"  -> Đã xử lý {loc_idx:,} / {total_input:,} tuyến đường ({loc_idx/total_input*100:.1f}%)...")

        orig_id = loc["location_id"]
        osm_id = loc["osm_way_id"]
        s_name = loc["street_name"]
        s_norm = loc["street_name_normalized"]
        hw_type = loc["highway_type"]
        h_num = loc.get("house_number")
        src = loc.get("source", "OSM")
        orig_geom = loc.get("geometry", [])

        if len(orig_geom) < 2:
            # Geometry lỗi
            entry = {
                "location_id": f"{orig_id}-unresolved",
                "original_location_id": orig_id,
                "osm_way_id": osm_id,
                "street_name": s_name,
                "street_name_normalized": s_norm,
                "highway_type": hw_type,
                "house_number": h_num,
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "geometry": orig_geom,
                "segment_length_m": 0.0,
                "residence_commune_new_code": None,
                "residence_commune_new": None,
                "residence_province_new_code": None,
                "residence_province_new": None,
                "residence_commune_old": None,
                "residence_district_old": None,
                "residence_province_old": None,
                "old_address_candidates": [],
                "administrative_match_status": "unresolved",
                "old_address_match_status": "unresolved",
                "source": src
            }
            enriched_locations.append(entry)
            streets_unresolved += 1
            segments_unresolved += 1
            continue

        line = LineString(orig_geom)
        
        # Truy vấn các polygon có khả năng giao nhau qua spatial index
        cands = tree.query(line)
        if len(cands) == 0:
            # Không giao polygon nào
            entry = {
                "location_id": f"{orig_id}-unresolved",
                "original_location_id": orig_id,
                "osm_way_id": osm_id,
                "street_name": s_name,
                "street_name_normalized": s_norm,
                "highway_type": hw_type,
                "house_number": h_num,
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "geometry": orig_geom,
                "segment_length_m": haversine_length_meters(orig_geom),
                "residence_commune_new_code": None,
                "residence_commune_new": None,
                "residence_province_new_code": None,
                "residence_province_new": None,
                "residence_commune_old": None,
                "residence_district_old": None,
                "residence_province_old": None,
                "old_address_candidates": [],
                "administrative_match_status": "unresolved",
                "old_address_match_status": "unresolved",
                "source": src
            }
            enriched_locations.append(entry)
            streets_unresolved += 1
            segments_unresolved += 1
            continue

        # Tính giao hình học chính xác với các ứng viên
        poly_hits = []
        for p_idx in cands:
            poly = all_polys[p_idx]
            if line.intersects(poly):
                inter = line.intersection(poly)
                sub_lines = extract_linestrings(inter)
                for sl in sub_lines:
                    poly_hits.append((p_idx, sl))

        if len(poly_hits) == 0:
            # Chỉ chạm biên điểm hoặc sai số không tạo thành đoạn đường
            entry = {
                "location_id": f"{orig_id}-unresolved",
                "original_location_id": orig_id,
                "osm_way_id": osm_id,
                "street_name": s_name,
                "street_name_normalized": s_norm,
                "highway_type": hw_type,
                "house_number": h_num,
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "geometry": orig_geom,
                "segment_length_m": haversine_length_meters(orig_geom),
                "residence_commune_new_code": None,
                "residence_commune_new": None,
                "residence_province_new_code": None,
                "residence_province_new": None,
                "residence_commune_old": None,
                "residence_district_old": None,
                "residence_province_old": None,
                "old_address_candidates": [],
                "administrative_match_status": "unresolved",
                "old_address_match_status": "unresolved",
                "source": src
            }
            enriched_locations.append(entry)
            streets_unresolved += 1
            segments_unresolved += 1
            continue

        # Đánh giá số phường giao
        unique_wards_hit = set(all_metadata[p_idx]["ward_code"] for p_idx, _ in poly_hits)
        if len(unique_wards_hit) == 1:
            streets_in_single_ward += 1
        else:
            streets_across_multiple_wards += 1

        # Tạo bản ghi cho từng đoạn giao
        for sub_idx, (p_idx, sub_line) in enumerate(poly_hits, start=1):
            w_meta = all_metadata[p_idx]
            w_code = w_meta["ward_code"]
            p_code = w_meta["province_code"]

            wards_with_streets.add(w_code)
            provinces_with_streets.add(p_code)

            # Lấy thông tin chuẩn hóa từ crosswalk
            cw_ward_info = new_wards_dict.get(w_code)
            if cw_ward_info:
                commune_new_name = cw_ward_info["new"]["ward_name"]
                province_new_name = cw_ward_info["new"]["province_name"]
                old_addrs = cw_ward_info.get("old_addresses", [])
            else:
                commune_new_name = w_meta["ward_name"]
                province_new_name = prov_name_by_code.get(p_code, f"Tỉnh {p_code}")
                old_addrs = []

            # Điểm đại diện (midpoint trên chính đoạn cắt này)
            mid_pt = sub_line.interpolate(0.5, normalized=True)
            rep_lat = round(float(mid_pt.y), 6)
            rep_lon = round(float(mid_pt.x), 6)

            sub_coords = [[round(float(c[0]), 6), round(float(c[1]), 6)] for c in sub_line.coords]
            seg_len_m = haversine_length_meters(sub_coords)

            # Xử lý địa chỉ cũ theo Section 6
            if len(old_addrs) == 1:
                # 1 xã cũ duy nhất ứng viên
                c_old = old_addrs[0].get("ward_name")
                d_old = old_addrs[0].get("district_name")
                p_old = old_addrs[0].get("province_name")
                cand_list = [old_addrs[0].get("address_3_level")]
                old_status = "crosswalk_unique"
                segments_crosswalk_unique_old += 1
            elif len(old_addrs) > 1:
                # Nhiều xã cũ sáp nhập -> ambiguous_old
                c_old = None
                d_old = None
                p_old = None
                cand_list = [a.get("address_3_level") for a in old_addrs if a.get("address_3_level")]
                old_status = "ambiguous_old"
                segments_ambiguous_old += 1
            else:
                c_old = None
                d_old = None
                p_old = None
                cand_list = []
                old_status = "unresolved"

            sub_loc_id = f"{orig_id}-{w_code}-{sub_idx:02d}"

            entry = {
                "location_id": sub_loc_id,
                "original_location_id": orig_id,
                "osm_way_id": osm_id,
                "street_name": s_name,
                "street_name_normalized": s_norm,
                "highway_type": hw_type,
                "house_number": h_num,
                "latitude": rep_lat,
                "longitude": rep_lon,
                "geometry": sub_coords,
                "segment_length_m": seg_len_m,
                "residence_commune_new_code": w_code,
                "residence_commune_new": commune_new_name,
                "residence_province_new_code": p_code,
                "residence_province_new": province_new_name,
                "residence_commune_old": c_old,
                "residence_district_old": d_old,
                "residence_province_old": p_old,
                "old_address_candidates": cand_list,
                "administrative_match_status": "spatial_verified_new",
                "old_address_match_status": old_status,
                "source": src
            }
            enriched_locations.append(entry)
            segments_spatial_verified += 1

    t_process = time.time() - t_start
    print(f"\nHoàn tất Spatial Join trong {t_process:.2f} giây.")
    print(f"Tổng số đoạn đường sau khi tách: {len(enriched_locations):,}")

    # Sắp xếp deterministic
    enriched_locations.sort(
        key=lambda x: (
            x["street_name_normalized"],
            x["residence_province_new_code"] or "99",
            x["residence_commune_new_code"] or "99999",
            x["location_id"]
        )
    )

    # 4. Ghi file enriched JSON
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_output = output_path.with_suffix(".json.tmp")

    out_json_data = {
        "metadata": {
            "version": "2.0.0",
            "source": "OpenStreetMap + administrative polygons",
            "boundary_source": "tinhthanhpho.com",
            "boundary_data_version": "2026.10.8",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "total_records": len(enriched_locations),
            "total_original_osm_locations": total_input,
            "streets_in_single_ward": streets_in_single_ward,
            "streets_across_multiple_wards": streets_across_multiple_wards,
            "streets_unresolved": streets_unresolved,
            "segments_spatial_verified_new": segments_spatial_verified,
            "segments_ambiguous_new": segments_ambiguous,
            "segments_unresolved": segments_unresolved,
            "segments_crosswalk_unique_old": segments_crosswalk_unique_old,
            "segments_ambiguous_old": segments_ambiguous_old
        },
        "locations": enriched_locations
    }

    with open(tmp_output, "w", encoding="utf-8") as f:
        json.dump(out_json_data, f, ensure_ascii=False, indent=2)

    if output_path.exists():
        output_path.unlink()
    tmp_output.rename(output_path)

    # 5. Lập báo cáo thống kê đầy đủ theo Section 11
    all_cw_ward_codes = set(new_wards_dict.keys())
    missing_wards_in_streets = sorted(all_cw_ward_codes - wards_with_streets)

    missing_wards_detail = []
    for w_code in missing_wards_in_streets:
        w_info = new_wards_dict.get(w_code, {})
        missing_wards_detail.append({
            "ward_code": w_code,
            "ward_name": w_info.get("new", {}).get("ward_name", "Không rõ"),
            "province_name": w_info.get("new", {}).get("province_name", "Không rõ")
        })

    report_data = {
        "report_title": "Báo cáo làm giàu ranh giới hành chính danh mục đường OpenStreetMap",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "boundary_data_source": "https://tinhthanhpho.com/api-docs",
        "boundary_data_version": "2026.10.8",
        "total_input_osm_locations": total_input,
        "total_geojson_boundaries_loaded": loaded_files,
        "total_ward_polygons_count": len(all_polys),
        "unmatched_ward_codes_count": 0,
        "streets_in_single_ward": streets_in_single_ward,
        "streets_across_multiple_wards": streets_across_multiple_wards,
        "streets_unresolved": streets_unresolved,
        "total_output_segments": len(enriched_locations),
        "segments_spatial_verified_new": segments_spatial_verified,
        "segments_ambiguous_new": segments_ambiguous,
        "segments_unresolved": segments_unresolved,
        "segments_crosswalk_unique_old": segments_crosswalk_unique_old,
        "segments_ambiguous_old": segments_ambiguous_old,
        "provinces_with_named_streets_count": len(provinces_with_streets),
        "wards_with_named_streets_count": len(wards_with_streets),
        "wards_without_named_streets_count": len(missing_wards_in_streets),
        "wards_without_named_streets_sample": missing_wards_detail[:30],
        "execution_time_seconds": round(time.time() - t_start, 2),
        "output_file_size_mb": round(output_path.stat().st_size / (1024 * 1024), 2)
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report_data, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 80)
    print("BÁO CÁO THỐNG KÊ KẾT QUẢ SPATIAL JOIN (MỤC 11)")
    print("=" * 80)
    print(f"1. Tổng số bản ghi OSM đầu vào:           {report_data['total_input_osm_locations']:,}")
    print(f"2. Tổng số GeoJSON tải được & nạp:         {report_data['total_geojson_boundaries_loaded']}")
    print(f"3. Tổng số polygon xã/phường mới:         {report_data['total_ward_polygons_count']:,}")
    print(f"4. Số tuyến nằm trọn trong 1 xã/phường:    {report_data['streets_in_single_ward']:,}")
    print(f"5. Số tuyến cắt qua nhiều xã/phường:       {report_data['streets_across_multiple_wards']:,}")
    print(f"6. Số tuyến không giao được polygon:       {report_data['streets_unresolved']:,}")
    print(f"7. Tổng số đoạn đường đầu ra sau khi tách: {report_data['total_output_segments']:,}")
    print(f"8. Số đoạn xác minh không gian mới:        {report_data['segments_spatial_verified_new']:,}")
    print(f"9. Số đoạn ambiguous_new:                  {report_data['segments_ambiguous_new']}")
    print(f"10. Số đoạn unresolved:                    {report_data['segments_unresolved']:,}")
    print(f"11. Số đoạn có 1 ứng viên hành chính cũ:   {report_data['segments_crosswalk_unique_old']:,}")
    print(f"12. Số đoạn có nhiều ứng viên hành chính cũ:{report_data['segments_ambiguous_old']:,}")
    print(f"13. Số tỉnh có dữ liệu đường có tên:       {report_data['provinces_with_named_streets_count']} / 34")
    print(f"14. Số xã/phường có dữ liệu đường có tên:  {report_data['wards_with_named_streets_count']:,} / 3.321")
    print(f"15. Số xã/phường chưa có đường có tên:     {report_data['wards_without_named_streets_count']:,}")
    print(f"16. Thời gian thực thi:                    {report_data['execution_time_seconds']} giây")
    print(f"17. Dung lượng file kết quả:               {report_data['output_file_size_mb']} MB")
    print("=" * 80)

    return report_data

def main():
    def _find_repo_root():
    p = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd().resolve()
    while p != p.parent:
        if (p / "data").is_dir() and ((p / ".git").is_dir() or (p / "README.md").is_file()):
            return p
        p = p.parent
    return Path.cwd().resolve()

repo_root = _find_repo_root()
    default_catalog = repo_root / "data" / "reference" / "addresses" / "processed" / "street_location_catalog.json"
    default_boundaries = repo_root / "data" / "reference" / "addresses" / "boundaries" / "new"
    default_crosswalk = repo_root / "data" / "reference" / "place_of_origin" / "administrative_crosswalk_old_new.json"
    default_output = repo_root / "data" / "reference" / "addresses" / "processed" / "street_location_catalog_enriched.json"
    default_report = repo_root / "data" / "reference" / "addresses" / "processed" / "street_admin_enrichment_report.json"

    parser = argparse.ArgumentParser(description="Spatial Join OSM streets with new Vietnam ward boundaries.")
    parser.add_argument("--catalog", type=Path, default=default_catalog, help="Đường dẫn file street_location_catalog.json")
    parser.add_argument("--boundaries", type=Path, default=default_boundaries, help="Thư mục chứa GeoJSON boundaries")
    parser.add_argument("--crosswalk", type=Path, default=default_crosswalk, help="Đường dẫn administrative_crosswalk_old_new.json")
    parser.add_argument("--output", type=Path, default=default_output, help="Đường dẫn file JSON đầu ra")
    parser.add_argument("--report", type=Path, default=default_report, help="Đường dẫn file JSON báo cáo")
    parser.add_argument("--provinces", nargs="*", default=None, help="Mã tỉnh cần chạy thử (ví dụ: 01 79)")

    args = parser.parse_args()
    target_provs = set(p.zfill(2) for p in args.provinces) if args.provinces else None

    enrich_street_catalog(
        catalog_path=args.catalog,
        boundaries_dir=args.boundaries,
        crosswalk_path=args.crosswalk,
        output_path=args.output,
        report_path=args.report,
        target_province_codes=target_provs
    )

if __name__ == "__main__":
    main()
