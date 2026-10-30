"""Build camera catalog from CONNECTED GeoJSON road geometry.

This is a geometry-based baseline (not a legally verified routing engine):
  - selects a continuous path on a graph of the OSM road linework,
  - places cameras at fractions of actual path length,
  - uses measured cumulative path distances for route_position_m,
  - derives observed direction from the selected forward path.

CAVEAT: GeoJSON must contain sufficiently connected LineString features for each
named road. The graph is undirected; turn restrictions, one-way legality and
lane-level connectivity are NOT verified. Refuse roads with no usable path.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path.cwd().resolve()
AGENCY_FILE = ROOT / "data" / "reference" / "camera_ai" / "camera_managing_agencies.json"
if AGENCY_FILE.is_file():
    with AGENCY_FILE.open(encoding="utf-8") as f:
        MANAGING_AGENCIES = json.load(f)
else:
    MANAGING_AGENCIES = {
        "hanoi": "Trung tâm điều khiển giao thông - Phòng Cảnh sát giao thông - Công an thành phố Hà Nội",
        "ho_chi_minh": "Phòng Cảnh sát giao thông (PC08) - Công an Thành phố Hồ Chí Minh",
    }

ROAD_SPECS = [
    dict(city_key="hanoi", canonical_road_name="Phạm Văn Đồng", road_name="Đường Phạm Văn Đồng", province_name="Thành phố Hà Nội", code_prefix="HN_PVD", sort_axis="lat_desc", direction_code="HN_PVD_OUTBOUND"),
    dict(city_key="hanoi", canonical_road_name="Võ Chí Công", road_name="Đường Võ Chí Công", province_name="Thành phố Hà Nội", code_prefix="HN_VCC", sort_axis="lat_desc", direction_code="HN_VCC_OUTBOUND"),
    dict(city_key="ho_chi_minh", canonical_road_name="Võ Văn Kiệt", road_name="Đại lộ Võ Văn Kiệt", province_name="Thành phố Hồ Chí Minh", code_prefix="HCM_VVK", sort_axis="lon_asc", direction_code="HCM_VVK_OUTBOUND"),
    dict(city_key="ho_chi_minh", canonical_road_name="Mai Chí Thọ", road_name="Đại lộ Mai Chí Thọ", province_name="Thành phố Hồ Chí Minh", code_prefix="HCM_MCT", sort_axis="lon_asc", direction_code="HCM_MCT_OUTBOUND"),
]


def haversine_m(p, q):
    lon1, lat1 = p
    lon2, lat2 = q
    r = 6_371_008.8
    a1, a2 = math.radians(lat1), math.radians(lat2)
    da, dl = a2 - a1, math.radians(lon2 - lon1)
    a = math.sin(da / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(p, q):
    lon1, lat1 = map(math.radians, p)
    lon2, lat2 = map(math.radians, q)
    dl = lon2 - lon1
    y = math.sin(dl) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def direction_label(bearing):
    names = ["Bắc", "Đông Bắc", "Đông", "Đông Nam", "Nam", "Tây Nam", "Tây", "Tây Bắc"]
    to_idx = int((bearing + 22.5) // 45) % 8
    from_idx = (to_idx + 4) % 8
    return f"{names[from_idx]} → {names[to_idx]}"


def lines_from_feature(feature):
    geo = feature.get("geometry") or {}
    if geo.get("type") == "LineString":
        return [geo["coordinates"]]
    if geo.get("type") == "MultiLineString":
        return geo["coordinates"]
    return []


def build_graph(features):
    g = nx.Graph()
    for feat in features:
        props = feat.get("properties", {})
        for line in lines_from_feature(feat):
            # Coordinate rounding only joins exactly coincident OSM nodes.
            # It does NOT guess or snap nearby disconnected roads together.
            nodes = [tuple(round(float(v), 7) for v in pair[:2]) for pair in line]
            for a, b in zip(nodes, nodes[1:]):
                length = haversine_m(a, b)
                if length <= 0:
                    continue
                attrs = {"weight": length, "properties": props}
                if not g.has_edge(a, b) or g[a][b]["weight"] > length:
                    g.add_edge(a, b, **attrs)
    return g


def furthest_vertex(g, start):
    lengths = nx.single_source_dijkstra_path_length(g, start, weight="weight")
    return max(lengths, key=lengths.get)


def select_continuous_corridor(graph):
    if graph.number_of_edges() == 0:
        raise ValueError("Không có cạnh hình học hợp lệ")
    best_path, best_len = None, 0.0
    # The longest approximate path among all connected components.
    # Double sweep approximates the diameter; does not guarantee longest road.
    for nodes in nx.connected_components(graph):
        if len(nodes) < 2:
            continue
        comp = graph.subgraph(nodes)
        first = next(iter(nodes))
        a = furthest_vertex(comp, first)
        b = furthest_vertex(comp, a)
        path = nx.shortest_path(comp, a, b, weight="weight")
        distance = sum(comp[path[i]][path[i+1]]["weight"] for i in range(len(path)-1))
        if distance > best_len:
            best_path, best_len = path, distance
    if best_path is None:
        raise ValueError("Không tìm được corridor liên tục")
    return best_path, best_len


def orient_path(path, sort_axis):
    first, last = path[0], path[-1]
    if sort_axis == "lat_desc":
        reverse = first[1] < last[1]
    elif sort_axis == "lon_asc":
        reverse = first[0] > last[0]
    else:
        raise ValueError(f"sort_axis không hợp lệ: {sort_axis}")
    return list(reversed(path)) if reverse else path


def sample_camera_positions(graph, path, n):
    # Calculate true cumulative lengths along connected OSM geometry.
    cumulative = [0.0]
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + graph[a][b]["weight"])
    total_length = cumulative[-1]
    if total_length <= 0:
        raise ValueError("Corridor có chiều dài bằng 0")

    cams = []
    for i in range(n):
        target = (i + 1) / (n + 1) * total_length
        seg_idx = next(j for j in range(len(cumulative)-1) if cumulative[j] <= target <= cumulative[j+1])
        a, b = path[seg_idx], path[seg_idx+1]
        edge_len = cumulative[seg_idx+1] - cumulative[seg_idx]
        frac = (target - cumulative[seg_idx]) / edge_len
        p = (a[0] + frac * (b[0] - a[0]), a[1] + frac * (b[1] - a[1]))
        props = graph[a][b].get("properties", {})
        cams.append({
            "point": p,
            "route_position_m": target,
            "bearing_deg": bearing_deg(a, b),
            "properties": props,
        })
    return cams, total_length


def normalize_lanes(props):
    value = props.get("lanes")
    try:
        n = int(value)
        if n >= 1:
            return n, "osm"
    except (TypeError, ValueError):
        pass
    return 3, "fallback_synthetic"


def build_catalog(processed_dir, output_path, cameras_per_road=5):
    if cameras_per_road < 1:
        raise ValueError("cameras_per_road phải >= 1")
    features_by_city = {}
    for city_key, filename in (
        ("hanoi", "hanoi_camera_roads.geojson"),
        ("ho_chi_minh", "hcm_camera_roads.geojson"),
    ):
        with (processed_dir / filename).open(encoding="utf-8") as f:
            data = json.load(f)
        features_by_city[city_key] = data.get("features", [])

    roads = []
    loc_num = 0
    for spec in ROAD_SPECS:
        features = [f for f in features_by_city[spec["city_key"]]
                    if f.get("properties", {}).get("canonical_road_name") == spec["canonical_road_name"]]
        if not features:
            raise ValueError(f"Không tìm thấy OSM segments: {spec['city_key']} / {spec['canonical_road_name']}")
        graph = build_graph(features)
        raw_path, raw_distance = select_continuous_corridor(graph)
        path = orient_path(raw_path, spec["sort_axis"])
        samples, measured_length = sample_camera_positions(graph, path, cameras_per_road)
        camera_rows = []
        for i, s in enumerate(samples, 1):
            loc_num += 1
            props = s["properties"]
            lanes, lane_source = normalize_lanes(props)
            cam_id = f"CAM_{spec['code_prefix']}_{i:02d}"
            lon, lat = s["point"]
            camera_rows.append({
                "camera_id": cam_id,
                "location_code": f"LOC_CAM_{loc_num:04d}",
                "camera_name": f"Camera AI - {spec['road_name']} - {cam_id}",
                "road_segment_id": props.get("segment_id"),
                "osm_way_id": props.get("osm_way_id"),
                "latitude": round(lat, 7),
                "longitude": round(lon, 7),
                "bearing_deg": round(s["bearing_deg"], 2),
                "observation_direction": direction_label(s["bearing_deg"]),
                "direction_code": spec["direction_code"],
                "route_position_m": round(s["route_position_m"], 2),
                "lane_count": lanes,
                "lane_count_source": lane_source,
                "monitored_lanes": f"Làn 1-{lanes} (Hỗn hợp)",
                "camera_type": "AI_ANPR_4K_TRAFFIC_MONITOR",
                "resolution": "4K (3840x2160)",
                "fps": 30,
                "installation_date": "2025-06-15",
                "status": "ACTIVE",
                "camera_location_address": f"{spec['road_name']}, {spec['province_name']}",
                "camera_managing_agency": MANAGING_AGENCIES[spec["city_key"]],
            })

        # Every consecutive camera pair must satisfy the geographic lower bound.
        for c1, c2 in zip(camera_rows, camera_rows[1:]):
            lower = haversine_m((c1["longitude"], c1["latitude"]),
                                (c2["longitude"], c2["latitude"]))
            route_gap = c2["route_position_m"] - c1["route_position_m"]
            if route_gap + 3 < lower:
                raise AssertionError(f"Khoảng cách không hợp lý: {c1['camera_id']} → {c2['camera_id']}: "
                                     f"route={route_gap:.1f}m, straight={lower:.1f}m")
        print(f"{spec['canonical_road_name']}: {len(camera_rows)} cameras, "
              f"connected corridor={measured_length:.0f}m, graph vertices={graph.number_of_nodes()}")
        roads.append({
            "city_key": spec["city_key"],
            "canonical_road_name": spec["canonical_road_name"],
            "road_name": spec["road_name"],
            "province_name": spec["province_name"],
            "code_prefix": spec["code_prefix"],
            "total_cameras": len(camera_rows),
            "corridor_length_m": round(measured_length, 2),
            "cameras": camera_rows,
        })

    catalog = {
        "metadata": {
            "title": "Vietnam Camera AI Road Catalog",
            "version": "2.0.0-geometry-baseline",
            "source": "OpenStreetMap vietnam-261027.osm.pbf via processed GeoJSON",
            "total_roads": len(roads),
            "total_cameras": sum(len(r["cameras"]) for r in roads),
            "distance_method": "measured_cumulative_length_on_connected_undirected_osm_polyline",
            "oneway_turn_restriction_verified": False,
            "note": "Camera giả lập. Chỉ kiểm tra liên tục hình học; chưa xác minh chiều lưu thông, phân làn hay hạn chế rẽ.",
        },
        "roads": roads,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)
    print("Wrote:", output_path)
    return catalog


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    p.add_argument("--processed-dir", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--cameras-per-road", type=int, default=5)
    a = p.parse_args()
    directory = a.processed_dir or a.root / "data/reference/road_localtion/processed"
    output = a.output or directory / "camera_road_catalog.json"
    build_catalog(directory, output, a.cameras_per_road)


if __name__ == "__main__":
    main()
