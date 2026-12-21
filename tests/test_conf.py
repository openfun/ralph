"""Tests for Ralph's configuration loading."""

from importlib import reload
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from ralph import conf
from ralph.backends.data.es import ESDataBackend
from ralph.conf import (
    AuthBackend,
    AuthBackends,
    CommaSeparatedTuple,
    Settings,
    settings,
)
from ralph.exceptions import ConfigurationException


def test_conf_settings_field_value_priority(fs, monkeypatch):
    """Test that the Settings object field values are defined in the following
    descending order of priority:

        1. Arguments passed to the initializer.
        2. Environment variables.
        3. Dotenv variables (.env)
        4. Default values.
    """

    # 4. Using default value.
    assert str(Settings().AUTH_FILE) == str(settings.APP_DIR / "auth.json")

    # 3. Using dotenv variables (overrides default value).
    fs.create_file(".env", contents="RALPH_AUTH_FILE=/dotenv\n")
    assert str(Settings().AUTH_FILE) == "/dotenv"

    # 2. Using environment variable value (overrides dotenv value).
    monkeypatch.setenv("RALPH_AUTH_FILE", "/environment")
    assert str(Settings().AUTH_FILE) == "/environment"

    # 1. Using argument value (overrides environment value).
    assert str(Settings(AUTH_FILE="/argument").AUTH_FILE) == "/argument"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("foo", ("foo",)),
        (("foo",), ("foo",)),
        (["foo"], ("foo",)),
        ("foo,bar,baz", ("foo", "bar", "baz")),
    ],
)
def test_conf_comma_separated_list_with_valid_values(value, expected, monkeypatch):
    """Test the CommaSeparatedTuple pydantic data type with valid values."""
    assert TypeAdapter(CommaSeparatedTuple).validate_python(value) == expected
    monkeypatch.setenv("RALPH_BACKENDS__DATA__ES__HOSTS", "".join(value))
    assert ESDataBackend().settings.HOSTS == expected


@pytest.mark.parametrize("value", [{}, None])
def test_conf_comma_separated_list_with_invalid_values(value):
    """Test the CommaSeparatedTuple pydantic data type with invalid values."""
    with pytest.raises(ValidationError, match="2 validation errors for function-after"):
        TypeAdapter(CommaSeparatedTuple).validate_python(value)


@pytest.mark.parametrize(
    "value,is_valid,expected",
    [
        ("oidc", True, (AuthBackend.OIDC,)),
        ("basic", True, (AuthBackend.BASIC,)),
        ("bASIc", True, (AuthBackend.BASIC,)),
        ("oidc,basic", True, (AuthBackend.OIDC, AuthBackend.BASIC)),
        ("notvalid", False, None),
        ("basic,notvalid", False, None),
    ],
)
def test_conf_auth_backend(value, is_valid, expected, monkeypatch):
    """Test the AuthBackends data type with valid and invalid values."""
    if is_valid:
        assert TypeAdapter(AuthBackends).validate_python(value) == expected
        monkeypatch.setenv("RALPH_RUNSERVER_AUTH_BACKENDS", "".join(value))
        if "oidc" in value.lower():
            monkeypatch.setenv("RALPH_RUNSERVER_AUTH_OIDC_AUDIENCE", "http://client")
            monkeypatch.setenv(
                "RALPH_RUNSERVER_AUTH_OIDC_ISSUER_URI",
                "http://idp.example/realms/x",
            )
        reload(conf)
        assert conf.settings.RUNSERVER_AUTH_BACKENDS == expected
    else:
        with pytest.raises(ValueError, match="'notvalid' is not a valid AuthBackend"):
            TypeAdapter(AuthBackends).validate_python(value)


def test_conf_core_settings_should_impact_settings_defaults(monkeypatch):
    """Test that core settings update application settings values."""
    monkeypatch.setenv("RALPH_APP_DIR", "/foo")
    monkeypatch.setenv("RALPH_LOCALE_ENCODING", "ascii")
    reload(conf)

    # Configuration.
    assert conf.Settings.model_config["env_file_encoding"] == "ascii"

    # Properties.
    assert str(conf.settings.APP_DIR) == "/foo"
    assert conf.settings.LOCALE_ENCODING == "ascii"

    # Defaults.
    assert str(conf.settings.AUTH_FILE) == "/foo/auth.json"


def test_conf_restrict_defaults_are_enabled():
    """LRS restrict-by-authority and restrict-by-scopes default to True (audit A2)."""
    assert Settings.model_fields["LRS_RESTRICT_BY_AUTHORITY"].default is True
    assert Settings.model_fields["LRS_RESTRICT_BY_SCOPES"].default is True


def test_conf_env_dist_restrict_defaults_are_enabled():
    """.env.dist must ship the secure restrict defaults."""
    env_dist = (Path(__file__).resolve().parents[1] / ".env.dist").read_text(
        encoding="utf-8"
    )
    assert "RALPH_LRS_RESTRICT_BY_AUTHORITY=True" in env_dist
    assert "RALPH_LRS_RESTRICT_BY_SCOPES=True" in env_dist


def test_conf_forbidden_scopes_without_authority(monkeypatch):
    """Test that using RESTRICT_BY_SCOPES without RESTRICT_BY_AUTHORITY raises an
    error."""

    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_AUTHORITY", False)
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_SCOPES", True)

    with pytest.raises(
        ConfigurationException,
        match=(
            "LRS_RESTRICT_BY_AUTHORITY must be set to True if using "
            "LRS_RESTRICT_BY_SCOPES=True"
        ),
    ):
        reload(conf)


def test_conf_typo_restrict_by_scope_env_is_ignored(monkeypatch):
    """The misspelled RALPH_LRS_RESTRICT_BY_SCOPE env var must not enable scopes."""
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_AUTHORITY", "True")
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_SCOPES", "False")
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_SCOPE", "True")
    settings = Settings()
    assert settings.LRS_RESTRICT_BY_SCOPES is False


def test_conf_restrict_by_scopes_env_is_honored(monkeypatch):
    """RALPH_LRS_RESTRICT_BY_SCOPES (with S) must enable scope restriction."""
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_AUTHORITY", "True")
    monkeypatch.setenv("RALPH_LRS_RESTRICT_BY_SCOPES", "True")
    settings = Settings()
    assert settings.LRS_RESTRICT_BY_SCOPES is True
    assert settings.LRS_RESTRICT_BY_AUTHORITY is True


def test_conf_oidc_requires_audience_and_issuer(monkeypatch):
    """OIDC must not start with an empty audience or issuer (Helm template bug)."""
    monkeypatch.setenv("RALPH_RUNSERVER_AUTH_BACKENDS", "oidc")
    monkeypatch.setenv("RALPH_RUNSERVER_AUTH_OIDC_AUDIENCE", "")
    monkeypatch.setenv(
        "RALPH_RUNSERVER_AUTH_OIDC_ISSUER_URI",
        "http://idp.example/realms/x",
    )
    with pytest.raises(
        ConfigurationException,
        match="RUNSERVER_AUTH_OIDC_AUDIENCE and RUNSERVER_AUTH_OIDC_ISSUER_URI",
    ):
        Settings()
