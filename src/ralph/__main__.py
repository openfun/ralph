#!/usr/bin/env python

"""Ralph main entrypoint.

This script is a POC for now, we aim to make ralph a nice CLI to use.
"""

import sentry_sdk

from ralph.conf import settings
from ralph.sentry import sentry_init_kwargs

from . import cli

if settings.SENTRY_DSN is not None:
    sentry_sdk.init(
        **sentry_init_kwargs(traces_sample_rate=settings.SENTRY_CLI_TRACES_SAMPLE_RATE)
    )

if __name__ == "__main__":
    cli.cli()
