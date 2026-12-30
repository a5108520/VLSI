# Skill Dashboard — Automated Data Backup

This branch holds automated, **sanitized** backups of the Skill Dashboard database (`skill.db`) and readable CSV snapshots (`snapshot/`).

- **Secrets excluded:** `teams_webhook`, `mail_outbox`, `teams_outbox`, and `mail_state` are purged and physically removed via `VACUUM` before every commit.
- **Inspect history:** `git log -p -- snapshot/` shows human-readable line-by-line diffs of skills, levels, goals, notes, targets, and assignments.
- **Restore `skill.db`:** Stop the dashboard server, copy `skill.db` from any commit on this branch to `<DATA_DIR>/skill.db`, restart, and re-enter personal Teams webhook URLs in **Admin > Teams**.
