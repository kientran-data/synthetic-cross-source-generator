"""Generic config-driven parameter parsing, safe SQL generation, pagination, and serialization."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from psycopg import sql
from starlette.datastructures import QueryParams

from app.config_loader import InputParamConfig, OrderByConfig, SourceConfig
from app.database import QueryDatabase
from app.introspection import TableMetadata

STRICT_POS_INT_RE = re.compile(r"^[0-9]+$")
STRICT_SIGNED_INT_RE = re.compile(r"^-?[0-9]+$")
STRICT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STRICT_ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|[+-]\d{2}:\d{2})$"
)
OPERATOR_SQL = {
    "eq": "=",
    "gte": ">=",
    "lte": "<=",
    "gt": ">",
    "lt": "<",
}
CURSOR_MAX_LENGTH = 2048


def _api_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


@dataclass(frozen=True)
class ResolvedFilter:
    param: InputParamConfig
    effective_operator: str
    value: Any
    comparison_value: Any
    is_exclusive_upper: bool = False
    raw_value: str = ""


@dataclass(frozen=True)
class ParsedQuery:
    filters: tuple[ResolvedFilter, ...]
    page: int | None
    page_size: int
    cursor_values: tuple[Any, ...] | None
    scope_hash: str


def _parse_strict_int(raw: str, name: str, *, signed: bool = True) -> int:
    pattern = STRICT_SIGNED_INT_RE if signed else STRICT_POS_INT_RE
    if not pattern.fullmatch(raw):
        raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{name}' must be a valid integer")
    return int(raw)


def _parse_single_value(param: InputParamConfig, raw: str) -> tuple[str, Any, Any, bool]:
    """Return (effective_operator, sql_value, range_comparison_value, is_exclusive_upper)."""
    if not raw or not raw.strip():
        raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must not be empty")

    ptype = param.param_type
    if ptype == "string":
        val = raw.strip()
        if not val or len(val) > param.max_length:
            raise _api_error(
                422,
                "VALIDATION_ERROR",
                f"Parameter '{param.name}' length must be between 1 and {param.max_length}",
            )
        return param.operator, val, val, False

    if ptype == "integer":
        val = _parse_strict_int(raw, param.name, signed=True)
        if param.min_value is not None and val < param.min_value:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' is below minimum value")
        if param.max_value is not None and val > param.max_value:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' exceeds maximum value")
        return param.operator, val, val, False

    if ptype == "decimal":
        try:
            val = Decimal(raw)
        except InvalidOperation:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must be a valid decimal") from None
        if not val.is_finite():
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must be a finite decimal")
        if param.min_value is not None and val < Decimal(str(param.min_value)):
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' is below minimum value")
        if param.max_value is not None and val > Decimal(str(param.max_value)):
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' exceeds maximum value")
        return param.operator, val, val, False

    if ptype == "boolean":
        low = raw.strip().lower()
        if low == "true":
            return param.operator, True, True, False
        if low == "false":
            return param.operator, False, False, False
        raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must be 'true' or 'false'")

    if ptype == "date":
        if not STRICT_DATE_RE.fullmatch(raw):
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must match YYYY-MM-DD")
        try:
            dval = date.fromisoformat(raw)
        except ValueError:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' is not a valid calendar date") from None
        return param.operator, dval, dval, False

    if ptype == "timestamp":
        if param.accept_date_only and STRICT_DATE_RE.fullmatch(raw):
            try:
                dval = date.fromisoformat(raw)
            except ValueError:
                raise _api_error(
                    422, "VALIDATION_ERROR", f"Parameter '{param.name}' is not a valid calendar date"
                ) from None
            try:
                tz = ZoneInfo(param.date_only_timezone)
            except ZoneInfoNotFoundError:
                tz = timezone.utc
            if param.date_only_upper_exclusive and param.operator == "lte":
                local_dt = datetime.combine(dval + timedelta(days=1), time.min, tzinfo=tz)
                utc_dt = local_dt.astimezone(timezone.utc)
                return "lt", utc_dt, utc_dt, True
            local_dt = datetime.combine(dval, time.min, tzinfo=tz)
            utc_dt = local_dt.astimezone(timezone.utc)
            return param.operator, utc_dt, utc_dt, False

        if not STRICT_ISO_TS_RE.fullmatch(raw):
            hint = "ISO-8601 timestamp with timezone or YYYY-MM-DD" if param.accept_date_only else "ISO-8601 timestamp with timezone"
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must be a valid {hint}")
        normalized = raw[:-1] + "+00:00" if raw[-1] in ("Z", "z") else raw
        try:
            dt = datetime.fromisoformat(normalized)
        except ValueError:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' is not a valid timestamp") from None
        if dt.tzinfo is None:
            raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' must include a timezone offset")
        utc_dt = dt.astimezone(timezone.utc)
        return param.operator, utc_dt, utc_dt, False

    raise _api_error(500, "INTERNAL_ERROR", f"Unsupported parameter type for '{param.name}'")


def _compute_scope_hash(source_name: str, filters: tuple[ResolvedFilter, ...]) -> str:
    payload = [
        {
            "name": f.param.name,
            "op": f.effective_operator,
            "raw": f.raw_value,
        }
        for f in sorted(filters, key=lambda x: x.param.name)
    ]
    canonical = json.dumps({"source": source_name, "filters": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _encode_cursor(scope_hash: str, values: list[Any]) -> str:
    serialized = [serialize_value(v) for v in values]
    blob = json.dumps({"v": 1, "s": scope_hash, "k": serialized}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(blob).decode("ascii").rstrip("=")


def _decode_cursor(
    token: str,
    expected_scope_hash: str,
    order_by: tuple[OrderByConfig, ...],
    table_meta: TableMetadata,
) -> tuple[Any, ...]:
    if not token or len(token) > CURSOR_MAX_LENGTH:
        raise _api_error(422, "VALIDATION_ERROR", "Invalid cursor parameter")
    padding = "=" * (-len(token) % 4)
    try:
        raw = base64.urlsafe_b64decode((token + padding).encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        raise _api_error(422, "VALIDATION_ERROR", "Malformed cursor parameter") from None

    if not isinstance(obj, dict) or obj.get("v") != 1:
        raise _api_error(422, "VALIDATION_ERROR", "Unsupported cursor version")
    if obj.get("s") != expected_scope_hash:
        raise _api_error(422, "VALIDATION_ERROR", "Cursor does not match current query filters")
    keys = obj.get("k")
    if not isinstance(keys, list) or len(keys) != len(order_by):
        raise _api_error(422, "VALIDATION_ERROR", "Cursor key cardinality mismatch")

    typed_values: list[Any] = []
    for raw_val, ob in zip(keys, order_by):
        if raw_val is None:
            raise _api_error(422, "VALIDATION_ERROR", "Cursor cannot contain null key values")
        pg_type = table_meta.columns[ob.column].pg_type
        typed_values.append(_coerce_cursor_value(raw_val, pg_type))
    return tuple(typed_values)


def _coerce_cursor_value(val: Any, pg_type: str) -> Any:
    try:
        if pg_type in {"int2", "int4", "int8"}:
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError("not int")
            return val
        if pg_type == "date":
            return date.fromisoformat(str(val))
        if pg_type in {"timestamp", "timestamptz"}:
            s = str(val)
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            return datetime.fromisoformat(s)
        if pg_type == "numeric":
            return Decimal(str(val))
        if pg_type in {"float4", "float8"}:
            f = float(val)
            if not math.isfinite(f):
                raise ValueError("non-finite")
            return f
        if pg_type == "bool":
            if not isinstance(val, bool):
                raise ValueError("not bool")
            return val
        return str(val)
    except Exception:
        raise _api_error(422, "VALIDATION_ERROR", "Cursor value type mismatch") from None


def parse_query_params(
    query_params: QueryParams,
    source_config: SourceConfig,
    table_meta: TableMetadata,
) -> ParsedQuery:
    """Validate all query parameters strictly against config.json."""
    items = list(query_params.multi_items())
    seen_keys: dict[str, str] = {}
    for key, val in items:
        if key in seen_keys:
            if source_config.validation.reject_duplicate_parameters:
                raise _api_error(422, "VALIDATION_ERROR", f"Duplicate query parameter: '{key}'")
        seen_keys[key] = val

    param_map = {p.name: p for p in source_config.input_parameters}
    allowed_keys = set(param_map.keys())
    if source_config.pagination.enabled:
        allowed_keys.update({"page", "page_size"})
        if source_config.pagination.supports_cursor:
            allowed_keys.add("cursor")

    if source_config.validation.reject_unknown_parameters:
        unknown = sorted(set(seen_keys.keys()) - allowed_keys)
        if unknown:
            raise _api_error(422, "VALIDATION_ERROR", f"Unsupported query parameter(s): {', '.join(unknown)}")

    # Parse pagination
    page_size = source_config.pagination.default_page_size
    page: int | None = 1
    raw_cursor: str | None = None

    if source_config.pagination.enabled:
        if "page_size" in seen_keys:
            ps = _parse_strict_int(seen_keys["page_size"], "page_size", signed=False)
            if ps < 1 or ps > source_config.pagination.max_page_size:
                raise _api_error(
                    422,
                    "VALIDATION_ERROR",
                    f"Parameter 'page_size' must be between 1 and {source_config.pagination.max_page_size}",
                )
            page_size = ps

        has_page = "page" in seen_keys
        has_cursor = "cursor" in seen_keys
        if has_page and has_cursor:
            raise _api_error(422, "VALIDATION_ERROR", "Parameters 'page' and 'cursor' are mutually exclusive")

        if has_page:
            p = _parse_strict_int(seen_keys["page"], "page", signed=False)
            if p < 1:
                raise _api_error(422, "VALIDATION_ERROR", "Parameter 'page' must be >= 1")
            page = p
        elif has_cursor:
            page = None
            raw_cursor = seen_keys["cursor"]

    # Parse business filters
    resolved_filters: list[ResolvedFilter] = []
    resolved_by_name: dict[str, ResolvedFilter] = {}

    for param in source_config.input_parameters:
        if param.name in seen_keys:
            raw_val = seen_keys[param.name]
        elif param.default is not None:
            raw_val = str(param.default)
        else:
            if param.required:
                raise _api_error(422, "VALIDATION_ERROR", f"Missing required parameter: '{param.name}'")
            continue

        if param.operator == "in":
            parts = [part.strip() for part in raw_val.split(",")]
            if not parts or any(not p for p in parts):
                raise _api_error(422, "VALIDATION_ERROR", f"Parameter '{param.name}' contains empty list items")
            if len(parts) > param.max_in_items:
                raise _api_error(
                    422,
                    "VALIDATION_ERROR",
                    f"Parameter '{param.name}' accepts at most {param.max_in_items} items",
                )
            parsed_items = [_parse_single_value(param, part)[1] for part in parts]
            rf = ResolvedFilter(
                param=param,
                effective_operator="in",
                value=parsed_items,
                comparison_value=parsed_items,
                raw_value=raw_val,
            )
        else:
            eff_op, sql_val, cmp_val, is_excl = _parse_single_value(param, raw_val)
            rf = ResolvedFilter(
                param=param,
                effective_operator=eff_op,
                value=sql_val,
                comparison_value=cmp_val,
                is_exclusive_upper=is_excl,
                raw_value=raw_val,
            )
        resolved_filters.append(rf)
        resolved_by_name[param.name] = rf

    # Validate range pairs (e.g. from_date <= to_date, observed_at_from <= observed_at_to)
    for rf in resolved_filters:
        start_name = rf.param.range_start_param
        if start_name and start_name in resolved_by_name:
            start_rf = resolved_by_name[start_name]
            if rf.is_exclusive_upper:
                if start_rf.comparison_value >= rf.comparison_value:
                    raise _api_error(
                        422,
                        "INVALID_DATE_RANGE",
                        f"Parameter '{start_name}' must not be after '{rf.param.name}'",
                    )
            else:
                if start_rf.comparison_value > rf.comparison_value:
                    raise _api_error(
                        422,
                        "INVALID_DATE_RANGE",
                        f"Parameter '{start_name}' must not be greater than '{rf.param.name}'",
                    )

    if source_config.validation.require_at_least_one_filter and not resolved_filters:
        raise _api_error(400, "FILTER_REQUIRED", "At least one filter parameter must be provided")

    filters_tuple = tuple(resolved_filters)
    scope_hash = _compute_scope_hash(source_config.source_name, filters_tuple)
    cursor_values: tuple[Any, ...] | None = None
    if raw_cursor is not None:
        cursor_values = _decode_cursor(raw_cursor, scope_hash, source_config.order_by, table_meta)

    return ParsedQuery(
        filters=filters_tuple,
        page=page,
        page_size=page_size,
        cursor_values=cursor_values,
        scope_hash=scope_hash,
    )


def _build_where_clause(filters: tuple[ResolvedFilter, ...]) -> tuple[sql.Composed, list[Any]]:
    clauses: list[sql.Composed] = []
    params: list[Any] = []
    for rf in filters:
        col_ident = sql.Identifier(rf.param.column)
        if rf.effective_operator == "in":
            clauses.append(sql.SQL("{} = ANY(%s)").format(col_ident))
            params.append(rf.value)
        else:
            op_sql = OPERATOR_SQL[rf.effective_operator]
            clauses.append(sql.SQL("{} " + op_sql + " %s").format(col_ident))
            params.append(rf.value)
    if not clauses:
        return sql.SQL("TRUE"), []
    return sql.SQL(" AND ").join(clauses), params


def _build_cursor_clause(
    order_by: tuple[OrderByConfig, ...],
    cursor_values: tuple[Any, ...],
) -> tuple[sql.Composed, list[Any]]:
    """Build deterministic keyset predicate supporting uniform or mixed ASC/DESC directions."""
    directions = {ob.direction for ob in order_by}
    if len(directions) == 1:
        op = ">" if next(iter(directions)) == "asc" else "<"
        cols = sql.SQL(", ").join(sql.Identifier(ob.column) for ob in order_by)
        placeholders = sql.SQL(", ").join(sql.SQL("%s") for _ in order_by)
        return sql.SQL("({cols}) " + op + " ({vals})").format(cols=cols, vals=placeholders), list(cursor_values)

    # Mixed ASC/DESC lexicographic disjunction
    branches: list[sql.Composed] = []
    params: list[Any] = []
    for idx, ob in enumerate(order_by):
        terms: list[sql.Composed] = []
        for prev_idx in range(idx):
            terms.append(sql.SQL("{} = %s").format(sql.Identifier(order_by[prev_idx].column)))
            params.append(cursor_values[prev_idx])
        op = ">" if ob.direction == "asc" else "<"
        terms.append(sql.SQL("{} " + op + " %s").format(sql.Identifier(ob.column)))
        params.append(cursor_values[idx])
        branches.append(sql.SQL("(") + sql.SQL(" AND ").join(terms) + sql.SQL(")"))
    return sql.SQL("(") + sql.SQL(" OR ").join(branches) + sql.SQL(")"), params


def serialize_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, datetime):
        utc_val = val.astimezone(timezone.utc) if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
        if utc_val.microsecond:
            return utc_val.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return utc_val.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, Decimal):
        return format(val, "f")
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if isinstance(val, UUID):
        return str(val)
    if isinstance(val, (bool, int, str)):
        return val
    return str(val)


def execute_query(
    db: QueryDatabase,
    source_config: SourceConfig,
    parsed: ParsedQuery,
) -> dict[str, Any]:
    """Execute parameterized read-only query in offset or cursor pagination mode."""
    table_ref = sql.SQL("{}.{}").format(
        sql.Identifier(source_config.db_schema),
        sql.Identifier(source_config.db_table),
    )
    where_sql, where_params = _build_where_clause(parsed.filters)

    # Build SELECT projection, ensuring order_by columns are fetched if cursor is enabled
    select_parts: list[sql.Composed] = []
    output_cols_by_col: dict[str, str] = {}
    for field_cfg in source_config.output_fields:
        select_parts.append(
            sql.SQL("{} AS {}").format(sql.Identifier(field_cfg.column), sql.Identifier(field_cfg.alias))
        )
        output_cols_by_col[field_cfg.column] = field_cfg.alias

    cursor_key_aliases: list[str] = []
    hidden_aliases: set[str] = set()
    if source_config.pagination.supports_cursor:
        for idx, ob in enumerate(source_config.order_by):
            if ob.column in output_cols_by_col:
                cursor_key_aliases.append(output_cols_by_col[ob.column])
            else:
                hidden_alias = f"__cursor_k_{idx}"
                select_parts.append(
                    sql.SQL("{} AS {}").format(sql.Identifier(ob.column), sql.Identifier(hidden_alias))
                )
                cursor_key_aliases.append(hidden_alias)
                hidden_aliases.add(hidden_alias)

    order_sql = sql.SQL(", ").join(
        sql.SQL("{} " + ("ASC" if ob.direction == "asc" else "DESC")).format(sql.Identifier(ob.column))
        for ob in source_config.order_by
    )
    select_sql = sql.SQL(", ").join(select_parts)

    # Cursor (keyset) mode — O(log N) on indexed columns, avoids COUNT(*) over 10M rows
    if parsed.cursor_values is not None:
        cursor_sql, cursor_params = _build_cursor_clause(source_config.order_by, parsed.cursor_values)
        combined_where = sql.SQL("({}) AND ({})").format(where_sql, cursor_sql)
        query_stmt = sql.SQL(
            "SELECT {cols} FROM {tbl} WHERE {where} ORDER BY {order} LIMIT %s"
        ).format(cols=select_sql, tbl=table_ref, where=combined_where, order=order_sql)

        with db.read_only_repeatable_read_transaction() as conn, conn.cursor() as cur:
            cur.execute(query_stmt, [*where_params, *cursor_params, parsed.page_size + 1])
            raw_rows = cur.fetchall()

        has_next = len(raw_rows) > parsed.page_size
        page_rows = raw_rows[: parsed.page_size]
        next_cursor: str | None = None
        if has_next and page_rows:
            last_row = page_rows[-1]
            key_vals = [last_row[alias] for alias in cursor_key_aliases]
            if all(v is not None for v in key_vals):
                next_cursor = _encode_cursor(parsed.scope_hash, key_vals)

        serialized = [_serialize_row(row, source_config, hidden_aliases) for row in page_rows]
        return {
            "page": None,
            "page_size": parsed.page_size,
            "count": len(serialized),
            "total_records": None,
            "total_pages": None,
            "has_next": has_next,
            "next_cursor": next_cursor,
            "data": serialized,
        }

    # Classic page/offset mode — consistent COUNT + SELECT inside one REPEATABLE READ transaction
    assert parsed.page is not None
    offset = (parsed.page - 1) * parsed.page_size
    count_stmt = sql.SQL("SELECT COUNT(*) AS total_records FROM {tbl} WHERE {where}").format(
        tbl=table_ref, where=where_sql
    )
    data_stmt = sql.SQL(
        "SELECT {cols} FROM {tbl} WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s"
    ).format(cols=select_sql, tbl=table_ref, where=where_sql, order=order_sql)

    with db.read_only_repeatable_read_transaction() as conn, conn.cursor() as cur:
        cur.execute(count_stmt, where_params)
        count_row = cur.fetchone()
        total_records = int(count_row["total_records"]) if count_row else 0
        if offset >= total_records or total_records == 0:
            raw_rows = []
        else:
            cur.execute(data_stmt, [*where_params, parsed.page_size, offset])
            raw_rows = cur.fetchall()

    total_pages = math.ceil(total_records / parsed.page_size) if total_records > 0 else 0
    has_next = parsed.page < total_pages
    next_cursor = None
    if source_config.pagination.supports_cursor and has_next and raw_rows:
        last_row = raw_rows[-1]
        key_vals = [last_row[alias] for alias in cursor_key_aliases]
        if all(v is not None for v in key_vals):
            next_cursor = _encode_cursor(parsed.scope_hash, key_vals)

    serialized = [_serialize_row(row, source_config, hidden_aliases) for row in raw_rows]
    return {
        "page": parsed.page,
        "page_size": parsed.page_size,
        "count": len(serialized),
        "total_records": total_records,
        "total_pages": total_pages,
        "has_next": has_next,
        "next_cursor": next_cursor,
        "data": serialized,
    }


def _serialize_row(
    row: dict[str, Any],
    source_config: SourceConfig,
    hidden_aliases: set[str],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field_cfg in source_config.output_fields:
        if field_cfg.alias not in hidden_aliases:
            out[field_cfg.alias] = serialize_value(row.get(field_cfg.alias))
    return out
