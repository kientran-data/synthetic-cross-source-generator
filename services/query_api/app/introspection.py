"""PostgreSQL pg_catalog schema introspection and fail-closed config validation."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from psycopg import sql

from app.config_loader import SourceConfig
from app.database import QueryDatabase

LOGGER = logging.getLogger("query_api.introspection")

COMPATIBLE_PG_TYPES: dict[str, frozenset[str]] = {
    "string": frozenset({"text", "varchar", "bpchar", "char", "name", "citext", "uuid"}),
    "integer": frozenset({"int2", "int4", "int8"}),
    "decimal": frozenset({"numeric", "float4", "float8", "int2", "int4", "int8"}),
    "boolean": frozenset({"bool"}),
    "date": frozenset({"date"}),
    "timestamp": frozenset({"timestamp", "timestamptz"}),
}


class SchemaValidationError(RuntimeError):
    """Raised when the database table/columns do not match config.json."""


@dataclass(frozen=True)
class ColumnMetadata:
    name: str
    pg_type: str
    formatted_type: str
    not_null: bool


@dataclass(frozen=True)
class TableMetadata:
    schema: str
    table: str
    columns: dict[str, ColumnMetadata]
    primary_key: tuple[str, ...]

    def summary(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "table": self.table,
            "column_count": len(self.columns),
            "primary_key": list(self.primary_key),
        }


TABLE_EXISTS_SQL = """
SELECT c.oid
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = %s
  AND c.relname = %s
  AND c.relkind IN ('r', 'p', 'v', 'm')
LIMIT 1
"""

COLUMNS_SQL = """
SELECT
    a.attname AS column_name,
    t.typname AS pg_type,
    pg_catalog.format_type(a.atttypid, a.atttypmod) AS formatted_type,
    a.attnotnull AS not_null
FROM pg_catalog.pg_attribute a
JOIN pg_catalog.pg_type t ON t.oid = a.atttypid
WHERE a.attrelid = %s
  AND a.attnum > 0
  AND NOT a.attisdropped
ORDER BY a.attnum ASC
"""

PRIMARY_KEY_SQL = """
SELECT a.attname AS column_name
FROM pg_catalog.pg_index i
JOIN pg_catalog.pg_attribute a
  ON a.attrelid = i.indrelid
 AND a.attnum = ANY(i.indkey)
WHERE i.indrelid = %s
  AND i.indisprimary
ORDER BY array_position(i.indkey, a.attnum)
"""


def introspect_and_validate(db: QueryDatabase, source_config: SourceConfig) -> TableMetadata:
    """Introspect PostgreSQL catalog and validate every column and type in config.json."""
    with db.connection() as conn, conn.cursor() as cur:
        cur.execute(TABLE_EXISTS_SQL, (source_config.db_schema, source_config.db_table))
        table_row = cur.fetchone()
        if not table_row:
            raise SchemaValidationError(
                f"Configured table {source_config.db_schema}.{source_config.db_table} does not exist"
            )
        table_oid = table_row["oid"]

        cur.execute(COLUMNS_SQL, (table_oid,))
        col_rows = cur.fetchall()
        columns: dict[str, ColumnMetadata] = {}
        for row in col_rows:
            col = ColumnMetadata(
                name=row["column_name"],
                pg_type=row["pg_type"],
                formatted_type=row["formatted_type"],
                not_null=bool(row["not_null"]),
            )
            columns[col.name] = col

        cur.execute(PRIMARY_KEY_SQL, (table_oid,))
        pk_cols = tuple(row["column_name"] for row in cur.fetchall())

        # Validate output fields exist
        for out_field in source_config.output_fields:
            if out_field.column not in columns:
                raise SchemaValidationError(
                    f"Configured output_fields column '{out_field.column}' does not exist in "
                    f"{source_config.db_schema}.{source_config.db_table}"
                )

        # Validate order_by columns exist
        for order_item in source_config.order_by:
            if order_item.column not in columns:
                raise SchemaValidationError(
                    f"Configured order_by column '{order_item.column}' does not exist in "
                    f"{source_config.db_schema}.{source_config.db_table}"
                )

        # Validate input parameters exist and have compatible types
        for param in source_config.input_parameters:
            col_meta = columns.get(param.column)
            if col_meta is None:
                raise SchemaValidationError(
                    f"Configured input parameter '{param.name}' references missing column '{param.column}' "
                    f"in {source_config.db_schema}.{source_config.db_table}"
                )
            allowed_pg = COMPATIBLE_PG_TYPES.get(param.param_type, frozenset())
            if col_meta.pg_type not in allowed_pg:
                raise SchemaValidationError(
                    f"Type mismatch for parameter '{param.name}' (config type='{param.param_type}', "
                    f"column '{param.column}' has PostgreSQL type '{col_meta.formatted_type}')"
                )

        # Verify actual SELECT privileges on all referenced columns
        referenced_cols = sorted(
            {f.column for f in source_config.output_fields}
            | {p.column for p in source_config.input_parameters}
            | {o.column for o in source_config.order_by}
        )
        probe_stmt = sql.SQL("SELECT {cols} FROM {schema}.{table} LIMIT 0").format(
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in referenced_cols),
            schema=sql.Identifier(source_config.db_schema),
            table=sql.Identifier(source_config.db_table),
        )
        try:
            cur.execute(probe_stmt)
            cur.fetchall()
        except Exception as exc:
            raise SchemaValidationError(
                f"Configured database user cannot SELECT required columns on "
                f"{source_config.db_schema}.{source_config.db_table}"
            ) from exc

    meta = TableMetadata(
        schema=source_config.db_schema,
        table=source_config.db_table,
        columns=columns,
        primary_key=pk_cols,
    )
    LOGGER.info(
        "Validated schema for source '%s': %s.%s (%d columns, pk=%s)",
        source_config.source_name,
        meta.schema,
        meta.table,
        len(meta.columns),
        list(meta.primary_key),
    )
    return meta
