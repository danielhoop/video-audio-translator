"""Validate configuration that can be checked without inference dependencies."""

from pathlib import Path

from .backend_registry import read_config
from .models import model_config
from .synthesis import validate_synthesis_config


def run_config_validation(config_path: Path | None = None) -> int:
    config = read_config(config_path)
    validate_synthesis_config(config)
    models = config.get("synthesize", {}).get("models", {})
    for name in models:
        model_config("synthesize", config_path, synth_model=name)
    print(f"Configuration is valid ({len(models)} synthesis model(s) checked).")
    return 0
