"""Ralph logging manager."""

import logging
from logging.config import dictConfig

from ralph.conf import settings
from ralph.exceptions import ConfigurationException

# uvicorn access: '%s - "%s %s HTTP/%s" %d' → args[2] is the path (+ query).
_UVICORN_ACCESS_PATH_INDEX = 2


class DropQueryStringFilter(logging.Filter):
    """Remove query strings from uvicorn access log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Strip ``?query`` from uvicorn access records."""
        if record.name != "uvicorn.access":
            return True
        args = record.args
        if (
            isinstance(args, tuple)
            and len(args) > _UVICORN_ACCESS_PATH_INDEX
            and isinstance(args[_UVICORN_ACCESS_PATH_INDEX], str)
        ):
            path = args[_UVICORN_ACCESS_PATH_INDEX].split("?", 1)[0]
            record.args = (
                args[:_UVICORN_ACCESS_PATH_INDEX]
                + (path,)
                + args[_UVICORN_ACCESS_PATH_INDEX + 1 :]
            )
        request_line = getattr(record, "request_line", None)
        if isinstance(request_line, str):
            method, _, rest = request_line.partition(" ")
            if rest:
                path, _, version = rest.partition(" ")
                record.request_line = (
                    f"{method} {path.split('?', 1)[0]} {version}".rstrip()
                )
        elif isinstance(record.msg, str) and "?" in record.msg:
            record.msg = record.msg.split("?", 1)[0]
        return True


def configure_logging() -> None:
    """Set up Ralph logging configuration."""
    try:
        dictConfig(settings.LOGGING)
    except Exception as error:
        raise ConfigurationException("Improperly configured logging") from error
