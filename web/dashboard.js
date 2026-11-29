const get = id => document.getElementById(id);
const labels = ["Home", "Draw", "Away"];
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short", timeZone: "Europe/London"});
let teams = [], trace = [], loaded = false;

function append(parent, tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function chart(canvas, points, format, axis) {
  const width = canvas.clientWidth, height = Number(canvas.dataset.height ||= canvas.getAttribute("height"));
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.style.height = height + "px";
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  if (!points.length || width < 120) return;
  const left = 54, right = width - 19, top = 14, bottom = height - 34;
  const values = points.map(point => point[1]);
  const low = Math.min(...values), high = Math.max(...values);
  const padding = Math.max((high - low) * .12, Math.abs(high) * .001, .001);
  const minX = points[0][0], maxX = points.at(-1)[0];
  const x = step => maxX === minX ? (left + right) / 2 : left + (step - minX) / (maxX - minX) * (right - left);
  const y = value => bottom - (value - low + padding) / (high - low + 2 * padding) * (bottom - top);
  ctx.font = "12px monospace";
  ctx.fillStyle = "#a3b3cc";
  ctx.strokeStyle = "#29384f";
  for (let i = 0; i <= 4; i++) {
    const value = low - padding + i * (high - low + 2 * padding) / 4;
    ctx.beginPath();
    ctx.moveTo(left, y(value));
    ctx.lineTo(right, y(value));
    ctx.stroke();
    ctx.fillText(format(value), 0, y(value) + 4);
  }
  ctx.fillText(String(minX), left, bottom + 14);
  if (maxX !== minX) ctx.fillText(String(maxX), right - 13, bottom + 14);
  ctx.textAlign = "center";
  ctx.fillText(axis, (left + right) / 2, height - 3);
  ctx.strokeStyle = "#59f1ce";
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach(([step, value], i) => {
    if (i === 0) ctx.moveTo(x(step), y(value));
    else ctx.lineTo(x(step), y(value));
  });
  ctx.stroke();
  ctx.fillStyle = "#59f1ce";
  for (const [step, value] of points) {
    ctx.beginPath();
    ctx.arc(x(step), y(value), 2.5, 0, 2 * Math.PI);
    ctx.fill();
  }
}

function renderTeam() {
  const team = teams[get("teams").value];
  const recent = get("recent");
  recent.replaceChildren();
  get("elo").textContent = team ? team.elo + " Elo" : "";
  const matches = team?.matches ?? [];
  chart(get("elo-chart"), matches.map((match, index) => [index + 1, match.elo]), Math.round, "Match");
  if (team && !matches.length) append(recent, "li", "No results in the loaded history.");
  for (const match of matches.slice(-5).reverse()) {
    const result = match.margin > 0 ? "Win" : match.margin < 0 ? "Loss" : "Draw";
    append(recent, "li", match.date + " · " + result + " vs " + title(match.opponent));
  }
}

function title(name) {
  return name.replace(/(^|\s)\p{L}/gu, c => c.toUpperCase()).replace(/\bAfc\b/g, "AFC");
}

function renderFixtures(rows, predicted = false) {
  const container = get("fixtures");
  container.replaceChildren();
  if (!rows.length) append(container, "p", "No upcoming fixtures loaded.", "muted");
  for (const row of rows) {
    const card = append(container, "article", undefined, "fixture");
    append(card, "time", dateFormat.format(new Date(row.kickoff)) + " UK");
    append(card, "h3", row.home + " vs " + row.away);
    if (!predicted) continue;
    if (row.probabilities) {
      const probabilities = append(card, "div", undefined, "probabilities");
      row.probabilities.forEach((p, index) => {
        const cell = append(probabilities, "div", labels[index], "probability");
        append(cell, "strong", (100 * p).toFixed(1) + "%");
      });
    } else {
      append(card, "p", "A team is missing from the loaded results.", "muted");
    }
    if (!row.odds.length) {
      append(card, "p", "Bookmaker prices unavailable.", "muted");
      continue;
    }
    const details = append(card, "details");
    append(details, "summary", "Bookmaker odds (" + row.odds.length + ")");
    const table = append(details, "table");
    const headings = append(append(table, "thead"), "tr");
    for (const label of ["Bookmaker", ...labels]) {
      append(headings, "th", label).scope = "col";
    }
    const body = append(table, "tbody");
    for (const book of row.odds) {
      const line = append(body, "tr");
      append(line, "td", book.name);
      for (const price of book.prices) append(line, "td", price.toFixed(2));
    }
  }
}

function drawLoss() {
  chart(get("loss-chart"), trace, number => number.toFixed(3), "Solver iterations");
}

function onEvent(event) {
  if (event.event === "error") throw new Error(event.message);
  if (event.event === "data") {
    loaded = event.matches >= 20;
    teams = event.teams;
    get("teams").replaceChildren();
    for (const [index, team] of teams.entries()) {
      append(get("teams"), "option", title(team.name)).value = index;
    }
    get("teams").disabled = !teams.length;
    renderTeam();
    trace = [];
    drawLoss();
    get("model-status").textContent = "Generate predictions to watch the training checkpoints.";
    renderFixtures(event.fixtures_list.map(([kickoff, home, away]) => ({kickoff, home, away})));
    get("status").textContent = [event.matches + " results · " + event.fixtures + " fixtures", ...event.warnings].join(" | ");
  }
  if (event.event === "progress") {
    trace.push([event.step, event.loss]);
    drawLoss();
    get("model-status").textContent = "Iteration " + event.step + " · log loss " + event.loss.toFixed(3);
  }
  if (event.event === "predictions") {
    get("model-status").textContent = event.summary;
    renderFixtures(event.rows, true);
  }
}

async function run(path) {
  const predict = path === "/predict";
  if (predict) {
    trace = [];
    drawLoss();
    get("model-status").textContent = "Training…";
  }
  const status = get("status"), previous = status.textContent;
  if (!predict) status.textContent = "Loading results and fixtures…";
  get("demo").disabled = get("live").disabled = get("predict").disabled = true;
  try {
    const response = await fetch(path, {method: "POST"});
    if (!response.ok || !response.body) throw new Error("The local server could not start the request.");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    let complete = false;
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      const lines = (pending + value).split("\n");
      pending = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        onEvent(event);
        complete ||= event.event === (predict ? "predictions" : "data");
      }
    }
    if (!complete) throw new Error("The connection ended before the request completed.");
  } catch (error) {
    if (predict) get("model-status").textContent = error.message;
    else status.textContent = error.message + " | " + previous;
  } finally {
    get("demo").disabled = get("live").disabled = false;
    get("predict").disabled = !loaded;
  }
}

get("teams").addEventListener("change", renderTeam);
get("live").addEventListener("click", () => run("/data/live"));
get("demo").addEventListener("click", () => run("/data/demo"));
get("predict").addEventListener("click", () => run("/predict"));
window.addEventListener("resize", () => { drawLoss(); renderTeam(); });
