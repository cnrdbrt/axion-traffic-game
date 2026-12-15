const $=id=>document.getElementById(id);
const state={playerId:"demo-player",round:null,player:null,stake:200,lastRoundId:null,busy:false,timer:null,resultTimer:null,cameras:[]};
const money=(minor,currency="EUR")=>new Intl.NumberFormat("es-ES",{style:"currency",currency:currency,maximumFractionDigits:2}).format((minor||0)/100);
const odds=n=>Number(n||0).toFixed(2)+"x";
const toast=message=>{const el=$("toast");el.textContent=message;el.classList.add("show");clearTimeout(state.timer);state.timer=setTimeout(()=>el.classList.remove("show"),2600);};
const randId=()=>crypto.randomUUID();
async function api(url,options={}){const response=await fetch(url,{...options,headers:Object.assign({"Content-Type":"application/json"},options.headers||{})});const data=await response.json().catch(()=>({}));if(!response.ok)throw new Error(data.detail||data.message||("HTTP "+response.status));return data;}
function esc(value){return String(value).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function countdown(r){if(!r)return "—";const target=r.state==="betting_open"?r.betting_closes_at:r.ends_at;return target?Math.max(0,Math.ceil((new Date(target).getTime()-Date.now())/1000))+"s":"—";}
function renderBets(r){const bets=r?.bets||[];$("bet-count").textContent=r?.betCount??bets.length;$("players-count").textContent=new Set(bets.map(b=>b.player_id)).size;$("pool-value").textContent=money(r?.totalStake||bets.reduce((s,b)=>s+Number(b.stake||0),0),state.player?.currency);$("pool-bar").style.width=Math.min(100,bets.length/18*100)+"%";$("bets-list").innerHTML=bets.slice().reverse().map(b=>'<div class="bet-row"><div class="bet-user"><span class="avatar">'+esc((b.label||"P").slice(0,1).toUpperCase())+'</span><div><b>'+esc(b.label||"Jugador")+'</b><small>'+b.side.toUpperCase()+" · "+money(b.stake,state.player?.currency)+'</small></div></div><div class="bet-amount">'+odds(b.odds)+'<small>'+money(Number(b.payout||b.stake*b.odds),state.player?.currency)+'</small></div></div>').join("")||'<div class="empty-bets">Sé el primero en apostar</div>';}
function showResult(r){$("result-title").textContent=r.state==="void"?"Ronda anulada":r.result.toUpperCase()+" · "+r.count+" vehículos";$("result-detail").textContent=r.state==="void"?"Reembolso automático. "+(r.void_reason||""):"Línea "+r.threshold+". "+(r.result==="over"?"El conteo superó la línea.":"El conteo quedó por debajo de la línea.");$("result-bets").innerHTML=(r.bets||[]).map(b=>"<p>"+esc(b.label||"Jugador")+" · "+b.state.toUpperCase()+" · "+money(b.payout,state.player?.currency)+"</p>").join("");$("result-panel").classList.remove("hidden");clearTimeout(state.resultTimer);state.resultTimer=setTimeout(()=>$("result-panel").classList.add("hidden"),6500);}
function render(data){state.round=data.round;state.player=data.player;state.cameras=data.cameras||[];const r=data.round,c=data.camera;$("camera-name").textContent=(c?.name||"NO CAMERA SELECTED").toUpperCase();if(c?.line){const L=c.line;const seg=$("tracking-line-segment");seg.setAttribute("x1",L.x1*1000);seg.setAttribute("y1",L.y1*560);seg.setAttribute("x2",L.x2*1000);seg.setAttribute("y2",L.y2*560);}$("round-short").textContent=r?r.id.slice(0,8).toUpperCase():"—";$("round-state").textContent=r?({betting_open:"APUESTAS ABIERTAS",live:"EN DIRECTO",settled:"FINALIZADA",void:"ANULADA"}[r.state]||r.state.toUpperCase()):"SIN RONDA";$("round-state").style.color=r?.state==="live"?"#ff8c72":"#65ee8c";$("vehicle-count").textContent=data.detector?.count??r?.count??0;$("threshold-value").textContent=r?.threshold??"—";$("round-duration").textContent=(r?.duration_seconds||0)+" s";$("countdown").textContent=countdown(r);$("counter-caption").textContent=r?.state==="betting_open"?"CIERRE DE APUESTAS":"VEHÍCULOS DETECTADOS";const rem=parseInt(countdown(r),10);$("counter-progress").style.width=(r?.state==="live"?Math.max(0,Math.min(100,100-rem/(r.duration_seconds||30)*100)):0)+"%";$("under-odds").textContent=odds(r?.odds_under||2.25);$("over-odds").textContent=odds(r?.odds_over||3.6);$("under-button").querySelector("small").textContent="MENOS DE "+(r?.threshold??"—");$("over-button").querySelector("small").textContent="MÁS DE "+(r?.threshold??"—");$("balance-value").textContent=money(data.player.balance,data.player.currency);$("stake-display").textContent=money(state.stake,data.player.currency);$("total-bet").textContent=money((r?.bets||[]).filter(b=>b.player_id===state.playerId).reduce((s,b)=>s+Number(b.stake),0),data.player.currency);$("potential-win").textContent=money(state.stake*(r?.odds_over||3.6),data.player.currency);$("under-button").disabled=!r||r.state!=="betting_open"||state.busy;$("over-button").disabled=!r||r.state!=="betting_open"||state.busy;renderBets(r);if(data.lastResult&&state.lastRoundId!==data.lastResult.id){state.lastRoundId=data.lastResult.id;showResult(data.lastResult);}if(r&&["settled","void"].includes(r.state)&&state.lastRoundId!==r.id){state.lastRoundId=r.id;showResult(r);}const selected=$("camera-select").value;$("camera-select").innerHTML=state.cameras.map(x=>'<option value="'+x.id+'">'+esc(x.name)+(x.enabled?"":" · desactivada")+"</option>").join("");if(selected)$("camera-select").value=selected;updateLineInputs();}
async function refresh(){try{render(await api("/api/state?playerId="+encodeURIComponent(state.playerId)));}catch(e){toast("Conexión: "+e.message);}}
async function place(side){if(!state.round||state.busy)return;state.busy=true;$("under-button").disabled=$("over-button").disabled=true;try{await api("/api/bets",{method:"POST",body:JSON.stringify({roundId:state.round.id,playerId:state.playerId,side:side,stake:state.stake,betId:randId()})});toast("Apuesta "+side.toUpperCase()+" aceptada");}catch(e){toast(e.message);}finally{state.busy=false;await refresh();}}
function adminPanel(open){$("admin-panel").classList.toggle("hidden",!open);}
function adminHeaders(){const token=$("admin-token-input").value.trim();return token?{"X-Admin-Token":token}:{};}
function updateLineInputs(){const cam=state.cameras.find(x=>x.id===$("camera-select").value);if(!cam?.line)return;for(const k of ["x1","y1","x2","y2"])$(("line-"+k)).value=cam.line[k];}
function adminHeaders(){const token=$("admin-token-input").value.trim();return token?{"X-Admin-Token":token}:{};}
$("under-button").addEventListener("click",()=>place("under"));$("over-button").addEventListener("click",()=>place("over"));
$("stake-minus").addEventListener("click",()=>{state.stake=Math.max(100,state.stake-100);$("stake-display").textContent=money(state.stake,state.player?.currency);});
$("stake-plus").addEventListener("click",()=>{state.stake=Math.min(100000,state.stake+100);$("stake-display").textContent=money(state.stake,state.player?.currency);});
$("admin-toggle").addEventListener("click",()=>adminPanel(true));$("admin-close").addEventListener("click",()=>adminPanel(false));$("camera-select").addEventListener("change",updateLineInputs);
$("results-button").addEventListener("click",()=>state.round?showResult(state.round):toast("No hay una ronda activa"));
$("history-button").addEventListener("click",async()=>{try{const d=await api("/api/state");toast("Últimas rondas: "+d.recentRounds.length);}catch(e){toast(e.message);}});
$("stats-button").addEventListener("click",()=>toast("Conteo detectado: "+$("vehicle-count").textContent));
$("result-close").addEventListener("click",()=>$("result-panel").classList.add("hidden"));$("sound-toggle").addEventListener("click",()=>toast("El sonido está desactivado"));
$("open-round-button").addEventListener("click",async()=>{try{const body={cameraId:$("camera-select").value,threshold:Number($("threshold-input").value),oddsUnder:Number($("under-input").value),oddsOver:Number($("over-input").value),bettingSeconds:Number($("bet-time-input").value),durationSeconds:Number($("duration-input").value)};await api("/api/admin/rounds",{method:"POST",headers:adminHeaders(),body:JSON.stringify(body)});$("admin-status").textContent="Nueva ronda abierta";toast("Ronda creada");adminPanel(false);await refresh();}catch(e){toast(e.message);}});
$("import-feeds-button").addEventListener("click",async()=>{try{const d=await api("/api/admin/feeds/import?limit=80",{method:"POST",headers:adminHeaders()});$("admin-status").textContent=d.added+" feeds nuevos · "+d.skipped+" duplicados";toast("Importados "+d.added+" feeds; quedan desactivados");const s=await api("/api/state");$("camera-select").innerHTML=(s.cameras||[]).map(c=>'<option value="'+c.id+'">'+esc(c.name)+(c.enabled?"":" · desactivada")+"</option>").join("");}catch(e){toast(e.message);}});
refresh();setInterval(refresh,1000);

$("enable-camera-button").addEventListener("click",async()=>{
  const cameraId=$("camera-select").value;
  if(!cameraId){toast("Selecciona una cámara");return;}
  try{
    await api("/api/admin/cameras/"+encodeURIComponent(cameraId)+"/enable",{method:"POST",headers:adminHeaders(),body:JSON.stringify({enabled:true})});
    $("admin-status").textContent="Feed habilitado; la línea por defecto se puede ajustar en configuración";
    toast("Feed habilitado");
    await refresh();
  }catch(e){toast(e.message);}
});

$("save-line-button").addEventListener("click",async()=>{
 const id=$("camera-select").value;
 const line={x1:Number($("line-x1").value),y1:Number($("line-y1").value),x2:Number($("line-x2").value),y2:Number($("line-y2").value)};
 try{await api("/api/admin/cameras/"+encodeURIComponent(id)+"/enable",{method:"POST",headers:adminHeaders(),body:JSON.stringify({line})});toast("Línea virtual guardada");await refresh();}
 catch(e){toast(e.message);}
});
$("enable-camera-button").addEventListener("click",async()=>{
 const id=$("camera-select").value;
 try{await api("/api/admin/cameras/"+encodeURIComponent(id)+"/enable",{method:"POST",headers:adminHeaders(),body:JSON.stringify({enabled:true})});toast("Feed habilitado");await refresh();}
 catch(e){toast(e.message);}
});
$("add-camera-button").addEventListener("click",async()=>{
 const payload={name:$("new-camera-name").value,url:$("new-camera-url").value,urlType:$("new-camera-type").value,enabled:false};
 try{
   const camera=await api("/api/admin/cameras",{method:"POST",headers:adminHeaders(),body:JSON.stringify(payload)});
   toast("Feed añadido (deshabilitado)");$("new-camera-name").value="";$("new-camera-url").value="";
   await refresh();$("camera-select").value=camera.id;updateLineInputs();
 }catch(e){toast(e.message);}
});
