#!/usr/bin/env sh
# Start the Skill Dashboard on Linux/macOS.
# Settings (environment): PORT (default 3000), HOST (default 127.0.0.1), SKILL_DB (default data/skill.db).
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
DB="${SKILL_DB:-data/skill.db}"
if [ ! -f "$DB" ]; then
  echo "No database found at $DB. Creating placeholder example data..."
  SKILL_DB="$DB" node $FLAGS src/seed.js || exit 1
fi
export SKILL_DB="$DB"
echo "Starting Skill Dashboard on http://$HOST:$PORT/ (db: $SKILL_DB). Stop with Ctrl+C."
exec node $FLAGS src/server.js