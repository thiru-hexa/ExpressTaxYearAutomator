from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ETT_", env_file=".env")

    cors_origins: list[str] = ["http://localhost:4200"]
    playbooks_dir: Path = BASE_DIR / "playbooks"
    registry_file: Path = BASE_DIR / "registry" / "commit_registry.yaml"
    data_dir: Path = BASE_DIR / "data"


settings = Settings()
