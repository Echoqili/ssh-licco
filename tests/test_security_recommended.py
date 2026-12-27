"""Recommended-tier hardening regressions (safe branch).

All SSH/SFTP operations are mocked; no network or real host is touched.
"""

import os
import stat
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ssh_mcp.audit_logger import redact_secrets
from ssh_mcp.config_manager import ConfigManager, SSHConfig
from ssh_mcp.handlers.connect import handle_connect
from ssh_mcp.handlers.docker import handle_docker
from ssh_mcp.handlers.key import handle_generate_key
from ssh_mcp.handlers.process import handle_process
from ssh_mcp.key_manager import KeyManager
from ssh_mcp.security import CommandValidator, SecurityError, SecurityLevel


@pytest.fixture
def context():
    session = MagicMock()
    session.execute_command = AsyncMock(
        return_value={"exit_code": 0, "stdout": "", "stderr": ""}
    )
    return SimpleNamespace(
        session_manager=SimpleNamespace(
            get_session=AsyncMock(return_value=session),
            execute_command=AsyncMock(
                return_value={"exit_code": 0, "stdout": "", "stderr": ""}
            ),
            create_session=AsyncMock(
                return_value=SimpleNamespace(
                    session_id="s1", host="example.test", port=22,
                    username="user", connected_at=datetime.now(),
                )
            ),
        ),
        config_manager=MagicMock(),
        key_manager=KeyManager(),
        env_config={},
        logger=MagicMock(),
        audit=None,
        tunnels={},
    )


# -- command policy -------------------------------------------------------

BLOCKED_BALANCED = [
    "cat /home/user/.ssh/id_rsa",
    "cat ~/.ssh/authorized_keys",
    "echo key > /home/user/.ssh/authorized_keys",
    "echo x > /etc/cron.d/evil",
    "tee /etc/sudoers.d/evil",
    "python3 -c 'print(1)'",
    "node -e 'console.log(1)'",
    "bash -c evil_unlisted_command",
    "docker run --privileged alpine id",
    "docker run -v /:/host alpine id",
    "docker run --net=host alpine id",
    "docker run -v /var/run/docker.sock:/var/run/docker.sock alpine id",
    "reboot",
    "shutdown now",
    "eval id",
    "nc -l 4444",
    "curl http://169.254.169.254/latest/meta-data/",
    "find . -exec cat {} +",
    "awk 'BEGIN{system(\"id\")}'",
    "git -c core.sshCommand=id clone https://example.test/x.git",
    "systemctl stop sshd",
    "systemctl reboot",
    "kill -9 1",
]

ALLOWED_BALANCED = [
    "ls -la /home",
    "bash -c 'ls -la'",
    "python3 app.py",
    "docker ps",
    "docker run -d -v /srv/app:/app nginx",
    "systemctl status nginx",
    "systemctl restart nginx",
    "curl https://example.com/health",
    "find . -name '*.log'",
    "git pull",
    "kill -9 1234",
    "sed -i s/a/b/ /etc/hosts",
]


@pytest.mark.parametrize("command", BLOCKED_BALANCED)
def test_balanced_blocks_privileged_capabilities(command, monkeypatch):
    monkeypatch.delenv("SSH_ALLOW_PRIVILEGED_COMMANDS", raising=False)
    with pytest.raises(SecurityError):
        CommandValidator(SecurityLevel.BALANCED).validate_command(command)


@pytest.mark.parametrize("command", ALLOWED_BALANCED)
def test_balanced_still_allows_operations(command, monkeypatch):
    monkeypatch.delenv("SSH_ALLOW_PRIVILEGED_COMMANDS", raising=False)
    assert CommandValidator(SecurityLevel.BALANCED).validate_command(command)


def test_operator_opt_in_reenables_privileged(monkeypatch):
    monkeypatch.setenv("SSH_ALLOW_PRIVILEGED_COMMANDS", "true")
    v = CommandValidator(SecurityLevel.BALANCED)
    # reboot is still not in the balanced allowlist; inline code is allowed
    # again only because the operator opted in.
    assert v.validate_command("python3 -c 'print(1)'")


def test_strict_blocks_credential_read(monkeypatch):
    monkeypatch.delenv("SSH_ALLOW_PRIVILEGED_COMMANDS", raising=False)
    with pytest.raises(SecurityError):
        CommandValidator(SecurityLevel.STRICT).validate_command(
            "cat /home/user/.ssh/id_ed25519"
        )


# -- structured-tool injection ---------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"action": "images", "image_name": "x'; id; echo '"},
    {"action": "logs", "container_name": "web", "tail": "1; id"},
    {"action": "logs", "container_name": "web", "tail": 0},
    {"action": "build", "image_name": "x;id"},
    {"action": "build", "image_name": "app", "context": "/srv;id"},
])
async def test_docker_rejects_injection(context, args):
    with patch("ssh_mcp.handlers.docker.ensure_session", AsyncMock(return_value="s1")):
        result = await handle_docker(context, args)
    assert "invalid" in result[0].text.lower()
    context.session_manager.execute_command.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"action": "stop", "task_id": "x; id"},
    {"action": "status", "task_id": "../etc/passwd"},
    {"action": "stop", "pid": "1"},
    {"action": "stop", "pid": "123", "signal": "TERM;id"},
    {"action": "tunnel_open", "local_port": 70000, "remote_host": "db", "remote_port": 5432},
    {"action": "tunnel_open", "local_port": 15432, "remote_host": "db;id", "remote_port": 5432},
])
async def test_process_rejects_injection(context, args):
    with patch("ssh_mcp.handlers.process.ensure_session", AsyncMock(return_value="s1")):
        result = await handle_process(context, args)
    assert "invalid" in result[0].text.lower()
    context.session_manager.execute_command.assert_not_awaited()


# -- operator gates ---------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"host": "example.test", "username": "u", "password": "x", "save_config": True},
    {"host": "example.test", "username": "u", "password": "x",
     "accept_new_host_key": True},
    {"host": "example.test", "username": "u", "password": "x",
     "strict_host_key_checking": False},
])
async def test_connect_weakening_requires_operator_opt_in(context, args, monkeypatch):
    monkeypatch.delenv("SSH_ALLOW_SAVE_CONFIG", raising=False)
    monkeypatch.delenv("SSH_ALLOW_ACCEPT_NEW_HOST_KEY", raising=False)
    result = await handle_connect(context, args)
    assert "operator" in result[0].text.lower()
    context.session_manager.create_session.assert_not_awaited()


# -- keys and credential files ----------------------------------------------

@pytest.mark.asyncio
async def test_generate_key_rejects_weak_rsa_and_bad_type(context):
    result = await handle_generate_key(context, {"key_type": "rsa", "key_size": 1024})
    assert "2048" in result[0].text
    result = await handle_generate_key(context, {"key_type": "dsa"})
    assert "invalid" in result[0].text.lower()


def test_save_key_never_overwrites(tmp_path):
    km = KeyManager()
    pair = km.generate_ed25519_key()
    target = tmp_path / "id_test"
    km.save_key(pair, target)
    if os.name != "nt":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        km.save_key(pair, target)
    with pytest.raises(ValueError):
        km.save_key(pair, tmp_path / "authorized_keys")


def test_config_write_is_private_and_atomic(tmp_path):
    cfg_path = tmp_path / "config" / "ssh-hosts.json"
    manager = ConfigManager(config_path=cfg_path)
    manager.save(SSHConfig(host="h", username="u", password="secret"))
    assert cfg_path.exists()
    if os.name != "nt":
        assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
    assert not list(cfg_path.parent.glob("*.tmp"))


# -- audit redaction ----------------------------------------------------------

def test_audit_redaction():
    assert redact_secrets("password=hunter2 token: abc") == "password=*** token: ***"
    assert redact_secrets({"sudo_password": "x", "host": "h"}) == {
        "sudo_password": "***", "host": "h",
    }
    assert "hunter2" not in redact_secrets("sshpass -p hunter2 ssh host")
    assert "PRIVATE KEY" not in redact_secrets(
        "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"
    ).replace("***PRIVATE KEY***", "")
