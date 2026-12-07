"""sec-rag. Importing the package loads KEY=VALUE lines from the project's .env into the
environment (without overriding variables already set). This must happen before
huggingface_hub loads, so HF_HOME can move the model cache to another drive.

Settings: HF_HOME, SECRAG_MODEL (embedding model name or local path), SECRAG_MODE
(default search mode), LLM_API_KEY / LLM_BASE_URL / LLM_MODEL (see llm.py)."""

import os
from pathlib import Path

_env = Path(__file__).resolve().parent.parent / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
