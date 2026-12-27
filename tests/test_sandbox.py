"""Sandbox L1 check parsing and L2 command wrapping."""

from ssh_mcp.sandbox import parse_sandbox_check, wrap_command


def test_wrap_off_is_identity(monkeypatch):
    monkeypatch.setenv("SSH_SANDBOX_MODE", "off")
    assert wrap_command("ls -la") == "ls -la"


def test_wrap_readonly_bwrap(monkeypatch):
    monkeypatch.setenv("SSH_SANDBOX_ENGINE", "bwrap")
    wrapped = wrap_command("ls -la", "readonly")
    assert wrapped.startswith("bwrap --ro-bind / /")
    assert "--bind . ." not in wrapped
    assert "'ls -la'" in wrapped


def test_wrap_limited_binds_cwd(monkeypatch):
    monkeypatch.setenv("SSH_SANDBOX_ENGINE", "bwrap")
    assert "--bind . ." in wrap_command("make", "limited")


def test_wrap_auto_refuses_without_engine(monkeypatch):
    monkeypatch.setenv("SSH_SANDBOX_ENGINE", "auto")
    wrapped = wrap_command("id", "readonly")
    assert "refusing to run unsandboxed" in wrapped
    assert "exit 127" in wrapped


def test_wrap_quotes_command(monkeypatch):
    monkeypatch.setenv("SSH_SANDBOX_ENGINE", "bwrap")
    wrapped = wrap_command("echo 'x; rm -rf /'", "readonly")
    # The whole command is one quoted argument to sh -c.
    assert wrapped.count("/bin/sh -c") == 1
    assert "rm -rf /" in wrapped  # inside quotes, validated upstream


def test_check_root_scores_low():
    out = (
        "LICCO_UID=0\nLICCO_USER=root\nLICCO_GROUPS=root docker\n"
        "LICCO_HOME_PERMS=755\nLICCO_SUDO=passwordless\n"
        "LICCO_BWRAP=no\nLICCO_SYSTEMD=yes\n"
    )
    report = parse_sandbox_check(out)
    assert report["score"] <= 20
    assert any("root" in f for f in report["findings"])


def test_check_dedicated_account_scores_high():
    out = (
        "LICCO_UID=1001\nLICCO_USER=ssh-licco\nLICCO_GROUPS=ssh-licco\n"
        "LICCO_HOME_PERMS=700\nLICCO_SUDO=none\n"
        "LICCO_BWRAP=yes\nLICCO_SYSTEMD=yes\n"
    )
    report = parse_sandbox_check(out)
    assert report["score"] == 100
    assert report["findings"] == []
