"""Tests for LRS target identifier validation."""

import pytest

from ralph.backends.lrs.base import validate_lrs_target


@pytest.mark.parametrize(
    "target",
    [None, "xapi", "test-index-foo", "test_xapi_events_all"],
)
def test_validate_lrs_target_accepts_safe_identifiers(target):
    validate_lrs_target(target)


@pytest.mark.parametrize(
    "target",
    ["../x", "a,b", "x; DROP", "BadIndex", "", "a.b", "x y", "a/b"],
)
def test_validate_lrs_target_rejects_metacharacters(target):
    with pytest.raises(ValueError, match="Invalid LRS target"):
        validate_lrs_target(target)
