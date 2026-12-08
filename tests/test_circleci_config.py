"""Static checks on CircleCI config (release-tag packaging hygiene)."""

from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / ".circleci" / "config.yml"
TEXT = CONFIG.read_text(encoding="utf-8")


def test_package_job_uses_python_build_module():
    """Tag pipelines must not invoke `setup.py sdist` (InvalidDistribution)."""
    assert "python -m build" in TEXT
    assert "python setup.py sdist bdist_wheel" not in TEXT


def test_changelog_job_skips_when_circle_tag_is_set():
    """`origin..HEAD` is empty on tags; the job must exit 0 instead."""
    assert "Skipping changelog check on tag" in TEXT
    assert 'if [ -n "${CIRCLE_TAG:-}" ]; then' in TEXT


def test_pytest_job_has_no_output_timeout():
    """Slow ES/Mongo suites exceeded the default 10m silence timeout."""
    assert "no_output_timeout: 20m" in TEXT
