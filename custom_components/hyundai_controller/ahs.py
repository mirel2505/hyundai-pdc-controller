"""Explicit, serialized heat-source transition; independent of the browser."""
import asyncio
import math

MIN="t4hmin"
AHS="ambient_temperature_trigger_for_ahs"
HEAT="water_flow_temperature_control_zone_1"
WEATHER="weather_compensation_zone_1"
CURVE="weather_compensation_curve_zone_1"
MANUAL="set_water_temperature_t1s_zone_1"
MODE="operational_mode"
DEFROST="status_bit_1_defrosting"
OUT="outdoor_ambient_temperature"
MAX="t4hmax"
BOILER="boiler_weather"

def numeric(value):
    try:
        n=float(value)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError):
        return None

def equal(value, expected):
    return numeric(value)==expected if isinstance(expected,(int,float)) else value==expected

def plan(mode, threshold, old_min, old_ahs):
    if mode not in ("weather","gas","pdc") or threshold not in range(-15,11):
        raise ValueError("Mod sau prag invalid")
    target=threshold if mode=="weather" else 10 if mode=="gas" else -15
    order=(AHS,MIN) if target>old_min else (MIN,AHS)
    return target, [(k,target) for k in order if (old_min if k==MIN else old_ahs)!=target]

class Transition:
    def __init__(self, read, write, publish, sleep=asyncio.sleep):
        self.read=read
        self.write=write
        self.publish=publish
        self.sleep=sleep

    def safety(self, target, mode):
        r=self.read
        if r(MODE)!="Heat": raise ValueError("Hyundai nu este în modul Heat")
        if r(DEFROST)!="off": raise ValueError("Degivrare activă sau stare necunoscută")
        outside, ceiling=numeric(r(OUT)),numeric(r(MAX))
        if outside is None or ceiling is None: raise ValueError("Exterior/T4HMAX indisponibil")
        if outside>=ceiling or target>=ceiling: raise ValueError("Limită T4HMAX depășită")
        if mode=="gas" and outside>=10: raise ValueError("AHS manual necesită exterior sub +10°C")
        if mode=="pdc" and outside<=-15: raise ValueError("PDC manual necesită exterior peste −15°C")
        if r(HEAT) not in ("on","off"): raise ValueError("Starea încălzirii zonei 1 indisponibilă")

    def snapshot(self):
        r=self.read
        values={k:r(k) for k in (MIN,AHS,HEAT)}
        for k in (MIN,AHS): values[k]=numeric(values[k])
        if values[MIN] is None or values[AHS] is None: raise ValueError("Praguri indisponibile")
        return values

    async def set(self,key,value,timeout=45):
        if key not in (MIN,AHS,HEAT) or (key==HEAT and value!="on"):
            raise ValueError("Comandă interzisă în comutarea AHS")
        if equal(self.read(key),value): return
        try:
            await asyncio.wait_for(self.write(key,value),timeout=45)
        except asyncio.TimeoutError as exc:
            raise TimeoutError(f"Serviciul HA nu a răspuns în 45 s: {key} → {value}") from exc
        except Exception as exc:
            raise RuntimeError(f"Serviciul HA a eșuat: {key} → {value}: {type(exc).__name__}: {exc}") from exc
        for _ in range(timeout):
            if equal(self.read(key),value): return
            await self.sleep(1)
        if not equal(self.read(key),value): raise TimeoutError(f"Scriere neconfirmată în 45 s: {key} → {value}; citit {self.read(key)}")

    def verify(self,target,require_on=False):
        r=self.read
        if not all(equal(r(k),target) for k in (MIN,AHS)): raise ValueError(f"Praguri neconfirmate: 3.4={r(MIN)}, 7.6={r(AHS)}, cerut={target}")
        if r(MODE)!="Heat": raise ValueError("Modul Heat nu mai este activ")
        if require_on and r(HEAT)!="on": raise ValueError("Încălzire Hyundai neconfirmată")

    async def run(self,mode,threshold):
        initial=None
        attempted=[]
        target=None
        try:
            initial=self.snapshot()
            target,ops=plan(mode,threshold,initial[MIN],initial[AHS])
            self.safety(target,mode)
            # Source selection never changes temperature, curve or AUTO/manual.
            for k,v in ops:
                self.safety(target,mode)
                attempted.append(k)
                self.publish("applying","Scriere și confirmare: "+k)
                await self.set(k,v)
                await self.sleep(5)
            self.publish("applying","Stabilizare 15 secunde")
            await self.sleep(15)
            self.safety(target,mode)
            self.verify(target)
            if self.read(HEAT)=="off":
                self.publish("applying","Reactivare încălzire Hyundai")
                await self.set(HEAT,"on")
            await self.sleep(10)
            self.safety(target,mode)
            self.verify(target,True)
        except Exception as exc:
            message="Comutare neconfirmată: "+(str(exc) or type(exc).__name__)
            # Never restore an originally incoherent pair. If recovery is unsafe,
            # report exact live values and stop rather than forcing equipment.
            if initial and attempted:
                try:
                    if initial[MIN]!=initial[AHS]: raise ValueError("Pragurile inițiale erau diferite")
                    old=initial[MIN]
                    self.safety(old,"weather")
                    _,rollback=plan("weather",int(old),numeric(self.read(MIN)),numeric(self.read(AHS)))
                    for k,v in rollback:
                        self.safety(old,"weather")
                        await self.set(k,v)
                        await self.sleep(5)
                    await self.sleep(15)
                    self.safety(old,"weather")
                    self.verify(old)
                    if initial[HEAT]=="on" and self.read(HEAT)=="off": await self.set(HEAT,"on")
                    message+=" · Configurație inițială restaurată"
                except Exception as rollback_error:
                    message+=" · Revenire neconfirmată: "+str(rollback_error)
            self.publish("error",message+f" · 3.4={self.read(MIN)} · 7.6={self.read(AHS)} · Încălzire={self.read(HEAT)}")
            return
        self.publish("configured","Praguri egale și Hyundai ON. Reglajele meteo/manual nu au fost comandate. Controlerul gestionează sursa.")
        if mode=="weather": return
        for _ in range(600):
            if not all(equal(self.read(k),target) for k in (MIN,AHS)) or self.read(HEAT)!="on":
                self.publish("error","Configurația s-a schimbat după comutare")
                return
            if mode=="gas":
                active=self.read("ahs_signal")=="on" and self.read("compressor")=="off" and self.read("flame")=="on" and self.read("heat_request")=="on"
            else:
                active=self.read("compressor")=="on" and self.read("ahs_signal")=="off" and self.read(DEFROST)=="off" and self.read("heat_request")=="off"
            if active:
                self.publish("confirmed","Funcționarea sursei selectate este confirmată")
                return
            await self.sleep(1)
        self.publish("configured","Configurație confirmată; funcționarea sursei nu a fost observată în 10 minute")
