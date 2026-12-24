"""Basic authentication & authorization related tools for the Ralph API."""

import hashlib
import hmac
import logging
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any, Iterator, List, Optional, Tuple

import bcrypt
from cachetools import TTLCache, cached
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import RootModel, model_validator
from starlette.authentication import AuthenticationError

import ralph.conf
from ralph.api.auth.user import AuthenticatedUser
from ralph.conf import AuthBackend, settings

# Unused password used to avoid timing attacks, by comparing passwords supplied
# with invalid credentials to something innocuous with the same method as if
# it were a legitimate user.
UNUSED_PASSWORD = bcrypt.hashpw(b"ralph", bcrypt.gensalt())
# Process-local HMAC key so TTLCache entries do not store the password in
# plaintext. Restarting the process rotates the key and empties the cache.
_AUTH_CACHE_HMAC_KEY = os.urandom(32)


security = HTTPBasic(auto_error=False)


async def _optional_basic_credentials(
    request: Request,
) -> Optional[HTTPBasicCredentials]:
    """Parse Basic credentials; malformed headers become None (401 later).

    FastAPI 0.128 ``HTTPBasic(auto_error=False)`` still raises 401
    ``Not authenticated`` on invalid base64. Return None so the LRS
    keeps ``Invalid authentication credentials``.
    """
    try:
        return await security(request)
    except HTTPException:
        return None


# API auth logger
logger = logging.getLogger(__name__)


class UserCredentials(AuthenticatedUser):
    """Pydantic model for user credentials as stored in the credentials file.

    Attributes:
        hash (str): Consists of the hashed password for a declared user.
        username (str): Consists of the username for a declared user.
    """

    hash: str
    username: str


class ServerUsersCredentials(RootModel[List[UserCredentials]]):
    """Custom root pydantic model.

    Describe expected list of all server users credentials as stored in
    the credentials file.

    Attributes:
        root (List): Custom root consisting of the
                        list of all server users credentials.
    """

    def __add__(self, other) -> Any:  # noqa: D105
        return ServerUsersCredentials.model_validate(self.root + other.root)

    def __getitem__(self, item: int) -> UserCredentials:  # noqa: D105
        return self.root[item]

    def __len__(self) -> int:  # noqa: D105
        return len(self.root)

    def __iter__(self) -> Iterator[UserCredentials]:  # noqa: D105
        return iter(self.root)

    @model_validator(mode="after")
    def ensure_unique_username(self) -> Any:
        """Every username should be unique among registered users."""
        usernames = [entry.username for entry in self.root]
        if len(usernames) != len(set(usernames)):
            raise ValueError(
                "You cannot create multiple credentials with the same username"
            )
        return self


def _auth_file_mtime(auth_file: os.PathLike) -> float:
    """Return the credentials file mtime, or -1 if it is missing."""
    try:
        return Path(auth_file).stat().st_mtime
    except OSError:
        return -1.0


@lru_cache(maxsize=8)
def _load_stored_credentials(auth_file: str, _mtime: float) -> ServerUsersCredentials:
    """Read and parse *auth_file*; *_mtime* is only a cache key."""
    path = Path(auth_file)
    if not path.exists():
        msg = "Credentials file <%s> not found."
        logger.warning(msg, path)
        raise AuthenticationError(msg.format(path))

    with open(path, encoding=ralph.conf.settings.LOCALE_ENCODING) as file:
        return ServerUsersCredentials.model_validate_json(file.read())


def get_stored_credentials(auth_file: os.PathLike) -> ServerUsersCredentials:
    """Helper to read the credentials/scopes file.

    Credentials are cached until the file's modification time changes so a
    user added or removed from ``auth.json`` is picked up without restart.
    """
    path = Path(auth_file)
    return _load_stored_credentials(str(path), _auth_file_mtime(path))


def _clear_stored_credentials_cache() -> None:
    _load_stored_credentials.cache_clear()


get_stored_credentials.cache_clear = _clear_stored_credentials_cache


def _basic_auth_user_cache_key(
    credentials: Optional[HTTPBasicCredentials] = None,
) -> Optional[Tuple[str, float, str, str]]:
    """TTLCache key: path, mtime, username, HMAC of the password (not plaintext)."""
    if credentials is None:
        return None
    auth_file = ralph.conf.settings.AUTH_FILE
    password_mac = hmac.new(
        _AUTH_CACHE_HMAC_KEY,
        credentials.password.encode(ralph.conf.settings.LOCALE_ENCODING),
        hashlib.sha256,
    ).hexdigest()
    return (
        str(auth_file),
        _auth_file_mtime(auth_file),
        credentials.username,
        password_mac,
    )


@cached(
    TTLCache(maxsize=settings.AUTH_CACHE_MAX_SIZE, ttl=settings.AUTH_CACHE_TTL),
    lock=Lock(),
    key=_basic_auth_user_cache_key,
)
def get_basic_auth_user(
    credentials: Optional[HTTPBasicCredentials] = Depends(_optional_basic_credentials),
) -> AuthenticatedUser:
    """Check valid auth parameters.

    Get the basic auth parameters from the Authorization header, and checks them
    against our own list of hashed credentials.

    Args:
        credentials (iterator): auth parameters from the Authorization header

    Raises:
        HTTPException
    """
    if AuthBackend.BASIC not in settings.RUNSERVER_AUTH_BACKENDS:
        logger.debug("Not using Basic auth. The Basic backend is disabled")
        return None

    if not credentials:
        logger.debug("No credentials were found for Basic auth")
        return None

    try:
        user = next(
            filter(
                lambda u: u.username == credentials.username,
                get_stored_credentials(ralph.conf.settings.AUTH_FILE),
            )
        )
        hashed_password = user.hash
    except StopIteration:
        # next() gets the first item in the enumerable; if there is none, it
        # raises a StopIteration error as it is out of bounds.
        logger.warning(
            "User %s tried to authenticate but this account does not exists",
            credentials.username,
        )
        hashed_password = None
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    # Check that a password was passed
    if not hashed_password:
        # We're doing a bogus password check anyway to avoid timing attacks on
        # usernames
        bcrypt.checkpw(
            credentials.password.encode(settings.LOCALE_ENCODING), UNUSED_PASSWORD
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Basic"},
        )

    # Check password validity
    if not bcrypt.checkpw(
        credentials.password.encode(settings.LOCALE_ENCODING),
        hashed_password.encode(settings.LOCALE_ENCODING),
    ):
        logger.warning(
            "Authentication failed for user %s",
            credentials.username,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Basic"},
        )

    user = AuthenticatedUser(
        scopes=user.scopes,
        agent=dict(user.agent),
        target=user.target,
    )

    return user
