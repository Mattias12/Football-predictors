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

For live data, open **Settings** and enter a Football-data.org token and an Odds API key. The app keeps entered keys in memory for the current page session. You can also copy `.env.example` to `.env` and set `FOOTBALL_DATA_TOKEN` and `ODDS_API_KEY` as local defaults. Choose the seasons and odds region, then select **Pull data**. Historical results are cached locally. Club metadata and squads depend on provider availability.

The **Teams** page shows Elo, results and goals scored and conceded. The goals forecast compares ARIMA(1,0,0) with a five-match rolling average on the last eight one-step forecasts and displays the lower-error method for each series. Its horizon is measured in matches and the model uses past goals alone. The **Model diagnostics** page shows chronological holdout log loss, accuracy, multiclass Brier score, calibration, a confusion matrix, standardised coefficients and monthly log loss.

The training chart shows out-of-sample log loss at warm-start checkpoints. Elo and the last five results are calculated before each match. The holdout starts at the match date around the 80% mark and is evaluated against a historical-frequency baseline. The final prediction model is refit on all loaded results. Forecasts for teams missing from the archive are omitted.

The original offline CSV workflow is also available through `python football_predictor.py --help`.
