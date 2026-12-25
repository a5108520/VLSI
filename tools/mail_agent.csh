#!/bin/csh -f
# Skill Dashboard mail agent for csh. Needs only csh, curl and sendmail (no Node).
# Run it on the host where sendmail works:      csh tools/mail_agent.csh
# It fetches the queued mails from the dashboard (SKILL_MAIL=agent), sends each with sendmail and reports the result.
# It checks again every minute. Stop it with Ctrl+C. To keep it running after you log out:
#     nohup csh tools/mail_agent.csh >& ~/skill_mail_agent.log &        (stop it later with: pkill -f mail_agent.csh)
# Options:  -dry   show what would be sent, send nothing (the mails stay queued)      -once   one pass, then stop
# Settings (all optional): SKILL_URL (default below), SKILL_MAIL_TOKEN_FILE (default ~/.skill_mail_token), SKILL_SENDMAIL.
# Run only ONE copy at a time, otherwise a mail can be sent twice.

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
      echo "usage: csh mail_agent.csh [-dry] [-once]"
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

# --- sendmail
set SM = ""
if ($?SKILL_SENDMAIL) then
  set SM = "$SKILL_SENDMAIL"
endif
if ("$SM" == "") then
  foreach d ($path /usr/sbin /usr/lib /usr/libexec)
    if (-x "$d/sendmail") then
      set SM = "$d/sendmail"
      break
    endif
  end
endif
if ("$SM" == "" && $DRY == 0) then
  echo "sendmail was not found. Set SKILL_SENDMAIL to its full path."
  exit 1
endif

set TMP = "/tmp/skill_mail_agent.$$"
set HDR = "$TMP.hdr"
set BODY = "$TMP.body"
set ERRF = "$TMP.err"
set PAY = "$TMP.pay"
set EXIT = 0
set LAST = ""
onintr done

set NOW = `date '+%Y-%m-%d %H:%M:%S'`
echo "$NOW mail agent started: $URL   (Ctrl+C to stop)"
if ($DRY) echo "$NOW -dry: nothing will be sent"

while (1)
  set more = 1
  while ($more)
    set more = 0
    set NOW = `date '+%Y-%m-%d %H:%M:%S'`
    rm -f "$HDR" "$BODY"
    set CODE = `curl -s -m 30 -D "$HDR" -o "$BODY" -w '%{http_code}' -H "Authorization: Bearer $TOK" "$URL/api/mail/next"`
    if ("$CODE" == "") set CODE = 000
    set MSG = ""
    if ("$CODE" == "204") then
      set LAST = ""
    else if ("$CODE" == "200") then
      set LAST = ""
      set ID = `grep -i '^X-Mail-Id:' "$HDR" | sed 's/^[^:]*: *//' | tr -d ' \r\n'`
      set TO = `grep -i '^X-Mail-To:' "$HDR" | sed 's/^[^:]*: *//' | tr -d ' \r\n'`
      if ("$ID" == "" || "$TO" == "") then
        set MSG = "answer without mail id or recipient"
      else if ($DRY) then
        echo "$NOW would send mail $ID to $TO"
      else
        $SM -i "$TO" < "$BODY" >& "$ERRF"
        set RC = $status
        if ($RC == 0) then
          set JSON = '{"results":[{"id":'$ID',"ok":true}]}'
        else
          set ERRTXT = `head -c 200 "$ERRF" | tr -cd 'A-Za-z0-9 ._:@/-'`
          set JSON = '{"results":[{"id":'$ID',"ok":false,"error":"sendmail exit '$RC' '"$ERRTXT"'"}]}'
        endif
        echo "$JSON" > "$PAY"
        set R2 = `curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' --data-binary "@$PAY" "$URL/api/mail/result"`
        if ("$R2" != "200") then
          sleep 3
          set R2 = `curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' --data-binary "@$PAY" "$URL/api/mail/result"`
        endif
        if ($RC == 0) then
          echo "$NOW sent mail $ID to $TO"
          set more = 1
        else
          echo "$NOW FAILED mail $ID to $TO (sendmail exit $RC): $ERRTXT"
        endif
        if ("$R2" != "200") then
          echo "$NOW WARNING: could not report mail $ID to the dashboard (HTTP $R2); it may be sent twice"
          set more = 0
        endif
      endif
    else if ("$CODE" == "401") then
      echo "$NOW The dashboard refused the token. Use the same value as on the dashboard host ($TF). Stopped."
      set EXIT = 1
      goto done
    else if ("$CODE" == "503") then
      set MSG = "the dashboard has no token (it was started without SKILL_MAIL_TOKEN_FILE)"
    else if ("$CODE" == "409") then
      set MSG = "the dashboard is not in agent mode (SKILL_MAIL=agent): restart it with the updated run_skill_dashboard.csh"
    else if ("$CODE" == "000") then
      set MSG = "cannot reach $URL"
    else
      set MSG = "unexpected answer HTTP $CODE"
    endif
    if ("$MSG" != "" && "$MSG" != "$LAST") echo "$NOW $MSG (will keep trying)"
    set LAST = "$MSG"
  end
  if ($ONCE) goto done
  sleep $EVERY
end

done:
rm -f "$HDR" "$BODY" "$ERRF" "$PAY"
exit $EXIT