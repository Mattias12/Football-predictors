const get = id => document.getElementById(id);
const labels = ["Home", "Draw", "Away"];
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short", timeZone: "Europe/London"});
let teams = [], trace = [], loaded = false;
let busy = false;
let settings = {football_token: "", odds_key: "", seasons: 5, regions: "uk"};
let activeView = "overview";
let goalForecast = [];
let resizeDiagnostics;

function showView(view) {
  activeView = view;
  for (const button of document.querySelectorAll("[data-view]")) {
    const selected = button.dataset.view === view;
    if (selected) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
    get(button.dataset.view).hidden = !selected;
  }
  if (view === "team-view") drawTeamCharts();
  if (view === "model-view") drawLoss();
}

function append(parent, tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function chart(canvas, points, format, axis, comparison = []) {
  const width = canvas.clientWidth, height = Number(canvas.dataset.height ||= canvas.getAttribute("height"));
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.style.height = height + "px";
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  if (!points.length || width < 120) return;
  const left = 54, right = width - 19, top = 14, bottom = height - 34;
  const values = [...points, ...comparison].map(point => point[1]);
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
  for (const [series, color] of [[points, "#59f1ce"], [comparison, "#bca5ff"]]) {
    if (!series.length) continue;
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    series.forEach(([step, value], index) => {
      if (index === 0) ctx.moveTo(x(step), y(value));
      else ctx.lineTo(x(step), y(value));
    });
    ctx.stroke();
    for (const [step, value] of series) {
      ctx.beginPath();
      ctx.arc(x(step), y(value), 2.5, 0, 2 * Math.PI);
      ctx.fill();
    }
  }
}

function table(parent, headers, rows) {
  const result = append(parent, "table");
  const headings = append(append(result, "thead"), "tr");
  for (const header of headers) append(headings, "th", header).scope = "col";
  const body = append(result, "tbody");
  for (const row of rows) {
    const tr = append(body, "tr");
    for (const value of row) append(tr, "td", value ?? "—");
  }
}

function keyValues(parent, values) {
  const list = append(parent, "dl");
  for (const [key, value] of values) {
    if (value === undefined || value === null || value === "") continue;
    append(list, "dt", key);
    append(list, "dd", value);
  }
}

function drawTeamCharts() {
  if (activeView !== "team-view") return;
  const matches = teams[get("teams").value]?.matches ?? [];
  chart(get("elo-chart"), matches.map((match, index) => [index + 1, match.elo]), Math.round, "Match");
  const scored = [], conceded = [];
  for (const [index, match] of matches.entries()) {
    if (Number.isFinite(match.goals_for) && Number.isFinite(match.goals_against)) {
      scored.push([index + 1, match.goals_for]);
      conceded.push([index + 1, match.goals_against]);
    }
  }
  chart(get("goal-trend"), scored, number => number.toFixed(1), "Match · teal scored / purple conceded", conceded);
  if (goalForecast.length) {
    chart(get("forecast-chart"), goalForecast.map((row, index) => [index + 1, row.goals_for]),
      number => number.toFixed(1), "Matches ahead · teal scored / purple conceded",
      goalForecast.map((row, index) => [index + 1, row.goals_against]));
  }
}

function renderTeam() {
  const team = teams[get("teams").value];
  const recent = get("recent");
  recent.replaceChildren();
  get("elo").textContent = team ? team.elo + " Elo" : "";
  for (const id of ["team-status", "club", "squad", "forecast-status", "forecast-values"]) get(id).replaceChildren();
  const matches = team?.matches ?? [];
  goalForecast = [];
  get("forecast-chart").hidden = true;
  drawTeamCharts();
  if (!matches.length) {
    append(recent, "p", team ? "No results in the loaded history." : "Load results to explore team performance.", "muted");
    return;
  }
  table(recent, ["Date", "Opponent", "Venue", "Result", "Score", "Elo"], [...matches].reverse().map(match => [
    match.date, title(match.opponent), match.venue,
    match.result ?? (match.margin > 0 ? "Win" : match.margin < 0 ? "Loss" : "Draw"),
    Number.isFinite(match.goals_for) ? match.goals_for + "–" + match.goals_against : null,
    match.elo,
  ]));
}

function renderTeamDetails(event, action) {
  if (action === "profile") {
    const club = get("club"), squad = get("squad");
    club.replaceChildren();
    squad.replaceChildren();
    const profile = event.profile;
    get("team-status").textContent = (event.warnings ?? []).join(" | ") ||
      (profile ? "" : "Club and squad data is unavailable for this team.");
    if (profile) {
      keyValues(club, [
        ["Club", profile.name], ["Founded", profile.founded], ["Ground", profile.venue],
        ["Club colours", profile.clubColors], ["Coach", profile.coach?.name],
        ["Website", profile.website],
      ]);
      if (profile.squad?.length) {
        table(squad, ["Player", "Position", "Nationality", "Date of birth"],
          profile.squad.map(player => [player.name, player.position, player.nationality, player.dateOfBirth]));
      } else append(squad, "p", "No squad was supplied by the data provider.", "muted");
    }
    return;
  }
  const forecast = event.forecast;
  goalForecast = forecast?.rows ?? [];
  get("forecast-chart").hidden = !goalForecast.length;
  drawTeamCharts();
  const values = get("forecast-values");
  values.replaceChildren();
  get("forecast-status").textContent = (forecast?.warnings ?? []).join(" | ") ||
    (forecast?.rows?.length ? "Estimates per match. Lower mean absolute error is better." : "A goals forecast is unavailable.");
  if (forecast?.rows?.length) {
    table(values, ["Ahead", "Goals scored", "Goals conceded"], forecast.rows.map(row => [
      row.match, decimal(row.goals_for, 2), decimal(row.goals_against, 2),
    ]));
  }
  if (forecast?.backtest?.length) {
    append(values, "h3", "Historical forecast errors");
    table(values, ["Series", "ARIMA MAE", "Rolling mean MAE", "Selected"],
      forecast.backtest.map(row => [humanize(row.series), decimal(row.arima_mae), decimal(row.baseline_mae), row.selected]));
  }
}

function humanize(value) {
  return String(value ?? "").replaceAll("_", " ").replace(/^./, letter => letter.toUpperCase());
}

function decimal(value, digits = 3) {
  return Number.isFinite(value) ? value.toFixed(digits) : "—";
}

function renderDiagnostics(diagnostics) {
  const target = get("diagnostics");
  resizeDiagnostics?.disconnect();
  target.replaceChildren();
  if (!diagnostics) {
    append(target, "p", "Generate predictions to calculate the validation diagnostics.", "muted");
    return;
  }
  keyValues(target, [
    ["Holdout start", diagnostics.cutoff], ["Holdout matches", diagnostics.holdout_matches],
    ["Log loss", decimal(diagnostics.log_loss)], ["Baseline log loss", decimal(diagnostics.baseline_log_loss)],
    ["Accuracy", Number.isFinite(diagnostics.accuracy) ? decimal(diagnostics.accuracy * 100, 1) + "%" : "—"],
    ["Brier score", decimal(diagnostics.brier)],
  ]);
  append(target, "p", "Log loss and Brier score measure probability quality. Lower values are better.", "muted");
  function detail(label, headers, rows) {
    if (!rows?.length) return;
    const details = append(target, "details");
    append(details, "summary", label);
    table(append(details, "div", undefined, "table-scroll"), headers, rows);
  }
  const outcomes = diagnostics.outcomes ?? [];
  detail("Confusion matrix", ["Actual / predicted", ...outcomes],
    diagnostics.confusion_matrix?.map((row, index) => [outcomes[index], ...row]));
  detail("Model coefficients", ["Outcome", "Elo difference", "Home form", "Away form", "Intercept"],
    diagnostics.coefficients?.map(row => [row.outcome, decimal(row.elo_difference), decimal(row.home_form), decimal(row.away_form), decimal(row.intercept)]));
  detail("Probability calibration", ["Outcome", "Predicted", "Observed", "Matches"],
    diagnostics.calibration?.map(row => [row.outcome, decimal(row.predicted), decimal(row.observed), row.count]));
  const validation = diagnostics.validation_trend ?? [];
  if (validation.length) {
    append(target, "h3", "Validation performance by month");
    const canvas = append(target, "canvas");
    canvas.height = 180;
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", "Validation log loss by month");
    const draw = () => chart(canvas, validation.map((row, index) => [index + 1, row.log_loss]),
      number => number.toFixed(2), "Holdout month");
    resizeDiagnostics = new ResizeObserver(entries => {
      if (entries[0].contentRect.width) draw();
    });
    resizeDiagnostics.observe(canvas);
    detail("Monthly validation values", ["Month", "Matches", "Log loss"],
      validation.map(row => [row.month, row.matches, decimal(row.log_loss)]));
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
  if (activeView !== "model-view") return;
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
    renderDiagnostics();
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
    renderDiagnostics(event.diagnostics);
  }
}

function updateControls() {
  for (const id of ["demo", "live"]) get(id).disabled = busy;
  get("predict").disabled = busy || !loaded;
  get("teams").disabled = busy || !teams.length;
  get("profile-refresh").disabled = busy || !teams.length;
  get("forecast-refresh").disabled = busy || !teams[get("teams").value]?.matches.length;
}

async function run(path, action) {
  if (busy) return;
  const predict = path === "/predict";
  const teamRequest = path === "/team";
  const expected = predict ? "predictions" : teamRequest ? "team" : "data";
  const status = get(predict ? "model-status" : teamRequest
    ? (action === "profile" ? "team-status" : "forecast-status") : "status");
  const previous = status.textContent;
  if (predict) {
    trace = [];
    showView("model-view");
    status.textContent = "Training…";
  } else status.textContent = teamRequest ? "Loading team details…" : "Loading results and fixtures…";
  const body = path === "/data/live" ? settings : teamRequest ? {
    team: teams[get("teams").value].name,
    football_token: settings.football_token,
    horizon: Number(get("horizon").value),
    action,
  } : undefined;

  busy = true;
  updateControls();
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: body ? {"Content-Type": "application/json"} : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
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
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        onEvent(event);
        if (event.event === "team") renderTeamDetails(event, action);
        complete ||= event.event === expected;
      }
    }
    if (!complete) throw new Error("The connection ended before the request completed.");
  } catch (error) {
    status.textContent = error.message + (!predict && !teamRequest ? " | " + previous : "");
  } finally {
    busy = false;
    updateControls();
  }
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => showView(button.dataset.view));
}

get("settings-form").addEventListener("submit", event => {
  event.preventDefault();
  settings = {
    football_token: get("football-token").value.trim(),
    odds_key: get("odds-key").value.trim(),
    seasons: Number(get("seasons").value),
    regions: get("regions").value,
  };
  get("settings-status").textContent = "Settings applied for this page session.";
});

get("clear-keys").addEventListener("click", () => {
  settings.football_token = settings.odds_key = "";
  get("football-token").value = get("odds-key").value = "";
  get("settings-status").textContent = "Session keys cleared.";
});

get("teams").addEventListener("change", () => {
  renderTeam();
  updateControls();
});
get("live").addEventListener("click", () => run("/data/live"));
get("demo").addEventListener("click", () => run("/data/demo"));
get("predict").addEventListener("click", () => run("/predict"));
get("profile-refresh").addEventListener("click", () => run("/team", "profile"));
get("forecast-refresh").addEventListener("click", () => run("/team", "forecast"));
window.addEventListener("resize", () => { drawLoss(); drawTeamCharts(); });

renderFixtures([]);
renderTeam();
renderDiagnostics();
