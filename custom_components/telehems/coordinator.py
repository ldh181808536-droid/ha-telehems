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
from .const import APPLIANCE_CACHE_SECONDS, DOMAIN, MIN_SCAN_INTERVAL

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
        self._base_scan_interval = max(int(scan_interval), MIN_SCAN_INTERVAL)
        self.update_interval = self._random_interval()
        self.client = client
        self._appliances_cache: list[dict] = []
        self._appliances_fetched_at: float = 0.0
        self._scenes_cache: dict[str, dict] = {}
        self._scenes_fetched_at: float = 0.0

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
        """在基准间隔的 80%~150% 之间随机取值，避免每天固定时间轮询。"""
        base = self._base_scan_interval
        return timedelta(seconds=random.randint(max(MIN_SCAN_INTERVAL, int(base * 0.8)), int(base * 1.5)))

    async def _async_update_data(self) -> dict:
        self.update_interval = self._random_interval()
        try:
            return await self.hass.async_add_executor_job(self._fetch_sync)
        except TeleHEMSAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TeleHEMSError as err:
            raise UpdateFailed(str(err)) from err

    def apply_switch_result(self, appliance_id: str, result: dict | None, is_on: bool) -> None:
        """Optimistically update switch state right after a control command."""
        if not self.data:
            return
        appliances = dict(self.data.get("appliances") or {})
        item = dict(appliances.get(appliance_id) or {})
        if result:
            item.update(result)
        else:
            item["runState"] = "1" if is_on else "0"
        appliances[appliance_id] = item
        self.async_set_updated_data({**self.data, "appliances": appliances})
