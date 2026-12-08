"""Provisional quality screening of retained aggregates; no history rewriting."""
from .weather_history import valid, SLOT

def quality_flags(series, room_ids, start, end):
    ids=sorted(set(room_ids))
    slots=list(range(int(start),int(end),SLOT))
    def val(r,s):
        return series.get(r,{}).get(str(s))
    def vals(r,ss):
        return [v for s in ss if valid(v:=val(r,s))]
    def span(v):
        return max(v)-min(v) if v else 0
    def robust_span(v):
        """Trim the outer 5% at each end; an isolated spike is not a sustained excursion."""
        v=sorted(v)
        trim=max(1,len(v)//20)
        return v[-trim-1]-v[trim] if len(v)>2*trim else 0
    result={}
    for rid in ids:
        spikes=[]
        for s in slots[1:-1]:
            a,b,c=(val(rid,s+d) for d in (-SLOT,0,SLOT))
            if all(valid(v) for v in (a,b,c)) and abs(b-a)>=3 and abs(b-c)>=3 and abs(a-c)<=.5:
                spikes.append(s)
        flat=excursion=False
        for offset in range(0,len(slots)-71,72):
            block=slots[offset:offset+72]
            own=vals(rid,block)
            peers=[vals(r,block) for r in ids if r!=rid]
            if len(own)>=65 and robust_span(own)>=6 and peers and all(len(v)>=65 and robust_span(v)<3 for v in peers):
                excursion=True
        for offset in range(0,len(slots)-287,72):
            day=slots[offset:offset+288]
            own,outside=vals(rid,day),vals("__outdoor__",day)
            if len(own)==288 and span(own)<=1e-9 and len(outside)>=260 and span(outside)>=3:
                flat |= any(len(v)>=260 and span(v)>=1 for r in ids if r!=rid for v in [vals(r,day)])
        flags=[]
        if spikes: flags.append("isolated_spike")
        if flat: flags.append("flat_with_changing_peers")
        if excursion: flags.append("large_room_excursion")
        if flags:
            result[rid]={"flags":flags,"spike_count":len(spikes),"first_spike_at":spikes[0] if spikes else None}
    return result
