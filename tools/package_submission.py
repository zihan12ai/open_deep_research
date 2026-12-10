"""Package tracked project files, excluding local credentials and runtime data."""

import hashlib
import json
import os
import subprocess
import zipfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode("utf-8").split("\0")
    secrets = [value for key, value in os.environ.items() if ("KEY" in key or "TOKEN" in key) and len(value) > 10]
    env = root / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and ("KEY" in key or "TOKEN" in key):
                value = value.strip().strip("\"'")
                if len(value) > 10:
                    secrets.append(value)
    files = {}
    for name in filter(None, paths):
        path = root / name
        if not path.resolve().is_relative_to(root):
            raise ValueError("Tracked path leaves project directory")
        if any(part in {".git", ".venv", "tmp", "dist", ".research_tasks", "__pycache__"} for part in path.relative_to(root).parts):
            raise ValueError("Local runtime data must not be packaged")
        if path.name.startswith(".env") and path.name != ".env.example":
            raise ValueError("Credential file must not be packaged")
        content = path.read_bytes()
        if any(secret.encode() in content for secret in secrets):
            raise ValueError("Configured credential found in tracked content")
        files[path.relative_to(root).as_posix()] = content
    for required in ["SUBMISSION.md", "README.md", "docs/design.md", "uv.lock", ".env.example", "src/open_deep_research/runtime.py"]:
        if required not in files:
            raise ValueError("Missing required submission file: " + required)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "diff", "HEAD", "--name-only"], cwd=root))
    manifest = {"git_revision": revision, "tracked_changes_after_commit": dirty, "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    output = root / "dist" / "research-employee-submission.zip"
    output.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr("research-employee/" + name, data)
        archive.writestr("research-employee/submission-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError("Archive integrity check failed")
        for name, expected in manifest["files"].items():
            if hashlib.sha256(archive.read("research-employee/" + name)).hexdigest() != expected:
                raise ValueError("Archive file hash mismatch")
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".sha256").write_text(digest + "  " + output.name + "\n", encoding="utf-8")
    print(json.dumps({"archive": str(output), "files": len(files), "bytes": output.stat().st_size, "sha256": digest, "clean_revision": not dirty}, indent=2))


if __name__ == "__main__":
    main()
