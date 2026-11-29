"""Forecast goals by match using a short rolling backtest."""
import warnings

from statsmodels.tsa.arima.model import ARIMA


def baseline(values, horizon):
    return [sum(values[-5:]) / len(values[-5:])] * horizon


def arima(values, horizon):
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        fitted = ARIMA(values, order=(1, 0, 0)).fit()
    if not fitted.mle_retvals.get("converged", True):
        raise ValueError("ARIMA failed to converge")
    return [max(0., float(value)) for value in fitted.forecast(horizon)]


def forecast_team(matches, horizon):
    output = {"rows": [], "backtest": [], "warnings": []}
    if len(matches) < 20:
        output["warnings"].append("At least 20 completed matches are needed for a goals forecast.")
        return output
    columns = {}
    for field in ("goals_for", "goals_against"):
        values = [match[field] for match in matches]
        origins = range(len(values) - 8, len(values))
        baseline_mae = sum(abs(values[i] - baseline(values[:i], 1)[0]) for i in origins) / len(origins)
        arima_mae = None
        selected = "Rolling average"
        columns[field] = baseline(values, horizon)
        try:
            arima_mae = sum(abs(values[i] - arima(values[:i], 1)[0]) for i in origins) / len(origins)
            if arima_mae < baseline_mae:
                columns[field] = arima(values, horizon)
                selected = "ARIMA(1,0,0)"
        except (ValueError, ArithmeticError):
            output["warnings"].append(f"ARIMA could not be fitted reliably for {field.replace('_', ' ')}.")
        output["backtest"].append(dict(series=field, arima_mae=arima_mae,
                                       baseline_mae=baseline_mae, selected=selected))
    output["rows"] = [dict(match=i + 1, **{field: round(values[i], 3)
                      for field, values in columns.items()}) for i in range(horizon)]
    return output
