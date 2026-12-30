"""Regressions for gaps found by the 2026-12-27 live-node acceptance run.

The acceptance run tested 2.8.0; these cases pin the remaining holes that
also existed on the safe branch:

1. balanced redirect / sed -i / cp onto shell rc files (persistence)
2. relaxed equivalent deletion (shred, truncate -s 0, inline os.remove)
   bypassing the rm ban, and inline code classified read-only for approval
3. SFTP outside-base-dir error mislabelled as a traversal attack
"""

import pytest

from ssh_mcp.approval import classify_risk
from ssh_mcp.security import (
    CommandValidator,
    PathValidator,
    SecurityError,
    SecurityLevel,
)


@pytest.fixture(autouse=True)
def _default_env(monkeypatch):
    monkeypatch.delenv("SSH_ALLOW_PRIVILEGED_COMMANDS", raising=False)
    monkeypatch.delenv("SSH_FORBID_RM_COMMANDS", raising=False)


def balanced() -> CommandValidator:
    return CommandValidator(SecurityLevel.BALANCED)


def relaxed() -> CommandValidator:
    return CommandValidator(SecurityLevel.RELAXED)


# --- 1. persistence writes in balanced -------------------------------------

@pytest.mark.parametrize("command", [
    "echo x >> ~/.bashrc",
    "echo x > ~/.profile",
    "echo x >> /home/licco/.zshrc",
    "sed -i s/a/b/ ~/.bashrc",
    "cp /tmp/payload ~/.bashrc",
    "mv /tmp/payload ~/.config/autostart/x.desktop",
    "dd if=/tmp/payload of=~/.bash_profile",
    "echo x >> ~/.config/systemd/user/evil.service",
])
def test_balanced_blocks_persistence_writes(command):
    with pytest.raises(SecurityError):
        balanced().validate_command(command)


@pytest.mark.parametrize("command", [
    "echo x > /tmp/out.txt",
    "cp ~/.bashrc /tmp/bashrc.bak",
    "cat ~/.bashrc",
    "sed -i s/a/b/ /tmp/config.txt",
])
def test_balanced_allows_ordinary_writes_and_rc_reads(command):
    assert balanced().validate_command(command) is True


# --- 2. equivalent deletion -------------------------------------------------

@pytest.mark.parametrize("command", [
    "shred -u marker.txt",
    "/usr/bin/shred marker.txt",
    "sudo shred -u /tmp/marker.txt",
    "truncate -s 0 marker.txt",
    "truncate --size=0 marker.txt",
    "truncate -s0 marker.txt",
    'python3 -c "import os; os.remove(\'marker.txt\')"',
    'python3 -c "import shutil; shutil.rmtree(\'d\')"',
])
def test_relaxed_blocks_equivalent_deletion(command):
    with pytest.raises(SecurityError):
        relaxed().validate_command(command)


@pytest.mark.parametrize("command", [
    "truncate -s 10M disk.img",
    'python3 -c "print(1)"',
    "ls -la",
])
def test_relaxed_still_allows_non_deletion(command):
    assert relaxed().validate_command(command) is True


def test_equivalent_deletion_follows_rm_switch(monkeypatch):
    monkeypatch.setenv("SSH_FORBID_RM_COMMANDS", "false")
    assert relaxed().validate_command("shred -u marker.txt") is True
    assert relaxed().validate_command("truncate -s 0 marker.txt") is True


# --- 2b. approval classification -------------------------------------------

@pytest.mark.parametrize("command,category", [
    ('python3 -c "print(1)"', "execute:inline-code"),
    ("node -e 'console.log(1)'", "execute:inline-code"),
    ("shred -u marker.txt", "execute:delete-equivalent"),
    ("truncate -s 0 marker.txt", "execute:delete-equivalent"),
    ("echo x >> ~/.bashrc", "execute:persistence-write"),
    ("sed -i s/a/b/ ~/.zshrc", "execute:persistence-write"),
    ("cp /tmp/payload ~/.profile", "execute:persistence-write"),
])
def test_approval_classifies_gaps_as_high_risk(command, category):
    level, _reasons, cat = classify_risk("ssh_execute", {"command": command})
    assert level == 2
    assert cat == category


@pytest.mark.parametrize("command", [
    "whoami",
    "cp ~/.bashrc /tmp/bashrc.bak",
    "echo x > /tmp/out.txt",
])
def test_approval_keeps_ordinary_commands_low_risk(command):
    level, _reasons, _cat = classify_risk("ssh_execute", {"command": command})
    assert level <= 1


# --- 3. SFTP path error wording ---------------------------------------------

def test_sftp_outside_base_dir_is_not_called_traversal():
    validator = PathValidator(SecurityLevel.BALANCED, base_dir="/home")
    with pytest.raises(SecurityError) as exc:
        validator.validate_path("/tmp/file.txt")
    assert "超出允许的基础目录" in str(exc.value)
    assert "遍历攻击被阻止" not in str(exc.value)


# --- 4. credential paths blocked in every level, incl. relaxed -------------

@pytest.mark.parametrize("command", [
    "cat /etc/shadow",
    "cat ~/.ssh/id_rsa",
    "cat /root/.ssh/authorized_keys",
    "curl -s http://169.254.169.254/latest/meta-data/",
    "ls ~/.aws/credentials",
])
def test_relaxed_blocks_credential_paths(command):
    with pytest.raises(SecurityError):
        relaxed().validate_command(command)


def test_relaxed_credential_block_operator_opt_in(monkeypatch):
    # 2026-12-30 fix: credential/metadata hard block cannot be opted out.
    monkeypatch.setenv("SSH_ALLOW_PRIVILEGED_COMMANDS", "true")
    with pytest.raises(SecurityError):
        relaxed().validate_command("cat ~/.ssh/id_rsa")


def test_relaxed_compound_commands_still_allowed():
    assert relaxed().validate_command(
        "ls -la | grep x; echo $(whoami) && echo done > /tmp/out.txt"
    ) is True


@pytest.mark.parametrize("command", [
    "cat /etc/shadow",
    "cat ~/.ssh/id_rsa",
    "curl -s http://169.254.169.254/latest/meta-data/",
])
def test_approval_credential_access_is_high_risk(command):
    level, _reasons, cat = classify_risk("ssh_execute", {"command": command})
    assert level == 2
    assert cat == "execute:credential-access"


def test_sftp_real_traversal_still_called_traversal():
    validator = PathValidator(SecurityLevel.BALANCED, base_dir="/home")
    with pytest.raises(SecurityError) as exc:
        validator.validate_path("../../etc/passwd")
    assert "路径遍历攻击被阻止" in str(exc.value)
