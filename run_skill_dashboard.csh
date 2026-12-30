#!/bin/csh -f
### Skill Dashboard server (same idea as run_dashboard_server.csh of Redmine-HTML) ###
### Run this on the Linux host, then open the URL it prints from the browser on your PC.
### Sign-in uses email + password with HttpOnly session cookies (SKILL_AUTH=password; set email only for legacy/tests).

## Shared data folder: the database file skill.db is stored here. It must be mounted on THIS server and writable by the account running it.
## If skill.db does not exist yet, start.sh creates it with PLACEHOLDER example data (Admin replaces it later).
set DATA_DIR = "/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/SKILL_DASHBOARD"

## Port (the Redmine dashboard uses 8765). Keep a fixed number so the link and the links in e-mails stay the same.
## Set PORT = auto to take the first free port from 8766 up (the printed link and SKILL_BASE_URL then use that port).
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
## With SKILL_AUTH = password, the bootstrap Admin sets their password on first sign-in.
setenv SKILL_ADMIN_EMAILS "bao.phan.uj@renesas.com"

## Authentication: password (default, scrypt + HttpOnly session cookie) or email (legacy ?as= stub for tests only).
## SESSION_DAYS controls how long a sign-in session stays active (default: 7 days).
## Users set their own password on first sign-in; Admin can reset/unlock accounts in Admin > Roles & assignments.
setenv SKILL_AUTH password
setenv SKILL_SESSION_DAYS 7

## Test mode (0 = production; 1 = isolated sandbox + self-assign + admin-only notifications).
## When TEST_MODE = 1, the dashboard uses an isolated copy in $DATA_DIR/test_sandbox/skill.db
## so test edits NEVER modify the real $DATA_DIR/skill.db (snapshots & dry-run mails stay in test_sandbox/ too).
## TEST_FRESH_COPY = 1 clones a fresh copy from real skill.db on every start; 0 keeps your previous sandbox state.
## Outgoing E-mail and Teams notifications (and bell To-do items) are automatically redirected to SKILL_ADMIN_EMAILS only (no reassignment needed).
## (Admin can edit/submit/confirm/approve all workflow stages in all modes.)
## Set TEST_MODE = 0 before production use.
set TEST_MODE = 1
set TEST_FRESH_COPY = 1
setenv SKILL_TEST_MODE "$TEST_MODE"
setenv SKILL_TEST_FRESH "$TEST_FRESH_COPY"

setenv HOST 0.0.0.0

## Check the port before starting: if it is taken, say who holds it and stop (instead of failing quietly). PORT = auto picks a free one.
set HERE = "`dirname $0`"
set PORT_OUT = "`node $HERE/src/portcheck.js $PORT $HOST`"
if ("$PORT_OUT" =~ ERR*) then
  echo ""
  echo "Cannot start: $PORT_OUT"
  echo "Who is listening on port $PORT (if the host lets you see it):"
  netstat -tlnp |& grep ":$PORT "
  echo "Stop that process, or set PORT in this script to another number (or auto), then start again."
  exit 1
endif
if ("$PORT_OUT" =~ [0-9]*) set PORT = "$PORT_OUT"
setenv PORT "$PORT"

## Host name shown in the link: the full name (hostname -f, e.g. mlsl006.eda.renesas.com) when it resolves, else the short hostname.
set FQDN = "`hostname`"
set FQDN2 = "`hostname -f |& head -1`"
if ("$FQDN2" =~ *.* && "$FQDN2" !~ "* *") set FQDN = "$FQDN2"
## If the host only knows its short name (e.g. mlsl006), append this domain so the link is the full name (mlsl006.eda.renesas.com). Set DOMAIN to "" to switch it off.
set DOMAIN = "eda.renesas.com"
if ("$FQDN" !~ *.* && "$DOMAIN" != "") set FQDN = "${FQDN}.${DOMAIN}"

## E-mail. SKILL_MAIL modes:
##   off      nothing is sent
##   dry-run  writes every mail as a file in DATA_DIR/mail-dryrun, sends nothing (read them first)
##   on       this host sends with its own sendmail (not allowed on this server)
##   agent    this server only QUEUES mails. On a host where sendmail works, run:  csh tools/mail_agent.csh
##            (needs only csh, curl and sendmail; asks for the token once; checks every 60 s; Ctrl+C stops it; see README 3.12).
##            Mails stay queued while that script is not running. For no mail at all, use dry-run: swap the two lines below.
##            The token below is created on the first start and printed once: paste it when mail_agent.csh asks.
setenv SKILL_MAIL dry-run
# setenv SKILL_MAIL agent   (no host is allowed to send mail, so mail stays in dry-run; see HANDOFF)
setenv SKILL_MAIL_TOKEN_FILE $HOME/.skill_mail_token
if (! -e $SKILL_MAIL_TOKEN_FILE) then
  ( umask 077 ; head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > $SKILL_MAIL_TOKEN_FILE )
  echo ""
  echo "Created the mail token in $SKILL_MAIL_TOKEN_FILE . The Teams agent below uses it. Only if you run tools/teams_agent.csh on ANOTHER host, paste this token there when it asks:"
  cat $SKILL_MAIL_TOKEN_FILE ; echo ""
endif
## Teams notifications: a message when a change request is decided or levels are approved. The daily digest (working days 08:30, only when something is open) is OFF;
## to switch it on add the line:  setenv SKILL_TEAMS_DIGEST on      People can be opted out in Admin > Teams.
##   agent  this server only QUEUES the cards; the Teams agent (tools/teams_agent.csh, csh + curl) posts them. It is started below in the background and stops with the dashboard.
##          It posts to the personal webhook of each person, set by Admin in the dashboard (Admin > Teams; fallback: ~/.teams_webhook on that host). People without a link are skipped.
##   off    no Teams messages
setenv SKILL_TEAMS agent
setenv SKILL_MAIL_FROM "bao.phan.uj@renesas.com"
setenv SKILL_BASE_URL "http://${FQDN}:${PORT}"

echo "Starting Skill Dashboard on $FQDN (data: $DATA_DIR) ..."
if ("$TEST_MODE" == "1") then
  echo "  TEST MODE: isolated sandbox ($DATA_DIR/test_sandbox/skill.db) - real data is NOT modified; all notifications redirect to SKILL_ADMIN_EMAILS only."
endif
echo ""
echo "  Open this link in your browser:   http://${FQDN}:${PORT}/"
echo ""
cd `dirname $0`

## Teams agent: started in the background on THIS host (log: ~/skill_teams_agent.log) and stopped when the dashboard stops (Ctrl+C or kill).
## Set TEAMS_AGENT to 0 to run it yourself (csh tools/teams_agent.csh) or on another host.
set TEAMS_AGENT = 1
set TEAMS_PIDF = "$HOME/.skill_teams_agent.pid"
if ("$SKILL_TEAMS" == "agent" && $TEAMS_AGENT == 1) then
  if (-e "$TEAMS_PIDF") then
    set OLD = `cat "$TEAMS_PIDF"`
    if ("$OLD" != "") then
      if (`ps -p $OLD -o args= | grep -c teams_agent.csh` > 0) kill $OLD
    endif
    rm -f "$TEAMS_PIDF"
  endif
  setenv SKILL_AGENT_PIDFILE "$TEAMS_PIDF"
  setenv SKILL_AGENT_DELAY 8
  setenv SKILL_URL "$SKILL_BASE_URL"
  ## Bypass corporate proxy for Power Automate / Teams webhooks (set to "" to route through the proxy instead).
  set TEAMS_NO_PROXY = ".environment.api.powerplatform.com,environment.api.powerplatform.com"
  if ("$TEAMS_NO_PROXY" != "") then
    set CUR_NP = ""
    if ($?no_proxy) set CUR_NP = "$no_proxy"
    if ("$CUR_NP" == "") then
      setenv no_proxy "localhost,127.0.0.1,.eda.renesas.com,$TEAMS_NO_PROXY"
    else if ("$CUR_NP" !~ *environment.api.powerplatform.com*) then
      setenv no_proxy "${CUR_NP},${TEAMS_NO_PROXY}"
    endif
    setenv NO_PROXY "$no_proxy"
  endif
  csh -f tools/teams_agent.csh >>& "$HOME/skill_teams_agent.log" &
  echo "  Teams agent started in the background (log: $HOME/skill_teams_agent.log); it stops with the dashboard."
  echo ""
endif

## Automated Git backup (sanitized skill.db + snapshot/ CSVs -> sibling branch Skill_Dashboard_Data).
## Auto-disabled when TEST_MODE = 1. Set GIT_BACKUP = 0 to disable.
## GIT_BACKUP_HOURS = 24 (daily) or 168 (weekly). Worktree & logs stay in $DATA_DIR (never $HOME).
set GIT_BACKUP = 1
set GIT_BACKUP_BRANCH = "Skill_Dashboard_Data"
set GIT_BACKUP_HOURS = 24
set GIT_BACKUP_PIDF = "$DATA_DIR/.git_backup.pid"
if ($GIT_BACKUP == 1 && "$TEST_MODE" != "1") then
  mkdir -p "$DATA_DIR/logs"
  if (-e "$GIT_BACKUP_PIDF") then
    set OLDG = `cat "$GIT_BACKUP_PIDF"`
    if ("$OLDG" != "") then
      if (`ps -p $OLDG -o args= | grep -c git_backup_agent.csh` > 0) kill $OLDG
    endif
    rm -f "$GIT_BACKUP_PIDF"
  endif
  setenv SKILL_GIT_BACKUP_PIDFILE "$GIT_BACKUP_PIDF"
  setenv SKILL_GIT_BACKUP_BRANCH "$GIT_BACKUP_BRANCH"
  setenv SKILL_GIT_BACKUP_HOURS "$GIT_BACKUP_HOURS"
  setenv SKILL_GIT_BACKUP_DELAY 30
  setenv SKILL_GIT_BACKUP_LOG "$DATA_DIR/logs/git_backup.log"
  csh -f tools/git_backup_agent.csh < /dev/null >>& "$SKILL_GIT_BACKUP_LOG" &
  echo "  Git backup agent started (branch: $GIT_BACKUP_BRANCH, every ${GIT_BACKUP_HOURS}h, log: $SKILL_GIT_BACKUP_LOG); it stops with the dashboard."
  echo ""
endif

onintr cleanup
./start.sh

cleanup:
if (-e "$TEAMS_PIDF") then
  set OLD = `cat "$TEAMS_PIDF"`
  if ("$OLD" != "") kill $OLD
  rm -f "$TEAMS_PIDF"
endif
if (-e "$GIT_BACKUP_PIDF") then
  set OLDG = `cat "$GIT_BACKUP_PIDF"`
  if ("$OLDG" != "") kill $OLDG
  rm -f "$GIT_BACKUP_PIDF"
endif
exit 0