"""Human-approval (HITL) regressions. No network beyond localhost page."""

import urllib.request
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ssh_mcp.approval import ApprovalManager, classify_risk


@pytest.mark.parametrize("tool,args,level", [
    ("ssh_execute", {"command": "ls -la"}, 0),
    ("ssh_execute", {"command": "systemctl status nginx"}, 0),
    ("ssh_execute", {"command": "cp a b"}, 1),
    ("ssh_execute", {"command": "systemctl restart nginx"}, 1),
    ("ssh_execute", {"command": "ls", "use_sudo": True}, 2),
    ("ssh_execute", {"command": "kill -9 123"}, 2),
    ("ssh_execute", {"command": "docker run nginx"}, 2),
    ("ssh_execute", {"command": "mysterycmd x"}, 2),
    ("ssh_connect", {"host": "1.2.3.4", "username": "u"}, 2),
    ("ssh_connect", {"name": "prod"}, 0),
    ("ssh_file_transfer", {"direction": "download"}, 0),
    ("ssh_file_transfer", {"direction": "upload"}, 1),
    ("ssh_file_transfer", {"direction": "delete"}, 2),
    ("ssh_docker", {"action": "ps"}, 0),
    ("ssh_docker", {"action": "restart"}, 1),
    ("ssh_docker", {"action": "build"}, 2),
    ("ssh_process", {"action": "tunnel_open"}, 2),
    ("ssh_generate_key", {"save_path": "/tmp/k"}, 2),
    ("unknown_tool", {}, 2),
])
def test_classify_risk(tool, args, level):
    assert classify_risk(tool, args)[0] == level


def manager(monkeypatch, mode="high-risk"):
    monkeypatch.setenv("SSH_APPROVAL_MODE", mode)
    monkeypatch.setenv("SSH_APPROVAL_OPEN_BROWSER", "false")
    monkeypatch.setenv("SSH_APPROVAL_TIMEOUT", "5")
    return ApprovalManager()


def test_default_mode_is_high_risk(monkeypatch):
    monkeypatch.delenv("SSH_APPROVAL_MODE", raising=False)
    m = ApprovalManager()
    assert m.mode == "high-risk"
    assert m.needs_approval(2, "execute:sudo")
    assert not m.needs_approval(1, "execute:cp")
    assert not m.needs_approval(0, "execute:ls")


@pytest.mark.asyncio
async def test_elicitation_approve(monkeypatch):
    m = manager(monkeypatch)
    session = SimpleNamespace(
        elicit_form=AsyncMock(return_value=SimpleNamespace(
            action="accept", content={"approve": True})),
        check_client_capability=lambda cap: True,
    )
    ctx = SimpleNamespace(session=session)
    assert await m.request(ctx, "ssh_execute", {"command": "kill 1"}, 2,
                           ["test"], "execute:kill")


@pytest.mark.asyncio
async def test_elicitation_decline_does_not_fall_back(monkeypatch):
    m = manager(monkeypatch)
    session = SimpleNamespace(
        elicit_form=AsyncMock(return_value=SimpleNamespace(
            action="decline", content=None)),
        check_client_capability=lambda cap: True,
    )
    ctx = SimpleNamespace(session=session)
    # If it fell back to the local page this would block for the timeout;
    # a decline is a decision and must return immediately.
    assert not await m.request(ctx, "ssh_execute", {"command": "kill 1"}, 2,
                               ["test"], "execute:kill")


@pytest.mark.asyncio
async def test_local_page_fallback_approve(monkeypatch, capsys):
    m = manager(monkeypatch)
    ctx = SimpleNamespace(session=None)  # no elicitation
    import asyncio

    task = asyncio.create_task(
        m.request(ctx, "ssh_docker", {"action": "build"}, 2, ["test"], "docker:build")
    )
    # Wait for the approval URL on stderr, then approve via HTTP.
    url = None
    for _ in range(100):
        await asyncio.sleep(0.05)
        err = capsys.readouterr().err
        if "Approve at: " in err:
            url = err.split("Approve at: ")[1].strip()
            break
    assert url and url.startswith("http://127.0.0.1:")
    req = urllib.request.Request(url, data=b"decision=approve", method="POST")
    urllib.request.urlopen(req, timeout=5).read()
    assert await task


@pytest.mark.asyncio
async def test_local_page_timeout_denies(monkeypatch):
    monkeypatch.setenv("SSH_APPROVAL_TIMEOUT", "5")
    m = manager(monkeypatch)
    m.timeout = 1
    ctx = SimpleNamespace(session=None)
    assert not await m.request(ctx, "ssh_docker", {"action": "build"}, 2,
                               ["test"], "docker:build")


def test_session_grant_never_for_sudo(monkeypatch):
    m = manager(monkeypatch)
    m._session_grants.add("docker:restart")
    assert not m.needs_approval(1, "docker:restart")
    assert m.needs_approval(2, "execute:sudo")
