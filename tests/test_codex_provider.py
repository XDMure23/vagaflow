import subprocess
from pathlib import Path

import pytest

from agent.config import Settings
from agent.llm import provider
from agent.llm.provider import LLMClient, LLMUnavailableError, llm_is_configured


def test_codex_uses_chatgpt_without_api_keys(monkeypatch):
    monkeypatch.setattr(provider.shutil, "which", lambda _: "codex.exe")
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "LLM_API_KEY"):
        monkeypatch.setenv(name, "should-not-be-forwarded")

    def fake_run(command, **kwargs):
        assert command[:2] == ["codex.exe", "exec"]
        assert "--ignore-user-config" in command
        assert "--ephemeral" in command
        assert command[command.index("--sandbox") + 1] == "read-only"
        assert 'forced_login_method="chatgpt"' in command
        assert "--model" not in command
        assert command[-1] == "-"
        assert "candidato fictício" in kwargs["input"]
        assert all(name not in kwargs["env"] for name in (
            "OPENAI_API_KEY", "CODEX_API_KEY", "LLM_API_KEY",
        ))
        output = Path(command[command.index("--output-last-message") + 1])
        assert output.parent == Path(kwargs["cwd"])
        output.write_text('{"score": 80}', encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(provider.subprocess, "run", fake_run)
    client = LLMClient(Settings(llm_model="codex/default", llm_api_key="ignored"))
    assert client.api_key is None
    assert client.chat_json("Score the candidate", "candidato fictício") == {"score": 80}


def test_codex_requires_installed_cli(monkeypatch):
    monkeypatch.setattr(provider.shutil, "which", lambda _: None)
    settings = Settings(llm_model="codex/default", llm_api_key="ignored")
    assert not llm_is_configured(settings)
    with pytest.raises(LLMUnavailableError, match="not found"):
        LLMClient(settings).chat("system", "user")


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing", "empty"])
def test_codex_failure_is_not_retried_or_leaked(monkeypatch, failure):
    monkeypatch.setattr(provider.shutil, "which", lambda _: "codex.exe")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 1, stderr="private details")
        if failure == "exit":
            return subprocess.CompletedProcess(command, 1, stderr="private details")
        if failure == "empty":
            Path(command[command.index("--output-last-message") + 1]).write_text(" ")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(provider.subprocess, "run", fake_run)
    with pytest.raises(LLMUnavailableError) as error:
        LLMClient(Settings(llm_model="codex/default")).chat("system", "user")
    assert "private details" not in str(error.value)
    assert len(calls) == 1


def test_codex_rejects_windows_batch_shim(monkeypatch):
    monkeypatch.setattr(provider.shutil, "which", lambda _: "codex.cmd")
    with pytest.raises(LLMUnavailableError, match="executable"):
        LLMClient(Settings(llm_model="codex/default")).chat("system", "user")
