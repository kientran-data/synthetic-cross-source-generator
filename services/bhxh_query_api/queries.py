"""Parameterized read-only SQL query builders and execution for public.social_insurance."""

from __future__ import annotations

from datetime import date
from typing import Any, Protocol

SOCIAL_INSURANCE_COLUMNS: tuple[str, ...] = (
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
)

SELECT_COLUMNS_SQL = ", ".join(SOCIAL_INSURANCE_COLUMNS)

ORDER_BY_SQL = (
    "ORDER BY insurance_start_date DESC, "
    "insurance_number ASC, "
    "employer_tax_token ASC"
)

MAX_POSTGRES_OFFSET = 9_223_372_036_854_775_807


class TransactionalDatabase(Protocol):
    """Minimal database interface needed to execute read-only BHXH queries."""

    def read_only_repeatable_read_transaction(self) -> Any: ...


def build_bhxh_queries(
    *,
    from_date: date | None,
    to_date: date | None,
    province: str | None,
    page: int,
    page_size: int,
) -> tuple[str, list[Any], str, list[Any]]:
    """Build parameterized COUNT and SELECT queries from static SQL fragments."""
    conditions: list[str] = []
    filter_params: list[Any] = []

    if from_date is not None:
        conditions.append("insurance_start_date >= %s")
        filter_params.append(from_date)

    if to_date is not None:
        conditions.append("insurance_start_date <= %s")
        filter_params.append(to_date)

    if province is not None:
        conditions.append("residence_province = %s")
        filter_params.append(province)

    if not conditions:
        raise ValueError("At least one filter (from_date, to_date, or province) is required")

    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100")

    offset = (page - 1) * page_size
    if offset > MAX_POSTGRES_OFFSET:
        raise ValueError("Pagination offset exceeds PostgreSQL supported range")

    where_sql = " AND ".join(conditions)
    count_sql = f"SELECT COUNT(*) AS total_records FROM public.social_insurance WHERE {where_sql}"
    select_sql = (
        f"SELECT {SELECT_COLUMNS_SQL} "
        f"FROM public.social_insurance "
        f"WHERE {where_sql} "
        f"{ORDER_BY_SQL} "
        "LIMIT %s OFFSET %s"
    )
    select_params = [*filter_params, page_size, offset]
    return count_sql, list(filter_params), select_sql, select_params


def execute_bhxh_query(
    db: TransactionalDatabase,
    *,
    from_date: date | None,
    to_date: date | None,
    province: str | None,
    page: int,
    page_size: int,
) -> tuple[int, list[dict[str, Any]]]:
    """Execute COUNT and SELECT inside a single REPEATABLE READ, READ ONLY transaction."""
    count_sql, count_params, select_sql, select_params = build_bhxh_queries(
        from_date=from_date,
        to_date=to_date,
        province=province,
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
