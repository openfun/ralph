"""Static checks on Helm templates (audit C1 / C2 / M9)."""

import shutil
import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parents[1] / "src" / "helm" / "ralph"
CM_LRS = (CHART / "templates" / "cm_lrs.yaml").read_text(encoding="utf-8")
DEPLOYMENT = (CHART / "templates" / "deployment.yaml").read_text(encoding="utf-8")
HELM = shutil.which("helm")


def test_helm_hardening_defaults_off():
    """Existing Helm installs keep the previous pod spec until they opt in."""
    values = (CHART / "values.yaml").read_text(encoding="utf-8")
    assert "enabled: false" in values.split("hardening:", 1)[1]


def test_helm_restrict_defaults_are_enabled():
    """Chart values must enable authority and scope restriction by default."""
    values = (CHART / "values.yaml").read_text(encoding="utf-8")
    assert "restrictByAuthority: true" in values
    assert "restrictByScope: true" in values


def test_helm_emits_restrict_by_scopes_env():
    """The ConfigMap must set RALPH_LRS_RESTRICT_BY_SCOPES (trailing S)."""
    assert "RALPH_LRS_RESTRICT_BY_SCOPES:" in CM_LRS
    assert "RALPH_LRS_RESTRICT_BY_SCOPE:" not in CM_LRS


def test_helm_reads_oidc_audience_from_values():
    """OIDC audience/issuer must come from lrs.auth.oidc.*, not missing keys."""
    assert "lrs.auth.oidc.audience" in CM_LRS
    assert "lrs.auth.oidc.issuerURI" in CM_LRS
    assert "lrs.authOIDCAudience" not in CM_LRS
    assert "lrs.authOIDCIssuerURI" not in CM_LRS


def test_helm_casts_request_body_bytes_to_int():
    """Large YAML numbers are float64 in Helm; quote without int is scientific."""
    assert "int .Values.lrs.maxRequestBodyBytes" in CM_LRS
    assert "int .Values.lrs.maxStatementsPerPost" in CM_LRS


def test_helm_liveness_uses_lbheartbeat():
    """Liveness must not hit the database; readiness does."""
    live = DEPLOYMENT.split("livenessProbe:", 1)[1].split("readinessProbe:", 1)[0]
    ready = DEPLOYMENT.split("readinessProbe:", 1)[1]
    assert "path: /__lbheartbeat__" in live
    assert "path: /__heartbeat__" not in live
    assert "path: /__heartbeat__" in ready


def _helm_template(*extra: str) -> str:
    return subprocess.check_output(
        ["helm", "template", "lrs", str(CHART), *extra],
        text=True,
    )


@pytest.mark.skipif(HELM is None, reason="helm is not installed")
def test_helm_hardening_off_keeps_legacy_pod_spec():
    """Default chart must stay the previous open pod spec."""
    rendered = _helm_template()
    assert "runAsNonRoot: true" not in rendered
    assert "kind: PodDisruptionBudget" not in rendered
    assert "--forwarded-allow-ips" not in rendered
    assert "kind: NetworkPolicy" not in rendered


@pytest.mark.skipif(HELM is None, reason="helm is not installed")
def test_helm_hardening_on_sets_security_context():
    """hardening.enabled applies production defaults without dropping 3.9."""
    rendered = _helm_template("--set", "hardening.enabled=true")
    assert "runAsNonRoot: true" in rendered
    assert "- ALL" in rendered
    assert "allowPrivilegeEscalation: false" in rendered
    assert "--forwarded-allow-ips" in rendered
    assert "kind: PodDisruptionBudget" not in rendered
    assert "kind: NetworkPolicy" not in rendered


@pytest.mark.skipif(HELM is None, reason="helm is not installed")
def test_helm_hardening_pdb_requires_two_replicas():
    """A PDB with one replica would block rolling updates."""
    rendered = _helm_template(
        "--set",
        "hardening.enabled=true",
        "--set",
        "replicaCount=2",
    )
    assert "kind: PodDisruptionBudget" in rendered
