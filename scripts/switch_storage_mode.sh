#!/usr/bin/env bash
# ==============================================================================
# scripts/switch_storage_mode.sh
#
# Safe Storage Mode Switcher for Camera Webhook API & MongoDB.
# Compatible with Windows Git Bash, WSL, Linux, and macOS.
#
# Usage:
#   ./scripts/switch_storage_mode.sh mongo    # Enable MongoDB & switch Webhook to mongo mode
#   ./scripts/switch_storage_mode.sh memory   # Switch Webhook to RAM mode & stop MongoDB
# ==============================================================================

set -euo pipefail

MODE="${1:-}"

if [[ "$MODE" != "mongo" && "$MODE" != "memory" ]]; then
  echo "Usage: $0 [mongo|memory]"
  echo ""
  echo "Modes:"
  echo "  mongo   - Start MongoDB, verify health, and configure Webhook in mongo storage mode."
  echo "  memory  - Pause publisher, stop MongoDB container (preserving volume), and configure Webhook in RAM mode."
  exit 1
fi

# 1. Locate project root (containing docker-compose.yml and .env)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

if [[ ! -f "docker-compose.yml" ]]; then
  echo "ERROR: docker-compose.yml not found at $PROJECT_ROOT" >&2
  exit 1
fi

if [[ ! -f ".env" ]]; then
  echo "ERROR: .env file not found at $PROJECT_ROOT" >&2
  exit 1
fi

# Helper to update or append environment variable in .env
update_env_var() {
  local key="$1"
  local val="$2"
  if grep -q "^${key}=" .env; then
    # Key exists and is uncommented
    sed -i.bak "s|^${key}=.*|${key}=${val}|" .env && rm -f .env.bak
  elif grep -q "^#\s*${key}=" .env; then
    # Key is commented out
    sed -i.bak "s|^#\s*${key}=.*|${key}=${val}|" .env && rm -f .env.bak
  else
    # Key does not exist; append
    echo "${key}=${val}" >> .env
  fi
}

# Helper to read env var from .env
read_env_var() {
  local key="$1"
  local default_val="${2:-}"
  local line
  line=$(grep -E "^${key}=" .env | tail -n 1 || true)
  if [[ -n "$line" ]]; then
    echo "${line#*=}"
  else
    echo "$default_val"
  fi
}

echo "======================================================================"
echo "TARGET STORAGE MODE: $MODE"
echo "Project root:        $PROJECT_ROOT"
echo "======================================================================"

if [[ "$MODE" == "mongo" ]]; then
  echo "[1/4] Updating configuration in .env for Mongo mode..."
  update_env_var "COMPOSE_PROFILES" "mongo"
  update_env_var "WEBHOOK_STORAGE_MODE" "mongo"

  echo "[2/4] Starting MongoDB service with profile 'mongo'..."
  docker compose --profile mongo up -d mongodb

  echo "[3/4] Waiting for MongoDB container to become healthy (up to 30s)..."
  MAX_ATTEMPTS=30
  ATTEMPT=1
  READY=false
  while [[ $ATTEMPT -le $MAX_ATTEMPTS ]]; do
    STATUS=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}unknown{{end}}' synthetic-mongodb 2>/dev/null || echo "not_running")
    if [[ "$STATUS" == "healthy" ]]; then
      READY=true
      echo "      MongoDB is healthy (attempt $ATTEMPT)."
      break
    fi
    echo "      Attempt $ATTEMPT/$MAX_ATTEMPTS: MongoDB health status is '$STATUS', waiting..."
    sleep 1
    ATTEMPT=$((ATTEMPT + 1))
  done

  if [[ "$READY" != "true" ]]; then
    echo "ERROR: MongoDB did not become healthy within 30 seconds." >&2
    echo "Check MongoDB logs with: docker compose logs mongodb" >&2
    exit 1
  fi

  echo "[4/4] Recreating camera-webhook-api with WEBHOOK_STORAGE_MODE=mongo..."
  docker compose --profile mongo up -d --no-deps --build camera-webhook-api

  # Verify Webhook health
  echo "      Verifying camera-webhook-api endpoint..."
  sleep 2
  HEALTH_JSON=$(curl -sf http://127.0.0.1:8080/health || echo '{"status":"error"}')
  echo "      Webhook /health response: $HEALTH_JSON"

  if echo "$HEALTH_JSON" | grep -q '"storage":"mongodb"'; then
    echo "======================================================================"
    echo "SUCCESS: Camera Webhook API is now running in MONGO mode."
    echo "MongoDB is active on port 27017."
    echo ""
    echo "NOTE: Previous events sent during RAM mode were ephemeral in memory."
    echo "To replay and backfill all historical events from PostgreSQL into MongoDB, run:"
    echo "  ./scripts/replay_to_mongo.sh"
    echo "======================================================================"
  else
    echo "WARNING: Webhook did not report storage='mongodb'. Check logs:" >&2
    echo "  docker compose logs camera-webhook-api" >&2
    exit 1
  fi

elif [[ "$MODE" == "memory" ]]; then
  echo "[1/5] Checking and safely pausing Camera Publisher if running..."
  ADMIN_KEY=$(read_env_var "PUBLISHER_ADMIN_KEY" "")
  if [[ -n "$ADMIN_KEY" ]]; then
    PUB_STATUS=$(curl -sf -H "X-Admin-Key: $ADMIN_KEY" http://127.0.0.1:8001/publisher/status 2>/dev/null || echo "")
    if echo "$PUB_STATUS" | grep -q '"status":"running"'; then
      echo "      Pausing publisher to prevent in-flight writes during mode switch..."
      curl -sf -X POST -H "X-Admin-Key: $ADMIN_KEY" http://127.0.0.1:8001/publisher/stop >/dev/null 2>&1 || true
      echo "      Publisher paused."
    else
      echo "      Publisher is not currently running."
    fi
  fi

  echo "[2/5] Updating configuration in .env for Memory mode..."
  update_env_var "COMPOSE_PROFILES" ""
  update_env_var "WEBHOOK_STORAGE_MODE" "memory"

  echo "[3/5] Stopping MongoDB container (preserving volume mongo_data)..."
  # Safely stop mongodb container without removing any volume
  docker compose stop mongodb 2>/dev/null || docker stop synthetic-mongodb 2>/dev/null || true
  echo "      MongoDB container stopped. (Data in 'mongo_data' volume is preserved)."

  echo "[4/5] Recreating camera-webhook-api with WEBHOOK_STORAGE_MODE=memory..."
  docker compose up -d --no-deps --build camera-webhook-api

  echo "[5/5] Verifying camera-webhook-api health..."
  sleep 2
  HEALTH_JSON=$(curl -sf http://127.0.0.1:8080/health || echo '{"status":"error"}')
  echo "      Webhook /health response: $HEALTH_JSON"

  if echo "$HEALTH_JSON" | grep -q '"storage":"memory"'; then
    echo "======================================================================"
    echo "SUCCESS: Camera Webhook API is now running in MEMORY (RAM) mode."
    echo "MongoDB container is safely stopped; no data was destroyed."
    echo ""
    echo "To resume Publisher (in memory mode), run:"
    echo "  curl -X POST -H \"X-Admin-Key: \$PUBLISHER_ADMIN_KEY\" http://localhost:8001/publisher/start"
    echo "======================================================================"
  else
    echo "WARNING: Webhook did not report storage='memory'. Check logs:" >&2
    echo "  docker compose logs camera-webhook-api" >&2
    exit 1
  fi
fi
