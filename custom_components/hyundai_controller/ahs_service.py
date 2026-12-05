"""HA adapter: fixed entity mapping, admin-only explicit service, no startup writes."""
import asyncio
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
from .ahs import Transition, MIN, AHS, HEAT, WEATHER, CURVE, MANUAL, MODE, DEFROST, OUT, MAX, BOILER

DOMAIN="hyundai_controller"
STATUS="sensor.homeheat_control_ahs_transition"
SERVICE="select_heat_source"
SCHEMA=vol.Schema({vol.Required("mode"):vol.In(["weather","gas","pdc"]),vol.Optional("threshold",default=-5):vol.All(vol.Coerce(int),vol.Range(min=-15,max=10))})

def register(hass, prefix):
    task=None
    def resolve():
        roots=[i.removeprefix("sensor.").removesuffix("_ch_flow_temp") for i in hass.states.async_entity_ids("sensor") if i.endswith("_ariston_ch_flow_temp")]
        if len(roots)!=1: raise HomeAssistantError("Asociere Ariston indisponibilă sau ambiguă")
        root=roots[0]
        def boiler(suffix, domain):
            matches=[i for i in hass.states.async_entity_ids(domain) if i.endswith(root+"_"+suffix)]
            return matches[0] if len(matches)==1 else None
        ids={k:f"number.{prefix}_{k}" for k in (MIN,AHS,CURVE,MANUAL,MAX)}
        ids.update({k:f"switch.{prefix}_{k}" for k in (HEAT,WEATHER)})
        ids.update({MODE:f"select.{prefix}_{MODE}",DEFROST:f"binary_sensor.{prefix}_{DEFROST}",OUT:f"sensor.{prefix}_{OUT}",BOILER:boiler("automatic_thermoregulation","switch"),"flame":boiler("is_flame_on","binary_sensor"),"heat_request":boiler("ch_heat_request_1","binary_sensor"),"ahs_signal":f"binary_sensor.{prefix}_load_output_auxiliary_heat_source","compressor":f"binary_sensor.{prefix}_compressor_running"})
        return ids

    async def handle(call):
        nonlocal task
        if task and not task.done():
            previous=hass.states.get(STATUS)
            if not previous or previous.state!="configured": raise HomeAssistantError("Comutare deja în curs")
            # After configuration only observation remains. A new explicit request may supersede it.
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
        ids=resolve()
        def read(k):
            entity_id=ids.get(k)
            state=hass.states.get(entity_id) if entity_id else None
            return state.state if state else None
        def publish(state,message):
            hass.states.async_set(STATUS,state,{"friendly_name":"HomeHeat · comutare AHS","message":message,"mode":call.data["mode"],"t4hmin":read(MIN),"ahs":read(AHS),"heating":read(HEAT)})
        async def write(k,v):
            entity_id=ids.get(k)
            if not entity_id: raise HomeAssistantError("Entitate indisponibilă: "+k)
            domain=entity_id.split(".")[0]
            if domain=="number": service,data="set_value",{"value":v}
            elif domain=="switch": service,data=("turn_on" if v=="on" else "turn_off"),{}
            else: raise HomeAssistantError("Comandă nepermisă")
            await hass.services.async_call(domain,service,{"entity_id":entity_id,**data},blocking=True,context=call.context)
        async def run():
            try: await Transition(read,write,publish).run(call.data["mode"],call.data["threshold"])
            except asyncio.CancelledError:
                current=hass.states.get(STATUS)
                if current and current.state=="applying": publish("error","Comutare întreruptă; verifică pragurile și încălzirea")
                raise
            except Exception:
                publish("error","Eroare neașteptată; verifică pragurile și încălzirea")
        publish("applying","Verificarea condițiilor inițiale")
        task=hass.async_create_task(run(),name="homeheat_ahs_transition")
    async_register_admin_service(hass,DOMAIN,SERVICE,handle,schema=SCHEMA)
    hass.states.async_set(STATUS,"idle",{"friendly_name":"HomeHeat · comutare AHS"})
    def unload():
        if task and not task.done(): task.cancel()
        hass.services.async_remove(DOMAIN,SERVICE)
        hass.states.async_remove(STATUS)
    return unload
