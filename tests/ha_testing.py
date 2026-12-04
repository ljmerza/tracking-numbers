"""Test helpers from whichever Home Assistant test package is installed.

pytest-homeassistant covers Home Assistant 2026.11 and later
(requirements_test.txt). pytest-homeassistant-custom-component ended at
2026.10.4, so it only runs the hacs.json minimum (requirements_test_min.txt).
The two packages can't be installed together.
"""
from __future__ import annotations

try:
    from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
    from pytest_homeassistant.test_util.aiohttp import (
        AiohttpClientMocker,
        AiohttpClientMockResponse,
    )
    from pytest_homeassistant.typing import ClientSessionGenerator
except ImportError:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMocker,
        AiohttpClientMockResponse,
    )
    from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

__all__ = [
    "AiohttpClientMockResponse",
    "AiohttpClientMocker",
    "ClientSessionGenerator",
    "MockConfigEntry",
    "async_fire_time_changed",
]
