"""Internet Health Monitor: gateway, hop and DNS health for Home Assistant."""

from __future__ import annotations

import logging
from functools import partial
from importlib.metadata import (
    PackageNotFoundError,
    version as package_version,
)

from aiohasupervisor import SupervisorError
from homeassistant.components.hassio import get_supervisor_client
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import (
    config_validation as cv,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.storage import Store
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from solentlabs.internet_health_monitor_core import timing
from solentlabs.internet_health_monitor_core.network_diagnostics import (
    NetworkDiagnostics,
    NetworkDiagnosticsConfig,
)
from solentlabs.internet_health_monitor_core.platforms import UnsupportedPlatformError
from solentlabs.internet_health_monitor_core.platforms.linux import OPTIONAL_TOOLS

from .card import async_register_card
from .const import (
    CONF_DNS_SERVER,
    CONF_HOP_OWNERSHIP,
    CONF_INTERNET_REFERENCE,
    CONF_LONG_TERM_STATISTICS,
    CONF_MLAB_CONSENT,
    CONF_PING_COUNT,
    CONF_SPEED_TEST_AUTOMATIC,
    CONF_SPEED_TEST_BACKEND,
    CONF_SPEED_TEST_BUDGET,
    CONF_SPEED_TEST_DAILY_LIMIT,
    CONF_SPEED_TEST_DATA_LIMIT,
    CONF_USAGE_TOTALS,
    DEFAULT_DNS_SERVER,
    DEFAULT_INTERNET_REFERENCE,
    DEFAULT_PING_COUNT,
    DNS_SERVERS,
    DOMAIN,
    INTERNET_REFERENCES,
    NAME,
    SPEED_TEST_OFF,
    TROUBLESHOOTING_URL,
    VERSION,
)
from .coordinator import (
    STORAGE_KEY,
    InternetHealthConfigEntry,
    InternetHealthCoordinator,
    InternetHealthRuntimeData,
    ReachabilityTarget,
    SpeedTestCoordinator,
)
from .log_buffer import async_setup_log_buffer
from .services import async_setup_services
from .usage import (
    STORAGE_KEY as USAGE_STORAGE_KEY,
    UsageTracker,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CORE_PACKAGE = "solentlabs-internet-health-monitor-core"  # manifest.json requirements


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Start the log buffer, register the actions and the dashboard card, once per HA start."""
    async_setup_log_buffer(hass)
    async_setup_services(hass)
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: InternetHealthConfigEntry) -> bool:
    """Set up from a config entry; fail clearly if this host cannot measure anything."""
    system_info = await async_get_system_info(hass)
    installation_type = system_info["installation_type"]
    core = await hass.async_add_executor_job(_core_version)
    _LOGGER.info("%s v%s starting [%s] — core: %s", NAME, VERSION, installation_type, core)
    options = entry.options
    dns_server = dns_server_address(options.get(CONF_DNS_SERVER, DEFAULT_DNS_SERVER))
    config = NetworkDiagnosticsConfig(
        ping_count=options.get(CONF_PING_COUNT, DEFAULT_PING_COUNT),
        dns_server=dns_server,
        host_dns=partial(_async_host_dns, hass) if is_hassio(hass) else None,
        hop_ownership=options.get(CONF_HOP_OWNERSHIP, False),
        internet_reference=reference_address(options.get(CONF_INTERNET_REFERENCE, DEFAULT_INTERNET_REFERENCE)),
        chassis=system_info.get("chassis"),
    )

    try:
        diagnostics = NetworkDiagnostics(config=config)
    except UnsupportedPlatformError as err:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="unsupported_platform") from err

    missing = await hass.async_add_executor_job(diagnostics.platform.missing_tools)
    if missing:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="missing_tools",
            translation_placeholders={"tools": ", ".join(missing)},
        )

    optional_missing = await hass.async_add_executor_job(diagnostics.platform.missing_optional_tools)
    _sync_missing_tool_issues(hass, optional_missing)

    usage = UsageTracker(hass)
    await usage.async_load()
    # Internet reachable watches the internet reference, so it exists only while one is set (ADR-015).
    targets: tuple[ReachabilityTarget, ...] = (
        ("gateway", "internet", "dns") if config.internet_reference else ("gateway", "dns")
    )
    coordinator = InternetHealthCoordinator(hass, entry, diagnostics, usage, targets)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = InternetHealthRuntimeData(
        coordinator=coordinator,
        diagnostics=diagnostics,
        usage_totals=options.get(CONF_USAGE_TOTALS, False),
        long_term_statistics=options.get(CONF_LONG_TERM_STATISTICS, False),
        installation_type=installation_type,
        speed_test=await _async_speed_test(hass, entry, usage),
    )
    _show_hidden_usage_sensors(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _remove_stale_entities(hass, entry)
    _LOGGER.info(
        "Initialized — polling every %d s; %s. Enable debug logging for per-poll details.",
        timing.POLL_INTERVAL_S,
        _speed_test_summary(entry.runtime_data.speed_test),
    )
    return True


def _speed_test_summary(speed_test: SpeedTestCoordinator | None) -> str:
    """The speed test part of the Initialized line: the service and when the next automatic test runs."""
    if speed_test is None:
        return "speed tests off"
    if speed_test.next_automatic is None:
        return f"speed tests: {speed_test.backend}, by button or automation only"
    when = dt_util.as_local(speed_test.next_automatic).strftime("%Y-%m-%d %H:%M")
    return f"speed tests: {speed_test.backend}, next automatic test {when}"


async def _async_speed_test(
    hass: HomeAssistant, entry: InternetHealthConfigEntry, usage: UsageTracker
) -> SpeedTestCoordinator | None:
    """The speed test runner, if the user chose a backend (and consented, for M-Lab); never runs here."""
    options = entry.options
    backend = options.get(CONF_SPEED_TEST_BACKEND, SPEED_TEST_OFF)
    if backend == SPEED_TEST_OFF or (backend == "mlab" and not options.get(CONF_MLAB_CONSENT)):
        return None
    coordinator = SpeedTestCoordinator(
        hass,
        entry,
        backend,
        data_limit_mb=options.get(CONF_SPEED_TEST_DATA_LIMIT, timing.SPEED_TEST_DATA_LIMIT_MB_AUTO),
        daily_limit=options.get(CONF_SPEED_TEST_DAILY_LIMIT, timing.SPEED_TEST_DAILY_DEFAULT),
        usage=usage,
        automatic=options.get(CONF_SPEED_TEST_AUTOMATIC, True),
        budget_gb=options.get(CONF_SPEED_TEST_BUDGET, timing.SPEED_TEST_BUDGET_GB_DEFAULT),
    )
    await coordinator.async_load()
    return coordinator


def _show_hidden_usage_sensors(hass: HomeAssistant, entry: InternetHealthConfigEntry) -> None:
    """Clear the hidden flag an older build gave usage sensors, so the Usage totals option alone decides.

    HA: entities an option controls are created or removed, not disabled by the
    integration. HA restores a removed entity's flag, so the flag is cleared
    (HA reloads the entry once, 30 s later). Ones a user hid stay hidden.
    """
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            entity.unique_id.startswith(f"{entry.entry_id}_usage_")
            and entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        ):
            registry.async_update_entity(entity.entity_id, disabled_by=None)


def _remove_stale_entities(hass: HomeAssistant, entry: InternetHealthConfigEntry) -> None:
    """Remove this entry's entities that the current options no longer create."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id not in entry.runtime_data.unique_ids:
            registry.async_remove(entity.entity_id)


def _sync_missing_tool_issues(hass: HomeAssistant, missing: list[str]) -> None:
    """Raise a repair issue for each missing optional tool; clear it once installed."""
    for tool in OPTIONAL_TOOLS:
        issue_id = f"{tool}_missing"
        if tool in missing:
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=issue_id,
                learn_more_url=TROUBLESHOOTING_URL,
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, issue_id)


async def async_remove_entry(hass: HomeAssistant, entry: InternetHealthConfigEntry) -> None:
    """Clear this integration's repair issues and stored speed test history when it is removed."""
    for tool in OPTIONAL_TOOLS:
        ir.async_delete_issue(hass, DOMAIN, f"{tool}_missing")
    await Store[dict[str, object]](hass, 1, STORAGE_KEY).async_remove()
    await Store[dict[str, object]](hass, 1, USAGE_STORAGE_KEY).async_remove()


def _core_version() -> str:
    """The installed Core's version, as the startup line shows it (reads package metadata: run in an executor)."""
    try:
        return f"v{package_version(CORE_PACKAGE)}"
    except PackageNotFoundError:
        return "not installed"


def dns_server_address(choice: str) -> str:
    """The server for a DNS choice; a stored address (older entries) passes through."""
    return DNS_SERVERS.get(choice, choice)


def reference_address(choice: str) -> str | None:
    """The address for an internet reference choice; None is off, and a typed address passes through."""
    return INTERNET_REFERENCES.get(choice, choice)


async def _async_host_dns(hass: HomeAssistant) -> str | None:
    """The host's own DNS server as the Supervisor reports it, not its DNS forwarder; Core asks again later."""
    try:
        info = await get_supervisor_client(hass).network.info()
    except SupervisorError as err:
        _LOGGER.debug("Supervisor network info unavailable, using the system resolver: %s", err)
        return None
    for interface in info.interfaces:
        if interface.primary and interface.ipv4 and interface.ipv4.nameservers:
            return str(interface.ipv4.nameservers[0])
    _LOGGER.debug("Supervisor reports no host DNS server, using the system resolver")
    return None


async def async_unload_entry(hass: HomeAssistant, entry: InternetHealthConfigEntry) -> bool:
    """Unload after a running speed test ends, writing the usage totals first; HA releases runtime_data."""
    if speed_test := entry.runtime_data.speed_test:
        await speed_test.async_wait_for_test()  # its data reaches the totals, and a reload cannot overlap it
    await entry.runtime_data.coordinator.usage.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
