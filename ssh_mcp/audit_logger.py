from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from enum import Enum
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_SECRET_PATTERNS = [
    # key=value / key: value for common secret names
    (re.compile(r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key|passphrase|authorization)"
                r"(\s*[:=]\s*)(\S+)"), r"\1\2***"),
    # Bearer tokens
    (re.compile(r"(?i)\bBearer\s+\S+"), "Bearer ***"),
    # PEM private key blocks
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
                re.DOTALL), "***PRIVATE KEY***"),
    # sshpass -p <pw>, mysql -p<pw>
    (re.compile(r"(\bsshpass\s+-p\s*)\S+"), r"\1***"),
]


def redact_secrets(value):
    """Redact secret-looking substrings from strings/dicts/lists."""
    if isinstance(value, str):
        for pattern, repl in _SECRET_PATTERNS:
            value = pattern.sub(repl, value)
        return value
    if isinstance(value, dict):
        return {
            k: ("***" if re.search(
                r"(?i)password|passwd|token|secret|api[_-]?key|passphrase", str(k))
                else redact_secrets(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_secrets(v) for v in value]
    return value


class AuditEventType(Enum):
    """审计事件类型"""

    CONNECT = "connect"
    DISCONNECT = "disconnect"
    COMMAND_EXECUTE = "command_execute"
    FILE_UPLOAD = "file_upload"
    FILE_DOWNLOAD = "file_download"
    AUTH_SUCCESS = "auth_success"
    AUTH_FAILED = "auth_failed"
    ERROR = "error"


class AuditLogger:
    """
    审计日志管理器

    特性：
    - 结构化审计日志
    - 用户操作记录
    - 满足合规审计要求
    """

    _instance: AuditLogger | None = None
    _logger: logging.Logger | None = None

    def __init__(self, audit_log_path: str | Path | None = None, log_level: int = logging.INFO):
        self._audit_log_path = audit_log_path
        self._log_level = log_level
        self._extra_fields: dict[str, Any] = {}

    @classmethod
    def get_instance(
        cls, audit_log_path: str | Path | None = None, log_level: int = logging.INFO
    ) -> AuditLogger:
        """获取审计日志单例"""
        if cls._instance is None:
            cls._instance = cls(audit_log_path, log_level)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self) -> None:
        """初始化审计日志器"""
        if self._audit_log_path:
            self._audit_log_path = Path(self._audit_log_path)
            self._audit_log_path.parent.mkdir(parents=True, exist_ok=True)

        self._logger = logging.getLogger("ssh-audit")
        self._logger.setLevel(self._log_level)

        if not self._logger.handlers:
            console_handler = logging.StreamHandler()
            console_handler.setLevel(self._log_level)

            formatter = logging.Formatter(
                "%(asctime)s | AUDIT | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
            )
            console_handler.setFormatter(formatter)
            self._logger.addHandler(console_handler)

            if self._audit_log_path:
                # Create with 0600 before the handler opens it (best effort
                # on Windows), and rotate so the log cannot fill the disk.
                try:
                    fd = os.open(self._audit_log_path, os.O_WRONLY | os.O_CREAT, 0o600)
                    os.close(fd)
                    os.chmod(self._audit_log_path, 0o600)
                except OSError:
                    pass
                file_handler = RotatingFileHandler(
                    self._audit_log_path, maxBytes=10 * 1024 * 1024,
                    backupCount=5, encoding="utf-8",
                )
                file_handler.setLevel(logging.DEBUG)
                file_handler.setFormatter(formatter)
                self._logger.addHandler(file_handler)

    def set_extra_fields(self, **kwargs) -> None:
        """设置额外字段"""
        self._extra_fields.update(kwargs)

    def log(
        self,
        event_type: AuditEventType,
        username: str,
        host: str,
        action: str,
        result: str,
        details: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> None:
        """记录审计日志"""
        audit_entry = {
            "timestamp": datetime.now().isoformat(),
            "event_type": event_type.value,
            "username": username,
            "host": host,
            "action": action,
            "result": result,
            "session_id": session_id,
            "details": redact_secrets(details or {}),
            **self._extra_fields,
        }

        log_message = json.dumps(audit_entry, ensure_ascii=False, default=str)
        if self._logger:
            self._logger.info(log_message)

    def log_connect(
        self,
        username: str,
        host: str,
        port: int,
        client_type: str,
        session_id: str | None = None,
        success: bool = True,
        error_message: str | None = None,
    ) -> None:
        """记录连接事件"""
        self.log(
            event_type=AuditEventType.CONNECT,
            username=username,
            host=host,
            action=f"SSH connect to {host}:{port}",
            result="success" if success else "failed",
            details={"port": port, "client_type": client_type, "error_message": error_message},
            session_id=session_id,
        )

    def log_disconnect(
        self, username: str, host: str, session_id: str, duration_seconds: float | None = None
    ) -> None:
        """记录断开连接事件"""
        self.log(
            event_type=AuditEventType.DISCONNECT,
            username=username,
            host=host,
            action=f"SSH disconnect from {host}",
            result="success",
            details={"session_id": session_id, "duration_seconds": duration_seconds},
            session_id=session_id,
        )

    def log_command(
        self,
        username: str,
        host: str,
        command: str,
        return_code: int,
        stdout_length: int,
        stderr_length: int,
        session_id: str | None = None,
        execution_time_ms: float | None = None,
    ) -> None:
        """记录命令执行事件"""
        self.log(
            event_type=AuditEventType.COMMAND_EXECUTE,
            username=username,
            host=host,
            action=f"Execute command: {redact_secrets(command[:100])}",
            result="success" if return_code == 0 else "failed",
            details={
                "command": redact_secrets(command),
                "return_code": return_code,
                "stdout_length": stdout_length,
                "stderr_length": stderr_length,
                "execution_time_ms": execution_time_ms,
            },
            session_id=session_id,
        )

    def log_file_transfer(
        self,
        event_type: AuditEventType,
        username: str,
        host: str,
        file_path: str,
        file_size: int,
        direction: str,
        success: bool = True,
        error_message: str | None = None,
        session_id: str | None = None,
    ) -> None:
        """记录文件传输事件"""
        self.log(
            event_type=event_type,
            username=username,
            host=host,
            action=f"{direction} file: {file_path}",
            result="success" if success else "failed",
            details={
                "file_path": file_path,
                "file_size": file_size,
                "direction": direction,
                "error_message": error_message,
            },
            session_id=session_id,
        )

    def log_auth(
        self,
        username: str,
        host: str,
        auth_method: str,
        success: bool,
        error_message: str | None = None,
    ) -> None:
        """记录认证事件"""
        self.log(
            event_type=AuditEventType.AUTH_SUCCESS if success else AuditEventType.AUTH_FAILED,
            username=username,
            host=host,
            action=f"SSH authentication using {auth_method}",
            result="success" if success else "failed",
            details={"auth_method": auth_method, "error_message": error_message},
        )


def get_audit_logger(
    audit_log_path: str | Path | None = None, log_level: int = logging.INFO
) -> AuditLogger:
    """便捷函数：获取审计日志实例"""
    return AuditLogger.get_instance(audit_log_path, log_level)
