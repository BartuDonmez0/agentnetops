"""Ortam ayarları. Gizli bilgiler depoda değil, sunucudaki /home/tasarimproje/state/.env içindedir."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    state_dir: Path
    lab_dir: Path
    lab_name: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    prometheus_url: str
    loki_url: str
    max_output_chars: int = 4000      # araç çıktısı modele gitmeden önce kırpılır
    max_fix_attempts: int = 3         # doğrulama reddederse çözüm ajanına dönüş sayısı
    rollback_timeout_s: int = 60      # uygulamadan sonra ağın beklenen duruma dönme süresi

    @property
    def intent_file(self) -> Path:
        return self.lab_dir / "intent.yaml"

    @property
    def topology_file(self) -> Path:
        return self.lab_dir / "topology.clab.yml"


def load_settings() -> Settings:
    state_dir = Path(os.environ.get("AGENTNETOPS_STATE", "/home/tasarimproje/state"))
    _load_env_file(state_dir / ".env")
    _load_env_file(REPO_ROOT / ".env")  # yerel geliştirme için; git'e girmez
    return Settings(
        state_dir=state_dir,
        lab_dir=Path(os.environ.get("AGENTNETOPS_LAB_DIR", REPO_ROOT / "lab" / "banka")),
        lab_name=os.environ.get("AGENTNETOPS_LAB", "banka"),
        llm_base_url=os.environ.get("LLM_BASE_URL", "https://api.deepseek.com"),
        llm_model=os.environ.get("LLM_MODEL", ""),
        llm_api_key=os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY", ""),
        prometheus_url=os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090"),
        loki_url=os.environ.get("LOKI_URL", "http://127.0.0.1:3100"),
    )
