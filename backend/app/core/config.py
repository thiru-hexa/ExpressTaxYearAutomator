from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ETT_", env_file=".env")

    cors_origins: list[str] = ["http://localhost:4200"]
    playbooks_dir: Path = BASE_DIR / "playbooks"
    registry_file: Path = BASE_DIR / "registry" / "commit_registry.yaml"
    data_dir: Path = BASE_DIR / "data"

    # Orchestrator
    executor: str = "dry-run"          # "dry-run" (plan only) or "claude" (Claude Code headless)
    target_repo: Path | None = None    # git working copy of the ETT code the agents change
    claude_bin: str = "claude"
    claude_model: str | None = None
    step_timeout_seconds: int = 1800
    check_commands: list[str] = []     # deterministic checks, e.g. ["dotnet build", "dotnet test"]


settings = Settings()
