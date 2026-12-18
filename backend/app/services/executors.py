import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import settings


@dataclass
class ExecResult:
    ok: bool
    output: str


class Executor(Protocol):
    name: str
    needs_repo: bool

    def run(self, prompt: str, cwd: Path | None, allowed_tools: list[str],
            extra_dirs: list[Path] | None = None) -> ExecResult: ...


class DryRunExecutor:
    """Plans only: records the prompt each agent would get, changes nothing."""

    name = "dry-run"
    needs_repo = False

    def run(self, prompt, cwd, allowed_tools, extra_dirs=None):
        return ExecResult(True, "[dry-run] no changes made. Prompt that would be sent:\n\n" + prompt)


class ClaudeCodeExecutor:
    """One headless Claude Code session per work item, limited to the repo and an allowed-tools list."""

    name = "claude"
    needs_repo = True

    def run(self, prompt, cwd, allowed_tools, extra_dirs=None):
        cmd = [settings.claude_bin, "-p", prompt, "--permission-mode", "acceptEdits",
               "--allowedTools", ",".join(allowed_tools)]
        for d in extra_dirs or []:           # read access to folders outside the repo (unpacked IRS ZIP)
            cmd += ["--add-dir", str(d)]
        if settings.claude_model:
            cmd += ["--model", settings.claude_model]
        try:
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                               timeout=settings.step_timeout_seconds)
        except subprocess.TimeoutExpired:
            return ExecResult(False, "Agent timed out")
        except FileNotFoundError:
            return ExecResult(False, f"Claude Code CLI not found: {settings.claude_bin}")
        return ExecResult(p.returncode == 0, (p.stdout or "") + (p.stderr or ""))


def get_executor(name: str | None = None) -> Executor:
    name = name or settings.executor
    if name == "claude":
        return ClaudeCodeExecutor()
    if name == "dry-run":
        return DryRunExecutor()
    raise ValueError(f"Unknown executor: {name}")
