"""The model list.

Choosing a model for a step is not available yet. It will be added in Phase 1,
based on what the step needs and how each model scored in our own tests.
"""

from pathlib import Path
from typing import Any, Dict, List

import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.yaml"


def list_models(config_path: Path = CONFIG_PATH) -> List[Dict[str, Any]]:
    """Returns every model in the list, exactly as recorded."""
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    return [{"role": role, **details} for role, details in config["models"].items()]
