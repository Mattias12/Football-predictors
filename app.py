"""Run the local Premier League dashboard with python app.py."""
import argparse
import json
import os
import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from football_predictor import TeamHistory, fit_model, read_results, team_key

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".football-data"
FOOTBALL_URL = "https://api.football-data.org/v4/competitions/PL/matches"
ODDS_URL = "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"


def download(url, headers=None):
    with urlopen(Request(url, headers=headers or {}), timeout=15) as response:
        return response.read()


def provider_error(name, error):
    if isinstance(error, HTTPError):
        return f"{name} returned HTTP {error.code}."
    return f"{name} could not be reached or returned an unexpected response."


def live_fixtures():
    token = os.getenv("FOOTBALL_DATA_TOKEN")
    if not token:
        return [], "Set FOOTBALL_DATA_TOKEN to load live fixtures."
    try:
        matches = json.loads(download(FOOTBALL_URL, {"X-Auth-Token": token}))["matches"]
        now = datetime.now(timezone.utc)
        upcoming = [
            (match["utcDate"], match["homeTeam"]["name"], match["awayTeam"]["name"])
            for match in matches
            if match["status"] in {"TIMED", "SCHEDULED"}
            and datetime.fromisoformat(match["utcDate"].replace("Z", "+00:00")) > now
        ]
        return sorted(upcoming)[:20], None
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], provider_error("Football-data.org", error)


def live_odds():
    key = os.getenv("ODDS_API_KEY")
    if not key:
        return {}, "Set ODDS_API_KEY to load UK bookmaker prices."
    query = urlencode({"apiKey": key, "regions": "uk", "markets": "h2h", "oddsFormat": "decimal"})
    try:
        events = json.loads(download(f"{ODDS_URL}?{query}"))
        prices = {}
        for event in events:
            home, away = team_key(event["home_team"]), team_key(event["away_team"])
            lines = []
            for bookmaker in event["bookmakers"]:
                for market in bookmaker["markets"]:
                    if market["key"] != "h2h":
                        continue
                    outcomes = {team_key(item["name"]): item["price"] for item in market["outcomes"]}
                    order = (home, "draw", away)
                    if all(name in outcomes for name in order):
                        lines.append({"name": bookmaker["title"], "prices": [outcomes[name] for name in order]})
            if lines:
                prices[event["commence_time"][:10], home, away] = lines
        return prices, None
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {}, provider_error("The Odds API", error)


def live_data():
    now = datetime.now(timezone.utc).date()
    season = now.year if now.month >= 8 else now.year - 1
    codes = [f"{year % 100:02d}{(year + 1) % 100:02d}" for year in range(season - 4, season + 1)]
    DATA.mkdir(exist_ok=True)
    warnings, paths = [], []
    with ThreadPoolExecutor(max_workers=7) as executor:
        fixtures_task = executor.submit(live_fixtures)
        odds_task = executor.submit(live_odds)
        archive = {code: executor.submit(download, f"https://www.football-data.co.uk/mmz4281/{code}/E0.csv")
                   for code in codes}
        for code, task in archive.items():
            path = DATA / f"{code}.csv"
            try:
                content = task.result()
                if not {b"Date", b"HomeTeam", b"FTHG", b"FTAG"} <= set(content.splitlines()[0].split(b",")):
                    raise ValueError("Unexpected CSV header")
                temporary = path.with_suffix(".tmp")
                temporary.write_bytes(content)
                temporary.replace(path)
            except (OSError, ValueError, IndexError):
                warnings.append(f"Season {code} download failed." + (" Using cached results." if path.exists() else ""))
            if path.exists():
                paths.append(path)
        fixtures, fixtures_warning = fixtures_task.result()
        odds, odds_warning = odds_task.result()
    results = read_results(paths)
    cutoff = min((date.fromisoformat(fixture[0][:10]) for fixture in fixtures), default=now)
    return [row for row in results if row[0] < cutoff], fixtures, odds, [
        *warnings, *filter(None, (fixtures_warning, odds_warning))
    ]


def demo_data():
    rng = random.Random(83)
    names = ["Arsenal", "Aston Villa", "Chelsea", "Everton", "Liverpool", "Manchester City"]
    start = date.today() - timedelta(days=130)
    results = []
    for offset in range(120):
        home, away = rng.sample(names, 2)
        margin = rng.randint(-2, 3) + (names.index(home) - names.index(away)) // 3
        results.append((start + timedelta(days=offset), team_key(home), team_key(away), margin))
    kickoff = (date.today() + timedelta(days=2)).isoformat() + "T15:00:00Z"
    fixtures = [(kickoff, names[i], names[i + 1]) for i in range(0, len(names), 2)]
    odds = {(kickoff[:10], team_key(home), team_key(away)):
            [{"name": "Example bookmaker", "prices": [2.15, 3.45, 3.05]}]
            for _, home, away in fixtures}
    return results, fixtures, odds, ["Demo data. Results, fixtures and odds are synthetic."]


def teams_snapshot(results, fixtures):
    history = TeamHistory()
    matches = defaultdict(list)
    for played, home, away, margin in results:
        history.update(home, away, margin)
        for team, opponent, difference in [(home, away, margin), (away, home, -margin)]:
            matches[team].append({
                "date": played.isoformat(), "opponent": opponent, "margin": difference,
                "elo": round(history.rating[team]),
            })
    for _, home, away in fixtures:
        matches.setdefault(team_key(home), [])
        matches.setdefault(team_key(away), [])
    return [{"name": name, "elo": round(history.rating[name]), "matches": rows}
            for name, rows in sorted(matches.items())]


class Dashboard(BaseHTTPRequestHandler):
    # The dashboard is served on loopback and holds only one local session.
    def do_GET(self):
        files = {"/": ("index.html", "text/html"), "/dashboard.js": ("dashboard.js", "text/javascript"),
                 "/dashboard.css": ("dashboard.css", "text/css")}
        if self.path not in files:
            self.send_error(404)
            return
        filename, mime = files[self.path]
        payload = (ROOT / "web" / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            self.send_error(403)
            return
        if self.path not in ("/data/live", "/data/demo", "/predict"):
            self.send_error(404)
            return
        if not self.server.job_lock.acquire(blocking=False):
            self.send_error(409)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.path == "/predict":
                self.predict()
            else:
                results, fixtures, odds, warnings = demo_data() if self.path.endswith("demo") else live_data()
                self.server.snapshot = results, fixtures, odds
                self.emit("data", teams=teams_snapshot(results, fixtures), matches=len(results),
                          fixtures=len(fixtures), fixtures_list=fixtures, warnings=warnings)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, ValueError, KeyError, TypeError):
            self.emit("error", message="Could not complete the request. Check the data and try again.")
        finally:
            self.server.job_lock.release()

    def emit(self, event, **fields):
        self.wfile.write((json.dumps({"event": event, **fields}) + "\n").encode())
        self.wfile.flush()

    def predict(self):
        if not self.server.snapshot or len(self.server.snapshot[0]) < 20:
            self.emit("error", message="Load at least 20 completed matches before generating predictions.")
            return
        results, fixtures, odds = self.server.snapshot
        model, history, summary = fit_model(
            results, progress=lambda step, loss: self.emit("progress", step=step, loss=loss))
        predictions = []
        for kickoff, home, away in fixtures:
            home_key, away_key = team_key(home), team_key(away)
            probabilities = None
            if home_key in history.form and away_key in history.form:
                by_label = dict(zip(model.classes_, model.predict_proba([history.features(home_key, away_key)])[0]))
                probabilities = [by_label[label] for label in ("H", "D", "A")]
            predictions.append({"kickoff": kickoff, "home": home, "away": away,
                                "probabilities": probabilities,
                                "odds": odds.get((kickoff[:10], home_key, away_key), [])})
        self.emit("predictions", rows=predictions, summary=summary)


def main():
    from threading import Lock
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Dashboard) as server:
        server.snapshot = None
        server.job_lock = Lock()
        print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
