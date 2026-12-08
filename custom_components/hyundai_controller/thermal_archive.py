"""Bounded read-only Recorder import and empirical thermal identification.

Historical state changes are not live sensor reports. Never replay these as
minute observations or count them toward the 24-hour balancing gate.
"""
from bisect import bisect_right
from datetime import datetime, timezone
from functools import partial
from math import isfinite, sqrt
from statistics import median
from hashlib import sha256
from json import dumps

HOUR=3600
BATCH=6*HOUR
WINDOW=3*HOUR
LOOKBACK=7*24*HOUR
RETENTION=30*24*HOUR
PADDING=2*HOUR

def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v)

def avg(v):
    return sum(v)/len(v) if v else None

def number(value):
    try:
        v=float(value)
        return v if isfinite(v) else None
    except (ValueError,TypeError):
        return None

def temperature(value,unit):
    v=number(value)
    if v is None:return None
    if unit=="°F":v=(v-32)*5/9
    elif unit=="K":v-=273.15
    elif unit!="°C":return None
    return v if -60<=v<=100 else None

class Series:
    def __init__(self,states,kind,climate_unit="°C",start=None):
        data={}
        for state in states:
            ts=getattr(state,"last_updated",None)
            if ts is None:continue
            t=ts.timestamp()
            attrs=state.attributes
            v=state.state
            if kind=="temperature":v=temperature(v,attrs.get("unit_of_measurement"))
            elif kind=="room":
                if state.entity_id.startswith("climate."):
                    v=temperature(attrs.get("current_temperature"),climate_unit) if v not in ("unknown","unavailable") else None
                else:v=temperature(v,attrs.get("unit_of_measurement"))
            elif kind=="power":
                value=number(v);factor={"W":.001,"kW":1}.get(attrs.get("unit_of_measurement"))
                v=value*factor if value is not None and factor is not None and 0<=value*factor<=100 else None
            # A clamped start-state does not prove a new numeric measurement.
            if kind in ("temperature","room","power") and start is not None and t<=start:
                continue
            data[t]=v
        self.times=sorted(data)
        self.values=[data[t] for t in self.times]

    def held(self,t,max_age=None):
        i=bisect_right(self.times,t)-1
        if i<0 or (max_age is not None and t-self.times[i]>max_age):return None
        return self.values[i]

    def interpolated(self,t,max_gap=2*HOUR):
        i=bisect_right(self.times,t)-1
        if i<0:return None
        a=self.times[i];v=self.values[i]
        if a==t:return v if finite(v) else None
        if i+1>=len(self.times):return None
        b=self.times[i+1];w=self.values[i+1]
        if b-a>max_gap or not finite(v) or not finite(w):return None
        return v+(w-v)*(t-a)/(b-a)

def extract_windows(raw,plan,start,end,climate_unit="°C"):
    """Build only fully covered, non-overlapping 3-hour intervals.
    No extrapolation of room temperature. Unknown states break coverage.
    """
    series={k:Series(raw.get(eid,[]),kind,climate_unit,start-PADDING) for k,(eid,kind) in plan.items()}
    rooms=[k for k in series if k.startswith("room:")]
    def val(k,t,age=None):
        return series[k].held(t,age) if k in series else None
    def interp(k,t):
        return series[k].interpolated(t) if k in series else None
    def house(t):
        values=[interp(k,t) for k in rooms]
        return avg(values) if values and all(finite(v) for v in values) else None
    def phase(t):
        if val("mode",t)!="Heat" or val("defrost",t)!="off" or val("ahs",t)!="off":return None
        if "flame" in series and val("flame",t)!="off":return None
        c=val("compressor",t)
        return "PDC" if c=="on" else "idle" if c=="off" else None
    windows=[];reasons={}
    def reject(k):reasons[k]=reasons.get(k,0)+1
    for a in range(int(start),int(end),WINDOW):
        b=a+WINDOW
        if b>end:break
        x,y=house(a),house(b)
        if x is None or y is None:
            reject("room_endpoints");continue
        samples=[];valid=True
        for t in range(a,b,300):
            if "sun" in series and val("sun",t)!="below_horizon":
                valid=False;reject("daylight_or_unknown");break
            ph=phase(t)
            out=interp("outside",t)
            indoor=house(t)
            # Even in idle, require a recorded recent bridge signal; an
            # unchanged binary flag is not proof of telemetry continuity.
            heartbeat=number(val("heartbeat",t,300))
            if ph is None or not finite(out) or not finite(indoor) or not finite(heartbeat):
                valid=False;reject("telemetry");break
            q=val("thermal",t,300)
            if ph=="idle":
                # Zero input only with explicitly near-zero reported heat.
                if q is None or q>.2:
                    valid=False;reject("idle_heat_unknown");break
                q=0.
            elif q is None or q<=0:
                valid=False;reject("power");break
            samples.append((q,indoor-out,ph))
        if not valid or not samples:continue
        # Exclude changes in commanded curve, mode, or manual setpoint.
        controls=[k for k in ("weather","curve","manual") if k in series]
        if any(len({val(k,t) for t in range(a,b,300)})!=1 or val(k,a) in (None,"unknown","unavailable") for k in controls):
            reject("settings");continue
        result=dict(t=a,q=avg([v[0] for v in samples]),loss=avg([v[1] for v in samples]),rate=(y-x)/3,
                    pdc=sum(v[2]=="PDC" for v in samples),idle=sum(v[2]=="idle" for v in samples),
                    rooms={k[5:]:(interp(k,b)-interp(k,a))/3 for k in rooms},source="recorder",
                    night="sun" in series,interpolated=True)
        windows.append(result)
    return dict(windows=windows,rejected=reasons,entities=len(raw),rows=sum(len(x) for x in raw.values()))

def query_batch(hass,plan,start,end,climate_unit,history):
    raw=history.get_significant_states(
        hass,datetime.fromtimestamp(start-PADDING,timezone.utc),
        datetime.fromtimestamp(end+PADDING,timezone.utc),
        entity_ids=sorted({eid for eid,kind in plan.values()}),
        include_start_time_state=True,significant_changes_only=False,
        minimal_response=False,no_attributes=False)
    return extract_windows(raw,plan,start,end,climate_unit)

async def read_batch(hass,plan,start,end,climate_unit):
    # Recorder database calls must run in its own executor, not the HA event loop.
    from homeassistant.components.recorder import get_instance, history
    return await get_instance(hass).async_add_executor_job(
        partial(query_batch,hass,plan,start,end,climate_unit,history))

def live_windows(model,room_ids,now):
    """Use actual live room timestamps and paired minute aggregates.
    No replay, no duplicate intervals with Recorder, no inference across a change.
    """
    from bisect import bisect_right
    by_hour={h["t"]:h for h in model.hours if h["t"]>=now-RETENTION}
    if not room_ids:return []
    series={}
    for eid in room_ids:
        rows=model.readings.get(eid,[])
        series[eid]=([r["stamp"] for r in rows],rows)
    def endpoint(eid,t,key):
        times,rows=series[eid];i=bisect_right(times,t)-1
        if i<0:return None
        a=rows[i]
        if a["key"]!=key:return None
        if a["stamp"]==t:return a["temp"] if finite(a["temp"]) else None
        if i+1>=len(rows):return None
        b=rows[i+1];dt=b["stamp"]-a["stamp"]
        if b["key"]!=key or not 0<dt<=2*HOUR or not finite(a["temp"]) or not finite(b["temp"]):return None
        return a["temp"]+(b["temp"]-a["temp"])*(t-a["stamp"])/dt
    result=[]
    for start,h in sorted(by_hour.items()):
        if start%WINDOW:continue
        group=[by_hour.get(start+i*HOUR) for i in range(3)]
        if any(z is None or z.get("mixed") or z["key"]!=h["key"] for z in group):continue
        stats=[z.get("physical",{}) for z in group]
        # At most six lost minutes per hour; any observed incompatible phase
        # invalidates the interval. Require the exact configured room set.
        if any(z.get("n",0)<54 or z.get("bad",0)>0 for z in stats):continue
        if any(set(z.get("rooms",{}))!=set(room_ids) for z in group):continue
        first=[endpoint(eid,start,h["key"]) for eid in room_ids]
        last=[endpoint(eid,start+WINDOW,h["key"]) for eid in room_ids]
        if not all(finite(v) for v in first+last):continue
        n=sum(z["n"] for z in stats)
        result.append(dict(t=start,q=sum(z["q"] for z in stats)/n,
                           loss=sum(z["loss"] for z in stats)/n,rate=(avg(last)-avg(first))/3,
                           pdc=round(sum(z["pdc"] for z in stats)/5),
                           idle=round(sum(z["idle"] for z in stats)/5),
                           rooms={eid:(b-a)/3 for eid,a,b in zip(room_ids,first,last)},
                           source="live",night=True,interpolated=True))
    return result

def regression(rows,key="rate"):
    """Fit dT/dt = a*Q + b*(Tin-Tout) + c; c absorbs unmeasured gains.
    Least squares in centered coordinates, no numerical-library dependency.
    """
    values=[(r["q"],r["loss"],r[key]) for r in rows if all(finite(r.get(k)) for k in ("q","loss",key))]
    if len(values)<8:return None
    mx,my,mz=[avg([v[i] for v in values]) for i in range(3)]
    xx=sum((x-mx)**2 for x,y,z in values);yy=sum((y-my)**2 for x,y,z in values)
    xy=sum((x-mx)*(y-my) for x,y,z in values)
    xz=sum((x-mx)*(z-mz) for x,y,z in values);yz=sum((y-my)*(z-mz) for x,y,z in values)
    det=xx*yy-xy*xy
    if xx<=1e-8 or yy<=1e-8 or det<=.05*xx*yy:return None
    a=(xz*yy-yz*xy)/det;b=(yz*xx-xz*xy)/det;c=mz-a*mx-b*my
    if not all(finite(v) for v in (a,b,c)):return None
    return a,b,c

def fit(rows):
    """Chronological holdout, positive parameters, adequate excitation.
    Values are effective system response, not material heat capacity or certified losses.
    """
    result=dict(status="insufficient",windows=len(rows),hours=3*len(rows))
    rows=sorted((r for r in rows if r.get("night") is True),key=lambda r:r["t"])
    result["night_windows"]=len(rows)
    if len(rows)<16:return result
    split=max(12,int(.7*len(rows)))
    train,test=rows[:split],rows[split:]
    if len(test)<4:return result
    if max(r["q"] for r in train)-min(r["q"] for r in train)<1.5 or max(r["loss"] for r in train)-min(r["loss"] for r in train)<3:
        result["status"]="insufficient_variation";return result
    if not any(r["idle"]>=12 for r in train) or not any(r["pdc"]>=24 for r in train):
        result["status"]="insufficient_phases";return result
    coeff=regression(train)
    if coeff is None:
        result["status"]="unidentifiable";return result
    a,b,c=coeff
    if a<=0 or b>=0:
        result["status"]="nonphysical";return result
    capacity=1/a;loss=-b/a
    if not .1<=capacity<=1000 or not .001<=loss<=10:
        result["status"]="nonphysical";return result
    mae=avg([abs(r["rate"]-(a*r["q"]+b*r["loss"]+c)) for r in test])
    baseline=avg([abs(r["rate"]-median(x["rate"] for x in train)) for r in test])
    result.update(validation_windows=len(test),mae_c_h=round(mae,4),baseline_mae_c_h=round(baseline,4))
    if mae>.08 or mae>=.9*baseline:
        result["status"]="validation_failed";return result
    # Guard against unstable fitted coefficients across chronological subsets.
    half=regression(train[:max(8,int(.8*len(train)))])
    if half is None or half[0]<=0 or half[1]>=0 or abs(half[0]-a)>.35*a or abs(half[1]-b)>.35*abs(b):
        result["status"]="unstable";return result
    result.update(status="estimated",effective_capacity_kwh_k=round(capacity,2),
                  effective_loss_kw_k=round(loss,4),time_constant_h=round(-1/b,1),
                  residual_gain_kw=round(c/a,2),
                  note="Parametri efectivi ai răspunsului sistemului, nu masă fizică măsurată. Aporturile interne și energia din șapă rămân factori de incertitudine.")
    return result

class ThermalArchive:
    def __init__(self,h=None):
        h=h or {}
        self.key=h.get("key")
        self.cursor=h.get("cursor")
        self.start=h.get("start")
        self.windows=h.get("windows",[])
        self.batches=h.get("batches",[])
        self.status="pending"
        self.error=None
    def snapshot(self):
        return dict(key=self.key,cursor=self.cursor,start=self.start,windows=self.windows,batches=self.batches)
    def prepare(self,plan,now,climate_unit):
        key=sha256(dumps([plan,climate_unit],sort_keys=True).encode()).hexdigest()[:16]
        latest=int((now-PADDING)//BATCH)*BATCH
        if self.key!=key or self.cursor is None:
            self.key=key;self.start=latest-LOOKBACK;self.cursor=self.start
        self.cursor=max(self.cursor,latest-LOOKBACK)
        if self.cursor>=latest:
            self.status="complete";return None
        return self.cursor,self.cursor+BATCH
    def accept(self,key,start,end,result,now):
        if key!=self.key or start!=self.cursor:return
        self.windows=[r for r in self.windows if r["t"]>=now-RETENTION and not (r.get("key")==key and start<=r["t"]<end)]
        self.windows.extend(dict(r,key=key) for r in result["windows"])
        self.batches=[r for r in self.batches if r["t"]>=now-RETENTION and not(r.get("key")==key and r["t"]==start)]
        self.batches.append(dict(t=start,key=key,rows=result["rows"],accepted=len(result["windows"]),rejected=result["rejected"]))
        self.cursor=end;self.status="importing";self.error=None
    def report(self,live=None):
        rows=[r for r in self.windows if r.get("key")==self.key]
        live=live or []
        # Prefer better timestamp coverage of live data, and count a window once.
        combined={r["t"]:r for r in rows}
        combined.update({r["t"]:r for r in live})
        batches=[r for r in self.batches if r.get("key")==self.key]
        rejected={}
        for b in batches:
            for k,n in b["rejected"].items():rejected[k]=rejected.get(k,0)+n
        room_rates={}
        for r in rows:
            for room,v in r["rooms"].items():
                room_rates.setdefault(room,[]).append(v)
        return dict(status=self.status,error=self.error,batches=len(batches),imported_rows=sum(b["rows"] for b in batches),
                    windows=len(rows),live_windows=len(live),rejected=rejected,fit=fit(list(combined.values())),
                    room_rates={k:round(median(v),3) for k,v in room_rates.items() if len(v)>=3},
                    note="Importul Recorder nu constituie raportări live. Nu este utilizat pentru confirmarea echilibrului de 24 h; intervalele fără date sunt respinse.")
