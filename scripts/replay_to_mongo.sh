#!/usr/bin/env bash
# ==============================================================================
# scripts/replay_to_mongo.sh
#
# Replay all Camera Observations from PostgreSQL to MongoDB Webhook.
# Compatible with Windows Git Bash, WSL, Linux, and macOS.
#
# Usage:
#   ./scripts/replay_to_mongo.sh             # Prompts interactively for confirmation
#   ./scripts/replay_to_mongo.sh --confirm   # Non-interactive confirmation (CI / scripts)
# ==============================================================================

set -euo pipefail

CONFIRM_FLAG=false
for arg in "$@"; do
  if [[ "$arg" == "--confirm" || "$arg" == "-y" ]]; then
    CONFIRM_FLAG=true
  fi
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

if [[ ! -f ".env" ]]; then
  echo "ERROR: .env file not found at $PROJECT_ROOT" >&2
  exit 1
fi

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

ADMIN_KEY=$(read_env_var "PUBLISHER_ADMIN_KEY" "")
if [[ -z "$ADMIN_KEY" ]]; then
  echo "ERROR: PUBLISHER_ADMIN_KEY not found in .env" >&2
  exit 1
fi

echo "======================================================================"
echo "CAMERA DATA REPLAY TO MONGODB"
echo "======================================================================"

# 1. Check Webhook is reachable and in MongoDB mode
echo "[1/4] Checking Camera Webhook API status..."
WEBHOOK_HEALTH=$(curl -sf http://127.0.0.1:8080/health 2>/dev/null || echo "")
if [[ -z "$WEBHOOK_HEALTH" ]]; then
  echo "ERROR: Camera Webhook API is not reachable at http://127.0.0.1:8080." >&2
  echo "Make sure containers are up with: docker compose up -d" >&2
  exit 1
fi

if ! echo "$WEBHOOK_HEALTH" | grep -q '"storage":"mongodb"'; then
  echo "ERROR: Camera Webhook API is NOT running in MongoDB mode!" >&2
  echo "Current status: $WEBHOOK_HEALTH" >&2
  echo "" >&2
  echo "To switch Webhook to MongoDB mode, run first:" >&2
  echo "  ./scripts/switch_storage_mode.sh mongo" >&2
  exit 1
fi
echo "      Webhook is running and healthy in 'mongodb' storage mode."

# 2. Check Publisher is reachable
echo "[2/4] Checking Camera Publisher API status..."
PUB_HEALTH=$(curl -sf http://127.0.0.1:8001/health 2>/dev/null || echo "")
if [[ -z "$PUB_HEALTH" ]]; then
  echo "ERROR: Camera Publisher API is not reachable at http://127.0.0.1:8001." >&2
  exit 1
fi
echo "      Camera Publisher is healthy."

# 3. Interactive confirmation (unless --confirm was passed)
echo "[3/4] Validating confirmation..."
if [[ "$CONFIRM_FLAG" != "true" ]]; then
  echo ""
  echo "  [WARNING]: Replaying will reset the Publisher checkpoint and re-send"
  echo "  ALL camera observations from PostgreSQL to MongoDB."
  echo "  MongoDB will deduplicate existing records using observation_id as _id."
  echo ""
  read -r -p "  Proceed with full replay to MongoDB? [y/N]: " REPLY
  if [[ ! "$REPLY" =~ ^[Yy]$ ]]; then
    echo "Replay cancelled by user."
    exit 0
  fi
fi
echo "      Replay confirmed."

# 4. Trigger replay via POST /publisher/replay
echo "[4/4] Triggering Publisher replay..."
RESPONSE=$(curl -s -w "\nHTTP_STATUS:%{http_code}" -X POST \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $ADMIN_KEY" \
  -d '{"confirm": true}' \
  http://127.0.0.1:8001/publisher/replay)

HTTP_BODY=$(echo "$RESPONSE" | sed -e '$d')
HTTP_STATUS=$(echo "$RESPONSE" | tail -n 1 | sed -e 's/HTTP_STATUS://')

if [[ "$HTTP_STATUS" -ge 200 && "$HTTP_STATUS" -lt 300 ]]; then
  echo "======================================================================"
  echo "SUCCESS: Replay started successfully!"
  echo "$HTTP_BODY"
  echo ""
  echo "To monitor replay progress:"
  echo "  Publisher status: curl -H \"X-Admin-Key: \$PUBLISHER_ADMIN_KEY\" http://localhost:8001/publisher/status"
  echo "  MongoDB counts:   curl http://localhost:8080/received"
  echo "======================================================================"
else
  echo "ERROR: Replay request failed with HTTP $HTTP_STATUS:" >&2
  echo "$HTTP_BODY" >&2
  exit 1
fi
