#!/bin/csh -f
### Background agent for automated daily/weekly Git backups (sanitized skill.db + snapshot/ CSVs -> Skill_Dashboard_Data).
### Started by run_skill_dashboard.csh when GIT_BACKUP = 1 and TEST_MODE = 0. Uses $DATA_DIR for worktree & logs (never $HOME).
### Options: -once (run once and exit), -dry (check changes without committing/pushing)

set ONCE = 0
set DRY = ""
foreach a ($argv)
  if ("$a" == "-once") set ONCE = 1
  if ("$a" == "-dry") set DRY = "--dry-run"
end

setenv GIT_TERMINAL_PROMPT 0
setenv GCM_INTERACTIVE never

if ($?SKILL_GIT_BACKUP_PIDFILE) then
  echo $$ > "$SKILL_GIT_BACKUP_PIDFILE"
endif

set HERE = "`dirname $0`"
set ROOT = "`cd $HERE/.. ; pwd`"
set HOURS = 24
if ($?SKILL_GIT_BACKUP_HOURS) set HOURS = "$SKILL_GIT_BACKUP_HOURS"
set DELAY = 30
if ($?SKILL_GIT_BACKUP_DELAY) set DELAY = "$SKILL_GIT_BACKUP_DELAY"

set VER = "`node -p process.versions.node`"
set MAJ = "`echo $VER | cut -d. -f1`"
set MIN = "`echo $VER | cut -d. -f2`"
set FLAGS = ""
if ($MAJ == 22 && $MIN < 13) set FLAGS = "--experimental-sqlite"

@ SLEEP_SEC = $HOURS * 3600
if ($SLEEP_SEC < 60) set SLEEP_SEC = 60

echo "[`date '+%Y-%m-%d %H:%M'`] git_backup_agent: started (every ${HOURS}h, pid $$)"

if ($ONCE == 0 && $DELAY > 0) then
  sleep $DELAY
endif

while (1)
  if ($?SKILL_GIT_BACKUP_LOG) then
    if (-f "$SKILL_GIT_BACKUP_LOG") then
      set SZ = "`wc -c < $SKILL_GIT_BACKUP_LOG`"
      if ($SZ > 1048576) mv -f "$SKILL_GIT_BACKUP_LOG" "${SKILL_GIT_BACKUP_LOG}.1"
    endif
  endif
  node $FLAGS "$ROOT/tools/git_backup.js" --once $DRY
  if ($ONCE == 1) exit $status
  sleep $SLEEP_SEC
end
