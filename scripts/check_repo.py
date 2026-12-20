import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_PATHS = [
    ".env.example",
    ".gitignore",
    ".github/workflows/ci.yml",
    "CONTRIBUTING.md",
    "README.md",
    "colab_backend.ipynb",
    "docker-compose.yml",
    "backend/__init__.py",
    "backend/.dockerignore",
    "backend/Dockerfile",
    "backend/main.py",
    "backend/requirements.txt",
    "backend/requirements-dev.txt",
    "backend/stt.py",
    "backend/translator.py",
    "backend/tts.py",
    "extension/manifest.json",
    "extension/background.js",
    "extension/content.js",
    "extension/offscreen.html",
    "extension/offscreen.js",
    "extension/overlay.css",
    "extension/pcm-processor.js",
    "extension/popup/popup.html",
    "extension/popup/popup.js",
]

IGNORE_DIRS = {".git", "venv", ".venv", "__pycache__", "node_modules"}


def has_hidden_unicode(name: str) -> list[str]:
    issues = []
    for ch in name:
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cc") or (cat == "Zs" and ch != " "):
            issues.append(f"U+{ord(ch):04X} ({unicodedata.name(ch, 'UNKNOWN')})")
    return issues


def main() -> int:
    errors: list[str] = []

    # 1. Hidden Unicode characters in file & directory names
    for path in ROOT.rglob("*"):
        if any(part in IGNORE_DIRS for part in path.parts):
            continue
        for part in path.relative_to(ROOT).parts:
            bad = has_hidden_unicode(part)
            if bad:
                errors.append(
                    f"Hidden Unicode in path '{path.relative_to(ROOT)}': {', '.join(bad)}"
                )

    # 2. Required repository files
    for rel in REQUIRED_PATHS:
        if not (ROOT / rel).exists():
            errors.append(f"Missing required file: {rel}")

    # 3. Validate manifest.json structure & referenced files
    manifest_path = ROOT / "extension/manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("manifest_version") != 3:
            errors.append("manifest.json must declare manifest_version: 3")
        sw = manifest.get("background", {}).get("service_worker")
        if not sw or not (ROOT / "extension" / sw).exists():
            errors.append(f"manifest.json service_worker missing: {sw}")
        popup = manifest.get("action", {}).get("default_popup")
        if not popup or not (ROOT / "extension" / popup).exists():
            errors.append(f"manifest.json default_popup missing: {popup}")
        for entry in manifest.get("content_scripts", []):
            for asset in entry.get("js", []) + entry.get("css", []):
                if not (ROOT / "extension" / asset).exists():
                    errors.append(f"manifest.json content_script asset missing: {asset}")

    # 4. Validate Colab notebook JSON
    nb_path = ROOT / "colab_backend.ipynb"
    if nb_path.exists():
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        if not isinstance(nb.get("cells"), list) or len(nb["cells"]) == 0:
            errors.append("colab_backend.ipynb has no cells")

    # 5. Check duplicate dependencies in backend/requirements.txt
    req_path = ROOT / "backend/requirements.txt"
    if req_path.exists():
        seen: set[str] = set()
        for raw_line in req_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            pkg = re.split(r"[<>=!~;\[]", line, maxsplit=1)[0].strip().lower()
            pkg = pkg.replace("_", "-")
            if pkg in seen:
                errors.append(f"Duplicate package in backend/requirements.txt: {pkg}")
            seen.add(pkg)

    if errors:
        print("Repository validation FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("Repository validation PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
