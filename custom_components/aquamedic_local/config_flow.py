"""Manual IPv4 setup for Aqua Medic Local."""

from ipaddress import IPv4Address

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow
from homeassistant.const import CONF_HOST

from .const import DOMAIN, REEFDOSER
from .protocol import Client, LoginError, ProtocolError, UnsupportedController


class AquaMedicConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        default = ""
        if user_input is not None:
            default = user_input[CONF_HOST]
            try:
                host = str(IPv4Address(default.strip()))
            except ValueError:
                errors[CONF_HOST] = "invalid_ip"
            else:
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                client = Client(host)
                try:
                    snapshot = await client.poll()
                except LoginError:
                    errors["base"] = "invalid_auth"
                except UnsupportedController:
                    errors["base"] = "unsupported_controller"
                except ProtocolError:
                    errors["base"] = "invalid_response"
                except (OSError, EOFError):
                    errors["base"] = "cannot_connect"
                finally:
                    await client.close()
                if not errors:
                    name = "Aqua Medic ReefDoser EVO 3" if snapshot.model == REEFDOSER else "Aqua Medic Local"
                    return self.async_create_entry(
                        title=f"{name} ({host})", data={CONF_HOST: host, "model": snapshot.model}
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST, default=default): str}),
            errors=errors,
        )
