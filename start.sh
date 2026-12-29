#!/usr/bin/env sh
# Start the Skill Dashboard on Linux/macOS.
# Settings (environment): PORT (default 3000), HOST (default 127.0.0.1), SKILL_DB (full path of the database) or SKILL_DATA_DIR (folder that holds skill.db); default data/skill.db.
cd "$(dirname "$0")" || exit 1
command -v node >/dev/null 2>&1 || { echo "Node.js 22.5 or newer is required." >&2; exit 1; }
ver=$(node -p "process.versions.node")
major=${ver%%.*}; rest=${ver#*.}; minor=${rest%%.*}
if [ "$major" -lt 22 ] || { [ "$major" -eq 22 ] && [ "$minor" -lt 5 ]; }; then
  echo "Node.js $ver is too old; 22.5 or newer is required (node:sqlite)." >&2; exit 1
fi
FLAGS=""
if [ "$major" -eq 22 ] && [ "$minor" -lt 13 ]; then FLAGS="--experimental-sqlite"; fi
export PORT="${PORT:-3000}" HOST="${HOST:-127.0.0.1}"
if [ -n "$SKILL_DB" ]; then DB="$SKILL_DB"; elif [ -n "$SKILL_DATA_DIR" ]; then DB="$SKILL_DATA_DIR/skill.db"; else DB="data/skill.db"; fi
if [ "$SKILL_TEST_MODE" = "1" ] && [ -z "$SKILL_DB" ]; then
  REAL_DB="$DB"
  DB="$(dirname "$DB")/test_sandbox/skill.db"
  mkdir -p "$(dirname "$DB")" || { echo "Cannot create the test sandbox folder for $DB" >&2; exit 1; }
  if [ -f "$REAL_DB" ] && { [ "$SKILL_TEST_FRESH" = "1" ] || [ ! -f "$DB" ]; }; then
    echo "Test mode: cloning fresh sandbox database from $REAL_DB -> $DB (real data will NOT be modified)..."
    node $FLAGS src/db.js --clone "$REAL_DB" "$DB" || exit 1
  elif [ -f "$DB" ]; then
    echo "Test mode: reusing sandbox database $DB (real data will NOT be modified)."
  fi
fi
mkdir -p "$(dirname "$DB")" || { echo "Cannot create the data folder for $DB" >&2; exit 1; }
if [ ! -f "$DB" ]; then
  if [ "$SKILL_START_EMPTY" = "1" ]; then
    echo "No database found at $DB. Creating an EMPTY database (level scale and one planned cycle)..."
    SKILL_DB="$DB" node $FLAGS src/seed.js --empty || exit 1
  else
    echo "No database found at $DB. Creating placeholder example data..."
    SKILL_DB="$DB" node $FLAGS src/seed.js || exit 1
  fi
fi
export SKILL_DB="$DB"
# Display only: never change PORT/HOST here, the server reads them from the environment.
SHOWN="$HOST"; SHOWPORT=":$PORT"
if [ "$HOST" = "0.0.0.0" ]; then SHOWN=$(hostname -f 2>/dev/null | head -1); [ -z "$SHOWN" ] && SHOWN=$(hostname); fi
if [ -n "$SKILL_BASE_URL" ]; then SHOWN=$(printf '%s' "$SKILL_BASE_URL" | sed -e 's#^[a-z]*://##' -e 's#/*$##'); SHOWPORT=""; fi
echo "Starting Skill Dashboard on http://${SHOWN}${SHOWPORT}/ (db: $SKILL_DB). Stop with Ctrl+C."
exec node $FLAGS src/server.js