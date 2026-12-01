"""The integration's strings.json common text in one language, for text HA does not translate itself."""

from __future__ import annotations

from collections.abc import Mapping

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN

_PREFIX = f"component.{DOMAIN}."


class Text:
    """Strings in one language, filled like str.format: ``text("speed_test_done_title")``."""

    def __init__(self, strings: Mapping[str, str], category: str = "common") -> None:
        """Hold *strings*, HA's flattened translations for *category*."""
        self._strings = strings
        self._prefix = f"{_PREFIX}{category}."

    def __call__(self, key: str, **values: str) -> str:
        """The string at *key*, its placeholders filled from *values*."""
        return str(self._strings[self._prefix + key]).format(**values)

    def get(self, key: str) -> str | None:
        """The string at *key*, unfilled, or None if this category has no such key."""
        value = self._strings.get(self._prefix + key)
        return None if value is None else str(value)


async def async_text(hass: HomeAssistant, language: str, category: str = "common") -> Text:
    """*category*'s strings in *language*; HA fills a key the language lacks with English."""
    return Text(await async_get_translations(hass, language, category, {DOMAIN}), category)
