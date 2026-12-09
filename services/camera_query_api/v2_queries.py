"""Parameterized read-only SQL query builders and execution for Camera Query API v2."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

CAMERA_OBSERVATION_COLUMNS: tuple[str, ...] = (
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
)

SELECT_COLUMNS_SQL = ", ".join(CAMERA_OBSERVATION_COLUMNS)

ORDER_BY_SQL = "ORDER BY observed_at DESC, observation_id ASC"

MAX_POSTGRES_OFFSET = 9_223_372_036_854_775_807


class TransactionalCameraDatabase(Protocol):
    """Minimal database interface required to execute read-only Camera v2 queries."""

    def read_only_repeatable_read_transaction(self) -> Any: ...


def build_camera_v2_queries(
    *,
    camera_id: str | None,
    road_name: str | None,
    observed_at_from: datetime | None,
    observed_at_to: datetime | None,
    observed_at_to_exclusive: bool,
    page: int,
    page_size: int,
) -> tuple[str, list[Any], str, list[Any]]:
    """Build parameterized COUNT and SELECT queries from static trusted SQL fragments."""
    conditions: list[str] = []
    filter_params: list[Any] = []

    if camera_id is not None:
        conditions.append("camera_id = %s")
        filter_params.append(camera_id)

    if road_name is not None:
        conditions.append("road_name = %s")
        filter_params.append(road_name)

    if observed_at_from is not None:
        conditions.append("observed_at >= %s")
        filter_params.append(observed_at_from)

    if observed_at_to is not None:
        upper_fragment = "observed_at < %s" if observed_at_to_exclusive else "observed_at <= %s"
        conditions.append(upper_fragment)
        filter_params.append(observed_at_to)

    if not conditions:
        raise ValueError("At least one business filter is required")
    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100")

    offset = (page - 1) * page_size
    if offset > MAX_POSTGRES_OFFSET:
        raise ValueError("Pagination offset exceeds PostgreSQL supported range")

    where_sql = " AND ".join(conditions)
    count_sql = f"SELECT COUNT(*) AS total_records FROM public.camera_observations WHERE {where_sql}"
    select_sql = (
        f"SELECT {SELECT_COLUMNS_SQL} "
        f"FROM public.camera_observations "
        f"WHERE {where_sql} "
        f"{ORDER_BY_SQL} "
        "LIMIT %s OFFSET %s"
    )
    select_params = [*filter_params, page_size, offset]
    return count_sql, list(filter_params), select_sql, select_params


def execute_camera_v2_query(
    db: TransactionalCameraDatabase,
    *,
    camera_id: str | None,
    road_name: str | None,
    observed_at_from: datetime | None,
    observed_at_to: datetime | None,
    observed_at_to_exclusive: bool,
    page: int,
    page_size: int,
) -> tuple[int, list[dict[str, Any]]]:
    """Execute COUNT and SELECT in one REPEATABLE READ, READ ONLY transaction, skipping SELECT when offset >= total."""
    count_sql, count_params, select_sql, select_params = build_camera_v2_queries(
        camera_id=camera_id,
        road_name=road_name,
        observed_at_from=observed_at_from,
        observed_at_to=observed_at_to,
        observed_at_to_exclusive=observed_at_to_exclusive,
        page=page,
        page_size=page_size,
    )
    offset = (page - 1) * page_size

    with db.read_only_repeatable_read_transaction() as conn, conn.cursor() as cur:
        cur.execute(count_sql, count_params)
        count_row = cur.fetchone()
        total_records = int(count_row["total_records"]) if count_row else 0

        if offset >= total_records:
            return total_records, []

        cur.execute(select_sql, select_params)
        rows = [dict(row) for row in cur.fetchall()]

    return total_records, rows
