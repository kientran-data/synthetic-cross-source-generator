#!/usr/bin/env bash
set -euo pipefail

# Official PostgreSQL /docker-entrypoint-initdb.d/ least-privilege role bootstrap.
# Reads reader credentials from environment variables; zero secrets are stored in SQL.

provision_ro_role() {
  local role_user="$1"
  local role_pass="$2"
  local target_table="$3"

  if [[ -z "${role_user}" || -z "${role_pass}" ]]; then
    echo "[init-roles] Skipping role for ${target_table}: credentials not provided in environment"
    return 0
  fi

  if [[ ! "${role_user}" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
    echo "[init-roles] ERROR: Invalid PostgreSQL role identifier for ${target_table}" >&2
    return 1
  fi

  psql -v ON_ERROR_STOP=1 \
       --username "${POSTGRES_USER}" \
       --dbname "${POSTGRES_DB}" \
       -v ro_user="${role_user}" \
       -v ro_pass="${role_pass}" \
       -v target_db="${POSTGRES_DB}" \
       -v target_table="${target_table}" <<'EOSQL'
SELECT set_config('app.ro_user', :'ro_user', false);
SELECT set_config('app.ro_pass', :'ro_pass', false);
SELECT set_config('app.target_db', :'target_db', false);
SELECT set_config('app.target_table', :'target_table', false);

DO $$
DECLARE
  v_user TEXT := current_setting('app.ro_user');
  v_pass TEXT := current_setting('app.ro_pass');
  v_db   TEXT := current_setting('app.target_db');
  v_tbl  TEXT := current_setting('app.target_table');
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = v_user) THEN
    EXECUTE format('CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', v_user, v_pass);
  ELSE
    EXECUTE format('ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', v_user, v_pass);
  END IF;

  EXECUTE format('REVOKE ALL ON DATABASE %I FROM %I', v_db, v_user);
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', v_db, v_user);
  EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', v_user);
  EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', v_user);
  EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', v_tbl, v_user);
  EXECUTE format('GRANT SELECT ON TABLE public.%I TO %I', v_tbl, v_user);
END
$$;
EOSQL

  echo "[init-roles] Provisioned read-only role '${role_user}' with SELECT on public.${target_table}"
}

provision_ro_role "${BHXH_DB_READER_USER:-}" "${BHXH_DB_READER_PASSWORD:-}" "social_insurance"
provision_ro_role "${CAMERA_DB_READER_USER:-}" "${CAMERA_DB_READER_PASSWORD:-}" "camera_observations"
