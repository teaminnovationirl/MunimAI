"""Deploy MunimAI to a Hugging Face Docker Space.

Usage (from repo root):
    uv run --project backend --with huggingface_hub python deploy/deploy_hf.py [--space owner/name]

Reads from .env (never printed): HF_TOKEN (write token, required), LLM_API_KEY (optional, becomes
a Space secret), LLM_MODEL_VISION (optional variable), DEPLOY_ADMIN_PASSWORD (optional secret for
the team's demo-panel login on the public instance).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "deploy" / ".staging"
INCLUDE_PREFIXES = ("backend/", "frontend/", "data/", "deploy/entrypoint.sh", "Dockerfile")
# backend/tests stays: the seed loads its rules corpus from backend/tests/fixtures.
EXCLUDE_PARTS = ("/.venv/", "/node_modules/", "/dist/", "__pycache__")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def stage_files() -> int:
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    if STAGING.exists():
        shutil.rmtree(STAGING)
    count = 0
    for rel in listed:
        if not rel.startswith(INCLUDE_PREFIXES) or any(p in f"/{rel}" for p in EXCLUDE_PARTS):
            continue
        src = ROOT / rel
        if not src.is_file():
            continue
        dst = STAGING / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        count += 1
    shutil.copy2(ROOT / "deploy" / "hf_space_README.md", STAGING / "README.md")
    return count


def space_url(repo_id: str) -> str:
    sub = re.sub(r"[^a-z0-9-]", "-", repo_id.lower().replace("/", "-"))
    return f"https://{sub}.hf.space"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--space", default="", help="owner/name (default: <you>/munimai)")
    parser.add_argument("--private", action="store_true")
    args = parser.parse_args()

    env = read_env(ROOT / ".env")
    token = env.get("HF_TOKEN", "")
    if not token:
        print("HF_TOKEN missing in .env (create a write token at huggingface.co/settings/tokens).")
        return 1

    api = HfApi(token=token)
    owner = api.whoami()["name"]
    repo_id = args.space or f"{owner}/munimai"
    api.create_repo(
        repo_id, repo_type="space", space_sdk="docker", exist_ok=True, private=args.private
    )

    if env.get("LLM_API_KEY"):
        api.add_space_secret(repo_id, "LLM_API_KEY", env["LLM_API_KEY"])
        api.add_space_variable(repo_id, "LLM_PROVIDER", "gemini")
        print("LLM_API_KEY stored as a Space secret (live bill reading on).")
    if env.get("LLM_MODEL_VISION"):
        api.add_space_variable(repo_id, "LLM_MODEL_VISION", env["LLM_MODEL_VISION"])
    if env.get("DEPLOY_ADMIN_PASSWORD"):
        api.add_space_secret(repo_id, "DEMO_ADMIN_PASSWORD", env["DEPLOY_ADMIN_PASSWORD"])

    count = stage_files()
    print(f"Uploading {count} files to spaces/{repo_id} ...")
    api.upload_folder(
        folder_path=str(STAGING),
        repo_id=repo_id,
        repo_type="space",
        commit_message="Deploy MunimAI",
        delete_patterns=["*"],
    )
    print(f"Space page : https://huggingface.co/spaces/{repo_id}")
    print(f"App URL    : {space_url(repo_id)}  (give judges this one)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
