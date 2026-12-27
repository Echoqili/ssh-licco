from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class SSHConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 22
    username: str = "root"
    password: str = ""
    timeout: int = 30


class SSHHost(BaseModel):
    name: str
    host: str
    port: int = 22
    username: str = "root"
    password: str = ""
    timeout: int = 30
    keepalive_interval: int = 30
    session_timeout: int = 7200
    banner_timeout: int = 60
    sudo_password: str = ""


class ServerConfig(BaseModel):
    ssh_hosts: list[SSHHost] = []


def _write_json_private(path: Path, data: dict) -> None:
    """Atomically write JSON that may contain passwords, mode 0600.

    Write to a temp file in the same directory, fsync, then replace, so a
    crash cannot leave a truncated credential file and readers never see
    a partially written one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass  # Windows ACLs: best effort
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class ConfigManager:
    # 项目根目录配置（优先）
    PROJECT_CONFIG_PATH = Path.cwd() / "config" / "ssh-hosts.json"
    # 用户主目录配置（后备）
    USER_CONFIG_PATH = Path.home() / ".ssh" / "mcp_config.json"
    # 服务器配置
    DEFAULT_HOSTS_CONFIG_PATH = Path(__file__).parent.parent / "config" / "hosts.json"

    def __init__(self, config_path: Path | None = None, server_config_path: Path | None = None):
        # 优先使用项目根目录配置
        self.config_path = config_path or self.PROJECT_CONFIG_PATH
        if server_config_path is not None:
            self.DEFAULT_HOSTS_CONFIG_PATH = server_config_path

    def load(self) -> SSHConfig | None:
        # 优先加载项目根目录配置
        if self.config_path.exists():
            try:
                with open(self.config_path, encoding="utf-8") as f:
                    data = json.load(f)
                return SSHConfig(**data)
            except Exception:
                pass

        # 后备：加载用户主目录配置
        if self.USER_CONFIG_PATH.exists():
            try:
                with open(self.USER_CONFIG_PATH, encoding="utf-8") as f:
                    data = json.load(f)
                return SSHConfig(**data)
            except Exception:
                pass

        return None

    def save(self, config: SSHConfig) -> None:
        _write_json_private(self.config_path, config.model_dump())

    @classmethod
    def get_default(cls) -> SSHConfig:
        config = cls().load()
        return config if config else SSHConfig()

    def load_server_config(self) -> ServerConfig | None:
        # 加载 config/hosts.json
        hosts_config_path = self.DEFAULT_HOSTS_CONFIG_PATH
        if hosts_config_path.exists():
            try:
                with open(hosts_config_path, encoding="utf-8") as f:
                    data = json.load(f)
                if "ssh_hosts" in data:
                    return ServerConfig(ssh_hosts=[SSHHost(**h) for h in data["ssh_hosts"]])
            except Exception:
                pass

        return None

    def get_host_by_name(self, name: str) -> SSHHost | None:
        server_config = self.load_server_config()
        if not server_config:
            return None
        for host in server_config.ssh_hosts:
            if host.name == name:
                return host
        return None

    def list_hosts(self) -> list[SSHHost]:
        server_config = self.load_server_config()
        if not server_config:
            return []
        return server_config.ssh_hosts

    def add_host(self, host: SSHHost) -> None:
        """Add a new SSH host to config/hosts.json"""
        config_path = self.DEFAULT_HOSTS_CONFIG_PATH

        # Load existing config
        data: dict[str, Any] = {"ssh_hosts": []}
        if config_path.exists():
            try:
                with open(config_path, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass

        # Check if host already exists (by name or host:port)
        for i, h in enumerate(data.get("ssh_hosts", [])):
            if h.get("name") == host.name:
                # Update existing
                data["ssh_hosts"][i] = host.model_dump()
                break
            if h.get("host") == host.host and h.get("port") == host.port:
                # Duplicate IP — skip silently
                return
        else:
            # Add new
            data.setdefault("ssh_hosts", []).append(host.model_dump())

        _write_json_private(config_path, data)

    def remove_host(self, name: str) -> bool:
        """Remove an SSH host from config/hosts.json by name"""
        config_path = self.DEFAULT_HOSTS_CONFIG_PATH

        if not config_path.exists():
            return False

        try:
            with open(config_path, encoding="utf-8") as f:
                data = json.load(f)

            # Find and remove host
            original_count = len(data.get("ssh_hosts", []))
            data["ssh_hosts"] = [h for h in data.get("ssh_hosts", []) if h.get("name") != name]

            if len(data["ssh_hosts"]) < original_count:
                _write_json_private(config_path, data)
                return True
            return False
        except Exception:
            return False
