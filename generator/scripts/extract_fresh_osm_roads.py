"""
Trích xuất dữ liệu đường giao thông chính thức từ OpenStreetMap PBF (vietnam-261027.osm.pbf)
Phục vụ mô phỏng Camera AI cho hai thành phố: Hà Nội và TP. Hồ Chí Minh.
"""

from pathlib import Path
from datetime import datetime, timezone
from math import radians, sin, cos, sqrt, asin, atan2, degrees
import json
import unicodedata
import osmium
import folium

ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path.cwd().resolve()
PBF_PATH = ROOT / "data" / "reference" / "road_localtion" / "vietnam-261027.osm.pbf"
PROCESSED_DIR = ROOT / "data" / "reference" / "road_localtion" / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

def normalize_text(text: str) -> str:
    t = unicodedata.normalize("NFD", str(text)).lower().replace("đ", "d")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").strip()

def haversine_m(a, b) -> float:
    lat1, lon1 = map(radians, a)
    lat2, lon2 = map(radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * 6371000 * asin(min(1.0, sqrt(h)))

def bearing_deg(a, b) -> float:
    lat1, lon1 = map(radians, a)
    lat2, lon2 = map(radians, b)
    x = sin(lon2 - lon1) * cos(lat2)
    y = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(lon2 - lon1)
    return (degrees(atan2(x, y)) + 360) % 360

def compass_vi(deg: float) -> str:
    labels = ["Bắc", "Đông Bắc", "Đông", "Đông Nam", "Nam", "Tây Nam", "Tây", "Tây Bắc"]
    return labels[int((deg + 22.5) // 45) % 8]

def direction_label(deg: float) -> str:
    return f"{compass_vi((deg + 180) % 360)} → {compass_vi(deg)}"

EXTRACTION_CONFIG = {
    "hanoi": {
        "city_name": "Thành phố Hà Nội",
        "bbox": (20.95, 105.70, 21.15, 105.95),
        "output_file": "hanoi_camera_roads.geojson",
        "roads": {
            "Phạm Văn Đồng": {
                "patterns": ["pham van dong", "duong pham van dong", "pho pham van dong"],
                "code_prefix": "HN_PVD"
            },
            "Võ Chí Công": {
                "patterns": ["vo chi cong", "duong vo chi cong", "pho vo chi cong"],
                "code_prefix": "HN_VCC"
            }
        }
    },
    "ho_chi_minh": {
        "city_name": "Thành phố Hồ Chí Minh",
        "bbox": (10.65, 106.55, 10.90, 106.85),
        "output_file": "hcm_camera_roads.geojson",
        "roads": {
            "Võ Văn Kiệt": {
                "patterns": ["vo van kiet", "duong vo van kiet", "dai lo vo van kiet"],
                "code_prefix": "HCM_VVK"
            },
            "Mai Chí Thọ": {
                "patterns": ["mai chi tho", "duong mai chi tho", "dai lo mai chi tho"],
                "code_prefix": "HCM_MCT"
            }
        }
    }
}

ALLOWED_HIGHWAYS = {
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link"
}

EXCLUDE_PREFIXES = ("hem ", "ngo ", "ngach ")

pattern_to_road = {}
for city_key, cdata in EXTRACTION_CONFIG.items():
    for rname, rdata in cdata["roads"].items():
        for pat in rdata["patterns"]:
            pattern_to_road[pat] = (city_key, rname, rdata["code_prefix"])

class WayHandler(osmium.SimpleHandler):
    def __init__(self, patterns):
        super().__init__()
        self.patterns = patterns
        self.ways = {}
        self.needed_nodes = set()
        self.total_ways_scanned = 0
        self.matched_ways_count = 0

    def way(self, way):
        self.total_ways_scanned += 1
        if "highway" not in way.tags:
            return
        hw = str(way.tags.get("highway", "")).strip()
        if hw not in ALLOWED_HIGHWAYS:
            return
            
        name = way.tags.get("name")
        if not name:
            return
        norm_name = normalize_text(name)
        
        if any(norm_name.startswith(p) for p in EXCLUDE_PREFIXES):
            return
            
        matched = None
        for pat, info in self.patterns.items():
            if norm_name == pat or norm_name == f"duong {pat}" or norm_name.startswith(f"{pat} ") or norm_name.endswith(f" {pat}"):
                matched = info
                break
        if not matched:
            return
            
        refs = tuple(int(n.ref) for n in way.nodes)
        if len(refs) < 2:
            return
            
        self.matched_ways_count += 1
        wid = int(way.id)
        self.ways[wid] = {
            "osm_way_id": wid,
            "name": str(name),
            "city_key": matched[0],
            "canonical_road_name": matched[1],
            "code_prefix": matched[2],
            "highway": hw,
            "oneway": str(way.tags.get("oneway", "")),
            "junction": str(way.tags.get("junction", "")),
            "lanes": str(way.tags.get("lanes", "")),
            "maxspeed": str(way.tags.get("maxspeed", "")),
            "ref": str(way.tags.get("ref", "")),
            "node_ids": refs,
        }
        self.needed_nodes.update(refs)

class NodeHandler(osmium.SimpleHandler):
    def __init__(self, needed_nodes):
        super().__init__()
        self.needed_nodes = needed_nodes
        self.coords = {}

    def node(self, node):
        nid = int(node.id)
        if nid in self.needed_nodes and node.location.valid():
            self.coords[nid] = (float(node.location.lat), float(node.location.lon))

def run_extraction():
    print("=" * 70)
    print("BẮT ĐẦU TRÍCH XUẤT DỮ LIỆU ĐƯỜNG TỪ VIETNAM OSM PBF")
    print(f"File nguồn: {PBF_PATH} ({PBF_PATH.stat().st_size / (1024*1024):.2f} MB)")
    print("=" * 70)
    
    t0 = datetime.now()
    way_handler = WayHandler(pattern_to_road)
    print("Lượt 1: Quét các Ways và lọc tuyến đường mục tiêu...")
    way_handler.apply_file(str(PBF_PATH), locations=False)
    print(f"  -> Tổng ways quét: {way_handler.total_ways_scanned:,}")
    print(f"  -> Ways khớp:      {way_handler.matched_ways_count:,}")
    print(f"  -> Unique Node IDs:{len(way_handler.needed_nodes):,}")
    
    node_handler = NodeHandler(way_handler.needed_nodes)
    print("\nLượt 2: Quét tọa độ cho các Node liên quan...")
    node_handler.apply_file(str(PBF_PATH), locations=False)
    print(f"  -> Tọa độ thu được:{len(node_handler.coords):,}/{len(way_handler.needed_nodes):,}")
    
    city_features = {"hanoi": [], "ho_chi_minh": []}
    city_road_stats = {"hanoi": {}, "ho_chi_minh": {}}
    
    def in_bbox(lat, lon, bbox):
        return bbox[0] <= lat <= bbox[2] and bbox[1] <= lon <= bbox[3]

    for wid, w in way_handler.ways.items():
        refs = w["node_ids"]
        points = [node_handler.coords[nid] for nid in refs if nid in node_handler.coords]
        if len(points) < 2:
            continue
            
        city_key = w["city_key"]
        city_cfg = EXTRACTION_CONFIG[city_key]
        bbox = city_cfg["bbox"]
        
        mid_lat = sum(p[0] for p in points) / len(points)
        mid_lon = sum(p[1] for p in points) / len(points)
        if not in_bbox(mid_lat, mid_lon, bbox):
            continue
            
        edges = []
        for i in range(len(points) - 1):
            d = haversine_m(points[i], points[i+1])
            if d > 0:
                edges.append((d, points[i], points[i+1], bearing_deg(points[i], points[i+1])))
                
        if not edges:
            continue
            
        total_len = sum(e[0] for e in edges)
        bearing = bearing_deg(points[0], points[-1]) if haversine_m(points[0], points[-1]) > 5 else edges[0][3]
        
        rname = w["canonical_road_name"]
        prefix = w["code_prefix"]
        
        stats = city_road_stats[city_key].setdefault(rname, {
            "count": 0, "total_len_m": 0.0, "road_types": {}
        })
        stats["count"] += 1
        stats["total_len_m"] += total_len
        stats["road_types"][w["highway"]] = stats["road_types"].get(w["highway"], 0) + 1
        
        seg_idx = stats["count"]
        segment_id = f"SEG_{prefix}_{seg_idx:03d}"
        
        lanes_val = None
        lanes_source = "not_provided"
        if w["lanes"]:
            try:
                lanes_val = int(w["lanes"])
                lanes_source = "OSM"
            except ValueError:
                lanes_source = "OSM_non_integer"
                
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[round(p[1], 7), round(p[0], 7)] for p in points]
            },
            "properties": {
                "segment_id": segment_id,
                "osm_way_id": wid,
                "road_name": w["name"],
                "canonical_road_name": rname,
                "normalized_road_name": normalize_text(rname),
                "road_type": w["highway"],
                "province_name": city_cfg["city_name"],
                "city_key": city_key,
                "oneway": w["oneway"],
                "junction": w["junction"],
                "lanes": lanes_val,
                "lanes_source": lanes_source,
                "maxspeed": w["maxspeed"] if w["maxspeed"] else None,
                "length_m": round(total_len, 2),
                "bearing_deg": round(bearing, 2),
                "direction_label": direction_label(bearing),
                "source": "OpenStreetMap vietnam-261027.osm.pbf"
            }
        }
        city_features[city_key].append(feature)
        
    # Write GeoJSON files
    for city_key, features in city_features.items():
        fname = EXTRACTION_CONFIG[city_key]["output_file"]
        out_path = PROCESSED_DIR / fname
        geojson_obj = {
            "type": "FeatureCollection",
            "name": f"{EXTRACTION_CONFIG[city_key]['city_name']} - Camera Selected Roads",
            "crs": {
                "type": "name",
                "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}
            },
            "metadata": {
                "extracted_at": datetime.now(timezone.utc).isoformat(),
                "city_name": EXTRACTION_CONFIG[city_key]["city_name"],
                "total_segments": len(features),
                "source_pbf": "vietnam-261027.osm.pbf"
            },
            "features": features
        }
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(geojson_obj, f, ensure_ascii=False, indent=1)
        print(f"Đã ghi GeoJSON: {out_path} ({len(features)} segments, {out_path.stat().st_size:,} bytes)")

    # Update Manifest
    manifest_path = PROCESSED_DIR / "osm_reference_manifest.json"
    manifest_data = {
        "source": "OpenStreetMap",
        "source_file": str(PBF_PATH.resolve()),
        "source_file_bytes": PBF_PATH.stat().st_size,
        "processed_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "OFFICIAL_ROAD_REFERENCE",
        "official_files": {
            "hanoi": "hanoi_camera_roads.geojson",
            "ho_chi_minh": "hcm_camera_roads.geojson"
        },
        "legacy_test_files_note": "hanoi_road_segments.geojson is a legacy POC test file and must NOT be used for camera production.",
        "cities": {
            "hanoi": {
                "city_name": EXTRACTION_CONFIG["hanoi"]["city_name"],
                "bbox": list(EXTRACTION_CONFIG["hanoi"]["bbox"]),
                "selected_roads": city_road_stats["hanoi"],
                "total_segments": len(city_features["hanoi"])
            },
            "ho_chi_minh": {
                "city_name": EXTRACTION_CONFIG["ho_chi_minh"]["city_name"],
                "bbox": list(EXTRACTION_CONFIG["ho_chi_minh"]["bbox"]),
                "selected_roads": city_road_stats["ho_chi_minh"],
                "total_segments": len(city_features["ho_chi_minh"])
            }
        }
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, ensure_ascii=False, indent=2)
    print(f"Đã cập nhật Manifest: {manifest_path}")

    # Generate interactive Folium preview maps
    center_hn = [21.06, 105.79]
    m_hn = folium.Map(location=center_hn, zoom_start=13, tiles="OpenStreetMap")
    for feat in city_features["hanoi"]:
        coords = feat["geometry"]["coordinates"]
        latlon = [[c[1], c[0]] for c in coords]
        props = feat["properties"]
        color = "blue" if props["canonical_road_name"] == "Phạm Văn Đồng" else "green"
        folium.PolyLine(
            latlon, weight=4, color=color, opacity=0.8,
            tooltip=f"{props['segment_id']} | {props['road_name']} ({props['road_type']})"
        ).add_to(m_hn)
    m_hn.save(str(PROCESSED_DIR / "hanoi_camera_roads_preview.html"))

    center_hcm = [10.75, 106.68]
    m_hcm = folium.Map(location=center_hcm, zoom_start=13, tiles="OpenStreetMap")
    for feat in city_features["ho_chi_minh"]:
        coords = feat["geometry"]["coordinates"]
        latlon = [[c[1], c[0]] for c in coords]
        props = feat["properties"]
        color = "red" if props["canonical_road_name"] == "Võ Văn Kiệt" else "purple"
        folium.PolyLine(
            latlon, weight=4, color=color, opacity=0.8,
            tooltip=f"{props['segment_id']} | {props['road_name']} ({props['road_type']})"
        ).add_to(m_hcm)
    m_hcm.save(str(PROCESSED_DIR / "hcm_camera_roads_preview.html"))
    print("Đã tạo bản đồ trực quan HTML cho Hà Nội và TP.HCM.")
    
    t_total = (datetime.now() - t0).total_seconds()
    print("=" * 70)
    print(f"HOÀN THÀNH TOÀN BỘ TRÍCH XUẤT TRONG {t_total:.1f} GIÂY!")
    print("=" * 70)

if __name__ == "__main__":
    run_extraction()
