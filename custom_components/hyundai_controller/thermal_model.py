"""Read-only room-level response model. No actuator commands."""
from collections import Counter
from hashlib import sha256
from json import dumps
from math import isfinite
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

    def snapshot(self):
        return dict(hours=self.hours,current=self.current,readings=self.readings,changes=self.changes,
                    key=self.key,settings=self.settings,since=self.since,last_minute=self.last_minute)

    def observe(self,s,rooms,settings,minute=True):
        t=s["t"]
        key=settings_key(settings)
        if key!=self.key:
            if self.key is not None:
                self.changes.append(dict(t=t,before=self.key,after=key,old=self.settings,new=settings))
            self.key,self.settings,self.since=key,settings,t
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
            rows.append(dict(stamp=stamp,temp=reading["temp"],key=key,
                             outside=s.get("outside"),phase=s.get("phase"),
                             target=reading["target"]))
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
        if phase=="PDC" and finite(s.get("flow")) and finite(s.get("target")):
            h["sums"]["gap"]=h["sums"].get("gap",0)+s["target"]-s["flow"]
            h["counts"]["gap"]=h["counts"].get("gap",0)+1
        for room,r in rooms.items():
            if not finite(r.get("temp")) or not finite(r.get("target")):
                continue
            z=h["rooms"].setdefault(room,dict(n=0,sum=0.,error=0.,minimum=r["temp"],maximum=r["temp"],first_stamp=r["stamp"],last_stamp=r["stamp"]))
            z["n"]+=1;z["sum"]+=r["temp"];z["error"]+=r["temp"]-r["target"]
            z["minimum"]=min(z["minimum"],r["temp"]);z["maximum"]=max(z["maximum"],r["temp"])
            z["last_stamp"]=r["stamp"]

    def report(self,s,rooms):
        t=s["t"]
        configured=sorted(rooms)
        complete=[h for h in self.hours if not h["mixed"] and h["key"]==self.key and h["n"]>=45
                  and configured and all(h["rooms"].get(r,{}).get("n",0)>=45 for r in configured)]
        # Use the last 24 fully covered consecutive hours, not scattered observations.
        day=complete[-24:]
        current_hour=int(t//HOUR)*HOUR
        consecutive=(len(day)==24 and day[-1]["t"]==current_hour-HOUR
                     and all(b["t"]-a["t"]==HOUR for a,b in zip(day,day[1:]))
                     and self.since is not None and t-self.since>=DAY)
        def error(h,r):
            z=h["rooms"][r];return z["error"]/z["n"]
        def balanced(h):
            vals=[error(h,r) for r in configured];center=mean(vals)
            return all(abs(v-center)<=TOL+1e-8 for v in vals)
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
            for first,last in zip(rows,rows[1:]):
                dt=last["stamp"]-first["stamp"]
                if not 1800<=dt<=9000: continue
                hs=[h for h in complete if h["t"]>=first["stamp"] and h["t"]+HOUR<=last["stamp"]]
                if not hs or sum(h["n"] for h in hs)*60<.8*dt: continue
                for phase in phase_rates:
                    if all(h["phases"].get(phase,0)>=.9*h["n"] for h in hs):
                        phase_rates[phase].append((last["temp"]-first["temp"])*HOUR/dt)
            reports.append(dict(id=room,name=r["name"],temp=r.get("temp"),target=r["target"],
                error=rounded(r["temp"]-r["target"]) if finite(r.get("temp")) else None,
                age=rounded(t-r["stamp"]) if finite(r.get("stamp")) else None,
                reports24=sum(z["stamp"]>=t-DAY for z in rows),rates=rates,
                phase_rates={k:rounded(median(v)) if len(v)>=3 else None for k,v in phase_rates.items()},
                phase_cases={k:len(v) for k,v in phase_rates.items()},circuits=r.get("circuits",{})))
        valid=all(finite(r["temp"]) for r in reports) and bool(reports)
        # Repeated values are not fresh room measurements; require distinct reports across 24 h.
        fresh=valid and all(r["reports24"]>=12 for r in reports)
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
        status="collecting"
        advice="Se colectează date. Reglajele rămân neschimbate."
        if not valid:
            status="missing";advice="Verifică senzorii camerelor; lipsesc temperaturi valide."
        elif len(configured)<2:
            status="collecting";advice="Adaugă cel puțin două camere pentru evaluarea echilibrului."
        elif persistent and all(r["reports24"]>=3 for r in reports):
            status="balance";advice="Abateri relative persistente în ultimele 6 ore. Verifică sursele de măsură, aporturile solare, pierderile și debitele circuitelor; nu modifica încă turul."
        elif consecutive and fresh and stable_hours>=24:
            daily=[mean([error(h,r) for h in day]) for r in configured]
            rates24=[r["rates"]["24"] for r in reports]
            settled=all(finite(v) and abs(v)<=.03 for v in rates24)
            all_cold=all(v< -TOL for v in daily) and all(v< -TOL for v in errors)
            all_warm=all(v>TOL for v in daily) and all(v>TOL for v in errors)
            if all(abs(v)<=TOL for v in daily+errors):
                status="comfort";advice="Echilibru și confort confirmate; păstrează reglajele."
            elif not settled:
                status="settling";advice="Temperaturile încă evoluează sau ritmul nu este confirmat. Continuă observarea."
            elif all_cold and pdc_comparable and gap>2:
                status="capacity";advice="Casa rămâne rece, iar turul este sub țintă. Verifică disponibilitatea puterii, debitul și degivrările înainte de a mări ținta."
            elif all_cold and pdc_comparable and abs(gap)<=1:
                status="raise_flow";advice="Camere echilibrate 24 h, sub țintă și stabilizate; turul urmărește ținta. Testează manual +1°C la tur/decalare, apoi compară minimum 24 h."
            elif all_warm and pdc_comparable and abs(gap)<=1:
                status="lower_flow";advice="Camere echilibrate 24 h, peste țintă și stabilizate. Testează manual −1°C la tur/decalare, apoi compară minimum 24 h."
            else:
                status="review";advice="Echilibrul relativ este stabil, dar datele sursei sau abaterile nu justifică un reglaj unic."
        changes=[]
        for change in self.changes[-5:]:
            before=[h for h in self.hours if h["key"]==change["before"] and not h["mixed"] and h["n"]>=45 and change["t"]-DAY<=h["t"]<=change["t"]-HOUR]
            after=[h for h in self.hours if h["key"]==change["after"] and not h["mixed"] and h["n"]>=45 and change["t"]<=h["t"]<change["t"]+DAY]
            pairs=[]
            for a in after:
                if not a["counts"].get("outside") or not all(r in a["rooms"] for r in configured):continue
                out=a["sums"]["outside"]/a["counts"]["outside"]
                candidates=[b for b in before if b["counts"].get("outside") and all(r in b["rooms"] for r in configured) and abs(b["sums"]["outside"]/b["counts"]["outside"]-out)<=2]
                if candidates:
                    b=min(candidates,key=lambda b:abs(b["sums"]["outside"]/b["counts"]["outside"]-out));before.remove(b);pairs.append((b,a))
            changes.append(dict(t=change["t"],comparable_hours=len(pairs),
                before_error=rounded(mean([mean([abs(error(a,r)) for r in configured]) for a,b in pairs])) if configured else None,
                after_error=rounded(mean([mean([abs(error(b,r)) for r in configured]) for a,b in pairs])) if configured else None))
        circuits=[]
        for r,direction in persistent:
            reading=rooms[r];circuits.append(dict(name=reading["name"],direction=direction,circuits=reading.get("circuits",{}),
                advice="Verifică posibilitatea de a crește debitul, după verificarea cauzei." if direction=="cold" else "Verifică posibilitatea de a reduce debitul, după verificarea cauzei."))
        return dict(version=1,status=status,advice=advice,rooms=reports,configured=len(configured),valid=sum(finite(r["temp"]) for r in reports),
            stable_hours=stable_hours,complete_hours=len(day),consecutive_24h=consecutive,distinct_reports_ok=fresh,
            hours_since_change=rounded((t-self.since)/HOUR) if self.since is not None else None,
            gap=rounded(gap),mean_error=rounded(center),circuits=circuits,changes=changes,
            reported_pdc_heat_kwh=rounded(sum(h["energy"].get("thermal",0) for h in day)) if any("thermal" in h["energy"] for h in day) else None,
            heat_samples=sum(h["counts"].get("thermal",0) for h in day),
            reported_pdc_electric_kwh=rounded(sum(h["energy"].get("electric_kw",0) for h in day)) if any("electric_kw" in h["energy"] for h in day) else None,
            electric_samples=sum(h["counts"].get("electric_kw",0) for h in day),
            note="Ritmuri observate, nu capacitate termică a clădirii. Energia raportată a PDC nu este măsurarea energiei pe cameră.")
