"""Websocket command that hands the Internet Health card its layout (docs/DASHBOARD_CARD.md § Card)."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.generated.languages import LANGUAGES

from ..common_text import async_text
from ..dashboard import CARD_OPTIONS_SCHEMA, build_card_config

CARD_CONFIG_COMMAND = "internet_health_monitor/card_config"
ERR_CARD_UNAVAILABLE = "card_unavailable"


@websocket_command(
    {
        probatio.Required("type"): CARD_CONFIG_COMMAND,
        probatio.Optional("options", default=dict): CARD_OPTIONS_SCHEMA,
        # The viewer's language. It names a translation file, so only a language HA knows is accepted.
        probatio.Optional("language"): probatio.In(LANGUAGES),
    }
)
@async_response
async def ws_card_config(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Send the card, or the reason there is none, in the viewer's language."""
    language = msg.get("language", hass.config.language)
    try:
        card = build_card_config(hass, msg["options"], await async_text(hass, language))
    except ServiceValidationError as err:
        errors = await async_text(hass, language, "exceptions")
        message = errors.get(f"{err.translation_key}.message") if err.translation_key else None
        connection.send_error(msg["id"], ERR_CARD_UNAVAILABLE, message or str(err))
        return
    connection.send_result(msg["id"], {"card": card})
