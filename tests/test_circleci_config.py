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


def test_package_job_runs_twine_check():
    """Twine 5.1.1 could not read setuptools Metadata 2.4 on tag pipelines."""
    assert "python -m twine check dist/*" in TEXT


def test_pip_audit_job_is_non_blocking():
    """pip-audit must run without being required by package/hub."""
    assert "pip-audit reported issues (informational, non-blocking)" in TEXT
    assert "requires:\n            - pip-audit" not in TEXT


def test_ci_extra_pins_twine_six():
    """Twine 5.1.1 cannot parse setuptools Metadata 2.4 Name/Version fields."""
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    assert "twine>=6.1,<8" in pyproject.read_text(encoding="utf-8")
