"""Guard against shipping the well-known Helm demo password hash."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# bcrypt of "password" that shipped in src/helm/manifests/auth-demo.json
# until 6.0.0. Must never reappear in the tree.
KNOWN_DEMO_HASH = "$2b$12$JFK.YCdbUWD2rS94fT4.m.KC/fIMzUMPMtjaD4t3t1iAfqki3ZPOq"


def test_known_admin_password_hash_is_not_in_the_repository():
    """CI / Helm manifests must not contain the public admin/password hash."""
    hits = []
    for path in REPO.rglob("*"):
        if not path.is_file():
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        if any(part in {".git", ".venv", "dist", "__pycache__"} for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if KNOWN_DEMO_HASH in text:
            hits.append(str(path.relative_to(REPO)))
    assert hits == [], f"known demo hash found in: {hits}"
