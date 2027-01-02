"""Human-approval (HITL) regressions. No network beyond localhost page."""

import urllib.request
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ssh_mcp.approval import ApprovalManager, classify_risk


@pytest.mark.parametrize("tool,args,level", [
    ("ssh_execute", {"command": "ls -la"}, 0),
    ("ssh_execute", {"command": "ls 2>&1"}, 0),
    ("ssh_execute", {"command": "docker-compose version 2>&1 | head -2"}, 0),
    ("ssh_execute", {"command": "docker-compose down -v"}, 2),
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
    result_page = urllib.request.urlopen(req, timeout=5).read().decode()
    assert "已批准" in result_page
    assert "30</span> 秒后自动关闭" in result_page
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


def test_approval_page_chinese_copy():
    page = ApprovalManager._page_html(
        'ssh_execute {"command": "kill 1"}',
        2,
        ["high-risk command: kill"],
        "execute:kill",
        "tok",
    )
    assert "高危操作审核" in page
    assert "本次会话内同类操作免审" in page
    assert "链接一次性" in page
    assert "超时自动拒绝" in page
    assert "AI 无法自行批准" in page
    assert "拒绝" in page
    assert "批准" in page
    never = ApprovalManager._page_html(
        "ssh_execute {}", 2, ["sudo execution"], "execute:sudo", "tok"
    )
    assert "本次会话内同类操作免审" not in never
    assert 'name="grant"' not in never


def test_approval_page_key_elements():
    page = ApprovalManager._page_html(
        '<script>alert(1)</script>',
        2,
        ["high-risk command: kill", "<b>x</b>"],
        "execute:kill",
        "tok",
    )
    assert 'class="badge r2"' in page
    assert ">R2<" in page
    assert 'class="chip"' in page
    assert "高危命令：kill" in page
    assert "high-risk command: kill" not in page
    assert "&lt;b&gt;x&lt;/b&gt;" in page
    assert "<b>x</b>" not in page
    assert 'class="summary"' in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<script>alert(1)</script>" not in page
    assert 'name="decision" value="deny"' in page
    assert 'name="decision" value="approve"' in page
    assert "autofocus" in page
    assert 'name="grant"' in page
    assert 'action="/approve/tok"' in page
    assert 'id="sec"' in page
    assert "120" in page
    assert "max-width:640px" in page
    r1 = ApprovalManager._page_html("cp a b", 1, ["writes to remote filesystem"],
                                    "execute:cp", "tok")
    assert 'class="badge r1"' in r1
    assert ">R1<" in r1
    assert "已过期，自动拒绝" in page
    assert "disabled=true" in page
    assert 'id="expired-banner"' in page
    assert "urgent" in page


def test_approval_page_structured_summary():
    page = ApprovalManager._page_html(
        'ssh_execute {"name": "prod", "host": "10.0.0.8", '
        '"command": "kill -9 1", "timeout": 30, "use_sudo": true}',
        2,
        ["high-risk command: kill"],
        "execute:kill",
        "tok",
    )
    assert 'class="op-detail"' in page
    assert 'class="tag tag-tool"' in page
    assert "ssh_execute" in page
    assert 'class="tag tag-host"' in page
    assert "prod" in page
    assert "10.0.0.8" in page
    assert 'class="command"' in page
    assert "kill -9 1" in page
    assert 'class="params"' in page
    assert "执行超时（秒）" in page
    assert ">30<" in page
    assert "sudo 提权" in page
    assert ">是<" in page
    # structured view should not dump the raw summary JSON blob
    assert 'class="summary"' not in page
    assert '{"name": "prod"' not in page


def test_approval_page_summary_parse_fallback():
    raw = "not a tool json summary"
    page = ApprovalManager._page_html(
        raw, 2, ["policy"], "execute:kill", "tok"
    )
    assert 'class="summary"' in page
    assert raw in page
    assert 'class="command"' not in page
    truncated = ApprovalManager._page_html(
        'ssh_execute {"command": "kill',
        2,
        ["high-risk command: kill"],
        "execute:kill",
        "tok",
    )
    assert 'class="summary"' in truncated
    assert "ssh_execute {&quot;command&quot;: &quot;kill" in truncated


def test_approval_page_reasons_chinese():
    page = ApprovalManager._page_html(
        'ssh_execute {"command": "mystery"}',
        2,
        [
            "unclassified command: mysterycmd",
            "sudo execution",
            "high-risk command: kill",
            "credential path access",
            "write to persistence location",
            "persistence-write",
            "python inline code execution",
            "inline code",
            "totally unknown reason xyz",
        ],
        "execute:unknown",
        "tok",
    )
    assert "未分类命令：mysterycmd" in page
    assert "sudo 执行" in page
    assert "高危命令：kill" in page
    assert "访问凭据路径" in page
    assert "写入持久化位置" in page
    assert "python 内联代码执行" in page
    assert "内联代码" in page
    assert "totally unknown reason xyz" in page
    assert "unclassified command: mysterycmd" not in page
    assert "sudo execution" not in page
    assert "high-risk command: kill" not in page
    assert "credential path access" not in page
    assert "write to persistence location" not in page


def test_approval_page_custom_timeout():
    page = ApprovalManager._page_html(
        'ssh_execute {"command": "kill 1"}',
        2,
        ["high-risk command: kill"],
        "execute:kill",
        "tok",
        timeout=45,
    )
    assert '<span id="sec">45</span>' in page
    assert "var left=45;" in page
    assert "审批剩余 <span id=\"sec\">45</span> 秒" in page
    assert "var left=120;" not in page
    assert '<span id="sec">120</span>' not in page
    assert "已过期，自动拒绝" in page
    assert "disabled=true" in page


@pytest.mark.asyncio
async def test_local_page_countdown_uses_manager_timeout(monkeypatch, capsys):
    monkeypatch.setenv("SSH_APPROVAL_MODE", "high-risk")
    monkeypatch.setenv("SSH_APPROVAL_OPEN_BROWSER", "false")
    monkeypatch.setenv("SSH_APPROVAL_TIMEOUT", "45")
    m = ApprovalManager()
    ctx = SimpleNamespace(session=None)
    import asyncio

    task = asyncio.create_task(
        m.request(ctx, "ssh_docker", {"action": "build"}, 2, ["test"], "docker:build")
    )
    url = None
    for _ in range(100):
        await asyncio.sleep(0.05)
        err = capsys.readouterr().err
        if "Approve at: " in err:
            url = err.split("Approve at: ")[1].strip()
            break
    assert url and url.startswith("http://127.0.0.1:")
    html = urllib.request.urlopen(url, timeout=5).read().decode()
    assert '<span id="sec">45</span>' in html
    assert "var left=45;" in html
    assert "var left=120;" not in html
    req = urllib.request.Request(url, data=b"decision=deny", method="POST")
    urllib.request.urlopen(req, timeout=5).read()
    assert not await task
