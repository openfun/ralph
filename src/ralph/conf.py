"""Configurations for Ralph."""

import io
import os
from enum import Enum
from pathlib import Path
from typing import Any, List, Optional, Tuple, Union
from urllib.parse import urlparse

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    AnyUrl,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    UrlConstraints,
    ValidatorFunctionWrapHandler,
    WrapValidator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing_extensions import Annotated

from ralph.exceptions import ConfigurationException
from ralph.utils import import_string

try:
    from click import get_app_dir
except ImportError:
    # If we use Ralph as a library and Click is not installed, we consider the
    # application directory to be the current directory. For non-CLI usage, it
    # has no consequences.
    from unittest.mock import Mock

    get_app_dir = Mock(return_value=".")


MODEL_PATH_SEPARATOR = "__"

NonEmptyStr = Annotated[str, Field(min_length=1)]
NonEmptyStrictStr = Annotated[str, StringConstraints(min_length=1, strict=True)]

BASE_SETTINGS_CONFIG = SettingsConfigDict(
    case_sensitive=True,
    env_nested_delimiter="__",
    env_prefix="RALPH_",
    extra="ignore",
    secrets_dir=os.environ.get("RALPH_SECRETS_DIR"),
)


class CoreSettings(BaseSettings):
    """Pydantic model for Ralph's core settings."""

    model_config = BASE_SETTINGS_CONFIG

    APP_DIR: Path = get_app_dir("ralph")
    LOCALE_ENCODING: str = getattr(io, "LOCALE_ENCODING", "utf8")


core_settings = CoreSettings()


def validate_comma_separated_tuple(value: Union[str, Tuple[str, ...]]) -> Tuple[str]:
    """Checks whether the value is a comma separated string or a tuple."""
    if isinstance(value, tuple):
        return value

    if isinstance(value, str):
        return tuple(value.split(","))

    raise TypeError("Invalid comma separated tuple")


CommaSeparatedTuple = Annotated[
    Union[str, Tuple[str, ...]], AfterValidator(validate_comma_separated_tuple)
]


class InstantiableSettingsItem(BaseModel):
    """Pydantic model for a settings configuration item that can be instantiated."""

    _class_path: str = None

    def get_instance(self, **init_parameters):
        """Return an instance of the settings item class using its `_class_path`."""
        return import_string(self._class_path)(**init_parameters)


class ClientOptions(BaseModel):
    """Pydantic model for additional client options."""

    model_config = ConfigDict(extra="forbid")


class HeadersParameters(BaseModel):
    """Pydantic model for headers parameters."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


# Active parser Settings.
class ESParserSettings(InstantiableSettingsItem):
    """Pydantic model for Elasticsearch parser configuration settings."""

    _class_path: str = "ralph.parsers.ElasticSearchParser"


class GELFParserSettings(InstantiableSettingsItem):
    """Pydantic model for GELF parser configuration settings."""

    _class_path: str = "ralph.parsers.GELFParser"


class ParserSettings(BaseModel):
    """Pydantic model for parsers configuration settings."""

    GELF: GELFParserSettings = GELFParserSettings()
    ES: ESParserSettings = ESParserSettings()


class XapiForwardingConfigurationSettings(BaseModel):
    """Pydantic model for xAPI forwarding configuration item."""

    url: AnyUrl
    is_active: bool
    basic_username: NonEmptyStr
    basic_password: SecretStr
    max_retries: int
    timeout: float


class AuthBackend(str, Enum):
    """Model for valid authentication methods."""

    BASIC = "basic"
    OIDC = "oidc"


def validate_auth_backends(
    value: Union[str, Tuple[str, ...], List[str]],
) -> Tuple[AuthBackend]:
    """Check whether the value is a comma separated string or a list/tuple."""
    if isinstance(value, (tuple, list)):
        return tuple(AuthBackend(val.lower()) for val in value)

    if isinstance(value, str):
        return tuple(AuthBackend(val) for val in value.lower().split(","))

    raise TypeError("Invalid comma separated tuple")


AuthBackends = Annotated[
    Union[str, Tuple[str, ...], List[str]], AfterValidator(validate_auth_backends)
]

CorsAllowOriginUrlTypeAdapter = TypeAdapter(
    Annotated[
        AnyHttpUrl,
        UrlConstraints(
            allowed_schemes=["http", "https"],
            host_required=True,
            preserve_empty_path=True,
        ),
    ]
)


def validate_cors_allow_origin_url(
    value: Any, _handler: ValidatorFunctionWrapHandler
) -> str:
    """Accepts url strings set in the 'Origin' header of a HTTP/HTTPS request.

    Validates scheme (http or https), host, and an port.

    Note: Pydantic's URL parser automatically adds the default port for
          a given schema to URLs.
          This is good in most cases, except preflight requests
          expect the 'Origin' header (which do not specify port if not default)
          to match our allowed URL EXACTLY.
          So we remove the port from Pydantic's output if we did not provide it
          in the first place.
    """
    url: AnyHttpUrl = CorsAllowOriginUrlTypeAdapter.validate_python(value)
    if url.username is not None or url.password is not None:
        raise ValueError(
            "CORS AllowOrigin URLs should not include username or password"
        )
    if url.path is not None:
        raise ValueError("CORS AllowOrigin URLs should have an empty path")
    parsed_url = urlparse(value)
    explicit_port = parsed_url.port
    port_suffix = ":" + str(explicit_port) if explicit_port is not None else ""
    origin = f"{url.scheme}://{url.host}{port_suffix}"
    if origin != str(value):
        raise ValueError(
            f"CORS AllowOrigin URL format incorrect."
            f" Expected: {origin}, got: {str(value)}"
        )
    return origin


CorsAllowOriginUrl = Annotated[str, WrapValidator(validate_cors_allow_origin_url)]


class Settings(BaseSettings):
    """Pydantic model for Ralph's global environment & configuration settings."""

    model_config = {
        **BASE_SETTINGS_CONFIG,
        **SettingsConfigDict(
            env_file=".env", env_file_encoding=core_settings.LOCALE_ENCODING
        ),
    }

    _CORE: CoreSettings = core_settings
    AUTH_FILE: Path = _CORE.APP_DIR / "auth.json"
    AUTH_CACHE_MAX_SIZE: int = 100
    AUTH_CACHE_TTL: int = 3600
    AUTH_OIDC_CACHE_TTL: int = 60
    CONVERTER_EDX_XAPI_UUID_NAMESPACE: Optional[str] = None
    EXECUTION_ENVIRONMENT: str = "development"
    HISTORY_FILE: Path = _CORE.APP_DIR / "history.json"
    LOGGING: dict = {
        "version": 1,
        "propagate": True,
        "formatters": {
            "ralph": {
                "format": "%(asctime)-23s %(levelname)-8s %(name)-8s %(message)s"
            },
        },
        "filters": {
            "drop_query_string": {
                "()": "ralph.logger.DropQueryStringFilter",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "level": "INFO",
                "stream": "ext://sys.stderr",
                "formatter": "ralph",
                "filters": ["drop_query_string"],
            },
        },
        "loggers": {
            "ralph": {
                "handlers": ["console"],
                "level": "INFO",
            },
            "swiftclient": {
                "handlers": ["console"],
                "level": "ERROR",
            },
            "uvicorn": {
                "handlers": ["console"],
                "level": "INFO",
            },
        },
    }
    PARSERS: ParserSettings = ParserSettings()
    RUNSERVER_AUTH_BACKENDS: AuthBackends = TypeAdapter(AuthBackends).validate_python(
        "Basic"
    )
    RUNSERVER_AUTH_OIDC_AUDIENCE: Optional[str] = None
    RUNSERVER_AUTH_OIDC_ISSUER_URI: Optional[AnyHttpUrl] = None
    RUNSERVER_AUTH_OIDC_CLIENT_ID: Optional[str] = None
    RUNSERVER_AUTH_OIDC_CLIENT_SECRET: Optional[str] = None
    RUNSERVER_BACKEND: str = "es"
    RUNSERVER_HOST: str = "0.0.0.0"  # noqa: S104
    RUNSERVER_MAX_SEARCH_HITS_COUNT: int = 100
    RUNSERVER_MAX_REQUEST_BODY_BYTES: int = 16 * 1024 * 1024
    RUNSERVER_MAX_STATEMENTS_PER_POST: int = 10000
    RUNSERVER_POINT_IN_TIME_KEEP_ALIVE: str = "1m"
    RUNSERVER_PORT: int = 8100
    RUNSERVER_CORS_ALLOW_ORIGINS: List[CorsAllowOriginUrl] = Field(
        [],
        title="CORS Allowed Origins",
        description="List of allowed origins URL when using CORS",
        examples=[
            ["https://my-allowed-origin.com", "https://my-other-allowed-origin.com"]
        ],
    )
    LRS_RESTRICT_BY_AUTHORITY: bool = False
    LRS_RESTRICT_BY_SCOPES: bool = False
    LRS_PAGINATION_KEY: Optional[SecretStr] = None
    LRS_PARTIAL_SUCCESS_DEFAULT: bool = False
    LRS_MONGO_UNIQUE_STATEMENT_IDS: bool = False
    LRS_CLICKHOUSE_UNIQUE_EVENT_IDS: bool = False
    LRS_ELASTICSEARCH_VALIDATE_KEYS: bool = True
    SENTRY_CLI_TRACES_SAMPLE_RATE: float = 0.1
    SENTRY_DSN: Optional[str] = None
    SENTRY_IGNORE_HEALTH_CHECKS: bool = False
    SENTRY_LRS_TRACES_SAMPLE_RATE: float = 0.1
    XAPI_FORWARDINGS: List[XapiForwardingConfigurationSettings] = []

    @property
    def APP_DIR(self) -> Path:
        """Return the path to Ralph's configuration directory."""
        return self._CORE.APP_DIR

    @property
    def LOCALE_ENCODING(self) -> str:
        """Return Ralph's default locale encoding."""
        return self._CORE.LOCALE_ENCODING

    @model_validator(mode="before")
    @classmethod
    def validate_paths(cls, values):
        """Coerce fields to `Path`."""
        for field in ["AUTH_FILE", "HISTORY_FILE"]:
            if field in values:
                if isinstance(values[field], str):
                    values[field] = Path(values[field])
        return values

    @model_validator(mode="after")
    def check_restriction_compatibility(self):
        """Raise an error if scopes are being used without authority restriction."""
        if self.LRS_RESTRICT_BY_SCOPES and not self.LRS_RESTRICT_BY_AUTHORITY:
            raise ConfigurationException(
                "LRS_RESTRICT_BY_AUTHORITY must be set to True if using "
                "LRS_RESTRICT_BY_SCOPES=True"
            )
        return self

    @model_validator(mode="after")
    def check_oidc_audience_and_issuer(self):
        """Refuse OIDC when audience or issuer is missing (empty Helm keys)."""
        if AuthBackend.OIDC not in self.RUNSERVER_AUTH_BACKENDS:
            return self
        if (
            not self.RUNSERVER_AUTH_OIDC_AUDIENCE
            or not self.RUNSERVER_AUTH_OIDC_ISSUER_URI
        ):
            raise ConfigurationException(
                "RUNSERVER_AUTH_OIDC_AUDIENCE and RUNSERVER_AUTH_OIDC_ISSUER_URI "
                "must be set when OIDC authentication is enabled"
            )
        return self


settings = Settings()
