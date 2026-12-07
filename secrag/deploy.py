"""Push the bundle (python -m secrag.bundle) to a Hugging Face Docker Space.

    hf auth login                         # once, in your own terminal
    python -m secrag.deploy               # -> https://huggingface.co/spaces/<you>/sec-rag
    python -m secrag.deploy --private

The LLM key is NOT uploaded: add LLM_API_KEY yourself under the Space's
Settings -> Variables and secrets. Without it the demo is search-only.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

# The package points HF_HOME at the model cache drive; the login token lives in the default
# location, so look for it there.
_default_token = Path.home() / ".cache" / "huggingface" / "token"
if _default_token.exists():
    os.environ.setdefault("HF_TOKEN_PATH", str(_default_token))

from huggingface_hub import HfApi  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="sec-rag")
    ap.add_argument("--dir", type=Path, default=ROOT / "deploy" / "space")
    ap.add_argument("--private", action="store_true")
    args = ap.parse_args()
    if not (args.dir / "Dockerfile").exists():
        raise SystemExit(f"no bundle in {args.dir}: run  python -m secrag.bundle")

    api = HfApi()
    user = api.whoami()["name"]
    repo = f"{user}/{args.name}"
    api.create_repo(repo, repo_type="space", space_sdk="docker", private=args.private, exist_ok=True)
    api.upload_folder(repo_id=repo, repo_type="space", folder_path=args.dir,
                      commit_message="Deploy sec-rag bundle", delete_patterns=["*"])
    print(f"https://huggingface.co/spaces/{repo}")
    print("Build logs: the Space page -> Logs. Add LLM_API_KEY under Settings -> Variables and secrets.")


if __name__ == "__main__":
    main()
