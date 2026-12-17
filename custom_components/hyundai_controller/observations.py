"""Independent, read-only thermal observations. No device commands or imputed readings."""
from collections import Counter
from math import isfinite
from statistics import median

HOUR=3600
PERIOD=900
RETENTION=30*24*HOUR
FIELDS=("outside","room","flow","back","target","hz","water","thermal","boiler_flow","boiler_back","boiler_target")
COUNTERS=("electric","produced","gas","boiler_electric")
# Plausibility ceiling per cumulative counter, in kW of implied average power
# over the counter's own reporting interval. Deliberately generous (a whole
# house meter, a large heat pump or boiler) so real consumption is never
# clipped; it only rejects absurd jumps such as 1,000 kWh in one minute.
# A rejected jump is a marked discontinuity: excluded from totals and COP,
# counted in reasons as "<counter>_jump" and summed in the block's
# "energy_excluded". The next sample becomes the new baseline, so a single
# bad jump cannot poison later deltas. Correction path: the excluded amount
# stays visible in the report ("counter_discontinuities") for manual review;
# it is never silently re-added.
COUNTER_MAX_KW={"electric":50.0,"produced":80.0,"gas":80.0,"boiler_electric":10.0}
# Resolution floor: a counter that only reports whole kWh legitimately steps
# by 1 kWh in a single minute, so no interval allowance goes below this.
COUNTER_FLOOR_KWH={"electric":1.0,"produced":1.0,"gas":1.0,"boiler_electric":0.2}
SOURCES=("PDC","AHS","defrost","idle","transition","unknown","other")


def finite(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)


def avg(values):
    return round(sum(values)/len(values),3) if values else None


def med(values):
    return round(median(values),3) if values else None


def source(s):
    if s.get("mode")!="Heat":
        return "other" if s.get("mode") in ("Cool","Auto") else "unknown"
    if s.get("defrost") is True:
        return "defrost"
    if s.get("defrost") is not False or s.get("compressor") not in (True,False) or s.get("ahs") not in (True,False):
        return "unknown"
    c,a,f=s["compressor"],s["ahs"],s.get("flame")
    if c and not a and f is False:
        return "PDC"
    if a and not c and f is True and s.get("ch_request") is True:
        return "AHS"
    if c or a or f is True:
        return "transition"
    if f is False:
        return "idle"
    return "unknown"


class Observations:
    def __init__(self, history=None):
        h=history or {}
        self.blocks=h.get("blocks",[])
        self.current=h.get("current")
        self.cycles=h.get("cycles",[])
        self.switches=h.get("switches",[])
        self.previous=None
        self.pending=None
        self.pending_switch=None

    def snapshot(self):
        return dict(blocks=self.blocks,current=self.current,cycles=self.cycles,switches=self.switches)

    def new_block(self,t):
        return dict(t=int(t//PERIOD)*PERIOD, samples=0, minutes={}, sums={}, counts={}, energy={}, paired_e=0.,paired_q=0.,paired_n=0, reasons={}, room_first=None,room_last=None,room_key=None,room_mixed=False,regimes={},outside_by_source={},source_room={})

    def add(self,b,k,v):
        if finite(v):
            b["sums"][k]=b["sums"].get(k,0)+v
            b["counts"][k]=b["counts"].get(k,0)+1

    def count(self,d,k,n=1):
        d[k]=d.get(k,0)+n

    def observe(self,s,minute=True):
        t=s["t"]
        self.blocks=[b for b in self.blocks if b["t"]>=t-RETENTION]
        self.cycles=[b for b in self.cycles if b["t"]>=t-RETENTION]
        self.switches=[b for b in self.switches if b["t"]>=t-RETENTION]
        prev=self.previous
        if prev and t<=prev["t"]:
            return
        phase=source(s)
        if prev is None or t-prev["t"]>150:
            self.pending=None
            self.pending_switch=None
        else:
            old=source(prev)
            if s.get("defrost") is True and prev.get("defrost") is False:
                self.pending=dict(start=t,ref=prev.get("flow"),minimum=s.get("flow"),end=None,outside=s.get("outside"))
            if self.pending:
                p=self.pending
                v=s.get("flow")
                if finite(v):
                    p["minimum"]=min(p["minimum"],v) if finite(p["minimum"]) else v
                if s.get("defrost") is None or s.get("ahs") is True or t-p["start"]>7200:
                    self.pending=None
                elif s.get("defrost") is True and p["end"] is not None:
                    # A second defrost before recovery: finish the first without a recovery estimate.
                    self.pending=dict(start=t,ref=prev.get("flow"),minimum=v,end=None,outside=s.get("outside"))
                elif s.get("defrost") is False:
                    if p["end"] is None:
                        p["end"]=t
                        self.cycles.append(dict(t=t,duration=(t-p["start"])/60,drop=max(0,p["ref"]-p["minimum"]) if finite(p["ref"]) and finite(p["minimum"]) else None,recovery=None,outside=p["outside"]))
                    if finite(v) and finite(p["ref"]) and v>=p["ref"]-1:
                        for row in reversed(self.cycles):
                            if row["t"]==p["end"]:
                                row["recovery"]=(t-p["end"])/60
                                break
                        self.pending=None
            if prev.get("ahs") in (True,False) and s.get("ahs") in (True,False) and prev["ahs"]!=s["ahs"]:
                self.pending_switch=dict(t=t,to="AHS" if s["ahs"] else "PDC")
            if self.pending_switch:
                p=self.pending_switch
                if phase==p["to"]:
                    self.switches.append(dict(t=t,to=phase,delay=(t-p["t"])/60))
                    self.pending_switch=None
                elif t-p["t"]>1800:
                    self.switches.append(dict(t=t,to=p["to"],delay=None))
                    self.pending_switch=None
        self.previous=dict(s)
        if not minute:
            return
        bucket=int(t//PERIOD)*PERIOD
        last=self.current.get("last_sample") if self.current else None
        if not self.current or self.current["t"]!=bucket:
            if self.current:
                self.current.pop("last_sample",None)
                self.blocks.append(self.current)
            self.current=self.new_block(t)
        b=self.current
        # A distinct minute sample, not a second callback from a state transition.
        minute_id=int(t//60)
        if b.get("last_minute")==minute_id:
            return
        b["last_minute"]=minute_id
        b["last_sample"]=dict(s)
        b["samples"]+=1
        self.count(b["minutes"],phase)
        for k in FIELDS:
            self.add(b,k,s.get(k))
            if not finite(s.get(k)):
                self.count(b["reasons"],k)
        if s.get("flame") is None:
            self.count(b["reasons"],"flame_unknown")
        if phase=="unknown":
            self.count(b["reasons"],"source_unknown")
        if phase=="transition":
            self.count(b["reasons"],"source_transition")
        if phase in ("PDC","AHS"):
            reg=s.get("regime") if phase=="PDC" else s.get("boiler_regime")
            if reg:
                self.count(b["regimes"],phase+"|"+reg)
            prefix="pdc_" if phase=="PDC" else "ahs_"
            flow=s.get("flow" if phase=="PDC" else "boiler_flow")
            back=s.get("back" if phase=="PDC" else "boiler_back")
            target=s.get("target" if phase=="PDC" else "boiler_target")
            if finite(flow) and finite(back):
                self.add(b,prefix+"delta",flow-back)
            if finite(target):
                self.add(b,prefix+"target",target)
            if finite(flow) and finite(target):
                self.add(b,prefix+"gap",target-flow)
            if phase=="PDC":
                for k in ("hz","water","thermal"):
                    self.add(b,"pdc_"+k,s.get(k))
        if finite(s.get("room")):
            key=s.get("key")
            if b["room_first"] is None:
                b["room_first"]=[t,s["room"]]
                b["room_key"]=key
            if key!=b["room_key"]:
                b["room_mixed"]=True
            b["room_last"]=[t,s["room"]]
            if "room_stamp" in s:
                if "room_stamp_first" not in b:
                    b["room_stamp_first"]=s["room_stamp"]
                b["room_stamp_last"]=s["room_stamp"]
        # Independent cumulative counters. Never bridge telemetry gaps or counter resets.
        if last and 0<t-last["t"]<=150 and last.get("meter_key")==s.get("meter_key"):
            differences={}
            for k in COUNTERS:
                a,z=last.get(k),s.get(k)
                if finite(a) and finite(z):
                    if z<a:
                        self.count(b["reasons"],k+"_reset")
                        continue
                    # Judge the jump over the counter's own reporting interval
                    # when stamps are known, so a counter that only reports
                    # hourly is not punished for bunching; otherwise use the
                    # sample interval.
                    stamp_a,stamp_z=last.get(k+"_stamp"),s.get(k+"_stamp")
                    if finite(stamp_a) and finite(stamp_z) and stamp_z>stamp_a:
                        interval=stamp_z-stamp_a
                    else:
                        interval=t-last["t"]
                    allowed=max(COUNTER_MAX_KW[k]*interval/3600,COUNTER_FLOOR_KWH[k])
                    if z-a>allowed:
                        self.count(b["reasons"],k+"_jump")
                        excluded=b.setdefault("energy_excluded",{})
                        excluded[k]=excluded.get(k,0)+(z-a)
                        continue
                    differences[k]=z-a
                    b["energy"][k]=b["energy"].get(k,0)+z-a
                    self.count(b["counts"],k)
            if phase in ("PDC","defrost") and source(last) in ("PDC","defrost") and all(k in differences for k in ("electric","produced")):
                b["paired_e"]+=differences["electric"]
                b["paired_q"]+=differences["produced"]
                b["paired_n"]+=1

    def report(self,s,comfort,legacy_cycles=0):
        t=s["t"]
        blocks=self.blocks+([self.current] if self.current else [])
        day=[b for b in blocks if b["t"]>=t-86400]
        near=[b for b in blocks if b["t"]>=t-7*86400]
        n=sum(b["samples"] for b in day)
        minutes=Counter()
        reasons=Counter()
        counts=Counter()
        sums=Counter()
        energy=Counter()
        for b in day:
            minutes.update(b["minutes"]);reasons.update(b["reasons"]);counts.update(b["counts"]);sums.update(b["sums"]);energy.update(b["energy"])
        def mean(k):
            return round(sums[k]/counts[k],2) if counts[k] else None
        def energy_value(k):
            return round(energy[k],3) if counts[k] else None
        def rate(b):
            a,z=b["room_first"],b["room_last"]
            if b["room_mixed"] or not a or not z or z[0]-a[0]<600 or b["samples"]<11 or b["counts"].get("room",0)<11:
                return None
            if "room_stamp_first" in b:
                first,last=b.get("room_stamp_first"),b.get("room_stamp_last")
                if not finite(first) or not finite(last) or last-first<600:
                    return None
                return (z[1]-a[1])*3600/(last-first)
            return (z[1]-a[1])*3600/(z[0]-a[0])
        def similar(phase):
            out=[]
            windows=[]
            # With slow room sensors, compare non-overlapping hours, not repeated minute values.
            if "room_stamp" in s:
                for i in range(0,len(near)-3,4):
                    group=near[i:i+4]
                    a,z=group[0],group[-1]
                    if any(y["t"]-x["t"]!=PERIOD for x,y in zip(group,group[1:])):
                        continue
                    if any(b["room_mixed"] or b["room_key"]!=a["room_key"] or b["samples"]<11 or b["counts"].get("room",0)<11 for b in group):
                        continue
                    first,last=a.get("room_stamp_first"),z.get("room_stamp_last")
                    if not finite(first) or not finite(last) or last-first<2700:
                        continue
                    merged=dict(a)
                    for k in ("sums","counts","minutes","regimes"):
                        total=Counter()
                        for b in group: total.update(b[k])
                        merged[k]=dict(total)
                    merged["samples"]=sum(b["samples"] for b in group)
                    merged["room_last"]=z["room_last"]
                    merged["room_stamp_last"]=last
                    windows.append(merged)
            else:
                windows=near
            for b in windows:
                v=rate(b)
                outdoor=b["sums"].get("outside",0)/max(1,b["counts"].get("outside",0))
                reg=s.get("regime") if phase=="PDC" else s.get("boiler_regime")
                if v is None or b["room_key"]!=s.get("key") or not finite(s.get("outside")) or not b["counts"].get("outside") or abs(outdoor-s["outside"])>2:
                    continue
                if b["minutes"].get(phase,0)<0.8*b["samples"] or (phase!="idle" and (not reg or b["regimes"].get(phase+"|"+reg,0)<0.8*b["samples"])):
                    continue
                if phase!="idle":
                    k="pdc_target" if phase=="PDC" else "ahs_target"
                    target=s.get("target" if phase=="PDC" else "boiler_target")
                    if not finite(target) or not b["counts"].get(k) or abs(b["sums"][k]/b["counts"][k]-target)>2:
                        continue
                if not finite(s.get("room")) or abs(b["room_first"][1]-s["room"])>.6:
                    continue
                out.append(v)
            return out
        rates={p:similar(p) for p in ("PDC","AHS","idle")}
        phase=source(s)
        comparable=rates.get(phase,[])
        eta=None
        if finite(s.get("room")) and s["room"]<comfort and len(comparable)>=3 and median(comparable)>.03:
            estimate=(comfort-s["room"])/median(comparable)
            if estimate<=12:
                eta=round(estimate,1)
        cy=[x for x in self.cycles if x["t"]>=t-86400]
        paired_e=sum(b["paired_e"] for b in day);paired_q=sum(b["paired_q"] for b in day);paired_n=sum(b["paired_n"] for b in day)
        excluded=Counter()
        for b in day: excluded.update(b.get("energy_excluded",{}))
        cop=round(paired_q/paired_e,2) if paired_e>=1 and paired_n>=60 and paired_q>0 else None
        source_labels={"PDC":"Pompa de căldură încălzește","AHS":"Centrala încălzește","defrost":"Pompa se degivrează","idle":"Sursele sunt în repaus","transition":"Sistemul este în așteptare sau tranziție","unknown":"Sursa nu poate fi confirmată","other":"Sistemul nu este în modul Încălzire"}
        room=s.get("room")
        comfort_text="Temperatura interioară nu este disponibilă."
        if finite(room):
            comfort_text=f"În casă sunt {room:.1f}°C, iar ținta este {comfort:g}°C."
            if abs(room-comfort)<=.3:
                comfort_text+=" Temperatura este în zona de confort."
            elif room<comfort:
                comfort_text+=" Casa este sub temperatura dorită."
                if eta is not None: comfort_text+=f" În condiții similare, estimăm aproximativ {eta:g} ore până la țintă."
                else: comfort_text+=" Încă nu avem suficiente observații comparabile pentru o estimare."
            else:
                comfort_text+=" Temperatura este peste țintă."
        advice=[]
        if n<60:
            advice.append("Încă strângem date. Nu schimba reglajele doar pe baza acestui istoric scurt.")
        elif minutes["unknown"]>n*.2:
            advice.append("Unele stări ale instalației lipsesc. Verifică disponibilitatea senzorilor în Expert.")
        if finite(room) and room<comfort-.3 and len(comparable)>=3 and median(comparable)<=.03:
            advice.append("În situații similare, casa nu s-a încălzit suficient. Verifică dacă sursa livrează căldură și dacă turul urmărește temperatura cerută.")
        if n>=180 and phase in ("PDC","AHS") and finite(room) and room<comfort-.3 and len(comparable)>=3 and median(comparable)<=.03:
            prefix="pdc_" if phase=="PDC" else "ahs_"
            gap=mean(prefix+"gap")
            if counts[prefix+"gap"]>=60 and finite(gap):
                if gap>2:
                    advice.append("Turul rămâne sub țintă în observațiile disponibile. Verifică puterea sursei și hidraulica înainte de a crește temperatura cerută.")
                elif abs(gap)<=1:
                    advice.append("Turul urmărește ținta în cazurile comparabile. Consultă exclusiv Model termic adaptiv pentru decizia de reglaj al turului, după validarea echilibrului camerelor.")
        if cy:
            advice.append(f"Au fost observate {len(cy)} degivrări finalizate în ultimele 24 de ore. Acestea sunt analizate separat, fără a elimina restul încălzirii.")
        if len(rates["PDC"])>=3 and len(rates["AHS"])>=3:
            advice.append("Există observații pentru ambele surse în condiții apropiate. Expert arată ritmul interior; acesta nu este singur o măsură a costului sau randamentului.")
        if excluded:
            advice.append("Un contor a sărit implauzibil și saltul a fost exclus din totaluri și COP (discontinuitate marcată, nu absorbită). Verifică contorul; cantitatea exclusă rămâne vizibilă în datele Expert.")
        if not advice: advice.append("Menține setările dacă temperatura este confortabilă; recomandările se actualizează din observații.")
        return dict(version=2,samples=n,coverage=round(min(n,1440)/1440*100,1),minutes=dict(minutes),missing=dict(reasons),counts=dict(counts),
            user=dict(status=source_labels[phase],comfort=comfort_text,advice=advice,eta=eta),
            current=dict(phase=phase,room=room,outside=s.get("outside"),comfort=comfort,reported_at=t,
                         flow=s.get("boiler_flow") if phase=="AHS" else s.get("flow"),
                         target=s.get("boiler_target") if phase=="AHS" else s.get("target"),
                         back=s.get("boiler_back") if phase=="AHS" else s.get("back")),
            pdc=dict(gap=mean("pdc_gap"),delta=mean("pdc_delta"),hz=mean("pdc_hz"),flow=mean("pdc_water"),thermal=mean("pdc_thermal"),electric=energy_value("electric"),produced=energy_value("produced"),cop=cop,cop_samples=paired_n),
            ariston=dict(gap=mean("ahs_gap"),delta=mean("ahs_delta"),gas=energy_value("gas"),electric=energy_value("boiler_electric")),
            counter_discontinuities={k:round(v,3) for k,v in excluded.items() if v>0},
            defrost=dict(count=len(cy),duration=med([c["duration"] for c in cy]),drop=med([c["drop"] for c in cy if finite(c["drop"])]),recovery=med([c["recovery"] for c in cy if finite(c["recovery"])]),legacy=legacy_cycles),
            house=dict(rates={p:med(v) if len(v)>=3 else None for p,v in rates.items()},cases={p:len(v) for p,v in rates.items()},eta=eta),
            ahs=dict(switches=len([x for x in self.switches if x["t"]>=t-86400]),delay=med([x["delay"] for x in self.switches if x["t"]>=t-86400 and finite(x["delay"])])),
            events=sorted([dict(type="defrost",**x) for x in cy]+[dict(type="switch",**x) for x in self.switches if x["t"]>=t-86400],key=lambda x:x["t"],reverse=True)[:50],
            trend=[[b["t"],*(round(b["sums"][k]/b["counts"][k],2) if b["counts"].get(k) else None for k in ("target","flow","back"))] for b in blocks if b["t"]>=t-48*HOUR])
