"""Read-only room-level response model. No actuator commands."""
from collections import Counter
from hashlib import sha256
from json import dumps
from math import isfinite,ceil,floor
from statistics import median

HOUR=3600
DAY=24*HOUR
TOL=.3
FIELDS=("outside","flow","back","target","water","hz","thermal","electric_kw")
RETENTION=30*DAY

def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v)

def mean(values):
    return sum(values)/len(values) if values else None

def rounded(v):
    return round(v,3) if finite(v) else None

def settings_key(settings):
    return sha256(dumps(settings,sort_keys=True,ensure_ascii=True).encode()).hexdigest()[:16]

def parse_circuits(text):
    """Manual entries: circuit:litres/minute. Blank = not configured."""
    result={}
    if not text.strip():
        return result
    for part in text.replace(";",",").split(","):
        circuit,sep,rate=part.strip().partition(":")
        circuit=circuit.strip()
        if not sep or not circuit.isdigit() or not 1<=int(circuit)<=100:
            raise ValueError("circuit")
        circuit=str(int(circuit))
        value=float(rate)
        if circuit in result or not finite(value) or not 0<=value<=10:
            raise ValueError("circuit")
        result[circuit]=round(value,3)
    return result

class ThermalModel:
    def __init__(self,history=None):
        h=history or {}
        self.hours=h.get("hours",[])
        self.current=h.get("current")
        self.readings=h.get("readings",{})
        self.changes=h.get("changes",[])
        self.key=h.get("key")
        self.settings=h.get("settings")
        self.since=h.get("since")
        self.last_minute=h.get("last_minute")
        self.telemetry=h.get("telemetry",{})
        self.pending=None
        self.settings_ready=False
        self.schema=h.get("schema",1)
        self.migration=self.schema!=2 and self.key is not None
        self.legacy_changes=h.get("legacy_changes",[])
        if self.migration:
            # Preserve the old journal, but do not compare unconfirmed startup events.
            self.legacy_changes=(self.legacy_changes+self.changes)[-100:]
            self.changes=[]
        self.schema=2

    def snapshot(self):
        return dict(hours=self.hours,current=self.current,readings=self.readings,changes=self.changes,
                    key=self.key,settings=self.settings,since=self.since,last_minute=self.last_minute,
                    schema=2,telemetry=self.telemetry,legacy_changes=self.legacy_changes)

    def observe(self,s,rooms,settings,minute=True):
        t=s["t"]
        # Ignore transient unavailable configuration, not genuine changes.
        settings=dict(settings)
        if settings.pop("_ready",True) is False:
            self.settings_ready=False
            self.pending=None
            if self.current:self.current["mixed"]=True
            return
        if self.settings and settings.get("prefix")==self.settings.get("prefix"):
            for name in ("ahs_min","ahs_trigger","boiler_weather","boiler_manual","boiler_offset"):
                if settings.get(name) is None and self.settings.get(name) is not None:
                    settings[name]=self.settings[name]
        key=settings_key(settings)
        if self.key is None or self.migration:
            # The migration changes observation quality rules, not physical settings.
            self.key,self.settings,self.since=key,settings,t
            self.migration=False
            self.pending=None
        elif key!=self.key:
            if not self.pending or self.pending["key"]!=key:
                self.pending={"key":key,"since":t,"minutes":set()}
            if minute:self.pending["minutes"].add(int(t//60))
            if len(self.pending["minutes"])<3 or t-self.pending["since"]<120:
                self.settings_ready=False
                if self.current:self.current["mixed"]=True
                return
            self.changes.append(dict(t=self.pending["since"],before=self.key,after=key,old=self.settings,new=settings,confirmed=True))
            self.key,self.settings,self.since=key,settings,self.pending["since"]
            self.pending=None
        else:
            self.pending=None
        self.settings_ready=True
        self.hours=[h for h in self.hours if h["t"]>=t-RETENTION]
        self.changes=[c for c in self.changes if c["t"]>=t-RETENTION][-100:]
        for room,reading in rooms.items():
            rows=self.readings.setdefault(room,[])
            rows[:]=[r for r in rows if r["stamp"]>=t-RETENTION]
            stamp=reading.get("stamp")
            if not finite(stamp) or not finite(reading.get("temp")):
                continue
            if (self.since is not None and stamp<self.since) or (rows and stamp<=rows[-1]["stamp"]):
                continue
            item=dict(stamp=stamp,temp=reading["temp"],key=key,
                      outside=s.get("outside"),phase=s.get("phase"),target=reading["target"])
            # Bound fast-sensor storage while preserving actual report timestamps.
            if rows and rows[-1]["key"]==key and int(rows[-1]["stamp"]//300)==int(stamp//300):
                rows[-1]=item
            else:
                rows.append(item)
        if not minute or self.last_minute==int(t//60):
            return
        self.last_minute=int(t//60)
        bucket=int(t//HOUR)*HOUR
        if not self.current or self.current["t"]!=bucket:
            if self.current:
                self.hours.append(self.current)
            self.current=dict(t=bucket,key=key,mixed=False,n=0,rooms={},sums={},counts={},phases={},energy={})
        h=self.current
        h["mixed"]=h["mixed"] or h["key"]!=key
        h["n"]+=1
        phase=s.get("phase","unknown")
        minute_id=int(t//60)
        self.telemetry[str(minute_id)]=[key,phase]
        if minute_id%60==0:
            cutoff=int((t-7*DAY)//60)
            self.telemetry={k:v for k,v in self.telemetry.items() if int(k)>=cutoff}
        h["phases"][phase]=h["phases"].get(phase,0)+1
        for field in FIELDS:
            value=s.get(field)
            if finite(value):
                h["sums"][field]=h["sums"].get(field,0)+value
                h["counts"][field]=h["counts"].get(field,0)+1
        # Integrate reported power only for covered minute samples, not heat delivered to a room.
        for field in ("thermal","electric_kw"):
            value=s.get(field)
            if phase=="PDC" and finite(value) and value>=0:
                h["energy"][field]=h["energy"].get(field,0)+value/60
                h["energy"][field+"_n"]=h["energy"].get(field+"_n",0)+1
        if phase=="PDC" and finite(s.get("flow")) and finite(s.get("target")):
            h["sums"]["gap"]=h["sums"].get("gap",0)+s["target"]-s["flow"]
            h["counts"]["gap"]=h["counts"].get("gap",0)+1
            g=s["target"]-s["flow"]
            h["gap_follow"]=h.get("gap_follow",0)+int(abs(g)<=1)
            h["gap_low"]=h.get("gap_low",0)+int(g>2)
        for room,r in rooms.items():
            if not finite(r.get("temp")) or not finite(r.get("target")):
                continue
            z=h["rooms"].setdefault(room,dict(n=0,sum=0.,error=0.,minimum=r["temp"],maximum=r["temp"],first_stamp=r["stamp"],last_stamp=r["stamp"]))
            z["n"]+=1;z["sum"]+=r["temp"];z["error"]+=r["temp"]-r["target"]
            z["minimum"]=min(z["minimum"],r["temp"]);z["maximum"]=max(z["maximum"],r["temp"])
            z["last_stamp"]=r["stamp"]
        # Physical calibration accumulates paired live observations independently
        # of the room-balancing recommendation gate.
        physical=h.setdefault("physical",dict(n=0,q=0.,loss=0.,pdc=0,idle=0,bad=0))
        values=[r.get("temp") for r in rooms.values()]
        q=s.get("thermal")
        if (s.get("night") is True and phase in ("PDC","idle") and values
            and all(finite(v) for v in values) and finite(s.get("outside"))
            and s.get("physical_fresh") is True and finite(q)
            and ((phase=="PDC" and q>0) or (phase=="idle" and 0<=q<=.2))):
            physical["n"]+=1
            physical["q"]+=q if phase=="PDC" else 0
            physical["loss"]+=mean(values)-s["outside"]
            physical["pdc"]+=int(phase=="PDC")
            physical["idle"]+=int(phase=="idle")
        else:
            physical["bad"]+=1
        if rooms and all(finite(r.get("temp")) and finite(r.get("target")) and finite(r.get("stamp")) and 0<=t-r["stamp"]<=5400 for r in rooms.values()):
            errors=[r["temp"]-r["target"] for r in rooms.values()]
            center=mean(errors)
            h["balance_n"]=h.get("balance_n",0)+1
            h["balance_bad"]=h.get("balance_bad",0)+int(any(abs(e-center)>TOL+1e-8 for e in errors))
            h["comfort_bad"]=h.get("comfort_bad",0)+int(any(abs(e)>TOL+1e-8 for e in errors))

    def report(self,s,rooms):
        t=s["t"]
        configured=sorted(rooms)
        complete=[h for h in self.hours if not h["mixed"] and h["key"]==self.key and h["n"]>=45
                  and h.get("balance_n",0)>=45 and configured and all(h["rooms"].get(r,{}).get("n",0)>=45 for r in configured)]
        # Use the last 24 fully covered consecutive hours, not scattered observations.
        day=complete[-24:]
        current_hour=int(t//HOUR)*HOUR
        consecutive_hours=0
        for h in reversed(complete):
            if h["t"]!=current_hour-(consecutive_hours+1)*HOUR:
                break
            consecutive_hours+=1
        consecutive=(consecutive_hours>=24 and self.since is not None and t-self.since>=DAY)
        def error(h,r):
            z=h["rooms"][r];return z["error"]/z["n"]
        def balanced(h):
            vals=[error(h,r) for r in configured];center=mean(vals)
            return h.get("balance_bad",1)==0 and all(abs(v-center)<=TOL+1e-8 for v in vals)
        stable_hours=0
        for h in reversed(complete):
            if h["t"]!=current_hour-(stable_hours+1)*HOUR or not balanced(h):
                break
            stable_hours+=1
        reports=[]
        for room,r in rooms.items():
            rows=[z for z in self.readings.get(room,[]) if z["key"]==self.key and z["stamp"]>=t-RETENTION]
            rates={}
            for n in (1,3,6,12,24):
                if not rows:
                    rates[str(n)]=None;continue
                last=rows[-1];past=[z for z in rows[:-1] if last["stamp"]-z["stamp"]>=n*HOUR]
                first=past[-1] if past else None
                duration=last["stamp"]-first["stamp"] if first else 0
                rates[str(n)]=rounded((last["temp"]-first["temp"])*HOUR/duration) if first and duration<=n*HOUR+5400 and t-last["stamp"]<=5400 else None
            # Only compare intervals with fully observed, consistent operating phases.
            phase_rates={"PDC":[],"AHS":[],"idle":[]}
            # Non-overlapping windows from real timestamps: fast sensors no longer
            # fail merely because adjacent reports are less than 30 minutes apart.
            recent_rows=[z for z in rows if z["stamp"]>=t-7*DAY]
            first=recent_rows[0] if recent_rows else None
            for last in recent_rows[1:]:
                dt=last["stamp"]-first["stamp"]
                if dt<3300:continue
                if dt<=9000:
                    lo,hi=ceil(first["stamp"]/60),floor(last["stamp"]/60)
                    slots=[self.telemetry.get(str(i)) for i in range(lo,hi)]
                    phases=Counter(v[1] for v in slots if v and v[0]==self.key)
                    # Unknown/mixed intervals and missing minutes do not count.
                    expected=hi-lo
                    for phase in phase_rates:
                        if expected>=50 and phases[phase]>=.9*expected:
                            phase_rates[phase].append((last["temp"]-first["temp"])*HOUR/dt)
                first=last
            reports.append(dict(id=room,name=r["name"],temp=r.get("temp"),target=r["target"],
                error=rounded(r["temp"]-r["target"]) if finite(r.get("temp")) else None,
                age=rounded(t-r["stamp"]) if finite(r.get("stamp")) else None,
                reports24=sum(z["stamp"]>=t-DAY for z in rows),
                report_hours24=len({int(z["stamp"]//HOUR) for z in rows if z["stamp"]>=t-DAY}),
                report_hours6=len({int(z["stamp"]//HOUR) for z in rows if z["stamp"]>=t-6*HOUR}),rates=rates,
                phase_rates={k:rounded(median(v)) if len(v)>=3 else None for k,v in phase_rates.items()},
                phase_cases={k:len(v) for k,v in phase_rates.items()},circuits=r.get("circuits",{})))
        valid=all(finite(r["temp"]) for r in reports) and bool(reports)
        # Repeated values are not fresh room measurements; require distinct reports across 24 h.
        fresh=valid and all(r["report_hours24"]>=12 for r in reports)
        errors=[r["error"] for r in reports] if valid else []
        center=mean(errors)
        offsets={r["id"]:rounded(r["error"]-center) for r in reports} if valid else {}
        for r in reports:r["offset"]=offsets.get(r["id"])
        persistent=[]
        recent=complete[-6:]
        if len(recent)==6 and recent[-1]["t"]==current_hour-HOUR and all(b["t"]-a["t"]==HOUR for a,b in zip(recent,recent[1:])):
            for room in configured:
                deviations=[error(h,room)-mean([error(h,k) for k in configured]) for h in recent]
                if all(v< -TOL for v in deviations):persistent.append((room,"cold"))
                if all(v> TOL for v in deviations):persistent.append((room,"warm"))
        gap_values=[h["sums"]["gap"]/h["counts"]["gap"] for h in day if h["counts"].get("gap",0)>=30]
        gap=mean(gap_values)
        pdc_comparable=(s.get("phase")=="PDC" and len(gap_values)>=12
                        and sum(h["phases"].get("AHS",0)+h["phases"].get("transition",0)+h["phases"].get("unknown",0) for h in day)<=.1*sum(h["n"] for h in day))
        gap_count=sum(h["counts"].get("gap",0) for h in day)
        following=gap_count>0 and sum(h.get("gap_follow",0) for h in day)>=.8*gap_count
        low=gap_count>0 and sum(h.get("gap_low",0) for h in day)>=.8*gap_count
        actual_gap=s.get("target")-s.get("flow") if finite(s.get("target")) and finite(s.get("flow")) else None
        settled=all(finite(r["rates"]["24"]) and abs(r["rates"]["24"])<=.03 for r in reports) and valid
        status="collecting"
        advice="Se colectează date. Reglajele rămân neschimbate."
        if not self.settings_ready:
            status="settings_pending";advice="Se confirmă setările; colectarea comparabilă se reia după stabilizarea comunicației."
        elif not valid:
            status="missing";advice="Verifică senzorii camerelor; lipsesc temperaturi valide."
        elif len(configured)<2:
            status="collecting";advice="Adaugă cel puțin două camere pentru evaluarea echilibrului."
        elif persistent and all(r["report_hours6"]>=3 for r in reports):
            status="balance";advice="Abateri relative persistente în ultimele 6 ore. Verifică sursele de măsură, aporturile solare, pierderile și debitele circuitelor; nu modifica încă turul."
        elif consecutive and fresh and stable_hours>=24:
            daily=[mean([error(h,r) for h in day]) for r in configured]
            all_cold=all(v< -TOL for v in daily) and all(v< -TOL for v in errors)
            all_warm=all(v>TOL for v in daily) and all(v>TOL for v in errors)
            if all(abs(v)<=TOL+1e-8 for v in daily+errors) and all(h.get("comfort_bad",1)==0 for h in day):
                status="comfort";advice="Echilibru și confort confirmate; păstrează reglajele."
            elif not settled:
                status="settling";advice="Temperaturile încă evoluează sau ritmul nu este confirmat. Continuă observarea."
            elif all_cold and pdc_comparable and low and finite(actual_gap) and actual_gap>2:
                status="capacity";advice="Casa rămâne rece, iar turul este sub țintă. Verifică disponibilitatea puterii, debitul și degivrările înainte de a mări ținta."
            elif all_cold and pdc_comparable and following and finite(actual_gap) and abs(actual_gap)<=1:
                status="raise_flow";advice="Camere echilibrate 24 h, sub țintă și stabilizate; turul urmărește ținta. Testează manual +1°C la tur/decalare, apoi compară minimum 24 h."
            elif all_warm and pdc_comparable and following and finite(actual_gap) and abs(actual_gap)<=1:
                status="lower_flow";advice="Camere echilibrate 24 h, peste țintă și stabilizate. Testează manual −1°C la tur/decalare, apoi compară minimum 24 h."
            else:
                status="review";advice="Echilibrul relativ este stabil, dar datele sursei sau abaterile nu justifică un reglaj unic."
        changes=[]
        for change in [c for c in self.changes if c.get("confirmed")][-5:]:
            before=[h for h in self.hours if h["key"]==change["before"] and not h["mixed"] and h["n"]>=45 and change["t"]-DAY<=h["t"]<=change["t"]-HOUR]
            after=[h for h in self.hours if h["key"]==change["after"] and not h["mixed"] and h["n"]>=45 and change["t"]<=h["t"]<change["t"]+DAY]
            def dominant(h):
                phases=h.get("phases",{})
                return next((p for p in ("PDC","AHS","idle") if phases.get(p,0)>=.8*h["n"]),None)
            pairs=[]
            for a in after:
                if not a["counts"].get("outside") or not all(r in a["rooms"] for r in configured):continue
                out=a["sums"]["outside"]/a["counts"]["outside"]
                candidates=[b for b in before if b["counts"].get("outside",0)>=45 and a["counts"].get("outside",0)>=45 and dominant(a) is not None and dominant(a)==dominant(b) and all(b["rooms"].get(r,{}).get("n",0)>=45 and a["rooms"].get(r,{}).get("n",0)>=45 for r in configured) and abs(b["sums"]["outside"]/b["counts"]["outside"]-out)<=2]
                if candidates:
                    b=min(candidates,key=lambda b:abs(b["sums"]["outside"]/b["counts"]["outside"]-out));before.remove(b);pairs.append((b,a))
            changes.append(dict(t=change["t"],comparable_hours=len(pairs),
                before_error=rounded(mean([mean([abs(error(a,r)) for r in configured]) for a,b in pairs])) if configured else None,
                after_error=rounded(mean([mean([abs(error(b,r)) for r in configured]) for a,b in pairs])) if configured else None))
        circuits=[]
        for r,direction in persistent if status=="balance" else []:
            reading=rooms[r];circuits.append(dict(name=reading["name"],direction=direction,circuits=reading.get("circuits",{}),
                advice="Verifică posibilitatea de a crește debitul, după verificarea cauzei." if direction=="cold" else "Verifică posibilitatea de a reduce debitul, după verificarea cauzei."))
        energy_hours=[h for h in self.hours+([self.current] if self.current else []) if h["t"]>=current_hour-23*HOUR]
        return dict(version=1,status=status,advice=advice,rooms=reports,reported_at=round(t),
            settings_ready=self.settings_ready,legacy_changes=len(self.legacy_changes),configured=len(configured),valid=sum(finite(r["temp"]) for r in reports),
            current=dict(phase=s.get("phase"),outside=s.get("outside"),flow=s.get("flow"),back=s.get("back"),target=s.get("target"),water=s.get("water"),thermal=s.get("thermal")),
            checks=dict(coverage_24h=consecutive,relative_balance_24h=stable_hours>=24,
                        distinct_reports=fresh,settled=settled,pdc_comparable=pdc_comparable,
                        target_following=following and finite(actual_gap) and abs(actual_gap)<=1,
                        target_low=low and finite(actual_gap) and actual_gap>2),
            stable_hours=stable_hours,complete_hours=len(day),consecutive_hours=consecutive_hours,consecutive_24h=consecutive,distinct_reports_ok=fresh,
            hours_since_change=rounded((t-self.since)/HOUR) if self.since is not None else None,
            gap=rounded(gap),mean_error=rounded(center),circuits=circuits,changes=changes,
            reported_pdc_heat_kwh=rounded(sum(h["energy"].get("thermal",0) for h in energy_hours)) if any("thermal" in h["energy"] for h in energy_hours) else None,
            heat_samples=sum(h["energy"].get("thermal_n",0) for h in energy_hours),
            reported_pdc_electric_kwh=rounded(sum(h["energy"].get("electric_kw",0) for h in energy_hours)) if any("electric_kw" in h["energy"] for h in energy_hours) else None,
            electric_samples=sum(h["energy"].get("electric_kw_n",0) for h in energy_hours),
            note="Ritmuri observate, nu capacitate termică a clădirii. Energia raportată a PDC nu este măsurarea energiei pe cameră.")
