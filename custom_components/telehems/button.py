"""Button platform for TeleHEMS scenes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import TeleHEMSError
from .const import DOMAIN
from .coordinator import TeleHEMSDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TeleHEMSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    def _sync_entities() -> None:
        new_entities = []
        for sid, scene in (coordinator.data or {}).get("scenes", {}).items():
            if sid not in known:
                known.add(sid)
                new_entities.append(TeleHEMSSceneButton(coordinator, entry, sid, scene))
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class TeleHEMSSceneButton(ButtonEntity):
    """Execute a TeleHEMS home scene."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:play-circle-outline"

    def __init__(
        self,
        coordinator: TeleHEMSDataUpdateCoordinator,
        entry: ConfigEntry,
        scene_id: str,
        scene: dict[str, Any],
    ) -> None:
        self.coordinator = coordinator
        self.entry = entry
        self.scene_id = scene_id
        self._attr_name = scene.get("modelName") or f"场景 {scene_id}"
        self._attr_unique_id = f"{DOMAIN}_scene_{scene_id}"

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, f"scenes_{self.entry.entry_id}")},
            "name": "赫马场景",
            "manufacturer": "赫马 TeleHEMS",
            "model": "智能场景",
        }

    async def async_press(self) -> None:
        try:
            await self.hass.async_add_executor_job(
                self.coordinator.client.execute_scene, self.scene_id
            )
        except TeleHEMSError as err:
            raise HomeAssistantError(f"赫马场景执行失败：{err}") from err
