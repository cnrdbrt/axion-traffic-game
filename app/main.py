from __future__ import annotations
import asyncio,hmac,ipaddress,json,logging,math,os,socket,sqlite3,time,uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any,Literal
from urllib.parse import urlparse
from fastapi import Depends,FastAPI,Header,HTTPException
from fastapi.responses import FileResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from .detection import TrafficDetector
from .feeds import importable_feeds,normalize_url_type
from .game import GameError,RoundSchedule,gross_payout,iso,new_id,parse_time,resolve,utc_now,validate_stake,validate_threshold,validate_odds
from .store import Store
from .wallet import InsufficientFunds

DB_PATH=os.getenv("AXION_TRAFFIC_DB","/tmp/axion-traffic.db")
ADMIN_TOKEN=os.getenv("AXION_TRAFFIC_ADMIN_TOKEN","")
ENV=os.getenv("AXION_TRAFFIC_ENV","development")
DEMO=os.getenv("AXION_TRAFFIC_DEMO","false" if ENV=="production" else "true").lower() in {"1","true","yes"}
if ENV=="production" and DEMO:
    raise RuntimeError("AXION_TRAFFIC_DEMO must be false in production")
STALE=int(os.getenv("AXION_TRAFFIC_STALE_SECONDS","12"))
WEB=Path(__file__).resolve().parent.parent/"web"
store=Store(DB_PATH)
detector=TrafficDetector(os.getenv("AXION_TRAFFIC_YOLO_MODEL","yolo11n.pt"),float(os.getenv("AXION_TRAFFIC_CONFIDENCE","0.35")),int(os.getenv("AXION_TRAFFIC_FRAME_WIDTH","960")),os.getenv("AXION_TRAFFIC_DETECTOR_DEVICE") or None)
round_lock=asyncio.Lock()
logger=logging.getLogger("axion.traffic")

def nowiso(): return iso(utc_now())
def audit(actor,action,entity,data): store.audit(actor,action,entity,data)

def seed():
    if not DEMO or store.list_cameras(): return
    c={"id":new_id(),"name":"Demo traffic feed","url":"simulation://traffic","url_type":"simulation","enabled":True,"line":{"x1":.12,"y1":.62,"x2":.88,"y2":.62},"created_at":nowiso()}
    store.add_camera(c); audit("system","camera.seeded",c["id"],{"mode":"simulation"})

def open_round(camera_id,threshold,betting_seconds,duration_seconds,under,over):
    camera=store.camera(camera_id)
    if not camera or not camera["enabled"]: raise GameError("camera does not exist or is disabled")
    RoundSchedule(betting_seconds,duration_seconds).validate()
    threshold=validate_threshold(threshold); under=validate_odds(under); over=validate_odds(over)
    if store.current_round(): raise GameError("there is already an open round")
    rid=new_id(); now=utc_now(); closes=now+timedelta(seconds=betting_seconds)
    with store.transaction() as db:
        active=db.execute("SELECT id FROM rounds WHERE state IN ('betting_open','live','settling') LIMIT 1").fetchone()
        if active: raise GameError("there is already an open round")
        db.execute("""INSERT INTO rounds(id,camera_id,state,threshold,betting_seconds,duration_seconds,odds_over,odds_under,betting_opened_at,betting_closes_at,created_at)
        VALUES(?,?,'betting_open',?,?,?,?,?,?,?,?)""",(rid,camera_id,threshold,betting_seconds,duration_seconds,over,under,iso(now),iso(closes),iso(now)))
    audit("admin","round.opened",rid,{"cameraId":camera_id,"threshold":threshold,"bettingSeconds":betting_seconds,"durationSeconds":duration_seconds,"oddsUnder":under,"oddsOver":over})
    return store.round(rid)

def payload(row):
    if not row:return None
    bets=row.get("bets") or store.bets_for_round(row["id"])
    total=sum(int(b["stake"]) for b in bets if b["state"]=="accepted")
    target=row["betting_closes_at"] if row["state"]=="betting_open" else row.get("ends_at") or nowiso()
    out=dict(row);out["bets"]=bets;out["totalStake"]=total;out["betCount"]=len(bets);out["secondsRemaining"]=max(0,int((parse_time(target)-utc_now()).total_seconds()))
    return out

def place_bet(rid,player,side,stake,betid):
    if side not in ("under","over"):raise GameError("side must be under or over")
    stake=validate_stake(stake)
    try:uuid.UUID(betid)
    except ValueError as exc:raise GameError("betId must be a UUID idempotency key") from exc
    with store.transaction() as db:
        prior=db.execute("SELECT * FROM bets WHERE id=?",(betid,)).fetchone()
        if prior:
            if (prior["round_id"],prior["player_id"],prior["side"],prior["stake"])!=(rid,player,side,stake):raise GameError("betId already used for a different bet")
            return dict(prior)
        r=db.execute("SELECT * FROM rounds WHERE id=?",(rid,)).fetchone()
        if not r or r["state"]!="betting_open" or parse_time(r["betting_closes_at"])<=utc_now():raise GameError("betting is closed")
        p=db.execute("SELECT * FROM players WHERE id=?",(player,)).fetchone()
        if not p:raise GameError("player does not exist")
        if int(p["balance"])<stake:raise InsufficientFunds()
        price=float(r["odds_under"] if side=="under" else r["odds_over"])
        db.execute("UPDATE players SET balance=balance-? WHERE id=?",(stake,player))
        db.execute("INSERT INTO wallet_transactions(id,player_id,kind,amount,created_at) VALUES(?,?,?,?,?)",("debit:"+betid,player,"debit",stake,nowiso()))
        db.execute("INSERT INTO bets(id,round_id,player_id,side,stake,odds,state,created_at) VALUES(?,?,?,?,?,?,'accepted',?)",(betid,rid,player,side,stake,price,nowiso()))
    audit(player,"bet.accepted",betid,{"roundId":rid,"side":side,"stake":stake,"odds":price})
    return next(b for b in store.bets_for_round(rid) if b["id"]==betid)

def settle(row,count,reason=""):
    rid=row["id"];bets=store.bets_for_round(rid);at=nowiso();valid=not reason and count is not None
    outcome=resolve(int(count),float(row["threshold"])) if valid else ""
    with store.transaction() as db:
        current=db.execute("SELECT state FROM rounds WHERE id=?",(rid,)).fetchone()
        if not current or current["state"] not in {"live","settling"}:return
        for b in bets:
            if b["state"]!="accepted":continue
            if not valid:amount=int(b["stake"]);kind="refund";tx="refund:"+b["id"];status="refunded"
            elif b["side"]==outcome:amount=gross_payout(int(b["stake"]),float(b["odds"]));kind="credit";tx="credit:"+b["id"];status="won"
            else:amount=0;kind="credit";tx="";status="lost"
            if amount and not db.execute("SELECT 1 FROM wallet_transactions WHERE id=?",(tx,)).fetchone():
                db.execute("UPDATE players SET balance=balance+? WHERE id=?",(amount,b["player_id"]))
                db.execute("INSERT INTO wallet_transactions(id,player_id,kind,amount,created_at) VALUES(?,?,?,?,?)",(tx,b["player_id"],kind,amount,at))
            db.execute("UPDATE bets SET state=?,payout=? WHERE id=?",(status,amount,b["id"]))
        db.execute("UPDATE rounds SET state=?,count=?,result=?,void_reason=?,settled_at=?,feed_healthy=? WHERE id=?",("settled" if valid else "void",int(count or 0),outcome,reason,at,int(valid),rid))
        db.execute("INSERT INTO audit_events(at,actor,action,entity_id,data_json) VALUES(?,?,?,?,?)",(at,"system","round.settled" if valid else "round.voided",rid,json.dumps({"count":count,"result":outcome,"reason":reason})))

def crossing(rid,event):
    try:
        with store.transaction() as db:
            db.execute("INSERT OR IGNORE INTO crossing_events(id,round_id,track_id,crossed_at,direction,evidence_hash) VALUES(?,?,?,?,?,?)",(event["id"],rid,event["trackId"],event["at"],event["direction"],event["evidenceHash"]))
    except Exception:pass

async def run_scheduler():
    while True:
        try:
            async with round_lock:
                r=store.current_round()
                if r and r["state"]=="betting_open" and parse_time(r["betting_closes_at"])<=utc_now():
                    c=store.camera(r["camera_id"])
                    if not c or not c["enabled"]:
                        with store.transaction() as db:db.execute("UPDATE rounds SET state='live',started_at=?,ends_at=? WHERE id=?",(nowiso(),nowiso(),r["id"]))
                        settle(store.round(r["id"]),None,"camera_disabled_before_capture")
                    else:
                        start=utc_now();end=start+timedelta(seconds=int(r["duration_seconds"]))
                        with store.transaction() as db:db.execute("UPDATE rounds SET state='live',started_at=?,ends_at=? WHERE id=?",(iso(start),iso(end),r["id"]))
                        detector.start(c["url"],c["url_type"],c["line"],lambda ev,rid=r["id"]:crossing(rid,ev))
                        audit("system","round.capture_started",r["id"],{"cameraId":c["id"]});r=store.round(r["id"])
                if r and r["state"]=="live":
                    snap=detector.snapshot();elapsed=(utc_now()-parse_time(r["started_at"])).total_seconds();frame=snap.get("lastFrameAt")
                    stale=(frame is None and elapsed>STALE) or (frame is not None and time.time()-float(frame)>STALE)
                    if snap["status"]=="error":settle(r,None,"detector_error: "+snap.get("lastError","unknown"));detector.stop()
                    elif parse_time(r["ends_at"])<=utc_now():
                        if snap["status"]=="live" and not stale and frame is not None:settle(r,int(snap["count"]))
                        else:settle(r,None,"camera_feed_stale_or_unavailable")
                        detector.stop()
                if not store.current_round() and DEMO:
                    with store.lock:
                        finished=store.db.execute("SELECT settled_at FROM rounds WHERE state IN ('settled','void') ORDER BY settled_at DESC LIMIT 1").fetchone()
                    ready=finished is None or not finished["settled_at"] or (utc_now()-parse_time(finished["settled_at"])).total_seconds()>=5
                    cams=[c for c in store.list_cameras() if c["enabled"]]
                    if ready and cams:open_round(cams[0]["id"],10.5,15,30,2.25,3.60)
        except Exception:
            logger.exception("traffic round scheduler failed")
        await asyncio.sleep(.5)

@asynccontextmanager
async def lifespan(_:FastAPI):
    seed()
    if DEMO and not store.current_round():
        cams=[c for c in store.list_cameras() if c["enabled"]]
        if cams:open_round(cams[0]["id"],10.5,15,30,2.25,3.60)
    task=asyncio.create_task(run_scheduler())
    yield
    task.cancel();detector.stop()
    try:await task
    except asyncio.CancelledError:pass

app=FastAPI(title="Axion Traffic Game",version="0.1.0",lifespan=lifespan)
app.mount("/assets",StaticFiles(directory=str(WEB)),name="assets")

class BetIn(BaseModel):
    roundId:str
    playerId:str="demo-player"
    side:Literal["under","over"]
    stake:int=Field(ge=100,le=1_000_000)
    betId:str
class RoundIn(BaseModel):
    cameraId:str
    threshold:float=10.5
    bettingSeconds:int=15
    durationSeconds:int=30
    oddsUnder:float=2.25
    oddsOver:float=3.60
class CameraIn(BaseModel):
    name:str=Field(min_length=2,max_length=160)
    url:str
    urlType:str|None=None
    enabled:bool=True
    line:dict[str,float]=Field(default_factory=lambda:{"x1":.1,"y1":.62,"x2":.9,"y2":.62})
    attribution:str=""

class CameraUpdate(BaseModel):
    enabled:bool|None=None
    line:dict[str,float]|None=None

def validate_line(line:dict[str,float])->dict[str,float]:
    keys=("x1","y1","x2","y2")
    if set(line)!=set(keys):raise HTTPException(422,"line requires x1, y1, x2 and y2")
    values={key:float(line[key]) for key in keys}
    if not all(math.isfinite(v) and 0<=v<=1 for v in values.values()):raise HTTPException(422,"line coordinates must be finite values from 0 to 1")
    if abs(values["x2"]-values["x1"])+abs(values["y2"]-values["y1"])<.05:raise HTTPException(422,"counting line is too short")
    return values

def validate_public_stream_url(raw:str):
    parsed=urlparse(raw)
    if parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(422,"camera URL must be a public HTTP(S) URL")
    host=parsed.hostname
    try:
        address=ipaddress.ip_address(host)
        if not address.is_global:raise HTTPException(422,"private, loopback and reserved camera addresses are blocked")
    except ValueError:
        if host.lower() in {"localhost","localhost.localdomain"}:raise HTTPException(422,"localhost camera URLs are blocked")
        try:
            resolved={ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host,parsed.port or (443 if parsed.scheme=="https" else 80),type=socket.SOCK_STREAM)}
        except OSError:
            raise HTTPException(422,"camera hostname did not resolve")
        if not resolved or any(not item.is_global for item in resolved):
            raise HTTPException(422,"camera hostname resolves to a private or reserved address")
    return parsed

async def admin(x_admin_token:str|None=Header(default=None,alias="X-Admin-Token")):
    if not ADMIN_TOKEN:
        if ENV=="production":raise HTTPException(503,"admin token is not configured")
        return "local-dev"
    if not x_admin_token or not hmac.compare_digest(x_admin_token,ADMIN_TOKEN):raise HTTPException(401,"invalid admin token")
    return "admin"

@app.get("/")
async def home():return FileResponse(WEB/"index.html")
@app.get("/healthz")
async def healthz():return {"status":"ok","detector":detector.snapshot()["status"],"demo":DEMO}
@app.get("/api/state")
async def state(playerId:str="demo-player"):
    r=store.current_round()
    if r:r=store.round(r["id"])
    p=store.player(playerId);cams=store.list_cameras();recent=store.list_rounds(20)
    last=next((x for x in recent if x["state"] in ("settled","void")),None)
    selected=store.camera(r["camera_id"]) if r else None
    safe_camera={"id":selected["id"],"name":selected["name"],"line":selected["line"]} if selected else None
    return {"serverTime":nowiso(),"player":{"id":p["id"],"label":p["label"],"balance":p["balance"],"currency":p["currency"]},
      "round":payload(r),"camera":safe_camera,
      "cameras":[{"id":c["id"],"name":c["name"],"enabled":c["enabled"],"urlType":c["url_type"],"line":c["line"],
                  "attribution":c.get("attribution",""),"source":c.get("source",""),"lastError":c["last_error"]} for c in cams],
      "detector":detector.snapshot(),"recentRounds":recent,
      "lastResult":store.round(last["id"]) if last else None,"demo":DEMO}
@app.get("/api/preview.mjpg")
async def preview():return StreamingResponse(detector.mjpeg(),media_type="multipart/x-mixed-replace; boundary=frame")
@app.post("/api/bets")
async def bet(body:BetIn):
    if not DEMO: raise HTTPException(503,"real RGS wallet adapter is not configured; demo betting is disabled")
    try:return {"status":"ok","bet":place_bet(body.roundId,body.playerId,body.side,body.stake,body.betId),"player":store.player(body.playerId)}
    except InsufficientFunds:raise HTTPException(409,"insufficient funds")
    except (GameError,KeyError) as exc:raise HTTPException(409,str(exc))
@app.get("/api/rounds/{round_id}")
async def get_round(round_id:str):
    r=store.round(round_id)
    if not r:raise HTTPException(404,"round not found")
    return payload(r)
@app.get("/api/admin/cameras")
async def cameras(_:str=Depends(admin)):return {"cameras":store.list_cameras()}
@app.post("/api/admin/cameras")
async def add_camera(body:CameraIn,_:str=Depends(admin)):
    if body.url=="simulation://traffic":
        if ENV=="production" or not DEMO:raise HTTPException(422,"simulation feeds are disabled outside demo mode")
        kind="simulation"
    else:
        validate_public_stream_url(body.url)
        kind=normalize_url_type(body.url,body.urlType)
    line=validate_line(body.line)
    c={"id":new_id(),"name":body.name,"url":body.url,"url_type":kind,"enabled":body.enabled,"line":line,"attribution":body.attribution[:240],"source":"manual","created_at":nowiso()}
    try:out=store.add_camera(c)
    except sqlite3.IntegrityError:raise HTTPException(409,"camera URL already exists")
    audit("admin","camera.created",c["id"],{"name":body.name,"urlType":kind});return out
@app.post("/api/admin/cameras/{camera_id}/enable")
async def enable_camera(camera_id:str, body:CameraUpdate, _:str=Depends(admin)):
    values={}
    current=store.camera(camera_id)
    if not current: raise HTTPException(404,"camera not found")
    if body.enabled is True:
        if current["url"]=="simulation://traffic":
            if ENV=="production" or not DEMO: raise HTTPException(422,"simulation feeds are disabled outside demo mode")
        else:
            validate_public_stream_url(current["url"])
    if body.enabled is not None: values["enabled"]=body.enabled
    if body.line is not None: values["line"]=validate_line(body.line)
    if not values: raise HTTPException(422,"no camera settings supplied")
    camera=store.update_camera(camera_id,values)
    audit("admin","camera.updated",camera_id,{"enabled":camera["enabled"],"line":camera["line"]})
    return camera

@app.post("/api/admin/feeds/import")
async def import_feeds(limit:int=80,_:str=Depends(admin)):
    try:items=await asyncio.to_thread(importable_feeds,limit)
    except Exception as exc:raise HTTPException(502,"feed catalogue import failed: "+str(exc)[:240])
    added=skipped=0
    for item in items:
        c={"id":new_id(),"name":item["name"],"url":item["url"],"url_type":item["urlType"],"enabled":False,"line":{"x1":.1,"y1":.62,"x2":.9,"y2":.62},"attribution":item.get("attribution",""),"source":item.get("source","Live Environment Streams"),"created_at":nowiso()}
        try:store.add_camera(c);added+=1
        except sqlite3.IntegrityError:skipped+=1
    audit("admin","feeds.imported","catalogue",{"seen":len(items),"added":added,"skipped":skipped})
    return {"seen":len(items),"added":added,"skipped":skipped,"message":"Imported feeds remain disabled until checked and configured."}
@app.post("/api/admin/rounds")
async def new_round(body:RoundIn,_:str=Depends(admin)):
    try:return payload(open_round(body.cameraId,body.threshold,body.bettingSeconds,body.durationSeconds,body.oddsUnder,body.oddsOver))
    except GameError as exc:raise HTTPException(409,str(exc))
@app.get("/api/admin/audit")
async def get_audit(limit:int=100,_:str=Depends(admin)):
    with store.lock:rows=store.db.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",(max(1,min(limit,500)),)).fetchall()
    return {"events":[dict(row) for row in rows]}
