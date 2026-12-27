"""Remote command sandbox (L2) and account sandbox check (L1).

L2 wraps an already-validated command in bubblewrap or systemd-run on the
remote host. Mode comes from the operator env SSH_SANDBOX_MODE:
off (default) | readonly | limited. If the remote has neither engine,
the wrapper exits 127 with a clear error instead of running unsandboxed.
"""

from __future__ import annotations

import os
import shlex

SANDBOX_MODES = {"off", "readonly", "limited"}


def sandbox_mode() -> str:
    mode = os.getenv("SSH_SANDBOX_MODE", "off").strip().lower()
    return mode if mode in SANDBOX_MODES else "off"


def wrap_command(command: str, mode: str | None = None) -> str:
    """Wrap *command* for sandboxed remote execution (mode != off)."""
    mode = mode or sandbox_mode()
    if mode == "off":
        return command
    engine = os.getenv("SSH_SANDBOX_ENGINE", "auto").strip().lower()
    inner = shlex.quote(command)

    bwrap_args = [
        "bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
        "--tmpfs", "/tmp", "--unshare-pid", "--die-with-parent",
    ]
    if mode == "limited":
        # Writable current directory on top of the read-only root.
        bwrap_args += ["--bind", ".", "."]
    bwrap = " ".join(bwrap_args) + f" /bin/sh -c {inner}"

    systemd_args = [
        "systemd-run", "--scope", "--quiet",
        "-p", "ProtectSystem=strict", "-p", "PrivateTmp=yes",
        "-p", "NoNewPrivileges=yes", "-p", "ProtectHome=read-only",
    ]
    if mode == "limited":
        systemd_args += [
            "-p", "MemoryMax=1G", "-p", "CPUQuota=100%",
            "-p", "TasksMax=256", "-p", "ReadWritePaths=.",
        ]
    systemd = " ".join(systemd_args) + f" /bin/sh -c {inner}"

    if engine == "bwrap":
        return bwrap
    if engine in {"systemd-run", "systemd"}:
        return systemd
    return (
        "if command -v bwrap >/dev/null 2>&1; then "
        f"exec {bwrap}; "
        "elif command -v systemd-run >/dev/null 2>&1; then "
        f"exec {systemd}; "
        "else echo 'ssh-licco sandbox: neither bwrap nor systemd-run "
        "available on remote; refusing to run unsandboxed' >&2; exit 127; fi"
    )


# Fixed read-only probe for the L1 account sandbox check. No caller input
# is interpolated. Markers make parsing robust across distros.
SANDBOX_CHECK_COMMAND = (
    "echo LICCO_UID=$(id -u); "
    "echo LICCO_USER=$(id -un); "
    "echo LICCO_GROUPS=$(id -Gn); "
    "echo LICCO_HOME_PERMS=$(stat -c %a \"$HOME\" 2>/dev/null || echo unknown); "
    "if sudo -n true 2>/dev/null; then echo LICCO_SUDO=passwordless; "
    "elif sudo -n -l >/dev/null 2>&1; then echo LICCO_SUDO=limited; "
    "else echo LICCO_SUDO=none; fi; "
    "command -v bwrap >/dev/null 2>&1 && echo LICCO_BWRAP=yes || echo LICCO_BWRAP=no; "
    "command -v systemd-run >/dev/null 2>&1 && echo LICCO_SYSTEMD=yes || echo LICCO_SYSTEMD=no"
)


def parse_sandbox_check(output: str) -> dict:
    """Parse probe output into a score (0-100) and findings."""
    values = {}
    for line in output.splitlines():
        if line.startswith("LICCO_") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    findings: list[str] = []
    score = 100

    uid = values.get("LICCO_UID", "")
    if uid == "0":
        score -= 50
        findings.append("CRITICAL: logging in as root; use a dedicated non-root account")
    groups = values.get("LICCO_GROUPS", "")
    if any(g in groups.split() for g in ("sudo", "wheel", "docker")):
        score -= 20
        findings.append(f"account is in a privileged group ({groups}); "
                        "docker group is root-equivalent")
    sudo = values.get("LICCO_SUDO", "none")
    if sudo == "passwordless":
        score -= 30
        findings.append("passwordless sudo: sandbox is effectively root")
    elif sudo == "limited":
        score -= 10
        findings.append("sudo available; restrict sudoers to specific commands")
    perms = values.get("LICCO_HOME_PERMS", "")
    if perms.isdigit() and int(perms[-1]) > 0:
        score -= 5
        findings.append(f"home directory is world-accessible (mode {perms})")
    if values.get("LICCO_BWRAP") != "yes" and values.get("LICCO_SYSTEMD") != "yes":
        findings.append("no bwrap/systemd-run on remote: L2 command sandbox unavailable")
    return {
        "score": max(0, score),
        "uid": uid,
        "user": values.get("LICCO_USER", ""),
        "groups": groups,
        "sudo": sudo,
        "bwrap": values.get("LICCO_BWRAP") == "yes",
        "systemd_run": values.get("LICCO_SYSTEMD") == "yes",
        "findings": findings,
    }
