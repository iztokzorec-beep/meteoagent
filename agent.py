"""MeteoAgent: deterministic forecasts, no AI services or third-party Python packages."""
import argparse, concurrent.futures, datetime as dt, json, math, os, statistics, sys, tempfile
import urllib.parse as up, urllib.request as ur, xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo
from email.utils import parsedate_to_datetime
from collections import defaultdict

ROOT=Path(__file__).resolve().parent
UTC=dt.timezone.utc
TZ=ZoneInfo("Europe/Ljubljana")
MODELS={"ECMWF":"ecmwf_ifs025","GFS":"gfs_global","ICON":"icon_global"}
FIELDS={"temp":"temperature_2m","rain":"precipitation","snow":"snowfall","gust":"wind_gusts_10m","direction":"wind_direction_10m","code":"weather_code"}
ARSO="https://meteo.arso.gov.si/uploads/probase/www/"
OBS=ARSO+"observ/surface/text/sl/observationAms_si_latest.xml"
FCAST=ARSO+"fproduct/text/sl/fcast_SLOVENIA_latest.xml"
REGIONS=["SOUTH-EAST","SOUTH-WEST","MIDDLE","NORTH-EAST","NORTH-WEST"]

def get(url, data=None):
    req=ur.Request(url,data=data,headers={"User-Agent":"MeteoAgent/1.0 (personal weather dashboard)"})
    with ur.urlopen(req,timeout=30) as r: return r.read(8_000_000)
def read_json(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
def write_json(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=p.parent,delete=False) as f:
        json.dump(obj,f,ensure_ascii=False,separators=(",",":"),allow_nan=False); tmp=f.name
    os.replace(tmp,p)
def iso(t): return t.astimezone(UTC).isoformat(timespec="minutes")
def parse(t): return dt.datetime.fromisoformat(t.replace("Z","+00:00")).astimezone(UTC)
def hour(t): return t.replace(minute=0,second=0,microsecond=0)
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None
def avg(xs):
    a=[x for x in xs if x is not None]; return round(statistics.mean(a),1) if a else None
def agg(xs,fn):
    a=[x for x in xs if x is not None]; return round(fn(a),1) if a else None
def station_distance(a,b):
    lat=math.radians((a["lat"]+b["lat"])/2)
    return round(111*math.hypot(a["lat"]-b["lat"],(a["lon"]-b["lon"])*math.cos(lat)),1)
def model_forecast(loc,now):
    qs={"latitude":loc["lat"],"longitude":loc["lon"],"hourly":",".join(FIELDS.values()),"models":",".join(MODELS.values()),"forecast_days":15,"timezone":"GMT","wind_speed_unit":"kmh"}
    # 15 UTC days covers 14 local calendar days even near midnight.
    raw=json.loads(get("https://api.open-meteo.com/v1/forecast?"+up.urlencode(qs)))
    h=raw["hourly"]; out=[]
    end=dt.datetime.combine(now.astimezone(TZ).date()+dt.timedelta(days=14),dt.time(),TZ).astimezone(UTC)
    for i,t in enumerate(h["time"]):
        stamp=dt.datetime.fromisoformat(t).replace(tzinfo=UTC)
        if stamp<hour(now) or stamp>=end: continue
        models={}
        for name,slug in MODELS.items():
            vals={f:num(h.get(key+"_"+slug,[None]*len(h["time"]))[i]) for f,key in FIELDS.items()}
            if vals["temp"] is not None: models[name]=vals
        if not models: continue
        vals={f:avg([x[f] for x in models.values()]) for f in ["temp","rain","snow","gust"]}
        temps=[x["temp"] for x in models.values()]
        sp=round(max(temps)-min(temps),1)
        vals.update({"time":iso(stamp),"models":models,"spread":sp,"count":len(models),
                     "agreement":"en model" if len(models)==1 else "visoko" if sp<=2 else "srednje" if sp<=4 else "nizko"})
        out.append(vals)
    if not out: raise ValueError("Prazna napoved")
    return out

def daily_summary(rows):
    groups=defaultdict(list)
    for r in rows: groups[parse(r["time"]).astimezone(TZ).date().isoformat()].append(r)
    result=[]
    for day,rr in groups.items():
        bymodel={}
        for m in MODELS:
            mm=[r["models"][m] for r in rr if m in r["models"]]
            if mm: bymodel[m]={"min":agg([x["temp"] for x in mm],min),"max":agg([x["temp"] for x in mm],max),"rain":agg([x["rain"] for x in mm],sum),"hours":len(mm)}
        result.append({"date":day,"hours":len(rr),"min":agg([r["temp"] for r in rr],min),"max":agg([r["temp"] for r in rr],max),"rain":agg([r["rain"] for r in rr],sum),"snow":agg([r["snow"] for r in rr],sum),"gust":agg([r["gust"] for r in rr],max),"spread":avg([r["spread"] for r in rr]),"models":bymodel})
    return result

def observations(data):
    out={}
    for x in ET.fromstring(data).iter("metData"):
        f=x.findtext; station=f("domain_meteosiId")
        try:
            t=parsedate_to_datetime(f("tsValid_issued_RFC822")).astimezone(UTC)
            lat,lon=float(f("domain_lat")),float(f("domain_lon"))
        except (ValueError,TypeError,AttributeError): continue
        if f("t_state") not in ("0",None,""): continue
        out[station]={"station":f("domain_longTitle"),"lat":lat,"lon":lon,"time":iso(t),"temp":num(f("t")),"gust":num(f("ffmax_val_kmh")),"humidity":num(f("rh"))}
    if not out: raise ValueError("Ni meritev")
    return out

def national(data):
    out=[]
    for x in ET.fromstring(data).iter("metData"):
        f=x.findtext
        out.append({"date":f("valid"),"issued":f("tsUpdated"),"description":"; ".join(filter(None,[f("nn_shortText"),f("wwsyn_shortText"),f("fog_shortText"),f("dd_longText"),f("note")])),"min":num(f("tn")),"max":num(f("tx"))})
    if not out: raise ValueError("Ni napovedi ARSO")
    return out[:5]

def in_polygon(lat,lon,s):
    pts=[tuple(map(float,p.split(","))) for p in s.split()]
    inside=False
    for (a,b),(c,d) in zip(pts,pts[1:]+pts[:1]):
        if (a>lat)!=(c>lat) and lon < (d-b)*(lat-a)/(c-a)+b: inside=not inside
    return inside

def cap(data,locations,now):
    root=ET.fromstring(data)
    for x in root.iter(): x.tag=x.tag.split("}")[-1]
    if root.tag!="alert" or root.findtext("status")!="Actual": raise ValueError("Nepričakovan CAP")
    if root.findtext("msgType")=="Cancel": return []
    out=[]; seen_sl=False
    for x in root.findall("info"):
        if x.findtext("language")!="sl": continue
        seen_sl=True
        p={y.findtext("valueName"):y.findtext("value") for y in x.findall("parameter")}
        level=int(p["awareness_level"].split(";")[0])
        if level<2 or parse(x.findtext("expires"))<=now: continue
        areas=x.findall("area"); places=[]
        for loc in locations:
            if any(in_polygon(loc["lat"],loc["lon"],poly.text) for area in areas for poly in area.findall("polygon") if poly.text):
                places.append(loc["name"])
        if places:
            out.append({"level":level,"title":x.findtext("headline"),"description":(x.findtext("description") or "").strip(),"instruction":(x.findtext("instruction") or "").strip(),"places":places,"onset":x.findtext("onset"),"expires":x.findtext("expires"),"region":areas[0].findtext("areaDesc"),"kind":p.get("awareness_type","")})
    if not seen_sl: raise ValueError("Ni slovenskih CAP podatkov")
    return out

def risk(rows,cfg):
    t=cfg["thresholds"]; r=rows[:24]; alerts=[]
    def add(key,desc): alerts.append({"key":key,"title":desc})
    gust=max((x["gust"] for a in r for x in a["models"].values() if x["gust"] is not None),default=0)
    if gust>=t["gust"]: add("wind",f"Močni sunki vetra (do {gust:.0f} km/h po posameznem modelu)")
    if any(x["gust"] is not None and x["gust"]>=t["gust"] and x["direction"] is not None and 20<=x["direction"]<=100 for a in r for x in a["models"].values()): add("bora","Možen močan severovzhodnik / burja (modelski signal)")
    snow=max((sum(a["models"].get(m,{}).get("snow") or 0 for a in r) for m in MODELS),default=0)
    rain=max((sum(a["models"].get(m,{}).get("rain") or 0 for a in r) for m in MODELS),default=0)
    if snow>=t["snow24"]: add("snow",f"Možnost sneženja: do {snow:.1f} cm v 24 h")
    if rain>=t["rain24"] or any((x["rain"] or 0)>=t["rain1"] for a in r for x in a["models"].values()): add("rain",f"Močne padavine (do {rain:.1f} mm v 24 h)")
    if any(x["temp"]<=t["ice_temp"] and (x["rain"] or 0)>0.1 for a in r for x in a["models"].values()): add("ice","Možnost poledice ob padavinah in nizki temperaturi")
    if any(x["code"] in (95,96,99) for a in r for x in a["models"].values()): add("storm","Model nakazuje nevihto; toče ni mogoče zanesljivo napovedati")
    return alerts

def changes(old,new,cfg):
    if not old: return []
    prev={r["time"]:r for r in old}; a=[r for r in new[:24] if r["time"] in prev and r["temp"] is not None and prev[r["time"]]["temp"] is not None]
    if len(a)<12: return []
    th=cfg["thresholds"]; dif=max(abs(r["temp"]-prev[r["time"]]["temp"]) for r in a)
    out=[]
    if dif>=th["change_temp"]: out.append({"key":"change-temp","title":f"Sprememba napovedane temperature do {dif:.1f} °C"})
    pairs=[(r["rain"],prev[r["time"]]["rain"]) for r in a if r["rain"] is not None and prev[r["time"]]["rain"] is not None]
    if len(pairs)>=12:
        d=abs(sum(x-y for x,y in pairs))
        if d>=th["change_rain"]: out.append({"key":"change-rain","title":f"Sprememba vsote napovedanih padavin za {d:.1f} mm"})
    return out

def track(state,name,rows,obs,now):
    store=state.setdefault("tracking",{}).setdefault(name,{"pending":{},"scores":{}})
    pending=store["pending"]; scores=store["scores"]
    if obs and obs["temp"] is not None:
        t=parse(obs["time"]); nearest=hour(t+dt.timedelta(minutes=30))
        key=iso(nearest)
        # Compare actual sample within 15 min of the forecast hour, not a future forecast run.
        if abs((nearest-t).total_seconds())<=900 and dt.timedelta(0)<=now-t<=dt.timedelta(hours=2) and key in pending and key not in scores:
            scores[key]={"actual":obs["temp"],"station":obs["station"],"predicted":pending[key]}
    for r in rows:
        lead=(parse(r["time"])-now).total_seconds()/3600
        if 24<=lead<25.5 and r["time"] not in pending:
            # complete paired sample: equal times across all 3 models
            if len(r["models"])==3: pending[r["time"]]={m:x["temp"] for m,x in r["models"].items()}
    cutoff=now-dt.timedelta(days=30)
    for key in list(pending):
        if parse(key)<now-dt.timedelta(hours=3): del pending[key]
    for key in list(scores):
        if parse(key)<cutoff: del scores[key]
    return {m:{"n":len(scores),"mae":avg([abs(v["predicted"][m]-v["actual"]) for v in scores.values()]),"bias":avg([v["predicted"][m]-v["actual"] for v in scores.values()])} for m in MODELS}

def morning_due(now,state,cfg,force=False):
    local=now.astimezone(TZ); hh,mm=map(int,cfg["morning"].split(":"))
    return force or (local.time()>=dt.time(hh,mm) and local.hour<10 and state.get("morning_sent")!=str(local.date()))

def telegram(message,token,chat):
    # No token in logs, URL or response printed.
    payload=up.urlencode({"chat_id":chat,"text":message[:3900],"disable_web_page_preview":"true"}).encode()
    return json.loads(get("https://api.telegram.org/bot"+token+"/sendMessage",payload)).get("ok") is True
def run(args):
    cfg=read_json(ROOT/"config.json",{}); state_path=ROOT/"state.json"; dest=ROOT/"docs/data/latest.json"
    state=read_json(state_path,{}); previous=read_json(dest,{}); now=dt.datetime.now(UTC)
    locations=cfg["locations"]; errors=[]
    tasks={}; results={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for loc in locations: tasks[pool.submit(model_forecast,loc,now)]="model:"+loc["name"]
        tasks[pool.submit(lambda: observations(get(OBS))) ]="observations"
        tasks[pool.submit(lambda: national(get(FCAST))) ]="national"
        for region in REGIONS:
            url=ARSO+"warning/text/sl/warning_SLOVENIA_"+region+"_latest_CAP.xml"
            tasks[pool.submit(lambda u: cap(get(u),locations,now),url)]="CAP:"+region
        for fut in concurrent.futures.as_completed(tasks):
            k=tasks[fut]
            try: results[k]=fut.result()
            except Exception as e: errors.append(k+": "+type(e).__name__)
    snap={"updated":iso(now),"locations":{},"arso":results.get("national",[]),"official":[],"errors":sorted(errors),"cap_regions":sum("CAP:"+r in results for r in REGIONS)}
    for region in REGIONS: snap["official"]+=results.get("CAP:"+region,[])
    for loc in locations:
        name=loc["name"]; rows=results.get("model:"+name,[])
        prev=previous.get("locations",{}).get(name,{})
        obs=results.get("observations",{}).get(loc["station"])
        if obs:
            obs["distance"]=station_distance(loc,obs)
            obs["stale"]=abs((now-parse(obs["time"])).total_seconds())>7200
        d={"location":loc,"observation":obs,"generated":iso(now) if rows else prev.get("generated"),"stale":not bool(rows)}
        score=track(state,name,rows,obs,now)
        if rows:
            daily=daily_summary(rows); alerts=risk(rows,cfg)+changes(prev.get("hourly",[]),rows,cfg)
            hist=state.setdefault("history",{}).setdefault(name,{})
            day=now.astimezone(TZ).date().isoformat()
            # One snapshot per day, preferentially first successful one after 05:25.
            if day not in hist or (not hist[day].get("morning") and now.astimezone(TZ).time()>=dt.time(5,25)):
                hist[day]={"issued":iso(now),"morning":now.astimezone(TZ).time()>=dt.time(5,25),"days":daily}
            for k in list(hist):
                if dt.date.fromisoformat(k)<now.astimezone(TZ).date()-dt.timedelta(days=cfg["history_days"]-1): del hist[k]
        else:
            rows=prev.get("hourly",[]); daily=prev.get("daily",[]); alerts=[]
        d.update(hourly=rows,daily=daily,alerts=alerts,score=score,history=list(reversed(sorted(state.get("history",{}).get(name,{}).values(),key=lambda x:x["issued"]))))
        snap["locations"][name]=d
    token=os.environ.get("TELEGRAM_BOT_TOKEN"); chat=os.environ.get("TELEGRAM_CHAT_ID")
    if not args.no_telegram and token and chat:
        sent=state.setdefault("sent",{})
        notifications=[]
        for name,d in snap["locations"].items():
            for a in d["alerts"]: notifications.append((name+":"+a["key"],name+": "+a["title"]))
        for a in snap["official"]: notifications.append(("arso:"+a["region"]+":"+a["kind"]+":"+a["onset"]+":"+str(a["level"]),", ".join(a["places"])+": "+a["title"]))
        for k,msg in notifications:
            if k not in sent or now-parse(sent[k])>=dt.timedelta(hours=24):
                try:
                    if telegram("⚠ MeteoAgent\n"+msg+"\nUradna opozorila: https://meteo.arso.gov.si/met/sl/warning/",token,chat): sent[k]=iso(now)
                    else: snap["errors"].append("Telegram: sporočilo ni potrjeno")
                except Exception: snap["errors"].append("Telegram: pošiljanje ni uspelo"); break
        for k in list(sent):
            if now-parse(sent[k])>dt.timedelta(days=7): del sent[k]
        if morning_due(now,state,cfg,args.morning) and any(not d["stale"] for d in snap["locations"].values()):
            lines=["🌤 MeteoAgent – jutranja napoved "+now.astimezone(TZ).strftime("%d.%m.%Y")]
            for name,d in snap["locations"].items():
                a=d["daily"][0] if d["daily"] and not d["stale"] else None
                lines.append(f'{name}: {a["min"]} do {a["max"]} °C, padavine {a["rain"]} mm (preostanek dneva)' if a else name+": sveža napoved ni na voljo")
            lines.append(f'ARSO: {len(snap["official"])} opozoril za izbrane kraje; pregledanih {snap["cap_regions"]}/5 regij.')
            if snap["errors"]: lines.append("Nekateri viri ali obvestila niso dosegljivi.")
            link=os.environ.get("DASHBOARD_URL")
            if link: lines.append(link)
            try:
                if telegram("\n".join(lines),token,chat): state["morning_sent"]=str(now.astimezone(TZ).date())
                else: snap["errors"].append("Telegram: jutranje poročilo ni potrjeno")
            except Exception: snap["errors"].append("Telegram: jutranje poročilo ni poslano")
    snap["telegram_configured"]=bool(token and chat)
    write_json(state_path,state); write_json(dest,snap)
    print(f"MeteoAgent: {len(locations)} krajev; {sum(not d['stale'] for d in snap['locations'].values())} svežih; CAP regije {snap['cap_regions']}/5; napake: {snap['errors']}")
    return snap
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--no-telegram",action="store_true"); p.add_argument("--morning",action="store_true",help="Ročno pošlji jutranji povzetek"); run(p.parse_args())
