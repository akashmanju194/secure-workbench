"""The model list, and the choice of a model for each step.

A model is chosen by what the step needs and by its score on our own tests. The
words in a message never decide it.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.yaml"


class NoModel(Exception):
    """No model can do this step. The message is fit to show to a person."""


def list_models(config_path: Path = CONFIG_PATH) -> List[Dict[str, Any]]:
    """Returns every model in the list, exactly as recorded."""
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    return [{"role": role, **details} for role, details in config["models"].items()]


def score_text(model: Dict[str, Any]) -> str:
    scores = model.get("scores")
    return f"{scores['passed']} of {scores['total']} on our tests" if scores else "not tested yet"


def rank(model: Dict[str, Any]) -> float:
    """Sorts the best score first and untested models last. Ties keep the order of the list."""
    scores = model.get("scores")
    return -(scores["passed"] / scores["total"]) if scores else 1


def choose(need: str, models: List[Dict[str, Any]], installed: Dict[str, Dict[str, Any]],
           wanted: Optional[str] = None) -> Dict[str, Any]:
    """Picks a model that can do what is needed, and says why.

    models is the model list, installed is what Ollama has, and wanted is the
    role a person picked by hand, if any.
    """
    able = [m for m in models if need in m["can"]]
    if wanted is not None:
        able = [m for m in able if m["role"] == wanted]
        if not able:
            raise NoModel("That model cannot do this step.")
    if not able:
        raise NoModel(f"No model in the list can do this step ({need}).")

    ready = [m for m in able if m["id"] in installed]
    if not ready:
        names = " or ".join(f"{m['name']} ({m['id']})" for m in able)
        raise NoModel(f"{names} is not installed on this computer, so there is no answer.")

    if wanted is not None:
        model, reason = ready[0], "You chose this model."
    elif need == "summary" and all(m.get("summary_score") for m in ready):
        # These evaluations are tiny. Break ties on measured peak memory, so
        # the default can leave more room for other programs on this Mac.
        def summary_order(m):
            group = m["summary_score"]
            return (-group["passed"] / group["total"], m["peak_memory_gb"])

        model = min(ready, key=summary_order)
        score = model["summary_score"]
        reason = (f"Best available summary score, {score['passed']} of {score['total']} summary tests. "
                  "Ties favour lower measured memory use.")
        missing = [m["name"] for m in able if m not in ready and m.get("summary_score")
                   and summary_order(m) < summary_order(model)]
        if missing:
            reason += f" Using a fallback because {', '.join(missing)} is unavailable."
    else:
        model = min(ready, key=rank)
        reason = (f"Best score among the installed models for this step: {score_text(model)}." if model.get("scores")
                  else "First installed choice in the model list. It is not tested yet.")
        reason += "".join(f" {m['name']} is not installed ({score_text(m)})."
                          for m in able if m not in ready and rank(m) < rank(model))

    digest = installed[model["id"]]["digest"]
    if model.get("exact_version") and digest != model["exact_version"]:
        reason += (" Warning: this copy is not the version we tested." if model.get("scores")
                   else " Warning: this copy is not the version in the model list.")
    return {"model": model, "digest": digest, "reason": reason}
