#!/usr/bin/env python3
"""Memory-bounded streaming synthetic data generator supporting up to 10M+ rows per dataset (40M+ total).

Preserves the exact data contracts, column ordering, Vietnamese business rules, cross-source
identity consistency, and zero Ground Truth leakage of `generator/notebooks/generate.ipynb`,
while replacing in-memory pandas/set bottlenecks with:
  - Exact target row planning (`TARGET_ROWS` per dataset).
  - O(1)-memory bijective affine permutations for globally unique CCCD, BHXH, MSISDN, and plates.
  - Chunked streaming CSV / GZIP writers with on-the-fly SHA-256 hashing and manifest generation.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import re
import time
import tracemalloc
from typing import Any, BinaryIO
import unicodedata
from zoneinfo import ZoneInfo

# ==============================================================================
# CANONICAL SOURCE COLUMN CONTRACTS (ZERO GROUND TRUTH LEAKAGE)
# ==============================================================================
BHXH_COLUMNS = [
    "insurance_start_date",
    "medical_facility_code",
    "initial_care_facility",
    "insurance_agency_name",
    "full_name",
    "date_of_birth",
    "gender",
    "insurance_number",
    "health_insurance_number",
    "ethnicity",
    "residence_commune",
    "residence_province",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
    "identity_document_number",
    "identity_document_type",
    "nationality",
    "insurance_salary",
    "occupation",
    "employer_name",
    "employer_tax_token",
]

TELECOM_COLUMNS = [
    "msisdn",
    "telco_operator",
    "identity_document_number",
    "document_issue_date",
    "document_issue_place",
    "document_expiry_date",
    "residence_address",
    "customer_id",
    "full_name",
    "date_of_birth",
    "gender",
    "nationality",
    "contract_id",
    "sub_id",
    "email",
    "sim_serial",
    "imsi",
    "plan_code",
    "sim_activated_at",
    "plan_type",
    "interests",
    "occupation",
    "billing_address",
    "residence_commune",
    "residence_province",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
]

VEHICLE_COLUMNS = [
    "plate_number",
    "plate_color",
    "vehicle_color",
    "owner_document_number",
    "owner_document_issue_date",
    "owner_document_issue_place",
    "registered_owner_name",
    "registered_owner_dob",
    "registered_owner_gender",
    "plate_registration_date",
    "registration_fee_payment_place",
    "owner_address",
    "residence_commune_old",
    "residence_district_old",
    "residence_province_old",
    "residence_commune_new",
    "residence_province_new",
    "residence_address_old",
    "residence_address_new",
    "created_at",
    "source_updated_at",
    "contact_phone",
    "contact_email",
    "vehicle_type",
    "manufacture_year",
    "vehicle_model",
    "vin_token",
    "engine_token",
]

CAMERA_COLUMNS = [
    "observation_id",
    "camera_id",
    "location_code",
    "camera_name",
    "road_name",
    "province_name",
    "latitude",
    "longitude",
    "observed_at",
    "detected_plate_number",
    "detected_plate_color",
    "detected_vehicle_type",
    "confidence_score",
    "speed_kph",
    "lane_number",
    "image_snapshot_path",
    "observation_direction",
    "camera_location_address",
    "camera_managing_agency",
    "source_updated_at",
    "plate_crop_image_path",
]

FORBIDDEN_GT_COLUMNS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "insurance_record_id",
        "source_row_index",
        "trip_id",
        "trip_sequence",
        "is_local_vehicle",
        "registered_owner_person_id",
    }
)

SURNAMES = [
    "Nguyễn", "Trần", "Lê", "Phạm", "Hoàng",
    "Huỳnh", "Phan", "Vũ", "Võ", "Đặng",
    "Bùi", "Đỗ", "Hồ", "Ngô", "Dương", "Lý",
]
PLATE_LETTERS = "ABCDEFGHKLMNPSTUVXYZ"
STREET_PREFIXES = (
    "đường ", "duong ", "phố ", "pho ", "ngõ ", "ngo ", "ngách ", "ngach ",
    "hẻm ", "hem ", "đại lộ ", "dai lo ", "quốc lộ ", "quoc lo ", "tỉnh lộ ",
    "tinh lo ", "ấp ", "ap ", "khu phố ", "khu pho ",
)
ACT_HOUR_WEIGHTS = [1, 1, 1, 1, 1, 2, 4, 8, 12, 14, 13, 10, 8, 11, 14, 13, 12, 11, 10, 8, 5, 3, 2, 1]
TZ_VN = timezone(timedelta(hours=7))
LOCAL_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


# ==============================================================================
# O(1) MEMORY BIJECTIVE PERMUTATIONS & STREAMING HASH WRITER
# ==============================================================================
def coprime_multiplier(modulus: int, seed: int) -> int:
    """Return a multiplier a coprime to modulus for bijective (a*x + b) % modulus permutation."""
    if modulus <= 2:
        return 1
    candidate = int(modulus * 0.6180339887) | 1
    candidate = (candidate + (seed * 2)) % modulus
    if candidate < 1:
        candidate = 1
    while math.gcd(candidate, modulus) != 1:
        candidate = (candidate + 1) % modulus
        if candidate == 0:
            candidate = 1
    return candidate


def permute_bijective(idx: int, modulus: int, mult: int, offset: int) -> int:
    return (idx * mult + offset) % modulus


class HashingBinaryWriter:
    """Wraps a raw binary stream to compute SHA-256 and exact byte length while streaming."""

    def __init__(self, raw_fh: BinaryIO) -> None:
        self._raw = raw_fh
        self.hasher = hashlib.sha256()
        self.bytes_written = 0

    def write(self, data: bytes | bytearray | memoryview) -> int:
        mv = memoryview(data)
        self.hasher.update(mv)
        n = self._raw.write(mv)
        self.bytes_written += n
        return n

    def flush(self) -> None:
        self._raw.flush()

    def close(self) -> None:
        self._raw.close()


class DatasetStreamWriter:
    """Streams CSV rows directly to .csv or .csv.gz with on-the-fly SHA-256 and atomic rename."""

    def __init__(self, final_path: Path, columns: list[str], *, use_gzip: bool, compresslevel: int = 3) -> None:
        self.final_path = final_path
        self.tmp_path = final_path.with_suffix(final_path.suffix + ".part")
        self.columns = columns
        self.use_gzip = use_gzip
        self.row_count = 0

        self.final_path.parent.mkdir(parents=True, exist_ok=True)
        self._raw_fh = self.tmp_path.open("wb")
        self._hash_writer = HashingBinaryWriter(self._raw_fh)
        if use_gzip:
            self._gz_fh: Any = gzip.GzipFile(
                filename=final_path.stem,
                mode="wb",
                fileobj=self._hash_writer,  # type: ignore[arg-type]
                compresslevel=compresslevel,
                mtime=0,
            )
            self._text_fh = io.TextIOWrapper(self._gz_fh, encoding="utf-8", newline="")
        else:
            self._gz_fh = None
            self._text_fh = io.TextIOWrapper(self._hash_writer, encoding="utf-8", newline="")  # type: ignore[arg-type]

        self._csv = csv.writer(self._text_fh)
        self._csv.writerow(columns)

    def write_row(self, row: list[Any]) -> None:
        self._csv.writerow(row)
        self.row_count += 1

    def close(self) -> dict[str, Any]:
        self._text_fh.flush()
        self._text_fh.detach()
        if self._gz_fh is not None:
            self._gz_fh.close()
        self._hash_writer.flush()
        self._hash_writer.close()
        os.replace(self.tmp_path, self.final_path)
        return {
            "path": str(self.final_path),
            "file_name": self.final_path.name,
            "compressed": self.use_gzip,
            "row_count": self.row_count,
            "column_count": len(self.columns),
            "size_bytes": self._hash_writer.bytes_written,
            "sha256": self._hash_writer.hasher.hexdigest(),
        }


# ==============================================================================
# REFERENCE DATA LOADER
# ==============================================================================
def _norm_text(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.replace("đ", "d").strip()
    return re.sub(r"\s*-\s*", "-", s)


def _strip_admin_prefix(s: str) -> str:
    s = _norm_text(s)
    for p in ("thanh pho ", "tinh ", "quan ", "huyen ", "thi xa ", "phuong ", "xa ", "thi tran ", "dac khu ", "tp. ", "tp "):
        if s.startswith(p):
            return s[len(p):].strip()
    return s


def _remove_diacritics_ascii(text: str) -> str:
    text = text.replace("Đ", "D").replace("đ", "d")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", text.lower())


def load_references(ref_dir: Path) -> dict[str, Any]:
    def _j(rel: str) -> Any:
        with (ref_dir / rel).open("r", encoding="utf-8-sig") as f:
            return json.load(f)

    def _names(rel: str) -> list[str]:
        with (ref_dir / rel).open("r", encoding="utf-8-sig") as f:
            vals = [unicodedata.normalize("NFC", " ".join(line.replace("Ð", "Đ").split())) for line in f]
        return list(dict.fromkeys(v for v in vals if v))

    boy_names = _names("names/boy.txt")
    girl_names = _names("names/girl.txt")
    raw_hobbies = _j("hobbies/hobbies.json")
    hobbies = list(dict.fromkeys(h.strip() for h in raw_hobbies if isinstance(h, str) and h.strip()))

    # Ethnicities
    eth_items = _j("ethnicities/vietnam_ethnicities_reference.json")["items"]
    minority_cnt = sum(1 for e in eth_items if str(e.get("percentage", "")).strip().startswith("<"))
    known_w = sum(
        float(str(e.get("percentage", "")).replace("%", "").strip())
        for e in eth_items
        if not str(e.get("percentage", "")).strip().startswith("<")
    )
    min_w = (100.0 - known_w) / max(1, minority_cnt)
    eth_names = [e["name"] for e in eth_items]
    eth_weights = [
        min_w if str(e.get("percentage", "")).strip().startswith("<") else float(str(e["percentage"]).replace("%", "").strip())
        for e in eth_items
    ]

    # Geography & crosswalk
    province_codes = _j("province_code/tinh_tp.json")
    provinces = _j("place_of_origin/province.json")
    wards = _j("place_of_origin/ward.json")
    admin_cw = _j("place_of_origin/administrative_crosswalk_old_new.json")
    street_by_ward = _j("addresses/processed/street_candidates_by_ward.json")

    cw_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in admin_cw.get("new_wards_by_code", {}).values():
        nw = entry["new"]
        w_clean = _strip_admin_prefix(nw["ward_name"])
        p_clean = _strip_admin_prefix(nw["province_name"])
        cw_lookup[(w_clean, p_clean)] = entry
        if nw.get("province_name_original"):
            cw_lookup[(w_clean, _strip_admin_prefix(nw["province_name_original"]))] = entry

    code_by_norm = {_norm_text(v["name"]): v["code"] for v in province_codes.values()}
    prov_name_to_cccd: dict[str, str] = {}
    for p in provinces.values():
        pn = _norm_text(p["name"])
        c_code = code_by_norm.get(pn, "46" if pn == "hue" else "01")
        code_str = str(c_code).zfill(3)
        prov_name_to_cccd[p["name"]] = code_str
        prov_name_to_cccd[p.get("name_with_type", p["name"])] = code_str

    # Pre-resolve ward records for ultra-fast O(1) lookup inside chunk loop
    prepared_wards: list[dict[str, Any]] = []
    for w in wards.values():
        p_info = provinces.get(w.get("parent_code"))
        if not p_info:
            continue
        p_nwt = p_info.get("name_with_type", p_info["name"])
        w_nwt = w.get("name_with_type", w["name"])
        cw_entry = cw_lookup.get((_norm_text(w["name"]), _strip_admin_prefix(p_nwt)))
        if not cw_entry:
            cw_entry = cw_lookup.get((_norm_text(w["name"]), _strip_admin_prefix(p_info["name"])))
        if not cw_entry:
            continue
        nw_info = cw_entry["new"]
        ward_code = str(nw_info["ward_code"]).zfill(5)
        old_cands = cw_entry.get("old_addresses", [])
        if not old_cands:
            inc = cw_entry.get("incomplete_old_source_rows", [])
            if inc:
                nm = inc[0].get("ward_name_original", nw_info["ward_name"])
                old_cands = [{"ward_name": nm, "district_name": nm, "province_name": nw_info["province_name"]}]
            else:
                old_cands = [{"ward_name": nw_info["ward_name"], "district_name": nw_info["ward_name"], "province_name": nw_info["province_name"]}]
        prepared_wards.append(
            {
                "ward_type": w.get("type", "xa"),
                "ward_code": ward_code,
                "residence_commune": w_nwt,
                "residence_province": p_nwt,
                "residence_commune_new": nw_info["ward_name"],
                "residence_province_new": nw_info["province_name"],
                "cccd_prov3": prov_name_to_cccd[p_nwt],
                "streets": street_by_ward.get(ward_code, []),
                "old_cands": old_cands,
            }
        )

    # Telco prefixes
    telco_ops = _j("phone/vietnam_mobile_prefixes.json")["operators"]
    op_choices = [op["operator_name"] for op in telco_ops]
    op_weights = [op["market_share_weight"] for op in telco_ops]
    op_prefixes = {op["operator_name"]: op["prefixes"] for op in telco_ops}
    prefix_to_op = {pref: op["operator_name"] for op in telco_ops for pref in op["prefixes"]}

    # Jobs & employers
    jobs_ref = _j("jobs/bls_jobs_vietnam.json")
    title_to_slug = {j["title"]: j["slug"] for j in jobs_ref}
    slug_to_title = {j["slug"]: j["title"] for j in jobs_ref}
    emp_rules = _j("jobs/employer_occupation_rules.json")
    common_sup = set(emp_rules.get("common_support_slugs", []))
    police_sup = set(emp_rules.get("police_support_slugs", []))
    military_sup = set(emp_rules.get("military_support_slugs", []))

    civilian_emps: list[tuple[str, str]] = []
    police_emps: list[tuple[str, str]] = []
    military_emps: list[tuple[str, str]] = []
    slug_to_core: dict[str, list[tuple[str, str]]] = defaultdict(list)
    police_core: set[str] = set()
    military_core: set[str] = set()

    for c in emp_rules["companies"]:
        ct = (c["employer_name"], c["employer_tax_token"])
        ctype = c.get("employer_type", "civilian")
        if ctype == "police":
            police_emps.append(ct)
        elif ctype == "military":
            military_emps.append(ct)
        else:
            civilian_emps.append(ct)
        for seg in c.get("segments", []):
            for s in seg.get("core_slugs", []):
                slug_to_core[s].append(ct)
                if ctype == "police":
                    police_core.add(s)
                elif ctype == "military":
                    military_core.add(s)

    civ_set = set(civilian_emps)
    all_mapped = common_sup | set(slug_to_core.keys()) | police_sup | military_sup
    mapped_titles = [slug_to_title[s] for s in sorted(all_mapped) if s in slug_to_title]
    unmapped_titles = [j["title"] for j in jobs_ref if j["slug"] not in all_mapped]

    # Pre-compute eligible employers per mapped job title for O(1) runtime
    eligible_employers_by_title: dict[str, list[tuple[str, str]]] = {}
    for title in mapped_titles:
        slug = title_to_slug[title]
        if slug in police_core:
            elig = police_emps
        elif slug in military_core:
            elig = military_emps
        else:
            civ_core = [c for c in slug_to_core.get(slug, []) if c in civ_set]
            elig = civ_core if civ_core else civilian_emps
        eligible_employers_by_title[title] = elig

    # Hospitals
    hosp_ref = _j("hospitals/benh_vien_34_tinh_thanh.json")
    hosp_by_norm = {_strip_admin_prefix(p["ten"]): p["benh_vien"] for p in hosp_ref["tinh_thanh"]}
    hospitals_by_prov: dict[str, list[tuple[str, str]]] = {}
    for p in provinces.values():
        p_code = p["code"]
        h_list = hosp_by_norm.get(_strip_admin_prefix(p["name"]), [])
        facs = [(f"{p_code}{idx:03d}", h["ten_benh_vien"]) for idx, h in enumerate(h_list, start=1)]
        hospitals_by_prov[p["name"]] = facs
        hospitals_by_prov[p.get("name_with_type", p["name"])] = facs

    # Vehicles & license plate codes
    veh_inv = _j("vehicle_types/vehicles.json")["vehicle_inventory"]
    plate_inv = _j("vehicle_types/vietnam_license_plates.json")["vietnam_license_plates"]
    aliases = {"thua thien hue": "hue"}
    plate_codes_by_prov: dict[str, list[str]] = {}
    for row in plate_inv:
        k = _strip_admin_prefix(row["province"])
        k = aliases.get(k, k)
        plate_codes_by_prov.setdefault(k, [])
        for rc in row["plate_codes"]:
            c = str(rc).zfill(2)
            if c not in plate_codes_by_prov[k]:
                plate_codes_by_prov[k].append(c)

    # Pre-attach province plate codes to each prepared ward
    for pw in prepared_wards:
        k = aliases.get(_strip_admin_prefix(pw["residence_province"]), _strip_admin_prefix(pw["residence_province"]))
        pw["plate_codes"] = plate_codes_by_prov[k]
        pw["hospitals"] = hospitals_by_prov[pw["residence_province"]]

    cars = [v for v in veh_inv if v["vehicle_type"] == "car"]
    motos = [v for v in veh_inv if v["vehicle_type"] == "motorcycle"]

    # Camera road catalog (4 corridors, 20 cameras)
    cam_cat = _j("road_localtion/processed/camera_road_catalog.json")
    selected_roads = {
        "hanoi": {"Phạm Văn Đồng", "Võ Chí Công"},
        "ho_chi_minh": {"Võ Văn Kiệt", "Mai Chí Thọ"},
    }
    corridors_map: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for road in cam_cat["roads"]:
        city = road["city_key"]
        cname = road["canonical_road_name"]
        if city not in selected_roads or cname not in selected_roads[city]:
            continue
        for c in road["cameras"]:
            corridors_map[(city, cname, c["direction_code"])].append(
                {
                    "camera_id": c["camera_id"],
                    "location_code": c["location_code"],
                    "camera_name": c.get("camera_name", f"Camera AI - {road['road_name']} - {c['camera_id']}"),
                    "road_name": road["road_name"],
                    "province_name": road["province_name"],
                    "city_key": city,
                    "latitude": float(c["latitude"]),
                    "longitude": float(c["longitude"]),
                    "observation_direction": c["observation_direction"],
                    "route_position_m": float(c["route_position_m"]),
                    "lane_count": int(c["lane_count"]),
                    "camera_location_address": c.get("camera_location_address", f"{road['road_name']}, {road['province_name']}"),
                    "camera_managing_agency": c.get(
                        "camera_managing_agency",
                        "Trung tâm điều khiển giao thông - Phòng Cảnh sát giao thông - Công an thành phố Hà Nội"
                        if city == "hanoi"
                        else "Phòng Cảnh sát giao thông (PC08) - Công an Thành phố Hồ Chí Minh",
                    ),
                }
            )
    corridors: list[list[dict[str, Any]]] = []
    for grp in corridors_map.values():
        grp.sort(key=lambda x: x["route_position_m"])
        corridors.append(grp)

    return {
        "boy_names": boy_names,
        "girl_names": girl_names,
        "hobbies": hobbies,
        "eth_names": eth_names,
        "eth_weights": eth_weights,
        "wards": prepared_wards,
        "op_choices": op_choices,
        "op_weights": op_weights,
        "op_prefixes": op_prefixes,
        "prefix_to_op": prefix_to_op,
        "mapped_titles": mapped_titles,
        "unmapped_titles": unmapped_titles,
        "eligible_employers": eligible_employers_by_title,
        "cars": cars,
        "motos": motos,
        "corridors": corridors,
    }


def calculate_cccd_expiry(dob: date, issue_date: date) -> str:
    age = issue_date.year - dob.year - ((issue_date.month, issue_date.day) < (dob.month, dob.day))
    if age < 12:
        target_age = 14
    elif age < 23:
        target_age = 25
    elif age < 38:
        target_age = 40
    elif age < 58:
        target_age = 60
    else:
        return ""
    ty = dob.year + target_age
    try:
        return date(ty, dob.month, dob.day).isoformat()
    except ValueError:
        return date(ty, 2, 28).isoformat()


# ==============================================================================
# EXACT ROW PLANNING (GUARANTEES TARGET_ROWS EXACTLY)
# ==============================================================================
def plan_population(target_bhxh: int, target_telecom: int, target_vehicle: int, target_camera: int) -> dict[str, int]:
    """Compute exact person counts and 8-region Venn counts to hit TARGET_ROWS exactly."""
    b_persons = max(1, min(target_bhxh, round(target_bhxh / 1.20)))
    bhxh_two_period = target_bhxh - b_persons

    t_persons = max(1, min(target_telecom, round(target_telecom / 1.30)))
    # Solve n1 + n2 + n3 = t_persons and n1 + 2*n2 + 3*n3 = target_telecom
    extra_sims = target_telecom - t_persons
    t_three = min(t_persons, extra_sims // 5)  # ~5% get 3 SIMs when extra_sims ~ 0.30*t_persons
    t_two = extra_sims - 2 * t_three
    while t_two < 0 and t_three > 0:
        t_three -= 1
        t_two = extra_sims - 2 * t_three
    while t_two + t_three > t_persons:
        t_three += 1
        t_two = extra_sims - 2 * t_three
    t_one = t_persons - t_two - t_three
    assert t_one >= 0 and t_two >= 0 and t_three >= 0
    assert t_one + 2 * t_two + 3 * t_three == target_telecom

    v_persons = max(1, min(target_vehicle, round(target_vehicle / 4.0)))
    # Choose total_persons large enough for all 8 Venn regions to be strictly non-negative
    total_persons = max(
        round(b_persons / 0.70),
        round(t_persons / 0.50),
        round(v_persons / 0.25),
        b_persons + t_persons + v_persons,
    )
    # Use clean realistic overlaps guaranteed valid
    btv = min(b_persons, t_persons, v_persons, round(v_persons * 0.30))
    bv = min(b_persons, v_persons, max(btv, round(v_persons * 0.60)))
    tv = min(t_persons, v_persons, max(btv, round(v_persons * 0.50)))
    # Ensure only_v >= 0
    if bv + tv - btv > v_persons:
        tv = v_persons - bv + btv
    bt = min(b_persons, t_persons, max(btv, round(min(b_persons, t_persons) * 0.45)))
    if bt + bv - btv > b_persons:
        bt = b_persons - bv + btv
    if bt + tv - btv > t_persons:
        bt = t_persons - tv + btv

    only_btv = btv
    only_bt = bt - btv
    only_bv = bv - btv
    only_tv = tv - btv
    only_b = b_persons - bt - bv + btv
    only_t = t_persons - bt - tv + btv
    only_v = v_persons - bv - tv + btv
    union_cnt = b_persons + t_persons + v_persons - bt - bv - tv + btv
    if total_persons < union_cnt:
        total_persons = union_cnt
    none_cnt = total_persons - union_cnt

    regions = [only_btv, only_bt, only_bv, only_tv, only_b, only_t, only_v, none_cnt]
    assert all(r >= 0 for r in regions), f"Invalid Venn partition: {regions}"
    assert sum(regions) == total_persons

    return {
        "total_persons": total_persons,
        "b_persons": b_persons,
        "bhxh_two_period": bhxh_two_period,
        "t_persons": t_persons,
        "t_one": t_one,
        "t_two": t_two,
        "t_three": t_three,
        "v_persons": v_persons,
        "target_bhxh": target_bhxh,
        "target_telecom": target_telecom,
        "target_vehicle": target_vehicle,
        "target_camera": target_camera,
        "only_btv": only_btv,
        "only_bt": only_bt,
        "only_bv": only_bv,
        "only_tv": only_tv,
        "only_b": only_b,
        "only_t": only_t,
        "only_v": only_v,
        "none": none_cnt,
    }


# ==============================================================================
# STREAMING GENERATOR EXECUTION
# ==============================================================================
def generate_datasets(
    *,
    ref_dir: Path,
    output_dir: Path,
    target_bhxh: int,
    target_telecom: int,
    target_vehicle: int,
    target_camera: int,
    seed: int = 42,
    use_gzip: bool = True,
    compresslevel: int = 3,
    camera_vehicle_pool_cap: int = 500_000,
    progress_every: int = 100_000,
    trace_memory: bool = False,
) -> dict[str, Any]:
    """Stream-generate all 4 datasets with bounded memory and exact row counts."""
    if trace_memory:
        tracemalloc.start()
    t_total_start = time.perf_counter()

    refs = load_references(ref_dir)
    plan = plan_population(target_bhxh, target_telecom, target_vehicle, target_camera)
    total_persons = plan["total_persons"]

    # Cumulative Venn boundaries on permuted person index
    b0 = plan["only_btv"]
    b1 = b0 + plan["only_bt"]
    b2 = b1 + plan["only_bv"]
    b3 = b2 + plan["only_tv"]
    b4 = b3 + plan["only_b"]
    b5 = b4 + plan["only_t"]
    b6 = b5 + plan["only_v"]

    p_mult = coprime_multiplier(total_persons, seed + 101)
    p_off = (seed * 7919) % total_persons
    b_mult = coprime_multiplier(plan["b_persons"], seed + 202)
    t_mult = coprime_multiplier(plan["t_persons"], seed + 303)
    v_mult = coprime_multiplier(plan["v_persons"], seed + 404)

    ext = ".csv.gz" if use_gzip else ".csv"
    sources_dir = output_dir / "sources"
    w_bhxh = DatasetStreamWriter(sources_dir / f"src_social_insurance{ext}", BHXH_COLUMNS, use_gzip=use_gzip, compresslevel=compresslevel)
    w_tel = DatasetStreamWriter(sources_dir / f"src_telecom_customers{ext}", TELECOM_COLUMNS, use_gzip=use_gzip, compresslevel=compresslevel)
    w_veh = DatasetStreamWriter(sources_dir / f"src_vehicle_registrations{ext}", VEHICLE_COLUMNS, use_gzip=use_gzip, compresslevel=compresslevel)
    w_cam = DatasetStreamWriter(sources_dir / f"src_camera_observation{ext}", CAMERA_COLUMNS, use_gzip=use_gzip, compresslevel=compresslevel)

    rng = random.Random(seed)
    dob_start = date(1950, 1, 1)
    dob_days = (date(2005, 12, 31) - dob_start).days
    cccd_start = date(2021, 1, 1)
    cccd_days = (date(2025, 12, 31) - cccd_start).days
    as_of = date(2026, 10, 26)
    tel_start = date(2024, 1, 1)
    tel_days = (as_of - tel_start).days
    reg_start = date(2026, 1, 1)
    reg_days = (as_of - reg_start).days

    # O(small) counters for bijective unique IDs (zero 10M-element sets!)
    cccd_counters: dict[tuple[str, str, str], int] = defaultdict(int)
    phone_counters: dict[str, int] = defaultdict(int)
    plate_counters: dict[tuple[str, str], int] = defaultdict(int)

    # Local shortcuts for hot loop speed
    boy_names = refs["boy_names"]
    girl_names = refs["girl_names"]
    wards = refs["wards"]
    eth_names = refs["eth_names"]
    eth_weights = refs["eth_weights"]
    op_choices = refs["op_choices"]
    op_weights = refs["op_weights"]
    op_prefixes = refs["op_prefixes"]
    prefix_to_op = refs["prefix_to_op"]
    mapped_titles = refs["mapped_titles"]
    unmapped_titles = refs["unmapped_titles"]
    eligible_employers = refs["eligible_employers"]
    hobbies = refs["hobbies"]
    cars = refs["cars"]
    motos = refs["motos"]

    # Precompute cumulative weights once (avoids O(K) accumulation inside hot loops)
    from itertools import accumulate
    eth_cum = list(accumulate(eth_weights))
    op_cum = list(accumulate(op_weights))
    act_hour_cum = list(accumulate(ACT_HOUR_WEIGHTS))
    hours_24 = list(range(24))

    def next_unique_phone() -> str:
        op = rng.choices(op_choices, cum_weights=op_cum, k=1)[0]
        pref = rng.choice(op_prefixes[op])
        cnt = phone_counters[pref]
        phone_counters[pref] = cnt + 1
        # Bijective permutation over 9,000,000 suffixes (gcd(4391927, 9_000_000) == 1)
        suf = ((cnt * 4391927 + 123457) % 9_000_000) + 1_000_000
        return f"{pref}{suf:07d}"

    # Vehicle allocation per owner
    base_v_per_owner, rem_v_owners = divmod(target_vehicle, plan["v_persons"])
    car_mod = 10  # 10% cars, 90% motorcycles

    # Compact bounded reservoir of real generated vehicles for Camera AI
    cam_vehicle_pool: list[tuple[str, str, str, int]] = []  # (plate, plate_color, vehicle_type, reg_ordinal)
    pool_stride = max(1, target_vehicle // max(1, camera_vehicle_pool_cap))

    bhxh_person_seq = 0
    tel_person_seq = 0
    sub_seq = 0
    veh_owner_seq = 0
    veh_seq = 0

    t_p1 = time.perf_counter()
    for p_idx in range(total_persons):
        perm = permute_bijective(p_idx, total_persons, p_mult, p_off)
        if perm < b0:
            has_b, has_t, has_v = True, True, True
        elif perm < b1:
            has_b, has_t, has_v = True, True, False
        elif perm < b2:
            has_b, has_t, has_v = True, False, True
        elif perm < b3:
            has_b, has_t, has_v = False, True, True
        elif perm < b4:
            has_b, has_t, has_v = True, False, False
        elif perm < b5:
            has_b, has_t, has_v = False, True, False
        elif perm < b6:
            has_b, has_t, has_v = False, False, True
        else:
            continue  # "none" region — contributes zero source rows, skip work immediately!

        # 1. Generate Person identity in O(1) RAM
        gender = "Nam" if (rng.getrandbits(1) == 0) else "Nữ"
        surname = rng.choice(SURNAMES)
        given_mid = rng.choice(boy_names if gender == "Nam" else girl_names)
        full_name = f"{surname} {given_mid}"

        dob = dob_start + timedelta(days=rng.randint(0, dob_days))
        dob_iso = dob.isoformat()
        yy = f"{dob.year % 100:02d}"
        century = ("0" if gender == "Nam" else "1") if dob.year < 2000 else ("2" if gender == "Nam" else "3")

        ward = rng.choice(wards)
        res_commune = ward["residence_commune"]
        res_prov = ward["residence_province"]
        res_commune_new = ward["residence_commune_new"]
        res_prov_new = ward["residence_province_new"]

        streets = ward["streets"]
        if streets:
            st = rng.choice(streets)
            st_name = st["street_name"].strip()
            hnum = str(st["house_number"]).strip() if st.get("house_number") else str(rng.randint(1, 299))
            formatted_st = st_name if st_name.lower().startswith(STREET_PREFIXES) else f"Đường {st_name}"
            res_detail = f"Số {hnum}, {formatted_st}"
        else:
            res_detail = f"Tổ dân phố {rng.randint(1, 30)}" if ward["ward_type"] == "phuong" else f"Thôn {rng.randint(1, 30)}"

        old_c = rng.choice(ward["old_cands"])
        res_commune_old = old_c["ward_name"]
        res_district_old = old_c["district_name"]
        res_prov_old = old_c["province_name"]
        res_addr_old = f"{res_detail}, {res_commune_old}, {res_district_old}, {res_prov_old}"
        res_addr_new = f"{res_detail}, {res_commune_new}, {res_prov_new}"

        # Bijective unique 12-digit CCCD
        prov3 = ward["cccd_prov3"]
        ckey = (prov3, century, yy)
        cc_cnt = cccd_counters[ckey]
        cccd_counters[ckey] = cc_cnt + 1
        rand6 = (cc_cnt * 613567 + 123457) % 1_000_000
        cccd = f"{prov3}{century}{yy}{rand6:06d}"

        ethnicity = rng.choices(eth_names, cum_weights=eth_cum, k=1)[0]
        primary_phone = next_unique_phone()
        parts = full_name.split()
        email = f"{_remove_diacritics_ascii(parts[-1])}.{_remove_diacritics_ascii(parts[0])}{yy}_{p_idx + 1}@gmail.com"
        occupation = rng.choice(mapped_titles) if has_b else rng.choice(unmapped_titles)

        doc_issue = cccd_start + timedelta(days=rng.randint(0, cccd_days))
        doc_issue_iso = doc_issue.isoformat()
        doc_issue_place = "Bộ Công an" if doc_issue >= date(2024, 7, 1) else "Cục Cảnh sát QLHC về TTXH"
        doc_expiry_iso = calculate_cccd_expiry(dob, doc_issue)

        # 2. Stream BHXH rows (exact count)
        if has_b:
            b_rank = permute_bijective(bhxh_person_seq, plan["b_persons"], b_mult, 17)
            two_periods = b_rank < plan["bhxh_two_period"]
            # Bijective unique 10-digit insurance_number (prov2 + 8 digits)
            prov2 = cccd[1:3]
            ins_8 = (bhxh_person_seq * 63641361 + 1442695) % 100_000_000
            ins_num = f"{prov2}{ins_8:08d}"
            bhxh_person_seq += 1

            fac_code, fac_name = rng.choice(ward["hospitals"])
            agency_name = f"Cơ quan BHXH {res_prov}"

            try:
                work_start = date(dob.year + 18, dob.month, dob.day)
            except ValueError:
                work_start = date(dob.year + 18, 2, 28)
            earliest = max(date(2010, 1, 1), work_start)

            if two_periods and (as_of - earliest).days >= 730:
                s1 = earliest + timedelta(days=rng.randint(0, (as_of - timedelta(days=730) - earliest).days))
                e1 = s1 + timedelta(days=rng.randint(180, max(180, (as_of - timedelta(days=365) - s1).days)))
                s2 = e1 + timedelta(days=rng.randint(30, max(30, (as_of - timedelta(days=30) - e1).days)))
                starts = [s1, s2]
            elif two_periods:
                s1 = earliest
                s2 = min(as_of, earliest + timedelta(days=60))
                starts = [s1, s2]
            else:
                max_s = max(earliest, date(2026, 6, 1))
                starts = [earliest + timedelta(days=rng.randint(0, max(0, (max_s - earliest).days)))]

            elig_emps = eligible_employers[occupation]
            prev_emp = None
            for st_date in starts:
                emp = rng.choice(elig_emps)
                if emp == prev_emp and len(elig_emps) > 1:
                    emp = elig_emps[(elig_emps.index(emp) + 1) % len(elig_emps)]
                prev_emp = emp
                emp_name, emp_tax = emp

                if st_date >= date(2021, 4, 1):
                    bhyt = ins_num
                else:
                    eu = emp_name.upper()
                    if "QUÂN SỰ" in eu or "BỘ QUỐC PHÒNG" in eu:
                        bhyt = f"QN597{ins_num}"
                    elif "CÔNG AN" in eu:
                        bhyt = f"CA598{ins_num}"
                    else:
                        bhyt = f"DN4{prov2}{ins_num}"

                salary = f"{rng.randint(50, 300) * 100_000}.00"
                w_bhxh.write_row(
                    [
                        st_date.isoformat(),
                        fac_code,
                        fac_name,
                        agency_name,
                        full_name,
                        dob_iso,
                        gender,
                        ins_num,
                        bhyt,
                        ethnicity,
                        res_commune,
                        res_prov,
                        res_commune_old,
                        res_district_old,
                        res_prov_old,
                        res_commune_new,
                        res_prov_new,
                        res_addr_old,
                        res_addr_new,
                        cccd,
                        "CCCD",
                        "Việt Nam",
                        salary,
                        occupation,
                        emp_name,
                        emp_tax,
                    ]
                )

        # 3. Stream Telecom rows (exact count)
        if has_t:
            t_rank = permute_bijective(tel_person_seq, plan["t_persons"], t_mult, 29)
            tel_person_seq += 1
            customer_id = f"C{tel_person_seq:08d}"
            interests = rng.choice(hobbies)
            if t_rank < plan["t_three"]:
                n_sims = 3
            elif t_rank < plan["t_three"] + plan["t_two"]:
                n_sims = 2
            else:
                n_sims = 1

            for s_idx in range(n_sims):
                sub_seq += 1
                msisdn = primary_phone if s_idx == 0 else next_unique_phone()
                op_name = prefix_to_op[msisdn[:3]]
                sub_id = f"SUB{sub_seq:08d}"
                contract_id = f"CONTRACT{sub_seq:08d}"
                sim_serial = f"898401{sub_seq:013d}"
                imsi = f"45204{sub_seq:010d}"
                if rng.getrandbits(1) == 0:
                    plan_type = "Trả trước"
                    plan_code = rng.choice(("PRE_BASIC", "PRE_DATA", "PRE_COMBO"))
                else:
                    plan_type = "Trả sau"
                    plan_code = rng.choice(("POST_BASIC", "POST_DATA", "POST_COMBO"))
                act_d = tel_start + timedelta(days=rng.randint(0, tel_days))
                act_h = rng.choices(hours_24, cum_weights=act_hour_cum, k=1)[0]
                act_str = f"{act_d.day:02d}-{act_d.month:02d}-{act_d.year:04d} {act_h:02d}:{rng.randint(0,59):02d}:{rng.randint(0,59):02d}"

                w_tel.write_row(
                    [
                        msisdn,
                        op_name,
                        cccd,
                        doc_issue_iso,
                        doc_issue_place,
                        doc_expiry_iso,
                        res_addr_new,
                        customer_id,
                        full_name,
                        dob_iso,
                        gender,
                        "Việt Nam",
                        contract_id,
                        sub_id,
                        email,
                        sim_serial,
                        imsi,
                        plan_code,
                        act_str,
                        plan_type,
                        interests,
                        occupation,
                        res_addr_new,
                        res_commune,
                        res_prov,
                        res_commune_old,
                        res_district_old,
                        res_prov_old,
                        res_commune_new,
                        res_prov_new,
                        res_addr_old,
                        res_addr_new,
                    ]
                )

        # 4. Stream Vehicle rows (exact count)
        if has_v:
            v_rank = permute_bijective(veh_owner_seq, plan["v_persons"], v_mult, 41)
            veh_owner_seq += 1
            n_vehs = base_v_per_owner + (1 if v_rank < rem_v_owners else 0)
            p_codes = ward["plate_codes"]
            fee_place = f"Điểm thu lệ phí trước bạ - {res_prov}"

            for _ in range(n_vehs):
                veh_seq += 1
                is_car = (veh_seq % car_mod) == 0
                v_type = "Ô tô" if is_car else "Xe máy"
                tpl = rng.choice(cars if is_car else motos)
                vin_pref = re.sub(r"[^A-Z0-9]", "", tpl["vin_number"].upper())[:5].ljust(5, "X")
                vin_token = f"{vin_pref}I{veh_seq:011d}"
                eng_pref = tpl["engine_number"].rsplit("-", 1)[0]
                engine_token = f"{eng_pref}-{veh_seq:08d}"

                p_code = rng.choice(p_codes)
                if is_car:
                    p_series = rng.choice(PLATE_LETTERS)
                    plate_color = "Vàng" if (veh_seq % 100) < 17 else "Trắng"
                else:
                    p_series = rng.choice(PLATE_LETTERS) + rng.choice(PLATE_LETTERS)
                    plate_color = "Trắng"

                # Bijective globally unique plate number (A-Z0-9, no punctuation)
                pkey = (p_code, p_series)
                pc = plate_counters[pkey]
                plate_counters[pkey] = pc + 1
                pnum5 = ((pc * 61807 + 13579) % 99_999) + 1
                plate_number = f"{p_code}{p_series}{pnum5:05d}"

                reg_d = reg_start + timedelta(days=rng.randint(0, reg_days))
                upd_d = reg_d + timedelta(days=rng.randint(0, max(0, (as_of - reg_d).days)))
                upd_str = f"{upd_d.day:02d}-{upd_d.month:02d}-{upd_d.year:04d} 07:00:00"
                if upd_d > reg_d:
                    cre_str = f"{reg_d.day:02d}-{reg_d.month:02d}-{reg_d.year:04d} {rng.randint(8,16):02d}:{rng.randint(0,59):02d}:{rng.randint(0,59):02d}"
                else:
                    cre_str = upd_str

                w_veh.write_row(
                    [
                        plate_number,
                        plate_color,
                        tpl["paint_color"],
                        cccd,
                        doc_issue_iso,
                        doc_issue_place,
                        full_name,
                        dob_iso,
                        gender,
                        reg_d.isoformat(),
                        fee_place,
                        res_addr_new,
                        res_commune_old,
                        res_district_old,
                        res_prov_old,
                        res_commune_new,
                        res_prov_new,
                        res_addr_old,
                        res_addr_new,
                        cre_str,
                        upd_str,
                        primary_phone,
                        email,
                        v_type,
                        int(tpl["manufacture_year"]),
                        tpl["model_name"],
                        vin_token,
                        engine_token,
                    ]
                )

                if (veh_seq - 1) % pool_stride == 0 and len(cam_vehicle_pool) < camera_vehicle_pool_cap:
                    cam_vehicle_pool.append((plate_number, plate_color, v_type, reg_d.toordinal()))

        if progress_every and (p_idx + 1) % progress_every == 0:
            elapsed = time.perf_counter() - t_p1
            print(
                f"[Phase1 persons {p_idx + 1:,}/{total_persons:,}] "
                f"bhxh={w_bhxh.row_count:,} tel={w_tel.row_count:,} veh={w_veh.row_count:,} "
                f"elapsed={elapsed:.1f}s",
                flush=True,
            )

    t_p1_dur = time.perf_counter() - t_p1

    # 5. Stream Camera observations chronologically using bounded vehicle pool
    t_p2 = time.perf_counter()
    cam_rng = random.Random(seed + 11)
    corridors = refs["corridors"]
    start_obs = datetime(2026, 10, 20, 6, 0, 0, tzinfo=LOCAL_TZ)
    end_obs = datetime(2026, 10, 26, 22, 0, 0, tzinfo=LOCAL_TZ)
    window_sec = int((end_obs - timedelta(hours=2) - start_obs).total_seconds())
    n_pool = len(cam_vehicle_pool)

    # Generate chronological chunks so timestamps are non-decreasing without sorting 10M objects in RAM
    cam_chunk_size = 50_000
    obs_written = 0
    num_chunks = max(1, math.ceil(target_camera / cam_chunk_size))
    sec_per_chunk = window_sec / num_chunks

    for c_idx in range(num_chunks):
        chunk_target = min(cam_chunk_size, target_camera - obs_written)
        if chunk_target <= 0:
            break
        c_start_s = int(c_idx * sec_per_chunk)
        c_end_s = max(c_start_s, int((c_idx + 1) * sec_per_chunk) - 1)
        chunk_events: list[tuple[datetime, dict[str, Any], tuple[str, str, str, int], float, float, int]] = []

        while len(chunk_events) < chunk_target:
            rem = chunk_target - len(chunk_events)
            grp = cam_rng.choice(corridors)
            limit = min(4, len(grp), rem)
            n_cams = cam_rng.randint(2, limit) if (limit >= 2 and cam_rng.random() < 0.65) else 1
            ix = cam_rng.randint(0, len(grp) - n_cams)
            path = grp[ix : ix + n_cams]
            speed = round(cam_rng.uniform(25.0, 55.0), 1)
            t0_obs = start_obs + timedelta(seconds=cam_rng.randint(c_start_s, c_end_s))
            veh = cam_vehicle_pool[cam_rng.randint(0, n_pool - 1)]
            # Ensure plate registration date <= observed_at
            if veh[3] > t0_obs.date().toordinal():
                t0_obs = datetime.combine(date.fromordinal(veh[3]), datetime.min.time(), tzinfo=LOCAL_TZ) + timedelta(hours=8)
            first_pos = path[0]["route_position_m"]
            for cam in path:
                dt_obs = t0_obs + timedelta(seconds=round((cam["route_position_m"] - first_pos) / (speed * 1000 / 3600)))
                chunk_events.append(
                    (
                        dt_obs,
                        cam,
                        veh,
                        speed,
                        round(cam_rng.uniform(0.92, 0.99), 3),
                        cam_rng.randint(1, cam["lane_count"]),
                    )
                )

        chunk_events.sort(key=lambda e: e[0])
        for dt_obs, cam, veh, speed, conf, lane in chunk_events:
            obs_written += 1
            obs_id = f"OBS{obs_written:08d}"
            ts_str = dt_obs.strftime("%d-%m-%Y %H:%M:%S")
            dt_upd = dt_obs + timedelta(seconds=cam_rng.randint(0, 180))
            ts_upd = dt_upd.strftime("%d-%m-%Y %H:%M:%S")
            img_base = f"synthetic://camera-ai/{dt_obs.strftime('%Y/%m/%d')}/{cam['camera_id']}/{obs_id}"
            w_cam.write_row(
                [
                    obs_id,
                    cam["camera_id"],
                    cam["location_code"],
                    cam["camera_name"],
                    cam["road_name"],
                    cam["province_name"],
                    cam["latitude"],
                    cam["longitude"],
                    ts_str,
                    veh[0],
                    veh[1],
                    veh[2],
                    conf,
                    speed,
                    lane,
                    f"{img_base}/frame.jpg",
                    cam["observation_direction"],
                    cam["camera_location_address"],
                    cam["camera_managing_agency"],
                    ts_upd,
                    f"{img_base}/plate_crop.jpg",
                ]
            )

        if progress_every and (obs_written % progress_every == 0 or obs_written == target_camera):
            print(
                f"[Phase2 camera {obs_written:,}/{target_camera:,}] elapsed={time.perf_counter() - t_p2:.1f}s",
                flush=True,
            )

    t_p2_dur = time.perf_counter() - t_p2

    # Finalize atomic streams & SHA-256 digests
    files_meta = {
        "bhxh": w_bhxh.close(),
        "telecom": w_tel.close(),
        "vehicle": w_veh.close(),
        "camera": w_cam.close(),
    }

    assert files_meta["bhxh"]["row_count"] == target_bhxh
    assert files_meta["telecom"]["row_count"] == target_telecom
    assert files_meta["vehicle"]["row_count"] == target_vehicle
    assert files_meta["camera"]["row_count"] == target_camera

    peak_ram_mib: float | None = None
    if trace_memory:
        _, peak_ram_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_ram_mib = round(peak_ram_bytes / (1024 * 1024), 2)
    total_dur = time.perf_counter() - t_total_start

    manifest = {
        "schema_version": "2.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "compressed": use_gzip,
        "compresslevel": compresslevel if use_gzip else None,
        "target_rows": {
            "bhxh": target_bhxh,
            "telecom": target_telecom,
            "vehicle": target_vehicle,
            "camera": target_camera,
            "total": target_bhxh + target_telecom + target_vehicle + target_camera,
        },
        "population_plan": plan,
        "performance": {
            "phase1_persons_bhxh_telecom_vehicle_sec": round(t_p1_dur, 3),
            "phase2_camera_sec": round(t_p2_dur, 3),
            "total_duration_sec": round(total_dur, 3),
            "peak_traced_ram_mib": peak_ram_mib,
        },
        "datasets": files_meta,
    }
    manifest_path = output_dir / "dataset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def validate_generated_output(manifest: dict[str, Any], *, exact_uniqueness_limit: int = 200_000) -> dict[str, Any]:
    """Validate generated CSV/CSV.GZ headers, zero GT leakage, row counts, and key uniqueness."""
    expected_cols = {
        "bhxh": BHXH_COLUMNS,
        "telecom": TELECOM_COLUMNS,
        "vehicle": VEHICLE_COLUMNS,
        "camera": CAMERA_COLUMNS,
    }
    results: dict[str, Any] = {}
    for name, meta in manifest["datasets"].items():
        path = Path(meta["path"])
        opener = gzip.open if meta["compressed"] else open
        with opener(path, "rt", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            hdr = next(reader)
            assert hdr == expected_cols[name], f"{name}: header mismatch"
            assert not (FORBIDDEN_GT_COLUMNS & set(hdr)), f"{name}: GT leakage detected"

            count = 0
            check_uniq = meta["row_count"] <= exact_uniqueness_limit
            seen: set[Any] = set()
            for row in reader:
                count += 1
                if check_uniq:
                    if name == "bhxh":
                        key = (row[7], row[0], row[25])  # (insurance_number, insurance_start_date, employer_tax_token)
                    elif name == "telecom":
                        key = row[0]  # msisdn
                    elif name == "vehicle":
                        key = row[0]  # plate_number
                    else:
                        key = row[0]  # observation_id
                    assert key not in seen, f"{name}: duplicate primary key {key!r}"
                    seen.add(key)

        assert count == meta["row_count"], f"{name}: row count mismatch {count} != {meta['row_count']}"
        results[name] = {
            "row_count": count,
            "columns_verified": len(hdr),
            "gt_leakage": False,
            "exact_key_uniqueness_checked": check_uniq,
            "unique_keys": len(seen) if check_uniq else None,
            "sha256": meta["sha256"],
        }
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Memory-bounded streaming Synthetic Dataset Generator V2")
    parser.add_argument("--ref-dir", default="generator/data/reference", help="Reference data directory")
    parser.add_argument("--output-dir", required=True, help="Output directory for generated dataset & manifest")
    parser.add_argument("--target-rows", type=int, default=None, help="Uniform target rows for all 4 datasets")
    parser.add_argument("--bhxh-rows", type=int, default=None)
    parser.add_argument("--telecom-rows", type=int, default=None)
    parser.add_argument("--vehicle-rows", type=int, default=None)
    parser.add_argument("--camera-rows", type=int, default=None)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--format", choices=["gz", "csv"], default="gz")
    parser.add_argument("--compresslevel", type=int, default=3)
    parser.add_argument("--validate", action="store_true", help="Run post-generation verification pass")
    parser.add_argument("--trace-mem", action="store_true", help="Enable Python tracemalloc (slower; for profiling)")
    parser.add_argument("--progress-every", type=int, default=100_000)
    args = parser.parse_args()

    default_n = args.target_rows if args.target_rows is not None else 10_000
    t_bhxh = args.bhxh_rows if args.bhxh_rows is not None else default_n
    t_tel = args.telecom_rows if args.telecom_rows is not None else default_n
    t_veh = args.vehicle_rows if args.vehicle_rows is not None else default_n
    t_cam = args.camera_rows if args.camera_rows is not None else default_n

    manifest = generate_datasets(
        ref_dir=Path(args.ref_dir),
        output_dir=Path(args.output_dir),
        target_bhxh=t_bhxh,
        target_telecom=t_tel,
        target_vehicle=t_veh,
        target_camera=t_cam,
        seed=args.seed,
        use_gzip=(args.format == "gz"),
        compresslevel=args.compresslevel,
        progress_every=args.progress_every,
        trace_memory=args.trace_mem,
    )
    if args.validate:
        manifest["validation"] = validate_generated_output(manifest)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
