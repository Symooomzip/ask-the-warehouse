"""Upload the model gateway to a Hugging Face Docker Space.

Log in first with `hf auth login` (a token with write access); the token is
read from your local Hugging Face cache and is never stored in this repository.

    python deploy/push_space.py <hf-username>/ask-the-warehouse-api --origin https://<site-origin>
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import tempfile

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[1]
SPACE_FILES = ROOT / "deploy" / "hf-space"
ADAPTER = ROOT / "models" / "adapter" / "pilot-001-f16.gguf"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("space", help="Space id, e.g. your-name/ask-the-warehouse-api")
    parser.add_argument("--adapter", type=Path, default=ADAPTER)
    parser.add_argument("--origin", action="append", default=[],
                        help="Allowed site origin for CORS (repeatable), e.g. https://your-name.github.io")
    args = parser.parse_args()
    if not args.adapter.exists():
        raise SystemExit(f"Adapter not found: {args.adapter}")

    api = HfApi()
    api.create_repo(args.space, repo_type="space", space_sdk="docker", exist_ok=True)
    if args.origin:
        api.add_space_variable(args.space, "ALLOWED_ORIGINS", ",".join(args.origin))
    with tempfile.TemporaryDirectory() as directory:
        staging = Path(directory)
        for name in ("Dockerfile", "README.md", "app.py", "start.sh", "requirements.txt"):
            shutil.copy2(SPACE_FILES / name, staging / name)
        shutil.copy2(args.adapter, staging / "adapter.gguf")
        # start.sh must keep Unix line endings even when checked out on Windows.
        start = staging / "start.sh"
        start.write_bytes(start.read_bytes().replace(b"\r\n", b"\n"))
        api.upload_folder(folder_path=staging, repo_id=args.space, repo_type="space",
                          commit_message="Deploy model gateway")
    owner, name = args.space.split("/")
    print(f"Uploaded. Build logs: https://huggingface.co/spaces/{args.space}")
    print(f"API URL for VITE_MODEL_ENDPOINT: https://{owner.lower()}-{name.lower().replace('_', '-')}.hf.space")


if __name__ == "__main__":
    main()
