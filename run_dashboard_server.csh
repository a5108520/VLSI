#!/bin/csh
### Interactive dashboard: serves Summary.html and lets you edit Redmine AND Jira tickets from the dashboard pages ###
### Run from this folder AFTER run_redmine_subticket_summary.csh has generated Summary.html + output/ ###
###
### Run this on the Linux host, then open the URL it prints from the browser on your PC.
### Your browser will ask for your OWN Redmine username/password (HTTP Basic) - Redmine edits are made as you.
### Use on a trusted intranet only (Basic auth is not encrypted).

## Jira sites that can be read / edited from the dashboard (one --jira_url per site, the first is the default).
## Without --jira_url the server answers "Jira is not configured" and Jira tickets stay read-only.
set JIRA_OPTS = '--jira_url https://jira.global.renesas.com --jira_url https://onefieldjira.renesas.com'
## Jira logins: EACH PERSON uses their own login (the one typed in the browser, same user / password as Redmine), so Jira edits and
## comments carry the real person and Jira applies that person's permissions.
## A shared login (jira_credentials.txt, one line per site: https://<site>=<user>:<password>, chmod 600) would make EVERY user work as
## that account. It is therefore OFF; to enable it for a site, remove the leading '#' below:
# if (-e jira_credentials.txt) set JIRA_OPTS = "$JIRA_OPTS --jira_cred_file jira_credentials.txt"

## Shared data folder (must be the same as DATA_DIR in run_redmine_subticket_summary.csh): Summary.html, output/, my_tasks.json ...
## Change it to a folder on the shared disk that is mounted on THIS server and writable by the account running the server.
set DATA_DIR = "/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/TICKET_DASHBOARD"

## IP release tickets created from the BOM page ("Create IP release ticket"): the default project (identifier or id) and tracker (id) of the form; the user can still choose.
## (the ticket is created as the logged-in person; the Checklists plugin gets one item per hierarchy)
set IPREL_OPTS = ""
# set IPREL_OPTS = "--ip_release_project x5lv2 --ip_release_tracker 5"

echo "Starting dashboard server on `hostname` (data: $DATA_DIR) ..."
python3 redmine_dashboard_server.py --base_redmine_url "http://masl002.eda.renesas.com" --dir "$DATA_DIR" --per_user --host 0.0.0.0 --port 8765 $JIRA_OPTS $IPREL_OPTS
#   open  http://`hostname`:8765/   from your PC (if the port is busy/blocked, change --port)

## Alternative (only when the browser runs on the SAME machine as the server, e.g. VNC/X session on the host):
# python3 redmine_dashboard_server.py --base_redmine_url "http://masl002.eda.renesas.com" --username a5108520 --port 8765 $JIRA_OPTS
#   open  http://localhost:8765/
