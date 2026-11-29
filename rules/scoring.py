"""Compatibilidad: score_prop() delega en el motor enchufable (rules/engine.py).
Los pesos, umbrales y banderas viven en rules/config.json."""
from __future__ import annotations

from rules.engine import evaluate, load_config

VERSION = load_config().get("version")


def score_prop(prop: dict, cfg: dict | None = None) -> dict:
    return evaluate(prop, cfg)
