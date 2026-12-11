"""prediction.py - linear regression on daily kWh to forecast next month."""
import calendar

import numpy as np

from billing import BillingEngine


class LinearRegressionModel:
    """Simple least-squares line:  y = slope * x + intercept."""

    def __init__(self):
        self.slope = 0.0
        self.intercept = 0.0

    def fit(self, x, y):
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        var = ((x - x.mean()) ** 2).sum()
        self.slope = ((x - x.mean()) * (y - y.mean())).sum() / var if var > 0 else 0.0
        self.intercept = y.mean() - self.slope * x.mean()
        return self

    def predict(self, x):
        return self.slope * np.asarray(x, dtype=float) + self.intercept


def evaluate(model, x, y):
    """Returns (R2, RMSE) of the model on the data."""
    y = np.asarray(y, dtype=float)
    err = y - model.predict(x)
    ss_res, ss_tot = (err ** 2).sum(), ((y - y.mean()) ** 2).sum()
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 1.0
    return float(r2), float(np.sqrt(ss_res / len(y)))


def daily_series(sessions):
    """(month, day numbers, kWh per day) for the latest month that has charging."""
    if not sessions:
        return None
    month = max(s.date[:7] for s in sessions)
    per_day = {}
    for s in sessions:
        if s.date[:7] == month:
            d = int(s.date[8:10])
            per_day[d] = per_day.get(d, 0.0) + s.grid_kwh
    days = list(range(min(per_day), max(per_day) + 1))
    return month, days, [per_day.get(d, 0.0) for d in days]


def predict_next_month(data, cust_id=None):
    """Forecast next month's daily kWh (and the bill, for one customer).
    Returns a dict, or None when there are fewer than 3 days of data."""
    sessions = [s for s in data.sessions if cust_id is None or s.customer_id == cust_id]
    series = daily_series(sessions)
    if series is None or len(series[1]) < 3:
        return None
    month, days, kwh = series
    year, mon = int(month[:4]), int(month[5:])
    days_cur = calendar.monthrange(year, mon)[1]
    ny, nm = (year + 1, 1) if mon == 12 else (year, mon + 1)
    days_next = calendar.monthrange(ny, nm)[1]

    model = LinearRegressionModel().fit(days, kwh)
    r2, rmse = evaluate(model, days, kwh)
    next_x = np.arange(days_cur + 1, days_cur + days_next + 1)
    pred = np.clip(model.predict(next_x), 0, None)

    month_rows = [s for s in sessions if s.date[:7] == month]
    total = sum(s.grid_kwh for s in month_rows)
    share = sum(s.peak_kwh for s in month_rows) / total if total > 0 else 0.3
    pred_total = float(pred.sum())
    bill = BillingEngine(data.tariff).calculate(pred_total * share, pred_total * (1 - share))
    return {"month": month, "target_month": f"{ny}-{nm:02d}", "days": days, "actual": kwh,
            "fit": model.predict(days), "next_x": next_x, "pred": pred, "days_cur": days_cur,
            "slope": model.slope, "r2": r2, "rmse": rmse,
            "peak_share": share, "pred_total": pred_total, "bill": bill,
            "dates": [f"{ny}-{nm:02d}-{d:02d}" for d in range(1, days_next + 1)]}
