"""Premier League predictor. Run python football_predictor.py --help."""
import argparse
import csv
import json
import os
import warnings
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from urllib.request import Request, urlopen

from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# Map API and CSV names onto the same team keys.
ALIASES = {
    "man city": "manchester city", "man united": "manchester united",
    "newcastle": "newcastle united", "tottenham": "tottenham hotspur",
    "wolves": "wolverhampton wanderers", "west ham": "west ham united",
    "brighton": "brighton & hove albion", "nott'm forest": "nottingham forest",
    "leeds": "leeds united", "leicester": "leicester city",
    "ipswich": "ipswich town", "bournemouth": "afc bournemouth",
    "brighton and hove albion": "brighton & hove albion",
    "nottingham": "nottingham forest", "sunderland afc": "sunderland",
}


def team_key(name):
    key = name.lower().strip().removesuffix(" fc").removesuffix(" afc")
    return ALIASES.get(key, key)


class TeamHistory:
    def __init__(self):
        self.rating = defaultdict(lambda: 1500.0)
        self.form = defaultdict(lambda: deque(maxlen=5))

    def features(self, home, away):
        def recent(team):
            goals = self.form[team]
            return sum(goals) / len(goals) if goals else 0.0

        return [self.rating[home] - self.rating[away], recent(home), recent(away)]

    def update(self, home, away, goal_difference):
        # Give the home team a fixed 60-point advantage for Elo updates.
        gap = self.rating[home] + 60 - self.rating[away]
        expected = 1 / (1 + 10 ** (-gap / 400))
        actual = 1 if goal_difference > 0 else 0.5 if goal_difference == 0 else 0
        change = 20 * (actual - expected)
        self.rating[home] += change
        self.rating[away] -= change
        self.form[home].append(goal_difference)
        self.form[away].append(-goal_difference)


def read_results(paths, include_scores=False):
    results = {}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not row.get("FTHG") or not row.get("FTAG"):
                    continue
                day, month, year = row["Date"].strip().split("/")
                played = date(int(year) + (2000 if len(year) == 2 else 0),
                              int(month), int(day))
                home = team_key(row["HomeTeam"])
                away = team_key(row["AwayTeam"])
                results[played, home, away] = (int(row["FTHG"]), int(row["FTAG"]))
    return [(played, home, away, *scores) if include_scores else
            (played, home, away, scores[0] - scores[1])
            for (played, home, away), scores in sorted(results.items())]


def fit_model(results, progress=None, diagnostics=None):
    history = TeamHistory()
    features, labels = [], []
    for _, home, away, margin in results:
        # Calculate features before updating Elo and form with this result.
        features.append(history.features(home, away))
        labels.append("H" if margin > 0 else "A" if margin < 0 else "D")
        history.update(home, away, margin)

    # Split by date, so the same matchday cannot straddle the split.
    cutoff = results[int(len(results) * 0.8)][0]
    split = sum(played < cutoff for played, *_ in results)
    if len(set(labels[:split])) < 3 or split == len(labels):
        raise ValueError("Provide more historical results with wins, draws and losses.")

    # Logistic regression learns one linear score per outcome.
    # Softmax turns those scores into three probabilities that sum to one.
    # The intercept learns a baseline including home advantage, since
    # every feature row is written from the home team's perspective.
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500))
    if progress:
        scaler = model.named_steps["standardscaler"]
        estimator = model.named_steps["logisticregression"]
        training = scaler.fit_transform(features[:split])
        validation = scaler.transform(features[split:])
        estimator.set_params(max_iter=2, warm_start=True)
        iterations = 0
        for _ in range(30):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                estimator.fit(training, labels[:split])
            iterations += int(estimator.n_iter_[0])
            validation_loss = log_loss(labels[split:], estimator.predict_proba(validation),
                                       labels=estimator.classes_)
            progress(iterations, validation_loss)
            if not any(isinstance(item.message, ConvergenceWarning) for item in caught):
                break
        estimator.set_params(max_iter=500, warm_start=False)
    else:
        model.fit(features[:split], labels[:split])
    predictions = model.predict_proba(features[split:])
    score = log_loss(labels[split:], predictions, labels=model.classes_)
    frequencies = [labels[:split].count(label) / split for label in model.classes_]
    baseline = log_loss(labels[split:], [frequencies] * (len(labels) - split),
                        labels=model.classes_)

    if diagnostics is not None:
        actual = labels[split:]
        outcomes = list(model.classes_)
        predicted = model.predict(features[split:])
        estimator = model.named_steps["logisticregression"]
        calibration, months = defaultdict(list), defaultdict(list)
        for (played, *_), label, row in zip(results[split:], actual, predictions):
            months[played.strftime("%Y-%m")].append((label, row))
            for outcome, probability in zip(outcomes, row):
                interval = min(int(probability * 5), 4)
                calibration[outcome, interval].append((probability, label == outcome))
        diagnostics.update(
            holdout_matches=len(actual), cutoff=cutoff.isoformat(), outcomes=outcomes,
            log_loss=score, baseline_log_loss=baseline,
            accuracy=sum(bool(a == b) for a, b in zip(actual, predicted)) / len(actual),
            brier=sum(sum((p - (label == outcome)) ** 2 for p, outcome in zip(row, outcomes))
                      for row, label in zip(predictions, actual)) / len(actual),
            confusion_matrix=confusion_matrix(actual, predicted, labels=outcomes).tolist(),
            coefficients=[
                dict(outcome=label, elo_difference=float(weights[0]),
                     home_form=float(weights[1]), away_form=float(weights[2]),
                     intercept=float(intercept))
                for label, weights, intercept in zip(outcomes, estimator.coef_, estimator.intercept_)
            ],
            calibration=[dict(outcome=label, predicted=sum(p for p, _ in rows) / len(rows),
                              observed=sum(hit for _, hit in rows) / len(rows), count=len(rows))
                         for (label, _), rows in sorted(calibration.items())],
            validation_trend=[
                dict(month=month, matches=len(rows),
                     log_loss=log_loss([label for label, _ in rows], [row for _, row in rows],
                                       labels=outcomes))
                for month, rows in sorted(months.items())
            ],
        )

    # After evaluation, retrain on all available results for live forecasts.
    model.fit(features, labels)
    summary = (f"Holdout from {cutoff} · {len(labels) - split} matches · "
               f"log loss {score:.3f} · historical-frequency baseline {baseline:.3f} "
               "(lower is better)")
    return model, history, summary


def read_fixtures(csv_path):
    if csv_path:
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            return [(row["Date"], row["HomeTeam"], row["AwayTeam"])
                    for row in csv.DictReader(handle)]
    token = os.getenv("FOOTBALL_DATA_TOKEN")
    if not token:
        raise ValueError("Set FOOTBALL_DATA_TOKEN or supply --fixtures.")
    request = Request("https://api.football-data.org/v4/competitions/PL/matches",
                      headers={"X-Auth-Token": token})
    with urlopen(request, timeout=20) as response:
        matches = json.load(response)["matches"]
    now = datetime.now(timezone.utc)
    upcoming = [(match["utcDate"], match["homeTeam"]["name"], match["awayTeam"]["name"])
                for match in matches
                if match["status"] in {"TIMED", "SCHEDULED"}
                and datetime.fromisoformat(match["utcDate"].replace("Z", "+00:00")) > now]
    return sorted(upcoming)[:20]


def read_odds(path):
    if not path:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        odds = {}
        for row in csv.DictReader(handle):
            prices = [float(row[key]) for key in ("H", "D", "A")]
            if any(not 1 < price < float("inf") for price in prices):
                raise ValueError("Decimal odds must be finite and greater than 1.")
            odds[row["Date"][:10], team_key(row["HomeTeam"]),
                 team_key(row["AwayTeam"])] = prices
        return odds


def render(model, history, summary, fixtures, odds):
    rows = []
    for kickoff, home_name, away_name in fixtures:
        home, away = team_key(home_name), team_key(away_name)
        known_teams = home in history.form and away in history.form
        if known_teams:
            raw = model.predict_proba([history.features(home, away)])[0]
            by_label = dict(zip(model.classes_, raw))
            probabilities = [by_label[label] for label in ("H", "D", "A")]
            forecast = " / ".join(f"{p:.1%}" for p in probabilities)
        else:
            forecast = "Team missing in history"
        prices = odds.get((kickoff[:10], home, away))
        market = expected = "—"
        if prices and known_teams:
            implied = [1 / price for price in prices]
            market = " / ".join(f"{p / sum(implied):.1%}" for p in implied)
            expected = " / ".join(f"{p * price - 1:+.1%}"
                                  for p, price in zip(probabilities, prices))
        rows.append("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in
                    (kickoff, f"{home_name} v {away_name}", forecast, market, expected))
                    + "</tr>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Premier League Predictor</title>
<style>
body {{ color:#182822;background:#f7f8f2;font:16px system-ui;margin:6vh auto;
max-width:1050px;padding:20px }} h1 {{font-size:clamp(28px,6vw,48px)}}
.table {{overflow:auto}} table {{border-collapse:collapse;width:100%;background:white}}
th,td {{padding:14px;border-bottom:1px solid #dce4dc;text-align:left}}
th {{background:#174838;color:white}} small {{color:#40584e}}
</style><main><h1>Premier League Predictor</h1><p>{escape(summary)}</p>
<p>Home win / draw / away win. Market probabilities remove the bookmaker margin by
normalising implied probabilities. Model return uses the actual offered price.</p>
<div class="table"><table><thead><tr><th>Kickoff</th><th>Fixture</th><th>Model</th>
<th>Market</th><th>Model expected return</th></tr></thead><tbody>
{''.join(rows) if rows else '<tr><td colspan="5">No upcoming fixtures found.</td></tr>'}
</tbody></table></div><p><small>Expected return depends on the model being right.
Odds are optional and supplied by CSV.</small></p></main></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", nargs="+", type=Path, help="Football-Data.co.uk E0.csv files")
    parser.add_argument("--fixtures", type=Path, help="Offline Date,HomeTeam,AwayTeam CSV")
    parser.add_argument("--odds", type=Path, help="Optional Date,HomeTeam,AwayTeam,H,D,A CSV")
    parser.add_argument("--output", type=Path, default=Path("predictions.html"))
    args = parser.parse_args()
    try:
        results = read_results(args.history)
        fixtures = read_fixtures(args.fixtures)
        if fixtures:
            first_fixture = min(date.fromisoformat(kickoff[:10]) for kickoff, *_ in fixtures)
            results = [result for result in results if result[0] < first_fixture]
        if len(results) < 20:
            raise ValueError("Provide at least 20 completed matches before the first fixture.")
        model, history, summary = fit_model(results)
        report = render(model, history, summary, fixtures, read_odds(args.odds))
        args.output.write_text(report, encoding="utf-8")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Could not generate predictions: {error}\n")
    print(summary)
    print(f"Open {args.output.resolve()} in your browser.")


if __name__ == "__main__":
    main()
