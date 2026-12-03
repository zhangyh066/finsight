import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse


LINK_PATTERN = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def markdown_files(root: Path):
    return [*sorted(root.glob("*.md")), *sorted(root.glob("docs/**/*.md"))]


def find_missing_links(root: Path):
    root = Path(root)
    checked = 0
    missing = []
    for file in markdown_files(root):
        for raw_target in LINK_PATTERN.findall(file.read_text(encoding="utf-8")):
            target = raw_target.strip().strip("<>")
            if not target or target.startswith("#") or urlparse(target).scheme:
                continue
            checked += 1
            relative = unquote(target.split("#")[0])
            if not (file.parent / relative).resolve().exists():
                missing.append({"file": str(file.relative_to(root)), "target": raw_target})
    return checked, missing


def main():
    root = Path(__file__).resolve().parent.parent
    checked, missing = find_missing_links(root)
    print(json.dumps({
        "checked_relative_links": checked,
        "missing": missing,
        "status": "error" if missing else "available",
    }, ensure_ascii=False, indent=2))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
