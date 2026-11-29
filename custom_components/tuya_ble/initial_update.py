"""Bounded startup refresh; normal lock controls keep their existing paths."""

from __future__ import annotations

import asyncio
import logging

_LOGGER = logging.getLogger(__name__)
INITIAL_UPDATE_TIMEOUT = 60


async def async_initial_update(device) -> None:
    """Run the existing status query once, without leaking task exceptions."""
    try:
        async with asyncio.timeout(INITIAL_UPDATE_TIMEOUT):
            await device.update()
    except asyncio.CancelledError:
        # Entry unload and HA shutdown must stop the work, not start a retry.
        raise
    except TimeoutError:
        _LOGGER.warning(
            "%s: Initial BLE update timed out after %ss; no startup retry",
            device.address, INITIAL_UPDATE_TIMEOUT,
        )
    except Exception as err:  # noqa: BLE001 - contain background task failures
        # Exception text/payloads may contain credentials; log only its type.
        _LOGGER.warning(
            "%s: Initial BLE update failed (%s); no startup retry",
            device.address, type(err).__name__,
        )


async def async_cancel_initial_update(device) -> None:
    """Release startup work before stop() waits on the connection lock."""
    task = getattr(device, "_cfm_initial_update_task", None)
    if task is None:
        return
    if not task.done():
        task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
    finally:
        device._cfm_initial_update_task = None
