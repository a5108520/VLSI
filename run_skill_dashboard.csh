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
## Allowed sign-in email domains. The PLACEHOLDER data uses @example.com emails, so example.com is listed for now.
## Once the real people are loaded, change this to just: renesas.com
## Start with an EMPTY database (no placeholder people) the first time: set START_EMPTY = 1.
## It only applies while skill.db does not exist yet; an existing database is never touched.
set START_EMPTY = 0
if ("$START_EMPTY" == "1") then
  setenv SKILL_START_EMPTY 1
  setenv SKILL_EMAIL_DOMAINS "renesas.com"
else
  setenv SKILL_EMAIL_DOMAINS "renesas.com example.com"
endif

## First admin: these emails sign in as Admin even before real people are loaded (then add people in the Admin console).
## Email sign-in has no password, so anyone who types this address becomes Admin: trusted network only.
setenv SKILL_ADMIN_EMAILS "bao.phan.uj@renesas.com"

setenv HOST 0.0.0.0
setenv PORT "$PORT"

## Host name shown in the link: the full name (hostname -f, e.g. mlsl006.eda.renesas.com) when it resolves, else the short hostname.
set FQDN = "`hostname`"
set FQDN2 = "`hostname -f |& head -1`"
if ("$FQDN2" =~ *.* && "$FQDN2" !~ "* *") set FQDN = "$FQDN2"
## If the host only knows its short name (e.g. mlsl006), append this domain so the link is the full name (mlsl006.eda.renesas.com). Set DOMAIN to "" to switch it off.
set DOMAIN = "eda.renesas.com"
if ("$FQDN" !~ *.* && "$DOMAIN" != "") set FQDN = "${FQDN}.${DOMAIN}"

## E-mail (uses the host's sendmail, like the Redmine scripts):
##   off      nothing is sent
##   dry-run  writes every mail as a file in DATA_DIR/mail-dryrun, sends nothing (read them first)
##   on       sends with sendmail
setenv SKILL_MAIL dry-run
setenv SKILL_MAIL_FROM "bao.phan.uj@renesas.com"
setenv SKILL_BASE_URL "http://${FQDN}:${PORT}"

echo "Starting Skill Dashboard on $FQDN (data: $DATA_DIR) ..."
echo ""
echo "  Open this link in your browser:   http://${FQDN}:${PORT}/"
echo ""
cd `dirname $0`
exec ./start.sh