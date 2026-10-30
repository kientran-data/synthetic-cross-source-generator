"""
Tạo file danh mục Camera và Tuyến đường chuẩn hóa: camera_road_catalog.json
Trích xuất vị trí 20 Camera AI thực tế trên 4 tuyến đường mục tiêu từ GeoJSON (OSM).
Phục vụ trực tiếp cho Cell Camera AI trong notebooks/generate.ipynb.
"""

from pathlib import Path
from math import radians, sin, cos, sqrt, asin, atan2, degrees
import json
import unicodedata
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path.cwd().resolve()
PROCESSED_DIR = ROOT / "data" / "reference" / "road_localtion" / "processed"
OUTPUT_CATALOG_PATH = PROCESSED_DIR / "camera_road_catalog.json"

ROAD_SPECS = [
    {
        "city_key": "hanoi",
        "canonical_road_name": "Phạm Văn Đồng",
        "road_name": "Đường Phạm Văn Đồng",
        "province_name": "Thành phố Hà Nội",
        "code_prefix": "HN_PVD",
        "cam_start_idx": 1,
        "loc_start_idx": 1,
        "direction_code": "HN_PVD_OUTBOUND",
        "sort_axis": "lat_desc",  # Bắc xuống Nam
    },
    {
        "city_key": "hanoi",
        "canonical_road_name": "Võ Chí Công",
        "road_name": "Đường Võ Chí Công",
        "province_name": "Thành phố Hà Nội",
        "code_prefix": "HN_VCC",
        "cam_start_idx": 1,
        "loc_start_idx": 6,
        "direction_code": "HN_VCC_OUTBOUND",
        "sort_axis": "lat_desc",  # Bắc xuống Nam
    },
    {
        "city_key": "ho_chi_minh",
        "canonical_road_name": "Võ Văn Kiệt",
        "road_name": "Đại lộ Võ Văn Kiệt",
        "province_name": "Thành phố Hồ Chí Minh",
        "code_prefix": "HCM_VVK",
        "cam_start_idx": 1,
        "loc_start_idx": 11,
        "direction_code": "HCM_VVK_OUTBOUND",
        "sort_axis": "lon_asc",  # Tây sang Đông
    },
    {
        "city_key": "ho_chi_minh",
        "canonical_road_name": "Mai Chí Thọ",
        "road_name": "Đại lộ Mai Chí Thọ",
        "province_name": "Thành phố Hồ Chí Minh",
        "code_prefix": "HCM_MCT",
        "cam_start_idx": 1,
        "loc_start_idx": 16,
        "direction_code": "HCM_MCT_OUTBOUND",
        "sort_axis": "lon_asc",  # Tây sang Đông
    },
]

def build_catalog():
    print("=" * 70)
    print("BẮT ĐẦU TẠO CAMERA ROAD CATALOG (camera_road_catalog.json)")
    print("=" * 70)

    # 1. Nạp GeoJSON
    with open(PROCESSED_DIR / "hanoi_camera_roads.geojson", encoding="utf-8") as f:
        hn_geo = json.load(f)
    with open(PROCESSED_DIR / "hcm_camera_roads.geojson", encoding="utf-8") as f:
        hcm_geo = json.load(f)

    all_features = {}
    for feat in hn_geo["features"]:
        rname = feat["properties"]["canonical_road_name"]
        all_features.setdefault(("hanoi", rname), []).append(feat)

    for feat in hcm_geo["features"]:
        rname = feat["properties"]["canonical_road_name"]
        all_features.setdefault(("ho_chi_minh", rname), []).append(feat)

    roads_output = []
    total_cameras_count = 0

    for spec in ROAD_SPECS:
        city = spec["city_key"]
        rname = spec["canonical_road_name"]
        feats = all_features.get((city, rname), [])
        if not feats:
            raise ValueError(f"Không tìm thấy đoạn đường nào cho {city} - {rname}")

        # Sắp xếp các đoạn đường theo thứ tự trục giao thông chính của hành lang
        if spec["sort_axis"] == "lat_desc":
            feats.sort(key=lambda x: -x["geometry"]["coordinates"][0][1])
        else:
            feats.sort(key=lambda x: x["geometry"]["coordinates"][0][0])

        # Chọn 5 đoạn đường phân bổ đều và đại diện (10%, 30%, 50%, 70%, 90%)
        # Đảm bảo tọa độ phân cách rõ rệt
        percentiles = [0.10, 0.30, 0.50, 0.70, 0.90]
        selected_indices = [int(len(feats) * p) for p in percentiles]
        
        # Đảm bảo không trùng lặp index
        final_indices = []
        for idx in selected_indices:
            idx = max(0, min(len(feats) - 1, idx))
            while idx in final_indices and idx < len(feats) - 1:
                idx += 1
            final_indices.append(idx)

        cams_list = []
        # Khoảng cách lũy tiến route_position_m dọc tuyến (m)
        route_positions = [800.0, 2000.0, 3400.0, 4800.0, 6200.0]

        for i, idx in enumerate(final_indices):
            feat = feats[idx]
            props = feat["properties"]
            coords = feat["geometry"]["coordinates"]
            mid_pt = coords[len(coords) // 2]
            lon = round(mid_pt[0], 7)
            lat = round(mid_pt[1], 7)

            cam_num = spec["cam_start_idx"] + i
            loc_num = spec["loc_start_idx"] + i
            cam_id = f"CAM_{spec['code_prefix']}_{cam_num:02d}"
            loc_code = f"LOC_CAM_{loc_num:04d}"

            lane_count = props.get("lanes")
            if not lane_count or not isinstance(lane_count, int) or lane_count < 2:
                lane_count = 3  # Chuẩn làn đô thị tuyến chính

            cam_obj = {
                "camera_id": cam_id,
                "location_code": loc_code,
                "camera_name": f"Camera AI - {spec['road_name']} - {cam_id}",
                "road_segment_id": props.get("segment_id", f"SEG_{spec['code_prefix']}_{cam_num:03d}"),
                "osm_way_id": props.get("osm_way_id", 0),
                "latitude": lat,
                "longitude": lon,
                "bearing_deg": float(props.get("bearing_deg", 0.0)),
                "observation_direction": props.get("direction_label", "Bắc → Nam"),
                "direction_code": spec["direction_code"],
                "route_position_m": route_positions[i],
                "lane_count": int(lane_count),
                "monitored_lanes": f"Làn 1-{lane_count} (Hỗn hợp)",
                "camera_type": "AI_ANPR_4K_TRAFFIC_MONITOR",
                "resolution": "4K (3840x2160)",
                "fps": 30,
                "installation_date": "2025-06-15",
                "status": "ACTIVE",
                "camera_location_address": f"{spec['road_name']}, {spec['province_name']}",
                "camera_managing_agency": "Trung tâm điều khiển giao thông - Phòng Cảnh sát giao thông - Công an thành phố Hà Nội" if city == "hanoi" else "Phòng Cảnh sát giao thông (PC08) - Công an Thành phố Hồ Chí Minh"
            }
            cams_list.append(cam_obj)
            total_cameras_count += 1

        road_entry = {
            "city_key": city,
            "canonical_road_name": rname,
            "road_name": spec["road_name"],
            "province_name": spec["province_name"],
            "code_prefix": spec["code_prefix"],
            "total_cameras": len(cams_list),
            "cameras": cams_list
        }
        roads_output.append(road_entry)
        print(f"  -> Tuyến {spec['road_name']} ({city}): 5 camera tạo thành công.")

    catalog_data = {
        "metadata": {
            "title": "Vietnam Camera AI Road Catalog",
            "version": "1.0.0",
            "source": "OpenStreetMap vietnam-261027.osm.pbf",
            "total_roads": len(roads_output),
            "total_cameras": total_cameras_count,
            "description": "Danh mục 20 Camera AI giám sát giao thông trên 4 tuyến đường chính Hà Nội & TP.HCM"
        },
        "roads": roads_output
    }

    with open(OUTPUT_CATALOG_PATH, "w", encoding="utf-8") as f:
        json.dump(catalog_data, f, ensure_ascii=False, indent=2)

    print(f"\nĐÃ TẠO THÀNH CÔNG: {OUTPUT_CATALOG_PATH}")
    print(f"Tổng số tuyến đường: {len(roads_output)}")
    print(f"Tổng số camera:     {total_cameras_count}")
    print("=" * 70)

if __name__ == "__main__":
    build_catalog()
