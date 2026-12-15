from __future__ import annotations
import asyncio, os, secrets, time
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .detection import TrafficDetector
from .feeds import importable_feeds, normalize_url_type
from .game import GameError, RoundSchedule, gross_payout, iso, new_id, parse_time, resolve, utc_now, validate_odds, validate_stake, validate_threshold
from .store import Store
from .wallet import DemoWallet, InsufficientFunds

DB_PATH=os.getenv("AXION_TRAFFIC_DB","./data/traffic.db")
ADMIN_TOKEN=os.getenv("AXION_TRAFFIC_ADMIN_TOKEN","")
DEMO_ENABLED=os.getenv("AXION_TRAFFIC_DEMO","true").lower()=="true"
store=Store(DB_PATH); wallet=DemoWallet(store); detector=TrafficDetector(os.getenv("AXION_TRAFFIC_YOLO_MODEL","yolo11n.pt"),float(os.getenv("AXION_TRAFFIC_CONFIDENCE","0.35")),int(os.getenv("AXION_TRAFFIC_FRAME_WIDTH","960")),os.getenv("AXION_TRAFFIC_DETECTOR_DEVICE") or None)
detector_round_id=None

def admin_guard(token):
    if ADMIN_TOKEN and not secrets.compare_digest(token or "",ADMIN_TOKEN): raise HTTPException(401,"Admin token required")
def audit(actor,action,entity,data): store.audit(actor,action,entity,data)
def public_round(row):
    if row is None:return None
    bets=row.get("bets",[])
    return {"id":row["id"],"state":row["state"],"threshold":row["threshold"],"bettingClosesAt":row["betting_closes_at"],"startedAt":row.get("started_at"),"endsAt":row.get("ends_at"),"count":row.get("count",0),"result":row.get("result",""),"voidReason":row.get("void_reason",""),"oddsOver":row["odds_over"],"oddsUnder":row["odds_under"],"betsCount":len(bets),"pool":sum(b["stake"] for b in bets),"bets":bets}

def start_detector(round_id,camera):
    global detector_round_id
    detector_round_id=round_id
    def on_count(event):
        try:
            with store.transaction() as db:
                row=db.execute("SELECT state FROM rounds WHERE id=?",(round_id,)).fetchone()
                if not row or row["state"]!="live":return
                db.execute("INSERT OR IGNORE INTO crossing_events(id,round_id,track_id,crossed_at,direction,evidence_hash) VALUES(?,?,?,?,?,?)",(event["id"],round_id,event["trackId"],event["at"],event["direction"],event["evidenceHash"]))
                db.execute("UPDATE rounds SET count=count+1,feed_healthy=1 WHERE id=?",(round_id,))
        except Exception: pass
    detector.start(camera["url"],camera["url_type"],camera["line"],on_count)

def void_round(round_id,reason):
    row=store.round(round_id)
    if not row or row["state"] in ("settled","void"):return
    for bet in store.bets_for_round(round_id):
        if bet["state"]=="accepted":
            wallet.credit(bet["player_id"],int(bet["stake"]),"traffic:"+round_id+":refund:"+bet["id"],"refund",iso(utc_now()))
            with store.transaction() as db: db.execute("UPDATE bets SET state='refunded',payout=? WHERE id=? AND state='accepted'",(bet["stake"],bet["id"]))
    with store.transaction() as db: db.execute("UPDATE rounds SET state='void',void_reason=?,settled_at=? WHERE id=?",(reason,iso(utc_now()),round_id))
    audit("system","round.voided",round_id,{"reason":reason});detector.stop()

def settle_round(round_id):
    row=store.round(round_id)
    if not row or row["state"] not in ("live","settling"):return
    snap=detector.snapshot()
    stale=snap["lastFrameAt"] is None or time.time()-snap["lastFrameAt"]>float(os.getenv("AXION_TRAFFIC_STALE_SECONDS","12"))
    if detector_round_id==round_id and (snap["status"]=="error" or stale):
        void_round(round_id,"feed_unhealthy");return
    if detector_round_id!=round_id:
        void_round(round_id,"detector_not_attached");return
    with store.transaction() as db: db.execute("UPDATE rounds SET state='settling' WHERE id=? AND state='live'",(round_id,))
    outcome=resolve(int(row["count"]),float(row["threshold"]))
    for bet in store.bets_for_round(round_id):
        if bet["state"]!="accepted":continue
        if bet["side"]==outcome:
            payout=gross_payout(int(bet["stake"]),float(bet["odds"]))
            wallet.credit(bet["player_id"],payout,"traffic:"+round_id+":payout:"+bet["id"],"credit",iso(utc_now()));state="won"
        else:payout=0;state="lost"
        with store.transaction() as db: db.execute("UPDATE bets SET state=?,payout=? WHERE id=? AND state='accepted'",(state,payout,bet["id"]))
    with store.transaction() as db: db.execute("UPDATE rounds SET state='settled',result=?,settled_at=? WHERE id=?",(outcome,iso(utc_now()),round_id))
    audit("system","round.settled",round_id,{"count":row["count"],"threshold":row["threshold"],"result":outcome});detector.stop()

async def round_worker():
    while True:
        try:
            row=store.current_round()
            if row:
                now=utc_now()
                if row["state"]=="betting_open" and now>=parse_time(row["betting_closes_at"]):
                    camera=store.camera(row["camera_id"])
                    if not camera or not camera["enabled"]:void_round(row["id"],"camera_unavailable")
                    else:
                        started=iso(now);ends=iso(now+timedelta(seconds=int(row["duration_seconds"])))
                        with store.transaction() as db: db.execute("UPDATE rounds SET state='live',started_at=?,ends_at=? WHERE id=? AND state='betting_open'",(started,ends,row["id"]))
                        start_detector(row["id"],camera);audit("system","round.started",row["id"],{"cameraId":camera["id"]})
                elif row["state"]=="live" and row.get("ends_at") and now>=parse_time(row["ends_at"]):settle_round(row["id"])
        except Exception as exc: print("round worker error: "+str(exc),flush=True)
        await asyncio.sleep(.5)

@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(round_worker());yield;task.cancel();detector.stop();store.close()
app=FastAPI(title="Axion Traffic Game",version="0.1.0",lifespan=lifespan)
app.mount("/assets",StaticFiles(directory="web"),name="assets")
class CameraIn(BaseModel):
    name:str=Field(min_length=2,max_length=160);url:str=Field(min_length=8,max_length=2048);urlType:str|None=None
    line:dict[str,float]=Field(default_factory=lambda:{"x1":.1,"y1":.62,"x2":.9,"y2":.62})
class RoundIn(BaseModel):
    cameraId:str;threshold:float;bettingSeconds:int=20;durationSeconds:int=60;oddsOver:float=1.9;oddsUnder:float=1.9
class BetIn(BaseModel):
    roundId:str;playerId:str="demo-player";side:str;stake:int=Field(ge=100,le=1000000);idempotencyKey:str=Field(min_length=8,max_length=128)

@app.get("/")
def index():return FileResponse("web/index.html")
@app.get("/healthz")
def health():return {"ok":True,"service":"axion-traffic-game","demo":DEMO_ENABLED}
@app.get("/api/v1/game")
def game_state():
    row=store.current_round();rd=store.round(row["id"]) if row else None;p=store.player();camera=store.camera(row["camera_id"]) if row else None;snap=detector.snapshot()
    return {"round":public_round(rd),"player":{"id":p["id"],"label":p["label"],"balance":p["balance"],"currency":p["currency"]},"camera":{"id":camera["id"],"name":camera["name"]} if camera else None,"detector":{"status":snap["status"],"count":snap["count"],"lastError":snap["lastError"]},"recentRounds":[public_round(x) for x in store.list_rounds(8)]}
@app.get("/api/v1/cameras")
def cameras():return {"items":store.list_cameras()}
@app.post("/api/v1/cameras")
def add_camera(payload:CameraIn,x_admin_token:str|None=Header(default=None)):
    admin_guard(x_admin_token)
    if not payload.url.startswith(("http://","https://","simulation://")):raise HTTPException(400,"Only HTTP(S) or simulation:// sources are supported")
    if payload.url.startswith("simulation://") and not DEMO_ENABLED:raise HTTPException(403,"Simulation mode is disabled")
    line=payload.line
    if any(not 0<=float(line[k])<=1 for k in ("x1","y1","x2","y2")) or (line["x1"]==line["x2"] and line["y1"]==line["y2"]):raise HTTPException(400,"Line coordinates must be normalized 0..1 and endpoints must differ")
    item={"id":new_id(),"name":payload.name,"url":payload.url,"url_type":normalize_url_type(payload.url,payload.urlType),"line":line,"enabled":True,"created_at":iso(utc_now())}
    try:result=store.add_camera(item)
    except Exception as exc:raise HTTPException(409,"Could not add camera: "+str(exc))
    audit("admin","camera.created",item["id"],{"name":item["name"],"urlType":item["url_type"]});return result
@app.post("/api/v1/cameras/import")
def import_cameras(limit:int=60,x_admin_token:str|None=Header(default=None)):
    admin_guard(x_admin_token)
    try:feeds=importable_feeds(limit)
    except Exception as exc:raise HTTPException(502,"Feed catalog unavailable: "+str(exc))
    existing={c["url"] for c in store.list_cameras()};added=0
    for f in feeds:
        if f["url"] in existing:continue
        item={"id":new_id(),"name":f["name"],"url":f["url"],"url_type":f["urlType"],"line":{"x1":.1,"y1":.62,"x2":.9,"y2":.62},"enabled":True,"created_at":iso(utc_now())}
        try:store.add_camera(item);added+=1
        except Exception:pass
    audit("admin","camera.catalog_imported","catalog",{"found":len(feeds),"added":added});return {"found":len(feeds),"added":added,"source":"Live Environment Streams"}
@app.post("/api/v1/rounds")
def create_round(payload:RoundIn,x_admin_token:str|None=Header(default=None)):
    admin_guard(x_admin_token)
    if store.current_round():raise HTTPException(409,"A round is already active")
    camera=store.camera(payload.cameraId)
    if not camera or not camera["enabled"]:raise HTTPException(404,"Enabled camera not found")
    try:
        threshold=validate_threshold(payload.threshold);schedule=RoundSchedule(payload.bettingSeconds,payload.durationSeconds).validate();oo=validate_odds(payload.oddsOver);ou=validate_odds(payload.oddsUnder)
    except GameError as exc:raise HTTPException(422,str(exc))
    now=utc_now();rid=new_id()
    with store.transaction() as db:db.execute("INSERT INTO rounds(id,camera_id,state,threshold,betting_seconds,duration_seconds,odds_over,odds_under,betting_opened_at,betting_closes_at,created_at) VALUES(?,?,'betting_open',?,?,?,?,?,?,?,?)",(rid,camera["id"],threshold,schedule.betting_seconds,schedule.duration_seconds,oo,ou,iso(now),iso(now+timedelta(seconds=schedule.betting_seconds)),iso(now)))
    audit("admin","round.created",rid,{"cameraId":camera["id"],"threshold":threshold});return public_round(store.round(rid))
@app.post("/api/v1/bets")
def place_bet(payload:BetIn):
    if payload.side not in ("over","under"):raise HTTPException(422,"side must be over or under")
    try:validate_stake(payload.stake)
    except GameError as exc:raise HTTPException(422,str(exc))
    row=store.round(payload.roundId)
    if not row or row["state"]!="betting_open" or utc_now()>=parse_time(row["betting_closes_at"]):raise HTTPException(409,"Betting is closed")
    prior=store.db.execute("SELECT * FROM bets WHERE id=?",(payload.idempotencyKey,)).fetchone()
    if prior:return {"betId":prior["id"],"state":prior["state"],"balance":store.player(payload.playerId)["balance"]}
    odds=float(row["odds_over"] if payload.side=="over" else row["odds_under"])
    try:wallet.debit(payload.playerId,payload.stake,"traffic:bet:"+payload.idempotencyKey,iso(utc_now()))
    except InsufficientFunds:raise HTTPException(409,"Insufficient balance")
    try:
        with store.transaction() as db:db.execute("INSERT INTO bets(id,round_id,player_id,side,stake,odds,state,created_at) VALUES(?,?,?,?,?,?,?,?)",(payload.idempotencyKey,payload.roundId,payload.playerId,payload.side,payload.stake,odds,"accepted",iso(utc_now())))
    except Exception:
        wallet.credit(payload.playerId,payload.stake,"traffic:bet-compensate:"+payload.idempotencyKey,"refund",iso(utc_now()));raise
    audit(payload.playerId,"bet.accepted",payload.idempotencyKey,{"roundId":payload.roundId,"side":payload.side,"stake":payload.stake,"odds":odds})
    return {"betId":payload.idempotencyKey,"state":"accepted","balance":store.player(payload.playerId)["balance"]}
@app.get("/api/v1/rounds")
def rounds():return {"items":[public_round(x) for x in store.list_rounds(30)]}
@app.get("/api/v1/rounds/{round_id}")
def get_round(round_id):
    row=store.round(round_id)
    if not row:raise HTTPException(404,"Round not found")
    return {**public_round(row),"bets":row["bets"]}
@app.get("/api/v1/preview.mjpg")
def preview():return StreamingResponse(detector.mjpeg(),media_type="multipart/x-mixed-replace; boundary=frame")
@app.get("/api/v1/detector")
def detector_status():return detector.snapshot()
@app.get("/api/v1/admin/summary")
def admin_summary(x_admin_token:str|None=Header(default=None)):
    admin_guard(x_admin_token)
    with store.lock:
        ac=store.db.execute("SELECT COUNT(*) n FROM audit_events").fetchone()["n"];bc=store.db.execute("SELECT COUNT(*) n FROM bets").fetchone()["n"]
    return {"cameras":len(store.list_cameras()),"rounds":len(store.list_rounds(1000)),"bets":bc,"auditEvents":ac,"detector":detector.snapshot()}
@app.get("/api/v1/admin/audit")
def admin_audit(x_admin_token:str|None=Header(default=None)):
    admin_guard(x_admin_token)
    with store.lock:rows=store.db.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT 100").fetchall()
    return {"items":[dict(x) for x in rows]}
@app.exception_handler(KeyError)
async def not_found_handler(request:Request,exc:KeyError):return JSONResponse(status_code=404,content={"detail":str(exc).strip("'")})
