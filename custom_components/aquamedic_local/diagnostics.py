"""Redacted config entry diagnostics."""

from .const import POLL_INTERVAL, PORT


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = getattr(entry, "runtime_data", None)
    snapshot = coordinator.data if coordinator is not None else None
    return {
        "controller_host": "**REDACTED**",
        "port": PORT,
        "poll_interval_seconds": POLL_INTERVAL,
        "controller_reachable": (
            coordinator.last_update_success if snapshot is not None else None
        ),
        "last_successful_communication": (
            snapshot.received_at.isoformat() if snapshot is not None else None
        ),
        "last_setpoint_percent": snapshot.setpoint if snapshot is not None else None,
    }
