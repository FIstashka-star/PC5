"use strict";

const byId = (id) => document.getElementById(id);
const canvas = byId("map");
const context = canvas.getContext("2d");
const timeline = byId("timeline");
const frames = [];
const terrain = new Map();
const mouseNumbers = new Map();
const roundTimes = new Map();
const colors = getComputedStyle(document.documentElement);
const readings = { frame: -1, roundStart: -1, mapIndex: -1, offset: 0 };
const camera = { zoom: 1, x: 0, y: 0 };
const facing = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };
const results = {
  wall: "стена", spawn: "граница спавна", trap: "ловушка",
  teleport: "телепорт", collision: "столкновение", invalid: "команда отклонена",
};
let follow = true;
let playing = null;
let selected = null;
let drag = null;
let queued = false;
let controlEnabled = false;
let choosing = false;
let guideMessage = "";
let publicScore = null;
let nextScoreRefresh = 0;
let requestedScoreKey = null;
const scoreTeam = byId("score-team");
const scoreMode = byId("score-mode");
try {
  scoreTeam.value = localStorage.getItem("dats-score-team") || "";
  const savedMode = localStorage.getItem("dats-score-mode");
  if (savedMode === "test" || savedMode === "final") scoreMode.value = savedMode;
} catch { /* The viewer also works when storage is disabled. */ }

const position = (item) => Array.isArray(item) ? item : item?.position;
const pointKey = (point) => point[0] + "," + point[1];
const color = (name) => colors.getPropertyValue(name).trim();

function rebuild(frameIndex) {
  const { roundStart } = frames[frameIndex];
  if (readings.roundStart !== roundStart || frameIndex < readings.mapIndex) {
    terrain.clear();
    mouseNumbers.clear();
    readings.roundStart = roundStart;
    readings.mapIndex = roundStart - 1;
  }
  for (let index = readings.mapIndex + 1; index <= frameIndex; index++) {
    const arena = frames[index].arena;
    for (const cell of arena.cells || []) terrain.set(pointKey(cell), { point: cell, wall: false });
    for (const wall of arena.walls || []) terrain.set(pointKey(wall), { point: wall, wall: true });
    for (const mouse of arena.mice || []) {
      if (!mouseNumbers.has(mouse.id)) mouseNumbers.set(mouse.id, mouseNumbers.size + 1);
    }
  }
  readings.mapIndex = frameIndex;
}

function getView(frame, width, height) {
  const arena = frame.arena;
  let points = [];
  if (byId("view").value === "squad") {
    points = [...(arena.mice || []), ...(frame.payload?.mice || []).flatMap((a) => a.path || [])]
      .map(position).filter(Boolean);
  }
  if (!points.length) points = Array.from(terrain.values(), ({point}) => point);
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const [x, y] of points) {
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x);
    maxY = Math.max(maxY, y);
  }
  if (!points.length) minX = minY = maxX = maxY = 0;
  const spanX = Math.max(13, maxX - minX + 9);
  const spanY = Math.max(13, maxY - minY + 9);
  const scale = Math.min(width / spanX, height / spanY, 34) * camera.zoom;
  return {
    scale,
    x: width / 2 - ((minX + maxX) / 2 + 0.5) * scale + camera.x,
    y: height / 2 - ((minY + maxY) / 2 + 0.5) * scale + camera.y,
  };
}

function draw() {
  const width = canvas.clientWidth, height = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
  const pixelWidth = Math.round(width * ratio), pixelHeight = Math.round(height * ratio);
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.fillStyle = color("--board");
  context.fillRect(0, 0, width, height);
  const frame = frames[readings.frame];
  if (!frame) {
    context.fillStyle = color("--muted");
    context.font = "14px Segoe UI, sans-serif";
    context.textAlign = "center";
    context.fillText("Ожидание ходов в записи", width / 2, height / 2);
    return;
  }
  const arena = frame.arena;
  const {scale, x: originX, y: originY} = getView(frame, width, height);
  const visible = new Set([...(arena.walls || []), ...(arena.cells || [])].map(pointKey));
  const coordinates = ([x, y]) => [originX + (x + 0.5) * scale, originY + (y + 0.5) * scale];
  const radius = Math.max(2, Math.min(7, scale * 0.33));

  for (const [key, {point: [x, y], wall}] of terrain) {
    const left = originX + x * scale, top = originY + y * scale;
    if (left > width || left + scale < 0 || top > height || top + scale < 0) continue;
    context.fillStyle = wall ? (visible.has(key) ? "#657487" : "#374455")
      : (visible.has(key) ? "#273950" : "#182435");
    const gap = scale > 5 ? 0.5 : 0;
    context.fillRect(left, top, scale - gap, scale - gap);
  }

  function mark(point, ink, shape, hollow = false) {
    if (!point) return;
    const [x, y] = coordinates(point);
    context.beginPath();
    if (shape === "diamond") {
      context.moveTo(x, y - radius);
      context.lineTo(x + radius, y);
      context.lineTo(x, y + radius);
      context.lineTo(x - radius, y);
      context.closePath();
    } else if (shape === "square") {
      context.rect(x - radius, y - radius, radius * 2, radius * 2);
    } else {
      context.arc(x, y, radius, 0, Math.PI * 2);
    }
    context.fillStyle = context.strokeStyle = ink;
    context.lineWidth = 1.5;
    if (hollow) context.stroke();
    else context.fill();
  }

  const center = Array.isArray(arena.size) ? arena.size.map((value) => Math.floor(value / 2)) : null;
  const exit = frame.knownExit || position(arena.exitPosition) || position(arena.exit);
  mark(exit || center, color("--team"), "square", !exit);
  for (const item of arena.coins || []) mark(position(item), color("--coin"), "diamond");
  for (const item of arena.cheese || []) mark(position(item), color("--cheese"), "square");
  for (const item of arena.bags || []) mark(position(item), color("--bag"), "square", true);
  for (const item of arena.traps || []) mark(position(item), "#fb986b", "circle", item.active === false);
  for (const [id, point] of Object.entries(frame.guides || {})) {
    if (!selected || selected === id) mark(point, color("--team"), "diamond", true);
  }

  const mice = new Map((arena.mice || []).map((mouse) => [mouse.id, mouse]));
  if (byId("routes").checked) {
    for (const action of frame.payload?.mice || []) {
      const mouse = mice.get(action.id);
      if (!mouse || !action.path?.length) continue;
      context.beginPath();
      context.moveTo(...coordinates(mouse.position));
      for (const step of action.path) context.lineTo(...coordinates(step));
      context.strokeStyle = action.target ? color("--enemy") : color("--team");
      context.globalAlpha = selected && selected !== mouse.id ? 0.32 : 0.86;
      context.lineWidth = selected === mouse.id ? 2.4 : 1.5;
      context.setLineDash([5, 4]);
      context.stroke();
      context.setLineDash([]);
      context.globalAlpha = 1;
    }
  }
  for (const enemy of arena.enemy || []) mark(position(enemy), color("--enemy"), "diamond");
  for (const mouse of mice.values()) {
    const [x, y] = coordinates(mouse.position);
    const [dx, dy] = facing[mouse.facing] || [0, 0];
    mark(mouse.position, color("--team"), "circle");
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + dx * (radius + 4), y + dy * (radius + 4));
    context.strokeStyle = color("--team");
    context.lineWidth = 2;
    context.stroke();
    if (mouse.id === selected) {
      context.beginPath();
      context.arc(x, y, radius + 5, 0, Math.PI * 2);
      context.stroke();
    }
    if (scale >= 8) {
      context.font = "600 12px Segoe UI, sans-serif";
      context.textAlign = "center";
      context.lineWidth = 3;
      context.strokeStyle = color("--board");
      context.strokeText(mouseNumbers.get(mouse.id), x, y - radius - 5);
      context.fillStyle = color("--ink");
      context.fillText(mouseNumbers.get(mouse.id), x, y - radius - 5);
    }
  }
}

function scheduleDraw() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => { queued = false; draw(); });
}

function element(tag, value, className = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = value;
  return node;
}

function display(index) {
  readings.frame = frames.length ? Math.max(0, Math.min(index, frames.length - 1)) : -1;
  const frame = frames[readings.frame];
  timeline.max = Math.max(0, frames.length - 1);
  timeline.value = Math.max(0, readings.frame);
  timeline.disabled = frames.length < 2;
  byId("prev").disabled = readings.frame <= 0;
  byId("next").disabled = readings.frame >= frames.length - 1;
  byId("play").disabled = frames.length < 2;
  byId("latest").setAttribute("aria-pressed", String(follow));
  displayScore(frame);
  if (!frame) {
    for (const id of ["mice", "events", "source", "outcome"]) byId(id).replaceChildren();
    byId("turn").textContent = "Ход —";
    byId("alive").textContent = byId("coins").textContent = "—";
    updateGuide();
    scheduleDraw();
    return;
  }
  rebuild(readings.frame);
  const {arena} = frame;
  const mice = arena.mice || [];
  if (selected !== null && !mice.some((mouse) => mouse.id === selected)) {
    selected = null;
    choosing = false;
  }
  byId("source").textContent = "Раунд " + arena.roundId;
  byId("turn").textContent = "Ход " + arena.turnNo;
  byId("alive").textContent = mice.length;
  byId("coins").textContent = mice.reduce((sum, mouse) => sum + (mouse.pocket?.coins || 0), 0);
  byId("outcome").textContent = [frame.outcome, frame.planMs == null ? "" : frame.planMs + " мс"].filter(Boolean).join(" · ");

  const mouseList = byId("mice");
  mouseList.replaceChildren();
  for (const mouse of mice) {
    const row = element("li", "", "mouse");
    const button = element("button", mouseNumbers.get(mouse.id));
    button.type = "button";
    button.setAttribute("aria-label", "Выделить мышь " + mouseNumbers.get(mouse.id));
    button.setAttribute("aria-pressed", String(mouse.id === selected));
    button.addEventListener("click", () => {
      selected = selected === mouse.id ? null : mouse.id;
      choosing = false;
      guideMessage = "";
      for (const sibling of mouseList.querySelectorAll("button")) {
        sibling.setAttribute("aria-pressed", String(button === sibling && selected !== null));
      }
      updateGuide();
      scheduleDraw();
    });
    const detail = element("div", "");
    detail.append(
      element("strong", mouse.hp + " HP"),
      element("span", (mouse.pocket?.coins || 0) + " мон. · " + (mouse.pocket?.cheese || 0) + " сыр", "details"),
    );
    row.append(button, detail, element("span", mouse.position.join(", "), "hint"));
    mouseList.append(row);
  }
  if (!mice.length) mouseList.append(element("li", "Отряд вне карты", "empty"));

  const eventList = byId("events");
  eventList.replaceChildren();
  const previous = frames[readings.frame - 1];
  if (previous?.roundStart === frame.roundStart && previous.arena.turnNo + 1 === arena.turnNo) {
    const hpBefore = new Map((previous.arena.mice || []).map((mouse) => [mouse.id, mouse.hp]));
    for (const mouse of mice) {
      if (!hpBefore.has(mouse.id)) continue;
      const change = mouse.hp - hpBefore.get(mouse.id);
      if (change) {
        const sign = change > 0 ? "+" : "−";
        const label = mouseNumbers.get(mouse.id);
        eventList.append(element("li", "Мышь " + label + " · " + sign + Math.abs(change) + " HP"));
      }
    }
  }
  for (const mouse of frame.evacuated || []) {
    const label = mouseNumbers.get(mouse.mouseId) || "—";
    eventList.append(element("li", "Мышь " + label + " · эвакуация · " + mouse.coins + " мон."));
  }
  if (frame.payload?.recall) eventList.append(element("li", "Запрошен отзыв отряда"));
  for (const move of arena.moves || []) {
    if (!move.reason && move.alive !== false) continue;
    const label = mouseNumbers.get(move.mouseId) || "—";
    const steps = Number.isInteger(move.requested) ? " · " + move.steps + "/" + move.requested + " шагов" : "";
    const reason = results[move.reason] || move.reason || "мышь покинула карту";
    eventList.append(element("li", "Мышь " + label + " · " + reason + steps));
  }
  if (!eventList.children.length) eventList.append(element("li", "Событий движения нет", "empty"));
  updateGuide();
  scheduleDraw();
}

function scoreKey(frame) {
  return frame?.roundStart + "|" + scoreMode.value + "|" + scoreTeam.value.trim().toLowerCase();
}

function displayScore(frame) {
  const result = publicScore?.key === scoreKey(frame) ? publicScore.data : null;
  const official = Number.isInteger(result?.points);
  const arenaScore = Number.isInteger(frame?.arena.score);
  byId("round-points").textContent = arenaScore ? frame.arena.score
    : official ? result.points : frame?.bank?.points ?? "—";
  byId("score-source").textContent = arenaScore ? "Счёт арены"
    : official ? "Игровые очки · таблица" : frame ? "Очки за эвакуации в записи" : "Ожидание записи";
  byId("score-delivered").textContent = "Доставлено монет · " + (result?.coins ?? frame?.bank?.coins ?? "—");
  if (official) {
    byId("score-status").textContent = result.team + " · " + result.round;
  }
}

async function refreshScore(force = false) {
  const frame = frames[readings.frame];
  const team = scoreTeam.value.trim();
  const key = scoreKey(frame);
  if (!frame || !team || (!force && key === requestedScoreKey && Date.now() < nextScoreRefresh)) return;
  const times = roundTimes.get(frame.roundStart);
  if (!times) {
    if (force) byId("score-status").textContent = "Для сверки раунда нужна запись с отметкой времени.";
    return;
  }
  requestedScoreKey = key;
  nextScoreRefresh = Date.now() + 60_000;
  if (force || publicScore?.key !== key) byId("score-status").textContent = "Загружаем таблицу…";
  const query = new URLSearchParams({
    team, mode: scoreMode.value, when: String((times.first + times.last) / 2),
  });
  try {
    const response = await fetch("/scoreboard?" + query, {cache: "no-store"});
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (key !== scoreKey(frames[readings.frame])) return;
    publicScore = {key, data: result};
    byId("score-status").textContent = !result ? "Раунд пока отсутствует в таблице."
      : Number.isInteger(result.points) ? "" : "Проверь название команды для " + result.round + ".";
  } catch {
    if (key !== scoreKey(frames[readings.frame])) return;
    byId("score-status").textContent = "Таблица сейчас недоступна.";
    return;
  }
  displayScore(frames[readings.frame]);
}

byId("score-form").addEventListener("submit", (event) => {
  event.preventDefault();
  try {
    localStorage.setItem("dats-score-team", scoreTeam.value.trim());
    localStorage.setItem("dats-score-mode", scoreMode.value);
  } catch { /* Storage is optional. */ }
  publicScore = null;
  displayScore(frames[readings.frame]);
  void refreshScore(true);
});

function canGuide(frame) {
  return controlEnabled && follow && frame?.control &&
    Date.now() / 1000 - frame.recordedAt < 12 &&
    frame.arena.mice?.some((mouse) => mouse.id === selected);
}

function updateGuide() {
  const frame = frames[readings.frame];
  const ready = canGuide(frame);
  byId("guide-panel").hidden = !controlEnabled;
  if (!ready) choosing = false;
  canvas.classList.toggle("choosing", choosing);
  byId("guide-pick").setAttribute("aria-pressed", String(choosing));
  byId("guide-pick").disabled = byId("guide-clear").disabled = !ready;
  byId("guide-center").disabled = !ready || !Array.isArray(frame?.arena.size);
  const point = frame?.guides?.[selected];
  let message = "Выбери мышь в списке на последнем ходу.";
  if (controlEnabled && follow && frame && (!frame.control || Date.now() / 1000 - frame.recordedAt >= 12)) {
    message = "Ожидаем свежую запись от бота с параметром --control.";
  } else if (ready && choosing) {
    message = "Кликни по клетке на карте.";
  } else if (ready) {
    message = guideMessage || (point ? "Цель " + point.join(", ") : "Мышь движется автоматически.");
  }
  if (byId("guide-status").textContent !== message) byId("guide-status").textContent = message;
}

async function sendGuide(point) {
  const frame = frames[readings.frame];
  if (!canGuide(frame)) return;
  choosing = false;
  guideMessage = "";
  updateGuide();
  try {
    const response = await fetch("/guide", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        roundId: frame.arena.roundId, turnNo: frame.arena.turnNo,
        mouseId: selected, position: point,
      }),
    });
    if (!response.ok) throw new Error();
    guideMessage = point ? "Цель передана · " + point.join(", ") : "Включено автоматическое движение.";
  } catch {
    guideMessage = "Цель не передана. Проверь подключение к просмотру.";
  }
  updateGuide();
}

byId("guide-pick").addEventListener("click", () => {
  if (!canGuide(frames[readings.frame])) return;
  choosing = !choosing;
  updateGuide();
});
byId("guide-center").addEventListener("click", () => {
  const frame = frames[readings.frame];
  if (frame?.arena.size) sendGuide(frame.knownExit || frame.arena.size.map((value) => Math.floor(value / 2)));
});
byId("guide-clear").addEventListener("click", () => sendGuide(null));

function stopPlayback() {
  if (playing !== null) clearInterval(playing);
  playing = null;
  byId("play").textContent = "Воспроизвести";
}

function seek(index) {
  stopPlayback();
  follow = false;
  display(index);
}

timeline.addEventListener("input", () => seek(Number(timeline.value)));
byId("prev").addEventListener("click", () => seek(readings.frame - 1));
byId("next").addEventListener("click", () => seek(readings.frame + 1));
byId("latest").addEventListener("click", () => {
  stopPlayback();
  follow = true;
  display(frames.length - 1);
});
byId("play").addEventListener("click", () => {
  if (playing !== null) return stopPlayback();
  follow = false;
  display(readings.frame >= frames.length - 1 ? 0 : readings.frame);
  byId("play").textContent = "Пауза";
  playing = setInterval(() => {
    if (readings.frame >= frames.length - 1) return stopPlayback();
    display(readings.frame + 1);
  }, 420);
});

function zoom(factor) {
  camera.zoom = Math.max(0.35, Math.min(9, camera.zoom * factor));
  scheduleDraw();
}

function fit() {
  Object.assign(camera, {zoom: 1, x: 0, y: 0});
  scheduleDraw();
}

byId("zoom-in").addEventListener("click", () => zoom(1.3));
byId("zoom-out").addEventListener("click", () => zoom(1 / 1.3));
byId("fit").addEventListener("click", fit);
byId("view").addEventListener("change", fit);
byId("routes").addEventListener("change", scheduleDraw);
canvas.addEventListener("wheel", (event) => {
  event.preventDefault();
  zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
}, {passive: false});
canvas.addEventListener("pointerdown", (event) => {
  if (event.button !== 0 || choosing) return;
  drag = {x: event.clientX - camera.x, y: event.clientY - camera.y};
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!drag) return;
  camera.x = event.clientX - drag.x;
  camera.y = event.clientY - drag.y;
  scheduleDraw();
});
canvas.addEventListener("lostpointercapture", () => { drag = null; });
canvas.addEventListener("click", (event) => {
  const frame = frames[readings.frame];
  if (!choosing || !canGuide(frame)) return;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const { scale, x, y } = getView(frame, width, height);
  const bounds = canvas.getBoundingClientRect();
  const point = [
    Math.floor((event.clientX - bounds.left - x) / scale),
    Math.floor((event.clientY - bounds.top - y) / scale),
  ];
  if (point.some((axis, index) => axis < 0 || (frame.arena.size && axis >= frame.arena.size[index]))
      || terrain.get(pointKey(point))?.wall) {
    choosing = false;
    guideMessage = "Выбери клетку прохода в границах карты.";
    updateGuide();
    return;
  }
  sendGuide(point);
});
new ResizeObserver(scheduleDraw).observe(canvas);

async function poll() {
  try {
    const response = await fetch("/frames?from=" + readings.offset, {cache: "no-store"});
    if (!response.ok) throw new Error("Запись недоступна");
    controlEnabled = response.headers.get("X-Waypoint-Control") === "1";
    let updated = false;
    if (response.headers.get("X-Log-Reset") === "1") {
      frames.length = 0;
      roundTimes.clear();
      publicScore = null;
      nextScoreRefresh = 0;
      requestedScoreKey = null;
      readings.roundStart = -1;
      readings.mapIndex = -1;
      updated = true;
    }
    for (const line of (await response.text()).split("\n")) {
      if (!line.trim()) continue;
      let frame;
      try { frame = JSON.parse(line); } catch { continue; }
      if (!Number.isInteger(frame?.arena?.turnNo)) continue;
      const previous = frames.at(-1);
      frame.roundStart =
        previous && previous.arena.roundId === frame.arena.roundId &&
        previous.arena.turnNo <= frame.arena.turnNo ? previous.roundStart : frames.length;
      const sameRound = previous?.roundStart === frame.roundStart;
      const base = sameRound ? previous.bank : {points: 0, coins: 0};
      const exits = sameRound && previous.arena.turnNo === frame.arena.turnNo ? [] : frame.evacuated || [];
      frame.bank = {
        points: base.points + exits.reduce((total, mouse) => total + 1 + 15 * (mouse.coins || 0), 0),
        coins: base.coins + exits.reduce((total, mouse) => total + (mouse.coins || 0), 0),
      };
      if (Number.isFinite(frame.recordedAt)) {
        const times = roundTimes.get(frame.roundStart);
        if (times) times.last = frame.recordedAt;
        else roundTimes.set(frame.roundStart, {first: frame.recordedAt, last: frame.recordedAt});
      }
      frames.push(frame);
      updated = true;
    }
    readings.offset = Number(response.headers.get("X-Log-Offset"));
    if (updated) display(follow ? frames.length - 1 : Math.max(0, readings.frame));
    else updateGuide();
    void refreshScore();
    const status = frames.length ? "Ходов в записи · " + frames.length : "Ожидание ходов в записи…";
    if (byId("status").textContent !== status) byId("status").textContent = status;
  } catch {
    byId("status").textContent = "Связь с просмотром потеряна. Повторяем подключение…";
  } finally {
    setTimeout(poll, 900);
  }
}

display(-1);
poll();
