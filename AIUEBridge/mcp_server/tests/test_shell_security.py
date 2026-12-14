"""R-02：Shell 默认关闭 + 白名单 + 参数校验。"""

from __future__ import annotations

import os

import pytest

from config import AppConfig
from shell_runner import (
    parse_allow_commands,
    run_shell_command,
    validate_shell_command,
)


def test_shell_default_disabled(monkeypatch, tmp_path):
    """未显式设置 ENABLE_SHELL 时默认关闭（含 localhost）。"""
    monkeypatch.delenv("ENABLE_SHELL", raising=False)
    monkeypatch.setenv("WEB_HOST", "127.0.0.1")
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "d"))
    assert AppConfig.load().shell_enabled is False


def test_shell_allow_commands_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ENABLE_SHELL", "true")
    monkeypatch.setenv("SHELL_ALLOW_COMMANDS", "git, python.exe ,PYTEST")
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "d"))
    cfg = AppConfig.load()
    assert cfg.shell_enabled is True
    assert parse_allow_commands(cfg.shell_allow_commands) == {"git", "python", "pytest"}


@pytest.mark.parametrize(
    "command",
    [
        "echo a & whoami",
        "echo a | findstr a",
        "echo a; whoami",
        "echo a > out.txt",
        "echo a < in.txt",
        "echo `whoami`",
        "echo a\nwhoami",
    ],
)
def test_metacharacters_rejected(command):
    assert validate_shell_command(command, {"echo"}) is not None


def test_empty_whitelist_denies_everything():
    assert "白名单" in (validate_shell_command("dir", set()) or "")


def test_command_not_in_whitelist_rejected():
    reason = validate_shell_command("whoami /all", {"git"})
    assert reason is not None and "whoami" in reason


def test_path_disguise_cannot_bypass_whitelist():
    reason = validate_shell_command(r"C:\Windows\System32\whoami.exe /all", {"git"})
    assert reason is not None


def test_whitelisted_command_executes(tmp_path):
    result = run_shell_command(
        "echo aiuebridge-ok",
        cwd=tmp_path,
        timeout=10,
        allowed_commands=parse_allow_commands("echo"),
    )
    assert result["ok"] is True
    assert "aiuebridge-ok" in result["stdout"]


def test_rejection_shape_keeps_contract(tmp_path):
    result = run_shell_command("whoami", cwd=tmp_path, timeout=10, allowed_commands={"echo"})
    assert result["ok"] is False
    assert "白名单" in result["error"]
    assert result["command"] == "whoami"
