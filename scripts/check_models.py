#!/usr/bin/env python3
"""Checks that each model in the list was downloaded whole and is the recorded version.

Run it from the repository root. It reads only local files and needs no network:

    python3 -m scripts.check_models

Every file is hashed and compared with the fingerprint in the model's manifest.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

from server.router import list_models

STORE = Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))

PUBLISHED = "application/vnd.docker.distribution.manifest.v2+json"


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def files_of(manifest):
    """The settings file, and every other file in order with its kind. A repeat counts once."""
    layers = [(part.get("mediaType"), part["digest"]) for part in manifest["layers"]
              if "manifest" not in part.get("mediaType", "")]
    return manifest["config"]["digest"], list(dict.fromkeys(layers))


def check(model, store=STORE):
    """Returns what was found, with a list of problems that is empty when all is well."""
    name, tag = model["id"].split(":")
    manifest = store / "manifests" / "registry.ollama.ai" / "library" / name / tag
    if not manifest.is_file():
        return {"problems": ["not installed"]}
    problems, size = [], 0
    try:
        content = json.loads(manifest.read_text())
        parts = [content["config"], *content["layers"]]
        # Ollama rewrites the manifest when it installs a model, and keeps the published one
        # beside it. Both must list the same files, apart from the published manifests themselves.
        published = [part["digest"] for part in parts if part.get("mediaType") == PUBLISHED]
        if published:
            listed = json.loads((store / "blobs" / published[0].replace(":", "-")).read_text())
            if files_of(listed) != files_of(content):
                problems.append("its files are not the ones the publisher listed")
        files = {part["digest"]: part["size"] for part in parts}  # An entry may repeat. Each is checked once.
        if not all(isinstance(digest, str) and isinstance(length, int) for digest, length in files.items()):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"problems": ["its list of files is damaged"]}
    for digest, expected in files.items():
        blob = store / "blobs" / digest.replace(":", "-")
        size += expected
        if not blob.is_file():
            problems.append(f"missing file {digest[:19]}")
        elif blob.stat().st_size != expected:
            problems.append(f"wrong size {digest[:19]}")
        elif f"sha256:{sha256(blob)}" != digest:
            problems.append(f"damaged file {digest[:19]}")
    # The version is the fingerprint of the published manifest, as in `ollama list`.
    version = published[0].removeprefix("sha256:") if published else sha256(manifest)
    if model.get("exact_version") and model["exact_version"] != version:
        problems.append(f"version {version[:12]} is not the recorded one, {model['exact_version'][:12]}")
    return {"version": version, "files": len(files), "gb": round(size / 1e9, 2), "problems": problems}


def main():
    failed = False
    for model in list_models():
        found = check(model)
        failed = failed or bool(found["problems"])
        print(f"{model['id']}: {'; '.join(found['problems']) or 'whole'}", flush=True)
        if "version" in found:
            print(f"  version {found['version']}\n  {found['files']} files, {found['gb']} GB")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
