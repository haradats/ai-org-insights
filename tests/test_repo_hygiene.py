"""Guard the public tree against tenant-specific strings from the private source."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".aoi-cache", "dist", "build"}


def _chars(*codes: int) -> str:
    return "".join(chr(code) for code in codes)


# Built from code points so the source tree does not contain the banned text.
NEEDLES = [
    _chars(110, 116, 116, 100, 97, 116, 97),
    _chars(97, 112, 112, 102, 111, 114, 109),
    _chars(30003, 35531, 26360),
    _chars(78, 84, 84) + _chars(12487, 12540, 12479),
]


def test_tree_has_no_tenant_specific_strings():
    hits = []
    for path in ROOT.rglob("*"):
        if any(part in SKIP for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix in {".pyc", ".png", ".parquet"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lowered = text.lower()
        for needle in NEEDLES:
            if needle.lower() in lowered:
                hits.append(f"{path.relative_to(ROOT)} contains {needle}")
        token = _chars(78, 84, 84)
        if f"\n{token}" in text or f" {token}" in text or f"{token} " in text:
            hits.append(f"{path.relative_to(ROOT)} contains a banned token")
    assert hits == []
