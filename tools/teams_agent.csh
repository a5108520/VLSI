#!/bin/csh -f
# Skill Dashboard Teams agent for csh. Needs only csh and curl (no Node, no sendmail).
# Run it on a host that can reach Teams (https):      csh tools/teams_agent.csh
# It fetches the queued cards from the dashboard (SKILL_TEAMS=agent), posts each one to the personal Teams webhook of the recipient and reports the result.
# The webhook link of each person is set by Admin in the dashboard (Admin > Teams) and arrives with the card. ~/.teams_webhook (one line per person   email=<Teams Workflows webhook URL> , chmod 600) is only a fallback. Links are never printed.
# A person without a line is reported as skipped and gets nothing. It checks again every minute. Stop it with Ctrl+C. To keep it running after you log out:
#     nohup csh tools/teams_agent.csh >& ~/skill_teams_agent.log &        (stop it later with: pkill -f teams_agent.csh)
# Options:  -dry   show what would be posted, post nothing (nothing is reported, the cards stay queued; shows the first card only)      -once   one pass, then stop
# Settings (all optional): SKILL_URL (default below), SKILL_MAIL_TOKEN_FILE (default ~/.skill_mail_token, the same token as the dashboard), SKILL_TEAMS_WEBHOOK_FILE.
# Run only ONE copy at a time, otherwise a card can be posted twice.

set noglob
set URL = "http://mlsl006.eda.renesas.com:8766"
if ($?SKILL_URL) then
  set URL = "$SKILL_URL"
endif
if ("$URL" =~ */) then
  set URL = "$URL:h"
endif
set EVERY = 60
set ONCE = 0
set DRY = 0
foreach a ($argv)
  switch ("$a")
    case -once:
      set ONCE = 1
      breaksw
    case -dry:
      set DRY = 1
      set ONCE = 1
      breaksw
    default:
      echo "usage: csh teams_agent.csh [-dry] [-once]"
      exit 2
  endsw
end

# --- token: read it, or ask for it once and keep it (chmod 600)
set TF = "$HOME/.skill_mail_token"
if ($?SKILL_MAIL_TOKEN_FILE) then
  set TF = "$SKILL_MAIL_TOKEN_FILE"
endif
if (! -e "$TF") then
  echo "There is no token file $TF yet."
  echo "On the dashboard host it was created when the dashboard started; show it there with:  cat ~/.skill_mail_token"
  echo -n "Paste the token here: "
  set T = "$<"
  if ("$T" == "") then
    echo "No token, stopped."
    exit 1
  endif
  ( umask 077 ; echo "$T" > "$TF" )
  echo "Saved to $TF"
endif
set TOK = `tr -d ' \r\n\t' < "$TF"`
if ("$TOK" == "") then
  echo "The token file $TF is empty."
  exit 1
endif

# --- webhook file
set WF = "$HOME/.teams_webhook"
if ($?SKILL_TEAMS_WEBHOOK_FILE) then
  set WF = "$SKILL_TEAMS_WEBHOOK_FILE"
endif


if ($?SKILL_AGENT_DELAY) then
  sleep $SKILL_AGENT_DELAY
endif
if ($?SKILL_AGENT_PIDFILE) then
  echo $$ > "$SKILL_AGENT_PIDFILE"
endif

set TMP = "/tmp/skill_teams_agent.$$"
set HDR = "$TMP.hdr"
set BODY = "$TMP.body"
set PAY = "$TMP.pay"
set EXIT = 0
set LAST = ""
onintr done

set PX = "direct"
if ($?https_proxy) then
  if ("$https_proxy" != "") set PX = "proxy=$https_proxy"
endif
if ("$PX" == "direct" && $?HTTPS_PROXY) then
  if ("$HTTPS_PROXY" != "") set PX = "proxy=$HTTPS_PROXY"
endif
set NOW = `date '+%Y-%m-%d %H:%M:%S'`
echo "$NOW teams agent started: $URL ($PX)   (Ctrl+C to stop)"
if ($DRY) echo "$NOW -dry: nothing will be posted"

while (1)
  set more = 1
  while ($more)
    set more = 0
    set REPORT = 0
    set NOW = `date '+%Y-%m-%d %H:%M:%S'`
    rm -f "$HDR" "$BODY"
    set CODE = `curl -s -m 30 -D "$HDR" -o "$BODY" -w '%{http_code}' -H "Authorization: Bearer $TOK" "$URL/api/teams/next"`
    if ("$CODE" == "") set CODE = 000
    set MSG = ""
    if ("$CODE" == "204") then
      set LAST = ""
    else if ("$CODE" == "200") then
      set LAST = ""
      set ID = `grep -i '^X-Teams-Id:' "$HDR" | sed 's/^[^:]*: *//' | tr -d ' \r\n'`
      set TO = `grep -i '^X-Teams-To:' "$HDR" | sed 's/^[^:]*: *//' | tr -d ' \r\n'`
      if ("$ID" == "" || "$TO" == "") then
        set MSG = "answer without card id or recipient"
      else
        set HOOK = `grep -i '^X-Teams-Hook:' "$HDR" | head -1 | sed 's/^[^:]*: *//' | tr -d ' \r\n\t'`
        if ("$HOOK" == "" && -e "$WF") then
          set HOOK = `grep -i "^${TO}=" "$WF" | head -1 | cut -d= -f2- | tr -d ' \r\n\t'`
        endif
        if ("$HOOK" == "") then
          if ($DRY) then
            echo "$NOW no webhook for $TO (set it in Admin > Teams) : would be skipped"
          else
            set JSON = '{"results":[{"id":'$ID',"ok":false,"skip":true,"error":"no webhook for this person"}]}'
            set REPORT = 1
            set more = 1
            echo "$NOW skipped card $ID for $TO (no webhook: set it in Admin > Teams)"
          endif
        else if ($DRY) then
          echo "$NOW would post card $ID to $TO"
        else
          rm -f "$TMP.err" "$TMP.code"
          ( curl -sS -m 30 -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data-binary "@$BODY" "$HOOK" > "$TMP.code" ) >& "$TMP.err"
          set PC = `cat "$TMP.code"`
          if ("$PC" == "") set PC = 000
          if ("$PC" == "200" || "$PC" == "201" || "$PC" == "202") then
            set JSON = '{"results":[{"id":'$ID',"ok":true}]}'
            set more = 1
            echo "$NOW posted card $ID to $TO"
          else
            set CERR = `tr '\r\n"' '   ' < "$TMP.err" | sed 's/  */ /g' | cut -c1-180`
            set JSON = '{"results":[{"id":'$ID',"ok":false,"error":"Teams answered HTTP '$PC' '"$CERR"'"}]}'
            echo "$NOW FAILED card $ID to $TO (Teams answered HTTP $PC $CERR)"
          endif
          set REPORT = 1
        endif
      endif
    else if ("$CODE" == "401") then
      echo "$NOW The dashboard refused the token. Use the same value as on the dashboard host ($TF). Stopped."
      set EXIT = 1
      goto done
    else if ("$CODE" == "503") then
      set MSG = "the dashboard has no token (it was started without SKILL_MAIL_TOKEN_FILE)"
    else if ("$CODE" == "409") then
      set MSG = "the dashboard is not in Teams agent mode (SKILL_TEAMS=agent): restart it with the updated run_skill_dashboard.csh"
    else if ("$CODE" == "000") then
      set MSG = "cannot reach $URL"
    else
      set MSG = "unexpected answer HTTP $CODE"
    endif
    if ($REPORT) then
      echo "$JSON" > "$PAY"
      set R2 = `curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' --data-binary "@$PAY" "$URL/api/teams/result"`
      if ("$R2" != "200") then
        sleep 3
        set R2 = `curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' --data-binary "@$PAY" "$URL/api/teams/result"`
      endif
      if ("$R2" != "200") then
        echo "$NOW WARNING: could not report card $ID to the dashboard (HTTP $R2); it may be posted twice"
        set more = 0
      endif
    endif
    if ("$MSG" != "" && "$MSG" != "$LAST") echo "$NOW $MSG (will keep trying)"
    set LAST = "$MSG"
  end
  if ($ONCE) goto done
  sleep $EVERY
end

done:
rm -f "$HDR" "$BODY" "$PAY" "$TMP.err" "$TMP.code"
if ($?SKILL_AGENT_PIDFILE) then
  rm -f "$SKILL_AGENT_PIDFILE"
endif
exit $EXIT