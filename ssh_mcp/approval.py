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
                verdict = "已批准" if outcome["approved"] else "已拒绝"
                color = "#16a34a" if outcome["approved"] else "#dc2626"
                body = (
                    "<!doctype html><html lang=\"zh-CN\"><head>"
                    "<meta charset=\"utf-8\"><title>审批结果</title></head>"
                    "<body style=\"margin:0;min-height:100vh;background:#0b0f14;"
                    "color:#e6edf3;display:flex;flex-direction:column;gap:10px;"
                    "align-items:center;justify-content:center;font-family:"
                    "-apple-system,\"Segoe UI\",\"PingFang SC\",sans-serif\">"
                    f"<p style=\"margin:0;font-size:20px;font-weight:700;color:{color}\">"
                    f"{verdict}</p>"
                    "<p style=\"margin:0;font-size:13px;color:#8b949e\">"
                    "本页将在 <span id=\"left\">30</span> 秒后自动关闭</p>"
                    "<script>"
                    "var n=30;var el=document.getElementById('left');"
                    "var t=setInterval(function(){n-=1;"
                    "if(el){el.textContent=n;}"
                    "if(n<=0){clearInterval(t);"
                    "window.open('','_self');window.close();}},1000);"
                    "</script></body></html>"
                ).encode()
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

    _REASON_ZH_EXACT = {
        "sudo execution": "sudo 执行",
        "background task": "后台任务",
        "credential path access": "访问凭据路径",
        "write to persistence location": "写入持久化位置",
        "persistence-write": "写入持久化位置",
        "package management": "软件包管理",
        "writes to remote filesystem": "写入远程文件系统",
        "in-place edit": "原地编辑",
        "service state change": "服务状态变更",
        "systemctl high-risk state change": "systemctl 高危状态变更",
        "git force push": "git 强制推送",
        "git reset --hard": "git 强制重置",
        "git clean -f": "git 强制清理",
        "connect to a new host": "连接新主机",
        "persist host credentials": "持久化主机凭据",
        "save private key to disk": "将私钥保存到磁盘",
        "policy": "策略要求",
        "inline code": "内联代码",
        "unclassified command": "未分类命令",
        "high-risk command": "高危命令",
        "unclassified tool": "未分类工具",
    }
    _REASON_ZH_PREFIXES = (
        ("unclassified command:", "未分类命令"),
        ("high-risk command:", "高危命令"),
        ("unclassified tool:", "未分类工具"),
        ("equivalent deletion:", "等效删除"),
        ("compose destructive:", "compose 破坏性操作"),
        ("compose state change:", "compose 状态变更"),
        ("docker destructive:", "docker 破坏性操作"),
        ("file ", "文件操作："),
        ("host ", "主机操作："),
        ("docker ", "docker 操作："),
        ("session ", "会话操作："),
        ("process ", "进程操作："),
    )

    @staticmethod
    def _reason_zh(reason) -> str:
        text = str(reason)
        mapped = ApprovalManager._REASON_ZH_EXACT.get(text)
        if mapped:
            return mapped
        for prefix, zh in ApprovalManager._REASON_ZH_PREFIXES:
            if text.startswith(prefix):
                rest = text[len(prefix):].strip()
                if prefix.endswith(" "):
                    return f"{zh}{rest}" if rest else zh.rstrip("：")
                return f"{zh}：{rest}" if rest else zh
        if text.endswith(" inline code execution"):
            base = text[: -len(" inline code execution")].strip()
            return f"{base} 内联代码执行" if base else "内联代码执行"
        if "inline code" in text:
            return text.replace("inline code execution", "内联代码执行").replace(
                "inline code", "内联代码"
            )
        if "persistence-write" in text:
            return text.replace("persistence-write", "写入持久化位置")
        return text

    @staticmethod
    def _reason_chips(reasons) -> str:
        items = list(reasons) if reasons else ["policy"]
        return "".join(
            f'<span class="chip">{html.escape(ApprovalManager._reason_zh(item))}</span>'
            for item in items
        )

    @staticmethod
    def _parse_summary(summary):
        """Parse 'tool {json}' summary. Return (tool, args) or None."""
        text = "" if summary is None else str(summary).strip()
        brace = text.find("{")
        if brace <= 0:
            return None
        tool = text[:brace].strip()
        payload = text[brace:]
        if not tool or " " in tool:
            return None
        try:
            data = json.loads(payload)
        except (TypeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        return tool, data

    @staticmethod
    def _fmt_arg(value) -> str:
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, default=str)
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    @staticmethod
    def _operation_html(summary) -> str:
        parsed = ApprovalManager._parse_summary(summary)
        if parsed is None:
            safe = html.escape("" if summary is None else str(summary))
            return f'<pre class="summary">{safe}</pre>'
        tool, data = parsed
        tags = [
            '<span class="tag tag-tool"><span class="tag-k">工具</span>'
            f"{html.escape(tool)}</span>"
        ]
        name = data.get("name")
        host = data.get("host")
        host_bits = []
        if name not in (None, ""):
            host_bits.append(ApprovalManager._fmt_arg(name))
        if host not in (None, "") and host != name:
            host_bits.append(ApprovalManager._fmt_arg(host))
        if host_bits:
            tags.append(
                '<span class="tag tag-host"><span class="tag-k">主机</span>'
                f"{html.escape(' · '.join(host_bits))}</span>"
            )
        command = data.get("command")
        command_html = ""
        if command not in (None, ""):
            command_html = (
                '<pre class="command" title="可复制">'
                f"{html.escape(ApprovalManager._fmt_arg(command))}</pre>"
            )
        skip = {"command", "name", "host"}
        rows = []
        # timeout first when present, then remaining args
        keys = []
        if "timeout" in data:
            keys.append("timeout")
        keys.extend(k for k in data.keys() if k not in skip and k != "timeout")
        labels = {
            "timeout": "执行超时（秒）",
            "use_sudo": "sudo 提权",
        }
        for key in keys:
            label = labels.get(key, str(key))
            value = data.get(key)
            if isinstance(value, bool):
                shown = "是" if value else "否"
            else:
                shown = ApprovalManager._fmt_arg(value)
            rows.append(
                "<li><span class=\"k\">"
                f"{html.escape(label)}</span>"
                "<span class=\"v\">"
                f"{html.escape(shown)}"
                "</span></li>"
            )
        params_html = f'<ul class="params">{"".join(rows)}</ul>' if rows else ""
        return (
            '<div class="op-detail">'
            f'<div class="op-head">{"".join(tags)}</div>'
            f"{command_html}{params_html}"
            "</div>"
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
        detail = ApprovalManager._operation_html(summary)
        safe_token = html.escape(token, quote=True)
        safe_level = html.escape(str(level))
        try:
            timeout_sec = int(timeout)
        except (TypeError, ValueError):
            timeout_sec = 120
        if timeout_sec < 1:
            timeout_sec = 120
        urgent = " urgent" if timeout_sec < 30 else ""
        css = """
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{min-height:100vh;background:#0b0f14;color:#e6edf3;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Noto Sans SC",sans-serif;
display:flex;justify-content:center;align-items:flex-start;padding:24px 16px}
.wrap{width:100%;max-width:640px}
.expired-banner{display:none;margin:0 0 12px;padding:12px 14px;border-radius:10px;
background:#7f1d1d;border:1px solid #ef4444;color:#fecaca;font-weight:700;text-align:center}
body.expired .expired-banner{display:block}
.card{background:#12181f;border:1px solid #243040;border-radius:12px;padding:20px;
box-shadow:0 12px 40px rgba(0,0,0,.45);display:flex;flex-direction:column;gap:16px}
.card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.head-main{display:flex;flex-direction:column;gap:10px;min-width:0}
.badge{display:inline-block;align-self:flex-start;font-weight:700;letter-spacing:.04em;
padding:6px 14px;border-radius:999px;font-size:15px;
font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.badge.r2{background:#7f1d1d;color:#fecaca;border:1px solid #ef4444}
.badge.r1{background:#78350f;color:#fde68a;border:1px solid #f59e0b}
.badge.r0{background:#1e293b;color:#cbd5e1;border:1px solid #64748b}
h1{margin:0;font-size:22px;font-weight:700}
.countdown{flex:0 0 auto;margin:0;padding:8px 12px;border-radius:10px;
background:#1c1910;border:1px solid #854d0e;color:#fbbf24;font-weight:700;
font-variant-numeric:tabular-nums;font-size:15px;line-height:1.3;text-align:right}
.countdown.urgent{background:#3f1212;border-color:#ef4444;color:#f87171}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0}
.chip{background:#1c2633;border:1px solid #334155;color:#cbd5e1;border-radius:999px;
padding:4px 10px;font-size:12px}
.op-detail{display:flex;flex-direction:column;gap:10px;padding:14px;background:#0f1720;
border:1px solid #2a3a4d;border-radius:10px}
.op-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.tag{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:999px;
font-size:12px;background:#1c2633;border:1px solid #334155;color:#e2e8f0}
.tag-k{color:#94a3b8;font-size:11px}
.tag-tool{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
pre.command,pre.summary{margin:0;padding:16px;background:#070b10;border:1px solid #1f2a37;
border-radius:8px;color:#86efac;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere;
overflow-x:hidden;overflow-y:auto;user-select:all;cursor:text}
pre.command{font-size:18px;line-height:1.55;font-weight:600;max-height:280px}
pre.summary{font-size:13px;line-height:1.5;max-height:240px}
.params{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:4px}
.params li{display:flex;gap:10px;font-size:12px;line-height:1.5;color:#94a3b8}
.params .k{flex:0 0 auto;min-width:72px;color:#64748b}
.params .v{color:#cbd5e1;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
word-break:break-word}
.grant-card{display:flex;align-items:center;gap:10px;padding:12px 14px;margin:0 0 16px;
background:#0f1720;border:1px solid #2a3a4d;border-radius:8px;cursor:pointer}
.grant-card input{width:18px;height:18px;accent-color:#22c55e;flex:0 0 auto}
.actions{display:flex;gap:12px}
.btn{flex:1;font-size:16px;font-weight:700;padding:14px 16px;border-radius:8px;cursor:pointer}
.btn.approve{background:#16a34a;color:#fff;border:1px solid #16a34a}
.btn.deny{background:transparent;color:#f87171;border:2px solid #ef4444}
.btn:disabled,.btn.approve:disabled,.btn.deny:disabled{background:#334155;color:#94a3b8;
border:1px solid #475569;opacity:1;cursor:not-allowed;filter:grayscale(1)}
.grant-card:has(input:disabled){opacity:.55;cursor:not-allowed}
.meta{margin:0;color:#94a3b8;font-size:12px;line-height:1.7}
@media (max-width:640px){.card{padding:16px}.actions{flex-direction:column}h1{font-size:20px}
.card-head{flex-direction:column}.countdown{align-self:stretch;text-align:left}
pre.command{font-size:16px}}
"""
        js = f"""
(function(){{
  var left={timeout_sec};
  var el=document.getElementById("sec");
  var box=document.getElementById("countdown");
  var banner=document.getElementById("expired-banner");
  if(!el)return;
  function paint(){{
    el.textContent=String(left);
    if(box){{
      if(left<30)box.classList.add("urgent");
      else box.classList.remove("urgent");
    }}
  }}
  function expire(){{
    left=0;
    el.textContent="0";
    if(box){{
      box.classList.add("urgent");
      box.textContent="已过期，自动拒绝";
    }}
    if(banner)banner.hidden=false;
    document.body.classList.add("expired");
    var buttons=document.querySelectorAll("button");
    for(var i=0;i<buttons.length;i++)buttons[i].disabled=true;
    var grants=document.querySelectorAll(".grant-card input");
    for(var j=0;j<grants.length;j++)grants[j].disabled=true;
  }}
  paint();
  var t=setInterval(function(){{
    left-=1;
    if(left<=0){{
      expire();
      clearInterval(t);
      return;
    }}
    paint();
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
<div class="expired-banner" id="expired-banner" hidden>审批已过期，操作已自动拒绝</div>
<section class="card">
<header class="card-head">
<div class="head-main">
<div class="badge {badge_class}">R{safe_level}</div>
<h1>高危操作审核</h1>
</div>
<p class="countdown{urgent}" id="countdown">审批剩余 <span id="sec">{timeout_sec}</span> 秒</p>
</header>
<div class="chips">{chips}</div>
{detail}
<form method="post" action="/approve/{safe_token}">
{grant_box}
<div class="actions">
<button class="btn deny" type="submit" name="decision" value="deny" autofocus>拒绝</button>
<button class="btn approve" type="submit" name="decision" value="approve">批准</button>
</div>
</form>
<p class="meta">链接一次性 · 超时自动拒绝 · AI 无法自行批准</p>
</section>
</main>
<script>{js}</script>
</body>
</html>"""
