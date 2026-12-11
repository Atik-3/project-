"""visualization.py - all Matplotlib charts (saved as PNG files in ./graphs)."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from prediction import predict_next_month  # noqa: E402
from storage import GRAPH_DIR  # noqa: E402


def _frame(data, cust_id):
    """Charging sessions as a DataFrame (one customer, or everyone if cust_id is None)."""
    rows = [s.to_row() for s in data.sessions if cust_id is None or s.customer_id == cust_id]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["dt"] = pd.to_datetime(df["date"])
        df["label"] = df["vehicle_name"] + " (" + df["vehicle_id"] + ")"
    return df


def _save(fig, folder, name):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def plot_daily(df, folder):
    """Daily charging energy (bars) with a 7-day average line."""
    daily = df.groupby("dt")["grid_kwh"].sum()
    daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max()), fill_value=0.0)
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.bar(daily.index, daily.values, color="#3b82f6", label="Daily energy")
    ax.plot(daily.index, daily.rolling(7, min_periods=1).mean(), color="#ef4444", lw=2,
            label="7-day average")
    ax.set(title="1. Daily Charging Energy", xlabel="Date", ylabel="Grid energy (kWh)")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.autofmt_xdate()
    return _save(fig, folder, "01_daily_charging.png")


def plot_peak_offpeak(df, folder):
    """Peak vs off-peak: overall pie + weekly stacked bars."""
    peak, off = df["peak_kwh"].sum(), df["offpeak_kwh"].sum()
    weekly = df.groupby(df["dt"].dt.strftime("%G-W%V"))[["peak_kwh", "offpeak_kwh"]].sum()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 5))
    a1.pie([peak, off], labels=["Peak", "Off-peak"], autopct="%1.1f%%",
           colors=["#ef4444", "#22c55e"], startangle=90)
    a2.bar(weekly.index, weekly["peak_kwh"], color="#ef4444", label="Peak")
    a2.bar(weekly.index, weekly["offpeak_kwh"], bottom=weekly["peak_kwh"], color="#22c55e",
           label="Off-peak")
    a2.set(title="Weekly kWh", xlabel="ISO week", ylabel="kWh")
    a2.legend()
    a2.tick_params(axis="x", rotation=45)
    fig.suptitle("2. Peak vs Off-peak Charging")
    return _save(fig, folder, "02_peak_vs_offpeak.png")


def plot_top_vehicles(df, folder):
    """Top 10 energy-consuming vehicles."""
    top = df.groupby("label")["grid_kwh"].sum().sort_values().tail(10)
    fig, ax = plt.subplots(figsize=(9, 5))
    bars = ax.barh(top.index, top.values, color="#f59e0b")
    ax.bar_label(bars, fmt="%.0f", fontsize=8)
    ax.set(title="3. Top Energy-Consuming Vehicles", xlabel="Grid energy (kWh)")
    ax.grid(axis="x", alpha=0.3)
    return _save(fig, folder, "03_top_vehicles.png")


def plot_category_share(df, folder):
    """Charging share by vehicle category."""
    cat = df.groupby("category")["grid_kwh"].sum()
    fig, ax = plt.subplots(figsize=(7, 7))
    ax.pie(cat.values, labels=cat.index, autopct="%1.1f%%", startangle=90)
    ax.set_title("4. Charging Share by Vehicle Category")
    return _save(fig, folder, "04_category_share.png")


def plot_prediction(data, cust_id, folder):
    """Actual vs regression fit vs next-month forecast."""
    res = predict_next_month(data, cust_id)
    if res is None:
        return None
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(res["days"], res["actual"], "o-", color="#3b82f6", label=f"Actual ({res['month']})")
    ax.plot(res["days"], res["fit"], "--", color="#ef4444", label="Regression fit")
    ax.plot(res["next_x"], res["pred"], "s-", color="#f59e0b", ms=3,
            label=f"Forecast ({res['target_month']})")
    ax.axvline(res["days_cur"] + 0.5, color="grey", ls=":")
    ax.set(title=f"5. Actual vs Predicted Consumption (R2 = {res['r2']:.3f}, "
                 f"RMSE = {res['rmse']:.2f} kWh)",
           xlabel="Day index", ylabel="kWh per day")
    ax.legend()
    ax.grid(alpha=0.3)
    return _save(fig, folder, "05_actual_vs_predicted.png")


def plot_all(data, cust_id=None):
    """Create all charts. Returns the list of saved file paths."""
    df = _frame(data, cust_id)
    if df.empty:
        print("  No charging data available. Run a simulation or add trips first.")
        return []
    scope = data.get_user(cust_id).username if cust_id else "ALL_CUSTOMERS"
    folder = os.path.join(GRAPH_DIR, scope)
    paths = []
    for make in (lambda: plot_daily(df, folder), lambda: plot_peak_offpeak(df, folder),
                 lambda: plot_top_vehicles(df, folder), lambda: plot_category_share(df, folder),
                 lambda: plot_prediction(data, cust_id, folder)):
        try:
            p = make()
            if p:
                paths.append(p)
        except Exception as e:
            print(f"  [WARN] a chart failed: {type(e).__name__}: {e}")
    return paths
