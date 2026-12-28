"""Static checks on the production Docker image."""

from pathlib import Path
from typing import Optional

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"


def _stage(text: str, header: str, until: Optional[str]) -> str:
    chunk = text.split(header, 1)[1]
    if until:
        chunk = chunk.split(until, 1)[0]
    return chunk


def test_dockerfile_pins_python_slim_by_digest():
    """The base image must be a 3.12 slim tag pinned by sha256 digest."""
    from_line = next(
        line
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if line.startswith("FROM python:")
    )
    assert from_line.startswith("FROM python:3.12"), from_line
    assert "-slim@" in from_line
    assert "sha256:" in from_line
    assert "3.13" not in from_line


def test_dockerfile_network_tools_are_development_only():
    """Production must not ship curl, wget, or jq (Compose DB healthchecks do)."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    core = _stage(text, "# -- Core --", "# -- Development --")
    development = _stage(text, "# -- Development --", "# -- Production --")
    production = _stage(text, "# -- Production --", None)
    for tool in ("curl", "wget", "jq"):
        assert tool not in core, f"{tool} must not be installed on core/production"
        assert tool not in production, f"{tool} must not be installed on production"
        assert tool in development, f"{tool} stays available on development"


def test_production_healthchecks_do_not_exec_curl():
    """CI and Swarm must not assume curl exists inside the production image."""
    circleci = (DOCKERFILE.parent / ".circleci" / "config.yml").read_text(
        encoding="utf-8"
    )
    swarm = (DOCKERFILE.parent / "src" / "swarm" / "docker-compose.prod.yml").read_text(
        encoding="utf-8"
    )
    assert "exec svc/lrs-ralph -- curl" not in circleci
    assert "urllib.request" in circleci
    assert "curl" not in swarm
    assert "urllib.request" in swarm
