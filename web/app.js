const $ = (id) => document.getElementById(id);
const state = {
  playerId: "demo-player", round: null, player: null, camera: null,
  stake: 200, side: "over", lastRoundId: null, selectedCameraId: null,
  busy: false, toastTimer: null, resultTimer: null, cameras: []
};

const money = (minor, currency = "EUR") => new Intl.NumberFormat("es-ES", {
  style: "currency", currency, maximumFractionDigits: 2
}).format((minor || 0) / 100);
const odds = (value) => Number(value || 0).toFixed(2) + "x";
const betId = () => crypto.randomUUID();

function toast(message) {
  const element = $("toast");
  element.textContent = message;
  element.classList.add("show");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => element.classList.remove("show"), 2600);
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: Object.assign({ "Content-Type": "application/json" }, options.headers || {})
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || ("HTTP " + response.status));
  return data;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

function adminHeaders() {
  const token = $("admin-token-input").value.trim();
  return token ? { "X-Admin-Token": token } : {};
}

function countdown(round) {
  if (!round) return "—";
  const target = round.state === "betting_open" ? round.betting_closes_at : round.ends_at;
  if (!target) return "—";
  return Math.max(0, Math.ceil((new Date(target).getTime() - Date.now()) / 1000)) + "s";
}

function updateTrackingLine(camera) {
  if (!camera || !camera.line) return;
  const line = camera.line;
  const segment = $("tracking-line-segment");
  segment.setAttribute("x1", line.x1 * 1000);
  segment.setAttribute("y1", line.y1 * 560);
  segment.setAttribute("x2", line.x2 * 1000);
  segment.setAttribute("y2", line.y2 * 560);
}

function updateLineInputs() {
  const camera = state.cameras.find((item) => item.id === $("camera-select").value);
  if (!camera || !camera.line) return;
  ["x1", "y1", "x2", "y2"].forEach((key) => {
    $("line-" + key).value = camera.line[key];
  });
}

function populateCameraSelect() {
  const select = $("camera-select");
  const previous = select.value;
  select.innerHTML = state.cameras.map((camera) => {
    return '<option value="' + camera.id + '">' + escapeHtml(camera.name) +
      (camera.enabled ? "" : " · desactivada") + "</option>";
  }).join("");
  if (state.cameras.some((camera) => camera.id === previous)) select.value = previous;
  else if (state.cameras.length) select.value = state.cameras[0].id;

  if (state.selectedCameraId !== select.value) {
    state.selectedCameraId = select.value;
    updateLineInputs();
  }
}

function renderBets(round) {
  const bets = round && round.bets ? round.bets : [];
  const total = round && round.totalStake !== undefined
    ? round.totalStake : bets.reduce((sum, item) => sum + Number(item.stake || 0), 0);
  $("bet-count").textContent = round && round.betCount !== undefined ? round.betCount : bets.length;
  $("players-count").textContent = new Set(bets.map((item) => item.player_id)).size;
  $("pool-value").textContent = money(total, state.player.currency);
  $("pool-bar").style.width = Math.min(100, bets.length / 18 * 100) + "%";

  $("bets-list").innerHTML = bets.slice().reverse().map((item) => {
    return '<div class="bet-row"><div class="bet-user"><span class="avatar">' +
      escapeHtml((item.label || "P").slice(0, 1).toUpperCase()) +
      '</span><div><b>' + escapeHtml(item.label || "Jugador") +
      '</b><small>' + item.side.toUpperCase() + " · " + money(item.stake, state.player.currency) +
      '</small></div></div><div class="bet-amount">' + odds(item.odds) +
      '<small>' + money(Number(item.payout || item.stake * item.odds), state.player.currency) +
      "</small></div></div>";
  }).join("") || '<div class="empty-bets">Sé el primero en apostar</div>';
}

function showResult(round) {
  if (!round) return;
  $("result-title").textContent = round.state === "void"
    ? "Ronda anulada" : String(round.result).toUpperCase() + " · " + round.count + " vehículos";
  $("result-detail").textContent = round.state === "void"
    ? "Reembolso automático. " + (round.void_reason || "")
    : "Línea " + round.threshold + ". " +
      (round.result === "over" ? "El conteo superó la línea." : "El conteo quedó por debajo de la línea.");
  $("result-bets").innerHTML = (round.bets || []).map((item) => {
    return "<p>" + escapeHtml(item.label || "Jugador") + " · " + item.state.toUpperCase() +
      " · " + money(item.payout, state.player.currency) + "</p>";
  }).join("");
  $("result-panel").classList.remove("hidden");
  clearTimeout(state.resultTimer);
  state.resultTimer = setTimeout(() => $("result-panel").classList.add("hidden"), 6500);
}

function render(data) {
  state.round = data.round;
  state.player = data.player;
  state.camera = data.camera;
  state.cameras = data.cameras || [];
  const round = state.round;
  const camera = state.camera;

  $("camera-name").textContent = (camera && camera.name ? camera.name : "NO CAMERA SELECTED").toUpperCase();
  updateTrackingLine(camera);
  $("round-short").textContent = round ? round.id.slice(0, 8).toUpperCase() : "—";
  const labels = { betting_open: "APUESTAS ABIERTAS", live: "EN DIRECTO", settled: "FINALIZADA", void: "ANULADA" };
  $("round-state").textContent = round ? (labels[round.state] || round.state.toUpperCase()) : "SIN RONDA";
  $("round-state").style.color = round && round.state === "live" ? "#ff8c72" : "#65ee8c";

  const count = round && round.state === "betting_open" ? 0 :
    (data.detector && data.detector.count !== undefined ? data.detector.count : (round ? round.count : 0));
  $("vehicle-count").textContent = count;
  $("threshold-value").textContent = round ? round.threshold : "—";
  $("round-duration").textContent = (round ? round.duration_seconds : 0) + " s";
  $("countdown").textContent = countdown(round);
  $("counter-caption").textContent = round && round.state === "betting_open"
    ? "CIERRE DE APUESTAS" : "VEHÍCULOS DETECTADOS";

  const remaining = parseInt(countdown(round), 10);
  const progress = round && round.state === "live"
    ? Math.max(0, Math.min(100, 100 - remaining / (round.duration_seconds || 30) * 100)) : 0;
  $("counter-progress").style.width = progress + "%";

  $("under-odds").textContent = odds(round ? round.odds_under : 2.25);
  $("over-odds").textContent = odds(round ? round.odds_over : 3.6);
  $("under-button").querySelector("small").textContent = "MENOS DE " + (round ? round.threshold : "—");
  $("over-button").querySelector("small").textContent = "MÁS DE " + (round ? round.threshold : "—");
  $("balance-value").textContent = money(data.player.balance, data.player.currency);
  $("stake-display").textContent = money(state.stake, data.player.currency);

  const ownStake = (round && round.bets ? round.bets : [])
    .filter((item) => item.player_id === state.playerId)
    .reduce((sum, item) => sum + Number(item.stake), 0);
  $("total-bet").textContent = money(ownStake, data.player.currency);
  const selectedOdds = state.side === "under"
    ? (round ? round.odds_under : 2.25) : (round ? round.odds_over : 3.6);
  $("potential-win").textContent = money(state.stake * selectedOdds, data.player.currency);
  $("under-button").disabled = !round || round.state !== "betting_open" || state.busy;
  $("over-button").disabled = !round || round.state !== "betting_open" || state.busy;

  renderBets(round);
  populateCameraSelect();

  if (data.lastResult && state.lastRoundId !== data.lastResult.id) {
    state.lastRoundId = data.lastResult.id;
    showResult(data.lastResult);
  }
  if (round && (round.state === "settled" || round.state === "void") && state.lastRoundId !== round.id) {
    state.lastRoundId = round.id;
    showResult(round);
  }
}

async function refresh() {
  try {
    const data = await api("/api/state?playerId=" + encodeURIComponent(state.playerId));
    render(data);
  } catch (error) {
    toast("Conexión: " + error.message);
  }
}

async function placeBet(side) {
  if (!state.round || state.busy) return;
  state.side = side;
  state.busy = true;
  $("under-button").disabled = true;
  $("over-button").disabled = true;
  try {
    await api("/api/bets", {
      method: "POST",
      body: JSON.stringify({
        roundId: state.round.id,
        playerId: state.playerId,
        side: side,
        stake: state.stake,
        betId: betId()
      })
    });
    toast("Apuesta " + side.toUpperCase() + " aceptada");
  } catch (error) {
    toast(error.message);
  } finally {
    state.busy = false;
    await refresh();
  }
}

function toggleAdmin(open) {
  $("admin-panel").classList.toggle("hidden", !open);
}

$("under-button").addEventListener("click", () => placeBet("under"));
$("over-button").addEventListener("click", () => placeBet("over"));
$("stake-minus").addEventListener("click", () => {
  state.stake = Math.max(100, state.stake - 100);
  $("stake-display").textContent = money(state.stake, state.player.currency);
});
$("stake-plus").addEventListener("click", () => {
  state.stake = Math.min(100000, state.stake + 100);
  $("stake-display").textContent = money(state.stake, state.player.currency);
});
$("admin-toggle").addEventListener("click", () => toggleAdmin(true));
$("admin-close").addEventListener("click", () => toggleAdmin(false));
$("camera-select").addEventListener("change", () => {
  state.selectedCameraId = $("camera-select").value;
  updateLineInputs();
});
$("results-button").addEventListener("click", () => {
  if (state.round) showResult(state.round);
  else toast("No hay una ronda activa");
});
$("history-button").addEventListener("click", async () => {
  try {
    const data = await api("/api/state");
    toast("Últimas rondas: " + data.recentRounds.length);
  } catch (error) {
    toast(error.message);
  }
});
$("stats-button").addEventListener("click", () => toast("Conteo detectado: " + $("vehicle-count").textContent));
$("result-close").addEventListener("click", () => $("result-panel").classList.add("hidden"));
$("sound-toggle").addEventListener("click", () => toast("El sonido está desactivado"));

$("open-round-button").addEventListener("click", async () => {
  try {
    const body = {
      cameraId: $("camera-select").value,
      threshold: Number($("threshold-input").value),
      oddsUnder: Number($("under-input").value),
      oddsOver: Number($("over-input").value),
      bettingSeconds: Number($("bet-time-input").value),
      durationSeconds: Number($("duration-input").value)
    };
    await api("/api/admin/rounds", { method: "POST", headers: adminHeaders(), body: JSON.stringify(body) });
    $("admin-status").textContent = "Nueva ronda abierta";
    toast("Ronda creada");
    toggleAdmin(false);
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});

$("import-feeds-button").addEventListener("click", async () => {
  try {
    const data = await api("/api/admin/feeds/import?limit=80", { method: "POST", headers: adminHeaders() });
    $("admin-status").textContent = data.added + " feeds nuevos · " + data.skipped + " duplicados";
    toast("Importados " + data.added + " feeds; quedan desactivados");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});

$("enable-camera-button").addEventListener("click", async () => {
  const cameraId = $("camera-select").value;
  if (!cameraId) return toast("Selecciona una cámara");
  try {
    await api("/api/admin/cameras/" + encodeURIComponent(cameraId) + "/enable", {
      method: "POST", headers: adminHeaders(), body: JSON.stringify({ enabled: true })
    });
    $("admin-status").textContent = "Feed habilitado";
    toast("Feed habilitado");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});

$("save-line-button").addEventListener("click", async () => {
  const cameraId = $("camera-select").value;
  const line = {
    x1: Number($("line-x1").value), y1: Number($("line-y1").value),
    x2: Number($("line-x2").value), y2: Number($("line-y2").value)
  };
  try {
    await api("/api/admin/cameras/" + encodeURIComponent(cameraId) + "/enable", {
      method: "POST", headers: adminHeaders(), body: JSON.stringify({ line: line })
    });
    $("admin-status").textContent = "Línea virtual guardada";
    toast("Línea virtual guardada");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});

$("add-camera-button").addEventListener("click", async () => {
  const body = {
    name: $("new-camera-name").value.trim(),
    url: $("new-camera-url").value.trim(),
    urlType: $("new-camera-type").value,
    enabled: false
  };
  try {
    const camera = await api("/api/admin/cameras", {
      method: "POST", headers: adminHeaders(), body: JSON.stringify(body)
    });
    $("new-camera-name").value = "";
    $("new-camera-url").value = "";
    await refresh();
    $("camera-select").value = camera.id;
    state.selectedCameraId = camera.id;
    updateLineInputs();
    toast("Feed añadido (deshabilitado hasta que lo habilites)");
  } catch (error) {
    toast(error.message);
  }
});

refresh();
setInterval(refresh, 1000);
