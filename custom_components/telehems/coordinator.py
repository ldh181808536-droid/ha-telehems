"""DataUpdateCoordinator for TeleHEMS."""

from __future__ import annotations

from datetime import timedelta
import logging
import random
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import TeleHEMSClient, TeleHEMSAuthError, TeleHEMSError
from .const import (
    APPLIANCE_CACHE_SECONDS,
    CONTROL_HOLD_SECONDS,
    CONTROL_MISMATCHES,
    CONTROL_TTL_SECONDS,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class TeleHEMSDataUpdateCoordinator(DataUpdateCoordinator[dict]):
    """Poll appliances states and scenes from TeleHEMS cloud."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: TeleHEMSClient,
        config_entry: ConfigEntry,
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
            config_entry=config_entry,
        )
        self._base_scan_interval = min(max(int(scan_interval), MIN_SCAN_INTERVAL), MAX_SCAN_INTERVAL)
        self.update_interval = self._random_interval()
        self.client = client
        self._appliances_cache: list[dict] = []
        self._appliances_fetched_at: float = 0.0
        self._scenes_cache: dict[str, dict] = {}
        self._scenes_fetched_at: float = 0.0
        # appliance_id -> 已受理但云端尚未回报的目标运行态，
        # 窗口内压住迟到快照，避免卡片闪回旧状态。
        self._settle: dict[str, tuple[str, float, float, int]] = {}

    def _fetch_sync(self) -> dict:
        self.client.ensure_login()
        now = time.time()
        if (
            not self._appliances_cache
            or now - self._appliances_fetched_at > APPLIANCE_CACHE_SECONDS
        ):
            self._appliances_cache = self.client.get_appliances()
            self._appliances_fetched_at = now

        ids = [
            str(a["applianceId"])
            for a in self._appliances_cache
            if a.get("applianceId")
        ]
        states = self.client.get_appliance_states(ids) if ids else {}

        if now - self._scenes_fetched_at > APPLIANCE_CACHE_SECONDS:
            scenes_list = self.client.get_scenes()
            self._scenes_cache = {
                str(s["sceneId"]): s for s in scenes_list if s.get("sceneId")
            }
            self._scenes_fetched_at = now

        appliances: dict[str, dict] = {}
        for meta in self._appliances_cache:
            aid = str(meta.get("applianceId") or "")
            if not aid:
                continue
            merged = dict(meta)
            merged.update(states.get(aid) or {})
            merged.setdefault("runState", "0")
            merged.setdefault("netWorkState", "0")
            merged.setdefault("detail", "")
            appliances[aid] = merged

        return {
            "appliances": appliances,
            "scenes": dict(self._scenes_cache),
        }

    def _random_interval(self) -> timedelta:
        """在 3～4 小时之间随机取值，避免频繁轮询触发风控。"""
        base = self._base_scan_interval
        low = max(MIN_SCAN_INTERVAL, min(int(base * 0.85), MAX_SCAN_INTERVAL))
        high = max(low, min(MAX_SCAN_INTERVAL, int(base * 1.14)))
        return timedelta(seconds=random.randint(low, high))

    async def _async_update_data(self) -> dict:
        self.update_interval = self._random_interval()
        try:
            data = await self.hass.async_add_executor_job(self._fetch_sync)
        except TeleHEMSAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TeleHEMSError as err:
            raise UpdateFailed(str(err)) from err
        return self._apply_settle(data)

    def _apply_settle(self, data: dict) -> dict:
        """Keep the accepted run state until the cloud reports it.

        红外空调/设备的状态回报本身有延迟，控制后马上轮询经常拿到旧
        runState，卡片就会"变一下→闪回→再变一下"。这里沿用已受理值，
        只有持续相反才放行。
        """
        if not self._settle:
            return data
        now = time.monotonic()
        appliances = dict(data.get("appliances") or {})
        for appliance_id, entry in list(self._settle.items()):
            wanted, expiry, hold_until, mismatches = entry
            if now >= expiry:
                self._settle.pop(appliance_id, None)
                continue
            item = dict(appliances.get(appliance_id) or {})
            if not item:
                self._settle.pop(appliance_id, None)
                continue
            if str(item.get("runState")) == wanted:
                self._settle.pop(appliance_id, None)
                continue
            if now < hold_until:
                item["runState"] = wanted
            else:
                mismatches += 1
                if mismatches < CONTROL_MISMATCHES:
                    item["runState"] = wanted
                    self._settle[appliance_id] = (wanted, expiry, hold_until, mismatches)
                else:
                    self._settle.pop(appliance_id, None)
            appliances[appliance_id] = item
        return {**data, "appliances": appliances}

    def snapshot_switch_state(self, appliance_id: str) -> dict | None:
        """Return a copy of the current appliance state for rollback."""
        item = ((self.data or {}).get("appliances") or {}).get(str(appliance_id))
        return dict(item) if isinstance(item, dict) else None

    def apply_switch_optimistic(self, appliance_id: str, is_on: bool) -> dict | None:
        """Publish the accepted state immediately, before waiting for the cloud."""
        previous = self.snapshot_switch_state(appliance_id)
        self.apply_switch_result(appliance_id, None, is_on)
        return previous

    def restore_switch_state(self, appliance_id: str, previous: dict | None) -> None:
        """Roll back an optimistic state after a definite command failure."""
        aid = str(appliance_id)
        self._settle.pop(aid, None)
        if self.data is None:
            return
        appliances = dict(self.data.get("appliances") or {})
        if previous is None:
            appliances.pop(aid, None)
        else:
            appliances[aid] = dict(previous)
        self.async_set_updated_data({**self.data, "appliances": appliances})

    def apply_switch_result(self, appliance_id: str, result: dict | None, is_on: bool) -> None:
        """Optimistically update switch state right after a control command."""
        if not self.data:
            return
        now = time.monotonic()
        self._settle[str(appliance_id)] = (
            "1" if is_on else "0",
            now + CONTROL_TTL_SECONDS,
            now + CONTROL_HOLD_SECONDS,
            0,
        )
        appliances = dict(self.data.get("appliances") or {})
        item = dict(appliances.get(appliance_id) or {})
        if result:
            item.update(result)
        item["runState"] = "1" if is_on else "0"
        appliances[appliance_id] = item
        self.async_set_updated_data({**self.data, "appliances": appliances})
