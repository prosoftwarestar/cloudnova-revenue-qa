"""Load business parameters (config.yaml) and runtime settings (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    raw: dict[str, Any]
    root: Path

    def path(self, key: str) -> Path:
        return self.root / self.raw["paths"][key]

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    # runtime (env) settings
    @property
    def openai_api_key(self) -> str | None:
        return os.getenv("OPENAI_API_KEY") or None

    @property
    def openai_model(self) -> str:
        return os.getenv("OPENAI_MODEL", "gpt-5-mini")

    @property
    def agent_mode(self) -> str:
        return os.getenv("AGENT_MODE", "auto").lower()


def load_settings(config_path: Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    path = config_path or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return Settings(raw=raw, root=ROOT)
