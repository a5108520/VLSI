#!/bin/csh
### Skill Dashboard server (same idea as run_dashboard_server.csh of Redmine-HTML) ###
### Run this on the Linux host, then open the URL it prints from the browser on your PC.
### Sign-in is by email only (NOT authentication): use on a trusted intranet only until SSO is connected.

## Shared data folder: the database file skill.db is stored here. It must be mounted on THIS server and writable by the account running it.
## If skill.db does not exist yet, start.sh creates it with PLACEHOLDER example data (Admin replaces it later).
set DATA_DIR = "/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/SKILL_DASHBOARD"

## Port (the Redmine dashboard uses 8765). Change it if the port is busy or blocked.
set PORT = 8766

setenv SKILL_DATA_DIR "$DATA_DIR"
setenv HOST 0.0.0.0
setenv PORT "$PORT"

echo "Starting Skill Dashboard on `hostname` (data: $DATA_DIR) ..."
#   open  http://`hostname`:$PORT/   from your PC
cd `dirname $0`
exec ./start.sh