"""Stable identity and subscriptions shared by all AC Mildew Control entities."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN


class ACEntity(Entity):
    """One separate device per room. Never adopt the original climate device."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    ac_domain: str

    def __init__(self, controller, key: str) -> None:
        self.control = controller
        entry = controller.entry
        self.key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            translation_key="preview" if controller.preview else "controller",
            translation_placeholders={"room": entry.data["name"]},
            manufacturer="AC Mildew Control",
            model="Virtual climate",
        )
        if key != "climate":
            self._attr_translation_key = key
        base = f"{DOMAIN}_{entry.data['key']}"
        # Keep the default ID independent of the translated name and preview label.
        # HA still honors registry renames and disambiguates an occupied ID.
        object_id = base if key == "climate" else f"{base}_{key}"
        self.entity_id = f"{self.ac_domain}.{object_id}"

    @property
    def available(self) -> bool:
        return self.control.state is not None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.control.subscribe(self.async_write_ha_state))
