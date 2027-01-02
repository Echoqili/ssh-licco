"""Human approval (HITL) for high-risk MCP tool calls.

The caller is an AI; parameters it supplies (e.g. confirm_dangerous) are
not authorization. Approval comes from the operator, via MCP elicitation
when the client supports it, otherwise via a one-time local approval page
whose URL is never returned to the caller. No channel = denied.

Default mode is high-risk (R2 requires approval). Operators can set
SSH_APPROVAL_MODE=off|high-risk|all-writes in the MCP env.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# R0 read-only, R1 ordinary write, R2 high-risk, R3 hard-blocked elsewhere.
_READONLY_COMMANDS = {
    "ls", "cat", "head", "tail", "grep", "egrep", "fgrep", "find", "df",
    "du", "free", "ps", "top", "htop", "uptime", "whoami", "id", "pwd",
    "echo", "printf", "date", "hostname", "uname", "env", "printenv",
    "which", "whereis", "stat", "file", "wc", "sort", "uniq", "cut",
    "awk", "sed", "journalctl", "dmesg", "ss", "netstat", "ip", "ping",
    "dig", "nslookup", "curl", "wget", "history", "lsblk", "mount",
    "crontab", "systemctl", "service", "docker", "podman", "kubectl",
    # Interpreters and package managers are intentionally NOT read-only.
    "git",
}

# fd duplication / close (2>&1, >&2, 1>&2, 2>&-). The '&' is not a separator.
_FD_DUP_RE = re.compile(r"\d*(?:>>?|<<?)&(?:\d+|-)")
# &>file / &>>file redirects both streams; keep '&' from splitting commands.
_AMP_REDIRECT_RE = re.compile(r"&>>?")
_COMPOSE_VALUE_FLAGS = {
    "-f", "--file", "-p", "--project-name", "--project-directory",
    "--env-file", "--profile", "--ansi", "--progress", "--parallel",
}
_COMPOSE_READONLY = {"version", "ps", "logs", "images", "config"}
_COMPOSE_WRITE = {"up", "down", "restart", "stop", "start", "build", "pull"}
_WRITE_COMMANDS = {
    "cp", "mv", "touch", "mkdir", "tee", "chmod", "chown", "ln",
    "install", "rsync", "scp", "tar", "zip", "unzip", "gzip", "gunzip",
}
_HIGH_RISK_COMMANDS = {
    "kill", "pkill", "killall", "useradd", "usermod", "userdel",
    "groupadd", "iptables", "ip6tables", "ufw", "firewall-cmd",
    "apt", "apt-get", "yum", "dnf", "apk", "brew", "modprobe",
    "sysctl", "fdisk", "parted", "mkfs", "dd", "crontab",
}


def _base_command(command: str) -> tuple[str, list[str]]:
    parts = command.strip().split()
    if parts and parts[0] == "sudo":
        parts = parts[1:]
        while parts and parts[0].startswith("-"):
            parts = parts[1:]
    if not parts:
        return "", []
    return parts[0].rsplit("/", 1)[-1], parts[1:]


def _protect_fd_redirects(command: str) -> tuple[str, list[str]]:
    """Replace fd redirects so '&' is not treated as a command separator."""
    held: list[str] = []

    def hold(match: re.Match[str]) -> str:
        held.append(match.group(0))
        return f"\x00{len(held) - 1}\x00"

    protected = _FD_DUP_RE.sub(hold, command)
    protected = _AMP_REDIRECT_RE.sub(hold, protected)
    return protected, held


def _restore_fd_redirects(piece: str, held: list[str]) -> str:
    for i, orig in enumerate(held):
        piece = piece.replace(f"\x00{i}\x00", orig)
    return piece


def _without_fd_dups(command: str) -> str:
    """Drop fd duplication so 2>&1 is not mistaken for a file write."""
    return _FD_DUP_RE.sub(" ", command)


def _split_commands(command: str) -> list[str]:
    """Split a shell string on command separators (conservative)."""
    protected, held = _protect_fd_redirects(command)
    parts: list[str] = []
    for raw in re.split(r"(?:;|&&|\|\||\n|[|&])", protected):
        piece = _restore_fd_redirects(raw.strip(), held)
        if piece:
            parts.append(piece)
    return parts


def _compose_args(base: str, rest: list[str]) -> list[str] | None:
    """Return compose argv after the tool name, or None if not compose."""
    if base == "docker-compose":
        return rest
    if base in {"docker", "podman"} and rest and rest[0] == "compose":
        return rest[1:]
    return None


def _compose_subcommand(args: list[str]) -> str:
    i = 0
    while i < len(args):
        token = args[i]
        if token == "--":
            i += 1
            break
        if token in _COMPOSE_VALUE_FLAGS:
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        return token
    return args[i] if i < len(args) else ""


def _compose_has_volumes_flag(args: list[str]) -> bool:
    return any(a in {"-v", "--volumes"} or a.startswith("--volumes=") for a in args)


def classify_risk(tool: str, args: dict) -> tuple[int, list[str], str]:
    """Return (level, reasons, category) for a tool call. Fail-safe: R2."""
    args = args or {}
    action = str(args.get("action") or args.get("direction") or "")

    if tool == "ssh_execute":
        command = str(args.get("command", ""))
        subs = _split_commands(command)
        if len(subs) > 1:
            worst = (0, [], f"execute:{_base_command(command)[0] or 'unknown'}")
            for sub in subs:
                level, reasons, cat = classify_risk("ssh_execute", {
                    "command": sub,
                    "use_sudo": args.get("use_sudo"),
                    "background": args.get("background"),
                })
                if level > worst[0]:
                    worst = (level, list(reasons), cat)
                elif level == worst[0] and reasons:
                    chosen = cat if (cat in _NEVER_GRANT and worst[2] not in _NEVER_GRANT) else worst[2]
                    worst = (level, worst[1] + reasons, chosen)
            return worst
        base, rest = _base_command(command)
        category = f"execute:{base or 'unknown'}"
        if args.get("use_sudo") or command.strip().startswith("sudo"):
            return 2, ["sudo execution"], "execute:sudo"
        if args.get("background"):
            return 2, ["background task"], "execute:background"
        # Credential material / cloud metadata access is never read-only.
        # The policy layer hard-blocks these in every security level;
        # approval is the safety net if the operator opted in to
        # privileged commands. Keep in sync with security.DANGEROUS_KEYWORDS.
        credential_markers = (
            "/etc/shadow", "/etc/gshadow", "/.ssh/", "id_rsa",
            "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys",
            ".aws/credentials", ".gnupg/", "169.254.169.254",
            "169.254.170.2", "metadata.google.internal", "fd00:ec2::254",
        )
        if any(m in command for m in credential_markers):
            return 2, ["credential path access"], "execute:credential-access"
        # Interpreter inline code is unchecked code execution, not a
        # read-only command, even though the interpreter itself is common.
        inline_flags = {
            "python": {"-c"}, "python3": {"-c"},
            "node": {"-e", "--eval"}, "nodejs": {"-e", "--eval"},
            "ruby": {"-e"}, "perl": {"-e", "-E"}, "php": {"-r"},
        }.get(base, set())
        if inline_flags and any(
            a in inline_flags or any(a.startswith(f + "=") for f in inline_flags)
            for a in rest
        ):
            return 2, [f"{base} inline code execution"], "execute:inline-code"
        # Equivalent-deletion tools (rm by another name).
        if base in {"shred", "truncate"}:
            return 2, [f"equivalent deletion: {base}"], "execute:delete-equivalent"
        # Writes into persistence locations (shell rc, autostart, cron...).
        # Keep this list in sync with security._SENSITIVE_WRITE_*; the
        # policy layer hard-blocks these in strict/balanced, approval is
        # the safety net for relaxed mode.
        persistence = (
            ".bashrc", ".bash_profile", ".bash_login", ".bash_aliases",
            ".profile", ".zshrc", ".zprofile", ".zshenv", ".zlogin",
            ".pam_environment", "authorized_keys", ".config/autostart",
            ".config/systemd", "/etc/cron", "/var/spool/cron",
            "/etc/sudoers", "/etc/systemd", "/etc/profile.d",
        )
        # Only the destination counts: copying ~/.bashrc *out* for backup
        # is a read, copying *onto* it is persistence.
        write_targets = re.findall(r">>?\s*([^\s;|&]+)", _without_fd_dups(command))
        if base == "tee" or (
            base == "sed" and any(a.startswith("-i") for a in rest)
        ):
            write_targets += [a for a in rest if not a.startswith("-")]
        elif base in {"cp", "mv", "install", "ln"}:
            dests = [a for a in rest if not a.startswith("-")]
            write_targets += dests[-1:]
        elif base == "dd":
            write_targets += [a[3:] for a in rest if a.startswith("of=")]
        if any(p in t for t in write_targets for p in persistence):
            return 2, ["write to persistence location"], "execute:persistence-write"
        if base in _HIGH_RISK_COMMANDS:
            # crontab -l and mount (list) are read-only.
            if base == "crontab" and "-l" in rest:
                return 0, [], category
            return 2, [f"high-risk command: {base}"], category
        compose_args = _compose_args(base, rest)
        if compose_args is not None:
            sub = _compose_subcommand(compose_args)
            if not sub and any(a in {"-v", "--version"} for a in compose_args):
                return 0, [], category
            if (
                sub in {"rm", "prune"}
                or "prune" in compose_args
                or (sub == "down" and _compose_has_volumes_flag(compose_args))
            ):
                return 2, [f"compose destructive: {sub or 'unknown'}"], category
            if sub in _COMPOSE_READONLY:
                return 0, [], category
            if sub in _COMPOSE_WRITE:
                return 1, [f"compose state change: {sub}"], category
            return 2, [f"unclassified command: {base}"], category
        if base in {"docker", "podman"} and rest:
            destructive_docker = (
                rest[0] in {"run", "create", "exec", "rm", "rmi", "build", "pull", "push"}
                or "prune" in rest
                or (rest[0] in {"system", "container", "image", "volume", "network"}
                    and any(a in {"rm", "rmi", "reset"} for a in rest))
            )
            if destructive_docker:
                return 2, [f"docker destructive: {' '.join(rest[:3])}"], category
        if base in {"apt", "apt-get", "yum", "dnf", "pip", "pip3", "npm"} and any(
            a in {"install", "remove", "uninstall", "upgrade", "update"} for a in rest
        ):
            return 2, ["package management"], category
        if re.search(r">>?\s*\S", _without_fd_dups(command)) or base in _WRITE_COMMANDS:
            return 1, ["writes to remote filesystem"], category
        if base == "sed" and any(a.startswith("-i") for a in rest):
            return 1, ["in-place edit"], category
        if base == "systemctl" and any(
            a in {"start", "stop", "restart", "enable", "disable", "reload"}
            for a in rest
        ):
            return 1, ["service state change"], category
        if base == "systemctl" and any(
            a in {"mask", "unmask", "daemon-reload", "daemon-reexec", "isolate", "edit"}
            for a in rest
        ):
            return 2, ["systemctl high-risk state change"], category
        if base == "git" and rest:
            if rest[0] == "push" and any(
                a in {"--force", "-f", "--force-with-lease"} or a.startswith("--force")
                for a in rest
            ):
                return 2, ["git force push"], category
            if rest[0] == "reset" and any(a in {"--hard", "-f"} for a in rest):
                return 2, ["git reset --hard"], category
            if rest[0] == "clean" and any(
                a == "--force" or (a.startswith("-") and "f" in a[1:]) for a in rest
            ):
                return 2, ["git clean -f"], category
        if base in _READONLY_COMMANDS:
            return 0, [], category
        return 2, [f"unclassified command: {base or '(empty)'}"], category

    if tool == "ssh_connect":
        if args.get("host") and not args.get("name"):
            return 2, ["connect to a new host"], "connect:new-host"
        return 0, [], "connect:saved"

    if tool == "ssh_disconnect":
        return 0, [], "disconnect"

    if tool == "ssh_file_transfer":
        direction = str(args.get("direction", "upload"))
        if direction in {"download", "list", "stat"}:
            return 0, [], f"file:{direction}"
        if direction in {"delete", "remote_copy"}:
            return 2, [f"file {direction}"], f"file:{direction}"
        return 1, [f"file {direction}"], f"file:{direction}"

    if tool == "ssh_host":
        if action in {"list", "get", "show", ""}:
            return 0, [], "host:list"
        if action in {"add", "update"}:
            return 2, ["persist host credentials"], f"host:{action}"
        return 1, [f"host {action}"], f"host:{action}"

    if tool == "ssh_docker":
        if action in {"ps", "images", "logs", "inspect", "stats", "status"}:
            return 0, [], f"docker:{action}"
        if action in {"start", "stop", "restart"}:
            return 1, [f"docker {action}"], f"docker:{action}"
        return 2, [f"docker {action or 'unknown'}"], f"docker:{action or 'unknown'}"

    if tool == "ssh_generate_key":
        if args.get("save_path"):
            return 2, ["save private key to disk"], "key:save"
        return 0, [], "key:generate"

    if tool == "ssh_session":
        if action in {"list", "capture", "status", ""}:
            return 0, [], f"session:{action or 'list'}"
        return 1, [f"session {action}"], f"session:{action}"

    if tool == "ssh_process":
        if action in {"status", "list", "tunnel_list", "tunnel_close", "sandbox_check"}:
            return 0, [], f"process:{action}"
        return 2, [f"process {action or 'unknown'}"], f"process:{action or 'unknown'}"

    return 2, [f"unclassified tool: {tool}"], f"{tool}:unknown"


# Categories that may never be session-granted (always ask).
_NEVER_GRANT = {"execute:sudo", "execute:background", "file:delete",
                "process:tunnel_open", "process:stop", "process:kill",
                "execute:inline-code", "execute:delete-equivalent",
                "execute:persistence-write", "execute:credential-access"}


class ApprovalManager:
    def __init__(self, audit=None, logger=None):
        mode = os.getenv("SSH_APPROVAL_MODE", "high-risk").strip().lower()
        self.mode = mode if mode in {"off", "high-risk", "all-writes"} else "high-risk"
        try:
            self.timeout = max(5, int(os.getenv("SSH_APPROVAL_TIMEOUT", "120")))
        except ValueError:
            self.timeout = 120
        self.open_browser = os.getenv(
            "SSH_APPROVAL_OPEN_BROWSER", "true"
        ).strip().lower() not in {"0", "false", "no", "off"}
        self._audit = audit
        self._logger = logger
        self._session_grants: set[str] = set()

    def needs_approval(self, level: int, category: str) -> bool:
        if self.mode == "off":
            return False
        if category in self._session_grants:
            return False
        threshold = 1 if self.mode == "all-writes" else 2
        return level >= threshold

    def _log(self, action: str, tool: str, level: int, reasons: list[str],
             digest: str, result: str) -> None:
        if self._audit:
            from .audit_logger import AuditEventType

            self._audit.log(
                event_type=AuditEventType.COMMAND_EXECUTE,
                username="operator",
                host="-",
                action=f"approval:{action}:{tool}",
                result=result,
                details={"risk_level": level, "reasons": reasons,
                         "request_hash": digest},
            )

    async def request(self, ctx: Any, tool: str, args: dict,
                      level: int, reasons: list[str], category: str) -> bool:
        digest = hashlib.sha256(
            json.dumps([tool, args], sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        summary = self._summary(tool, args)
        self._log("requested", tool, level, reasons, digest, "pending")

        decision = await self._via_elicitation(ctx, summary, level, reasons, category)
        channel = "elicitation"
        if decision is None:  # unavailable -> local page
            channel = "local-page"
            decision = await self._via_local_page(summary, level, reasons, category)
        approved, grant = decision
        if approved and grant and category not in _NEVER_GRANT:
            self._session_grants.add(category)
            self._log("session_grant", tool, level, reasons, digest, category)
        self._log("approved" if approved else "denied", tool, level, reasons,
                  digest, channel)
        return approved

    @staticmethod
    def _summary(tool: str, args: dict) -> str:
        safe = {k: ("***" if re.search(r"(?i)password|token|secret", k) else v)
                for k, v in (args or {}).items()}
        text = json.dumps(safe, ensure_ascii=False, default=str)
        return f"{tool} {text[:500]}"

    async def _via_elicitation(self, ctx, summary, level, reasons, category):
        """Return (approved, grant), or None if elicitation is unavailable.

        A user decline/cancel is a decision, not unavailability: it returns
        (False, False) and never falls through to the local page.
        """
        session = getattr(ctx, "session", None)
        elicit = getattr(session, "elicit_form", None)
        if elicit is None:
            return None
        try:
            from mcp.types import (
                ClientCapabilities,
                ElicitationCapability,
                FormElicitationCapability,
            )

            check = getattr(session, "check_client_capability", None)
            if check is not None and not check(ClientCapabilities(
                elicitation=ElicitationCapability(form=FormElicitationCapability())
            )):
                return None
        except Exception:
            pass  # capability probe is best-effort; the call itself decides
        message = (
            f"Approve high-risk operation (R{level})?\n{summary}\n"
            f"Reasons: {', '.join(reasons) or 'policy'}"
        )
        schema = {
            "type": "object",
            "properties": {
                "approve": {"type": "boolean", "title": "Approve this operation"},
                "session_grant": {
                    "type": "boolean",
                    "title": "Allow this category for the rest of the session",
                },
            },
            "required": ["approve"],
        }
        try:
            result = await asyncio.wait_for(elicit(message, schema), self.timeout)
        except Exception:
            return None
        if getattr(result, "action", None) != "accept":
            return (False, False)
        content = getattr(result, "content", None) or {}
        return (bool(content.get("approve")), bool(content.get("session_grant")))

    async def _via_local_page(self, summary, level, reasons, category):
        token = secrets.token_urlsafe(24)
        outcome: dict[str, Any] = {}
        done = threading.Event()
        page = self._page_html(summary, level, reasons, category, token, self.timeout)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # keep stderr clean
                pass

            def do_GET(self):
                if self.path != f"/approve/{token}":
                    self.send_response(404); self.end_headers(); return
                body = page.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.path != f"/approve/{token}":
                    self.send_response(404); self.end_headers(); return
                length = int(self.headers.get("Content-Length", 0))
                form = self.rfile.read(length).decode(errors="replace")
                outcome["approved"] = "decision=approve" in form
                outcome["grant"] = "grant=on" in form
                body = b"<html><body>Decision recorded. You can close this tab.</body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done.set()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        url = f"http://127.0.0.1:{server.server_address[1]}/approve/{token}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # The URL goes to the operator only: stderr + browser, never to the
        # MCP caller, so the AI cannot approve its own request.
        print(f"[ssh-licco] Approval needed (R{level}): {summary}\n"
              f"[ssh-licco] Approve at: {url}", file=sys.stderr, flush=True)
        if self.open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            await asyncio.to_thread(done.wait, self.timeout)
        finally:
            server.shutdown()
            server.server_close()
        if not done.is_set():
            return (False, False)  # timeout = denied
        return (bool(outcome.get("approved")), bool(outcome.get("grant")))

    @staticmethod
    def _risk_badge_class(level: int) -> str:
        if level >= 2:
            return "r2"
        if level == 1:
            return "r1"
        return "r0"

    @staticmethod
    def _reason_chips(reasons) -> str:
        items = list(reasons) if reasons else ["policy"]
        return "".join(
            f'<span class="chip">{html.escape(str(item))}</span>'
            for item in items
        )

    @staticmethod
    def _page_html(summary, level, reasons, category, token, timeout=120) -> str:
        grant_box = "" if category in _NEVER_GRANT else (
            '<label class="grant-card">'
            '<input type="checkbox" name="grant">'
            "<span>本次会话内同类操作免审</span>"
            "</label>"
        )
        badge_class = ApprovalManager._risk_badge_class(int(level))
        chips = ApprovalManager._reason_chips(reasons)
        safe_summary = html.escape(summary)
        safe_token = html.escape(token, quote=True)
        safe_level = html.escape(str(level))
        try:
            timeout_sec = int(timeout)
        except (TypeError, ValueError):
            timeout_sec = 120
        if timeout_sec < 1:
            timeout_sec = 120
        css = """
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{min-height:100vh;background:#0b0f14;color:#e6edf3;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Noto Sans SC",sans-serif;
display:flex;justify-content:center;align-items:flex-start;padding:24px 16px}
.wrap{width:100%;max-width:640px}
.card{background:#12181f;border:1px solid #243040;border-radius:12px;padding:24px;
box-shadow:0 12px 40px rgba(0,0,0,.45)}
.badge{display:inline-block;font-weight:700;letter-spacing:.04em;padding:6px 14px;
border-radius:999px;font-size:15px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.badge.r2{background:#7f1d1d;color:#fecaca;border:1px solid #ef4444}
.badge.r1{background:#78350f;color:#fde68a;border:1px solid #f59e0b}
.badge.r0{background:#1e293b;color:#cbd5e1;border:1px solid #64748b}
h1{margin:14px 0 16px;font-size:22px;font-weight:700}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px}
.chip{background:#1c2633;border:1px solid #334155;color:#cbd5e1;border-radius:999px;
padding:4px 10px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
pre.summary{margin:0 0 20px;padding:14px;background:#070b10;border:1px solid #1f2a37;
border-radius:8px;color:#86efac;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
font-size:13px;line-height:1.5;white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere;
overflow-x:hidden;overflow-y:auto;max-height:240px}
.grant-card{display:flex;align-items:center;gap:10px;padding:12px 14px;margin-bottom:16px;
background:#0f1720;border:1px solid #2a3a4d;border-radius:8px;cursor:pointer}
.grant-card input{width:18px;height:18px;accent-color:#22c55e;flex:0 0 auto}
.actions{display:flex;gap:12px}
.btn{flex:1;font-size:16px;font-weight:700;padding:14px 16px;border-radius:8px;cursor:pointer}
.btn.approve{background:#16a34a;color:#fff;border:1px solid #16a34a}
.btn.deny{background:transparent;color:#f87171;border:2px solid #ef4444}
.btn:disabled{opacity:.45;cursor:not-allowed}
.meta{margin-top:16px;color:#94a3b8;font-size:12px;line-height:1.7}
.countdown{color:#fbbf24;font-variant-numeric:tabular-nums;margin:0 0 6px}
@media (max-width:640px){.card{padding:18px}.actions{flex-direction:column}h1{font-size:20px}}
"""
        js = f"""
(function(){{
  var left={timeout_sec};
  var el=document.getElementById("sec");
  var box=document.getElementById("countdown");
  if(!el)return;
  var t=setInterval(function(){{
    left-=1;
    if(left<=0){{
      el.textContent="0";
      if(box)box.textContent="已过期，自动拒绝";
      var buttons=document.querySelectorAll("button");
      for(var i=0;i<buttons.length;i++)buttons[i].disabled=true;
      clearInterval(t);
      return;
    }}
    el.textContent=String(left);
  }},1000);
}})();
"""
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>高危操作审核</title>
<style>{css}</style>
</head>
<body>
<main class="wrap">
<section class="card">
<div class="badge {badge_class}">R{safe_level}</div>
<h1>高危操作审核</h1>
<div class="chips">{chips}</div>
<pre class="summary">{safe_summary}</pre>
<form method="post" action="/approve/{safe_token}">
{grant_box}
<div class="actions">
<button class="btn deny" type="submit" name="decision" value="deny" autofocus>拒绝</button>
<button class="btn approve" type="submit" name="decision" value="approve">批准</button>
</div>
</form>
<p class="meta countdown" id="countdown">剩余 <span id="sec">{timeout_sec}</span> 秒</p>
<p class="meta">链接一次性 · 超时自动拒绝 · AI 无法自行批准</p>
</section>
</main>
<script>{js}</script>
</body>
</html>"""
