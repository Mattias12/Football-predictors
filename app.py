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

from trends import forecast_team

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


def live_fixtures(token=None):
    token = token or os.getenv("FOOTBALL_DATA_TOKEN")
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


def live_odds(key=None, regions="uk"):
    key = key or os.getenv("ODDS_API_KEY")
    if not key:
        return {}, "Set ODDS_API_KEY to load bookmaker prices."
    query = urlencode({"apiKey": key, "regions": regions, "markets": "h2h", "oddsFormat": "decimal"})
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


def live_data(football_token=None, odds_key=None, seasons=5, regions="uk"):
    now = datetime.now(timezone.utc).date()
    season = now.year if now.month >= 8 else now.year - 1
    codes = [f"{year % 100:02d}{(year + 1) % 100:02d}" for year in range(season - seasons + 1, season + 1)]
    DATA.mkdir(exist_ok=True)
    warnings, paths = [], []
    with ThreadPoolExecutor(max_workers=7) as executor:
        fixtures_task = executor.submit(live_fixtures, football_token)
        odds_task = executor.submit(live_odds, odds_key, regions)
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
    results = read_results(paths, include_scores=True)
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
        common = rng.randint(0, 2)
        results.append((start + timedelta(days=offset), team_key(home), team_key(away),
                        common + max(margin, 0), common + max(-margin, 0)))
    kickoff = (date.today() + timedelta(days=2)).isoformat() + "T15:00:00Z"
    fixtures = [(kickoff, names[i], names[i + 1]) for i in range(0, len(names), 2)]
    odds = {(kickoff[:10], team_key(home), team_key(away)):
            [{"name": "Example bookmaker", "prices": [2.15, 3.45, 3.05]}]
            for _, home, away in fixtures}
    return results, fixtures, odds, ["Demo data. Results, fixtures and odds are synthetic."]


def teams_snapshot(results, fixtures):
    history = TeamHistory()
    matches = defaultdict(list)
    for played, home, away, home_goals, away_goals in results:
        history.update(home, away, home_goals - away_goals)
        for team, opponent, scored, conceded, venue in (
            (home, away, home_goals, away_goals, "Home"),
            (away, home, away_goals, home_goals, "Away"),
        ):
            matches[team].append({
                "date": played.isoformat(), "opponent": opponent, "margin": scored - conceded,
                "goals_for": scored, "goals_against": conceded, "venue": venue,
                "result": "W" if scored > conceded else "L" if scored < conceded else "D",
                "elo": round(history.rating[team]),
            })
    for _, home, away in fixtures:
        matches.setdefault(team_key(home), [])
        matches.setdefault(team_key(away), [])
    return [{"name": name, "elo": round(history.rating[name]), "matches": rows}
            for name, rows in sorted(matches.items())]


def provider_team(name, token):
    token = token or os.getenv("FOOTBALL_DATA_TOKEN")
    if not token:
        return None, ["Add a football-data.org token in Settings to load club and squad information."]
    headers = {"X-Auth-Token": token}
    base = "https://api.football-data.org/v4"
    try:
        clubs = json.loads(download(f"{base}/competitions/PL/teams", headers))["teams"]
        club = next((row for row in clubs if team_key(row["name"]) == name), None)
        if club is None:
            return None, ["The team is absent from the provider’s current Premier League club list."]
        profile = json.loads(download(f"{base}/teams/{int(club['id'])}", headers))
        return profile, []
    except (OSError, ValueError, KeyError, TypeError) as error:
        return None, [provider_error("Football-data.org team profile", error)]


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
        if self.path not in ("/data/live", "/data/demo", "/predict", "/team"):
            self.send_error(404)
            return
        if not self.server.job_lock.acquire(blocking=False):
            self.send_error(409)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 8192:
                self.send_error(413)
                return
            try:
                settings = json.loads(self.rfile.read(length)) if length else {}
                if not isinstance(settings, dict):
                    raise ValueError("Expected an object")
            except ValueError:
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.path == "/predict":
                self.predict()
            elif self.path == "/team":
                self.team_details(settings)
            else:
                demo = self.path.endswith("demo")
                seasons = max(1, min(5, int(settings.get("seasons", 5))))
                regions = str(settings.get("regions", "uk"))
                if not set(regions.split(",")) <= {"uk", "eu", "us", "au"}:
                    raise ValueError("Unsupported odds region")
                results, fixtures, odds, warnings = demo_data() if demo else live_data(
                    settings.get("football_token"), settings.get("odds_key"), seasons, regions)
                self.server.demo = demo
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

    def team_details(self, settings):
        if not self.server.snapshot:
            self.emit("error", message="Load match data to view team details.")
            return
        results, fixtures, _ = self.server.snapshot
        name = team_key(str(settings.get("team", "")))
        team = next((team for team in teams_snapshot(results, fixtures) if team["name"] == name), None)
        if team is None:
            self.emit("error", message="This team is absent from the loaded match data.")
            return
        horizon = max(1, min(10, int(settings.get("horizon", 5))))
        action = settings.get("action")
        profile, warnings = None, []
        if action != "forecast":
            if self.server.demo:
                warnings = ["Demo data does not include live squad information."]
            else:
                profile, warnings = provider_team(name, settings.get("football_token"))
        forecast = forecast_team(team["matches"], horizon) if action != "profile" else None
        self.emit("team", team=team, profile=profile, warnings=warnings, forecast=forecast)

    def predict(self):
        if not self.server.snapshot or len(self.server.snapshot[0]) < 20:
            self.emit("error", message="Load at least 20 completed matches before generating predictions.")
            return
        results, fixtures, odds = self.server.snapshot
        diagnostics = {}
        model, history, summary = fit_model(
            [(played, home, away, scored - conceded) for played, home, away, scored, conceded in results],
            progress=lambda step, loss: self.emit("progress", step=step, loss=loss),
            diagnostics=diagnostics,
        )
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
        self.emit("predictions", rows=predictions, summary=summary, diagnostics=diagnostics)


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
