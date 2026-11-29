# Football Predictor

A local Premier League dashboard for exploring Elo ratings, recent team form, logistic regression training and upcoming match probabilities.

## Run it

Requires Python 3.10 or newer.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:8000>. Select **Load demo** and **Generate predictions** to try a fully offline run with synthetic data.

For live data, copy `.env.example` to `.env` and fill in `FOOTBALL_DATA_TOKEN` from [Football-data.org](https://www.football-data.org/) and `ODDS_API_KEY` from [The Odds API](https://the-odds-api.com/). Then select **Pull data**. Results come from [Football-Data.co.uk](https://www.football-data.co.uk/englandm.php) and are cached locally. The dashboard lists UK bookmaker decimal prices where it can match them to fixtures. Missing data and provider errors appear in the dashboard. Real keys belong in the local, ignored `.env` file. Restart the server after changing keys.

The training chart shows out-of-sample log loss at warm-start checkpoints. Elo and the last five results are calculated before each match. The holdout starts at the match date around the 80% mark and is evaluated against a historical-frequency baseline. The final prediction model is refit on all loaded results. Forecasts for teams missing from the archive are omitted.

The original offline CSV workflow is also available through `python football_predictor.py --help`.
