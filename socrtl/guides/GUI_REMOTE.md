# Working on a remote Linux server

The design can stay on a Linux server while you use only the local app. **File > Connect to Server…** starts SoC Builder on the server over SSH, forwards a local port to it, and switches this window to the remote design. Nothing has to be installed on the server.

## Before the first connection (once per user and server)

**SSH key login** (a password cannot be typed in the app):

1. Make a key: `ssh-keygen -t rsa -b 4096` (Enter to accept; an RSA key works with old and new servers).
2. Copy it to the server: `ssh-copy-id user@server`, or in Windows PowerShell:

```
type $env:USERPROFILE\.ssh\id_rsa.pub | ssh user@server "cat >> ~/.ssh/authorized_keys"
```

Then:

- `ssh` must be on PATH (built into Windows 10 / 11).
- New host keys are accepted on first use. Older servers that only offer `ssh-rsa` (OpenSSH 5 / 6, for example RHEL 6 / 7) are accepted too.
- **The server**: any x86_64 Linux (RHEL / Alma / Rocky 7, 8, 9, ...; Linux kernel 3.2 or newer) with about 400 MB free in the chosen install folder (the pre-flight check measures free space on the target install directory `$B`—walking up to its nearest existing parent—rather than unconditionally checking `$HOME`, so a small home directory will not block installing on a project disk) and any login shell (sh, bash, csh, tcsh, zsh). No Python, GHDL, Yosys, glibc version or package is needed there.
- **Not supported**: RHEL / CentOS 6 (kernel 2.6.32). The app says so after its first check.

If something is missing, the dialog says so and how to fix it.

## Connect (Linux server, one click)

1. **File > Connect to Server…** → **Linux server (SSH)**.
2. **Server** (for example `linux-srv01`), optionally **User** (default: the same as here).
3. **Project**: the path of the `project.yaml` on the server, for example `/proj/my_soc/project.yaml`.
4. Press **Connect** (or Enter in *Project*).

The dialog shows each step: checking the server, copying (with a percentage), installing, starting, compiling. The first open compiles the design on the server (into the server user's `~/.cache/socbuilder`); later opens reuse it. Then this window shows the remote design.

### Advanced

- **Folder on the server**: where the copy of SoC Builder goes, instead of `~/.socbuilder-server` (for example a project disk when your home is small; disk space is checked on this folder rather than `$HOME`).
- **Installed SoC Builder**: use an existing install on the server instead of copying one—either its command / full path, or an **LSF / farm / grid wrapper command** such as:

  ```
  bs -os RHEL8 -M 64000 -R "rusage[mem=64000]" /path/to/socbuilder
  ```

  (Shell metacharacters such as `; & | ` $ > < ( )` are refused for safety.)

### Environment variables (large SoCs & shared disks)

Set these on the Linux host (or in your wrapper script / shell profile) when working with very large designs or NFS/SMB shares:

| Variable | Default | Purpose |
|---|---|---|
| `SOCBUILDER_COMPILE_TIMEOUT` | `900` (seconds) | Compile worker timeout in seconds (positive integer). Raise this for very large SoCs whose elaboration takes longer than 15 minutes. |
| `SOCBUILDER_DB` | `<project>/db/design.db` (app) / `./.socrtl/design.db` (CLI) | Override the design database path—for example `/tmp/$USER/design.db` on a local disk to avoid SQLite locking on NFS/SMB shares. Honored by both CLI commands and `socbuilder app`. |

## What is copied to the server

On the first connection the app copies SoC Builder into your home there, over the same SSH login (no root, no internet needed on the server):

| Folder | What | When |
|---|---|---|
| `~/.socbuilder-server/rt-<id>/` | The runtime: its own Python 3.12, SoC Builder's dependencies, GHDL for VHDL, `yowasp-yosys` for offline equivalence checks, and its own C runtime (the server's glibc does not matter and is never changed). About 60 MB to copy, 350 MB unpacked | once; again only when the dependencies change |
| `~/.socbuilder-server/code-<id>/` | This app's own version of SoC Builder and its GUI (about 3 MB) | again after an update of the local app, so the server runs exactly the local version |

Older copies are removed (the last 3 versions / 2 runtimes are kept). To remove SoC Builder from a server, delete that folder. Nothing outside it is touched.

The runtime comes from the release; without it the app builds it once on this computer (downloads about 70 MB).

## While connected

- The menu bar shows a **remote: server** badge. You work on the server's project and its files (the design is compiled and edited there). Files and folders you browse in the app (*Open recipe file…*, IP Catalog *＋ Catalog…* / New IP *Browse…*, Problems Waivers *Browse file…* / *Attach file…*) are on the server.
- The server side listens on the server's 127.0.0.1 only, and stops when you disconnect, close the app, or the network drops.

## Back to local, other connections

- **← back to local** in the badge returns this window to the local design.
- **File > Connect to Server…** lists **Open connections** with **Open** and **Disconnect**, and **Recent** servers / projects (stored in the browser; click one to fill the form).

## By URL

For a SoC Builder server you can already reach: an SSH tunnel you opened, VS Code port forwarding, or a reachable host.

1. **File > Connect to Server…** → **By URL**.
2. Type the **URL** and press **Check**: it shows the server's version, project and top; a version different from the local one is flagged.
3. Press **Open remote design**.

To tunnel by hand: `ssh -L 8765:127.0.0.1:8765 host`, run `socbuilder serve` on the host, then use `http://127.0.0.1:8765/` as the URL.

## Security

Starting ssh and probing URLs are answered only for a browser on this machine (refused for any other).

## Alternatives

- Work through the SMB share from the Windows app: see the Windows part of [Getting started](help:gui-start).
- When VHDL does not work on an old Linux host, the Windows app or Connect to Server (which brings its own GHDL and C runtime) avoids the problem.
