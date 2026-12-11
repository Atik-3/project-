#!/usr/bin/env python3
"""main.py - program entry point: login and the Admin / Customer menus.

Requirements : pip install pandas numpy matplotlib
Run          : python main.py
First login  : admin / admin123      (Admin menu -> "Load demo data" to try it out)
Demo users   : ali, sara, usman      (password: pass123)
"""
import os
from datetime import date

import pandas as pd

import storage
from billing import consolidated_report, generate_all_bills, generate_bill, render_bill
from models import User, Vehicle
from prediction import predict_next_month
from simulation import EVSimulator, detect_alerts
from storage import load_all, save_all
from utils import (confirm, get_date, get_float, get_int, get_month, get_password, get_text,
                   get_time, money, pick, run_menu, show_table, today_str)
from visualization import plot_all

CATEGORIES = ["Scooter", "Hatchback", "Sedan", "SUV", "Van"]


# ============================================================================
# Login
# ============================================================================
def login(data):
    print("\n--- LOGIN ---")
    for attempt in range(3):
        user = data.find_user(get_text("Username"))
        if user and user.check_password(get_password("Password: ")):
            print(f"\nWelcome, {user.name} ({user.role})!")
            return user
        print(f"  Invalid credentials ({2 - attempt} attempt(s) left).")
    return None


def change_password(data, uid):
    user = data.get_user(uid)
    if not user.check_password(get_password("Current password: ")):
        print("  Wrong password.")
        return
    new = get_password("New password (min 4 chars): ")
    if len(new) < 4:
        print("  Too short.")
    elif get_password("Repeat new password: ") != new:
        print("  Passwords do not match.")
    else:
        user.set_password(new)
        print("  Password changed.")


# ============================================================================
# Customer actions
# ============================================================================
def view_account(data, uid):
    u = data.get_user(uid)
    print(f"\n  ID: {u.user_id}   Username: {u.username}   Name: {u.name}   Email: {u.email}"
          f"\n  Monthly budget: {money(u.budget)}   Target charge: {u.target_soc:.0f}%"
          f"   Vehicles: {len(data.vehicles_of(uid))}")


def list_vehicles(data, uid):
    rows = [{"ID": v.vehicle_id, "Name": v.name, "Category": v.category, "Battery kWh": v.battery_kwh,
             "kWh/km": f"{v.efficiency:.3f}", "Charger kW": v.charger_kw,
             "Max range km": v.max_range_km, "SoC %": v.soc} for v in data.vehicles_of(uid)]
    show_table(pd.DataFrame(rows))


def add_vehicle(data, uid):
    u = data.get_user(uid)
    name = get_text("Vehicle name (e.g. Nissan Leaf)")
    cat = CATEGORIES[get_int("Category " + ", ".join(f"{i}={c}" for i, c in enumerate(CATEGORIES, 1)),
                             1, len(CATEGORIES)) - 1]
    v = Vehicle(vehicle_id=data.next_id(data.vehicles, "vehicle_id", "V"), owner_id=uid, name=name,
                category=cat, battery_kwh=get_float("Battery capacity (kWh)", 0.5, 500),
                efficiency=get_float("Efficiency (kWh per km, e.g. 0.16)", 0.01, 3),
                charger_kw=get_float("Charger power (kW)", 0.1, 400), soc=u.target_soc)
    data.vehicles.append(v)
    print(f"  Added {name} ({v.vehicle_id}). Max range = {v.max_range_km:.1f} km.")


def remove_vehicle(data, uid):
    v = pick(data.vehicles_of(uid), lambda x: f"{x.vehicle_id} - {x.name}", "Vehicle to remove")
    if v and confirm(f"Remove {v.name}? (past records are kept)"):
        data.vehicles = [x for x in data.vehicles if x.vehicle_id != v.vehicle_id]
        print("  Vehicle removed.")


def choose_vehicle(data, uid):
    vs = data.vehicles_of(uid)
    if not vs:
        print("  Add a vehicle first.")
        return None
    return vs[0] if len(vs) == 1 else pick(
        vs, lambda x: f"{x.vehicle_id} - {x.name} (SoC {x.soc:.0f}%)", "Select vehicle")


def enter_trip(data, uid):
    v = choose_vehicle(data, uid)
    if not v:
        return
    day = get_date("Date", today_str())
    km = get_float("Distance driven (km)", 0, 5000)
    start = get_time("Charging start time after the trip")
    trip, sess = EVSimulator(data).drive_and_charge(v, day.isoformat(), km, start)
    print(f"\n  Trip: {trip.distance_km:.1f} km, {trip.energy_used_kwh:.2f} kWh used. "
          f"Battery {trip.soc_before:.1f}% -> {trip.soc_after:.1f}%")
    print(sess.describe() if sess else "  No charging needed - battery is at or above your target.")


def charge_now(data, uid):
    v = choose_vehicle(data, uid)
    if not v:
        return
    u = data.get_user(uid)
    print(f"  {v.name} is at {v.soc:.1f}%.")
    target = get_float("Charge up to (%)", 1, 100, f"{u.target_soc:.0f}")
    if v.soc >= target:
        print("  Battery is already at or above that level.")
        return
    sim = EVSimulator(data)
    start = get_time("Start time")
    sess = sim.charge(v, today_str(), sim.auto_start_hour() if start is None else start, target)
    print(sess.describe())


def battery_levels(data, uid):
    rows = [{"ID": v.vehicle_id, "Name": v.name, "SoC %": v.soc, "kWh left": v.energy_available(),
             "Range left km": v.remaining_range(), "Max range km": v.max_range_km,
             "Status": "LOW" if v.soc < data.tariff.low_soc_alert else "OK"}
            for v in data.vehicles_of(uid)]
    show_table(pd.DataFrame(rows))


def view_bill(data, uid):
    months = sorted({s.date[:7] for s in data.sessions if s.customer_id == uid})
    if not months:
        print("  No charging records yet - run a simulation or enter trips.")
        return
    print("  Months with charging: " + ", ".join(months))
    month = get_month("Month to view", months[-1])
    bill = generate_bill(data, uid, month)
    if bill is None:
        print("  No charging in that month.")
        return
    detect_alerts(data, uid, today_str(), month=month)
    print(render_bill(data, bill))


def set_budget(data, uid):
    u = data.get_user(uid)
    u.budget = get_float("Monthly budget (Rs)", 0, 10_000_000, f"{u.budget:.0f}")
    u.target_soc = get_float("Target charge after each trip (%)", 10, 100, f"{u.target_soc:.0f}")
    print("  Saved.")


def history(data, uid):
    rows = [s.to_row() for s in data.sessions if s.customer_id == uid]
    if not rows:
        print("  No charging history yet.")
        return
    df = pd.DataFrame(rows)
    monthly = df.groupby(df["date"].str[:7]).agg(
        sessions=("session_id", "count"), energy_kwh=("grid_kwh", "sum"),
        peak_kwh=("peak_kwh", "sum"), cost=("cost", "sum")).reset_index()
    print("\n  MONTHLY SUMMARY")
    show_table(monthly.rename(columns={"date": "month"}))
    print("\n  LAST 15 SESSIONS")
    show_table(df.tail(15)[["session_id", "date", "vehicle_name", "start_time", "end_time",
                            "soc_start", "soc_end", "grid_kwh", "cost"]])


def view_alerts(data, uid):
    alerts = [a for a in data.alerts if a.customer_id == uid]
    for a in alerts[-30:]:
        print(f"  {a.alert_id} [{a.type}] {a.message}")
    print(f"  ({len(alerts)} alert(s) in total)" if alerts else "  No alerts.")


def show_graphs(data, uid=None):
    paths = plot_all(data, uid)
    if paths:
        print(f"\n  {len(paths)} graph(s) saved in: {os.path.dirname(paths[0])}")


def show_prediction(data, uid):
    res = predict_next_month(data, uid)
    if not res:
        print("  Need at least 3 days of charging data in a month to predict.")
        return
    u, b = data.get_user(uid), res["bill"]
    print(f"\n  Data of {res['month']} -> forecast for {res['target_month']}")
    print(f"  Trend: {res['slope']:+.3f} kWh/day per day")
    print(f"  Predicted consumption : {res['pred_total']:.1f} kWh "
          f"(peak share assumed {res['peak_share'] * 100:.0f}%)")
    print(f"  Estimated monthly bill: {money(b.total)}")
    print(f"  Model accuracy: R2 = {res['r2']:.3f}, RMSE = {res['rmse']:.2f} kWh/day")
    if u.budget > 0:
        print(f"  [WARNING] Predicted bill is above your budget of {money(u.budget)}."
              if b.total > u.budget else f"  Predicted bill is within your budget of {money(u.budget)}.")


def run_simulation(data, vehicles):
    if not vehicles:
        print("  No vehicles available.")
        return
    start = get_date("Simulation start date", date.today().replace(day=1).isoformat())
    days = get_int("Number of days", 30, 180, 30)
    print("  Note: existing records of these vehicles in that period will be replaced.")
    if confirm("Run simulation?"):
        EVSimulator(data).run(vehicles, start, days)


def user_menu(data, uid):
    u = data.get_user(uid)
    for a in [a for a in data.alerts if a.customer_id == uid][-3:]:
        print(f"  [{a.type}] {a.message}")
    run_menu(f"CUSTOMER DASHBOARD - {u.name}", [
        ("View my account", lambda: view_account(data, uid)),
        ("My vehicles", lambda: list_vehicles(data, uid)),
        ("Add a vehicle", lambda: add_vehicle(data, uid)),
        ("Remove a vehicle", lambda: remove_vehicle(data, uid)),
        ("Enter daily driving distance (trip + charging)", lambda: enter_trip(data, uid)),
        ("Charge a vehicle now", lambda: charge_now(data, uid)),
        ("Check battery levels", lambda: battery_levels(data, uid)),
        ("View monthly bill", lambda: view_bill(data, uid)),
        ("Set monthly budget / target charge", lambda: set_budget(data, uid)),
        ("Charging history", lambda: history(data, uid)),
        ("View alerts", lambda: view_alerts(data, uid)),
        ("Graphs", lambda: show_graphs(data, uid)),
        ("Predict next month's demand and bill", lambda: show_prediction(data, uid)),
        ("Run driving simulation (30+ days)", lambda: run_simulation(data, data.vehicles_of(uid))),
        ("Change password", lambda: change_password(data, uid)),
    ], after=lambda: save_all(data))


# ============================================================================
# Admin actions
# ============================================================================
def pick_customer(data, prompt="Select customer"):
    return pick(data.customers(), lambda u: f"{u.user_id} - {u.username} ({u.name})", prompt)


def list_customers(data):
    rows = [{"ID": u.user_id, "Username": u.username, "Name": u.name, "Budget": u.budget,
             "Target %": u.target_soc, "Vehicles": len(data.vehicles_of(u.user_id))}
            for u in data.customers()]
    show_table(pd.DataFrame(rows))


def add_customer(data):
    while True:
        username = get_text("Username")
        if not data.find_user(username):
            break
        print("  Username already exists.")
    pw = get_password("Password (min 4 chars): ")
    while len(pw) < 4:
        pw = get_password("Too short, try again: ")
    user = User(user_id=data.next_id(data.users, "user_id", "C"), username=username,
                password_hash="", name=get_text("Full name"), email=get_text("Email", blank_ok=True),
                budget=get_float("Monthly budget (Rs)", 0, 10_000_000, f"{data.tariff.default_budget:.0f}"),
                target_soc=get_float("Target charge level (%)", 10, 100, 80))
    user.set_password(pw)
    data.users.append(user)
    print(f"  Customer {user.user_id} created.")


def edit_customer(data):
    u = pick_customer(data, "Customer to edit")
    if not u:
        return
    u.name = get_text("Name", u.name)
    u.email = get_text("Email", u.email or "-", blank_ok=True)
    u.budget = get_float("Monthly budget (Rs)", 0, 10_000_000, f"{u.budget:.0f}")
    u.target_soc = get_float("Target SoC (%)", 10, 100, f"{u.target_soc:.0f}")
    print("  Customer updated.")


def delete_customer(data):
    u = pick_customer(data, "Customer to delete")
    if not u or get_text(f"Type DELETE to remove {u.username} and ALL their data", blank_ok=True) != "DELETE":
        return
    uid = u.user_id
    data.users = [x for x in data.users if x.user_id != uid]
    data.vehicles = [x for x in data.vehicles if x.owner_id != uid]
    for name in ("trips", "sessions", "bills", "alerts"):
        setattr(data, name, [x for x in getattr(data, name) if x.customer_id != uid])
    print("  Customer and related records deleted.")


def customers_menu(data):
    run_menu("Manage customers", [
        ("List customers", lambda: list_customers(data)),
        ("Add customer", lambda: add_customer(data)),
        ("Edit customer", lambda: edit_customer(data)),
        ("Delete customer", lambda: delete_customer(data)),
    ], after=lambda: save_all(data))


def manage_tariff(data):
    t, names = data.tariff, data.tariff.names()
    while True:
        print("\n  TARIFF (rates and limits)")
        for i, k in enumerate(names, 1):
            print(f"  {i:>2}. {t.LABELS[k]:<45} = {getattr(t, k):g}")
        s = get_text("Number to edit (blank = done)", blank_ok=True)
        if s == "":
            return
        if not s.isdigit() or not 1 <= int(s) <= len(names):
            print("  Invalid number.")
            continue
        k = names[int(s) - 1]
        hi = 24 if k in ("peak_start", "peak_end") else 1 if k == "charging_eff" else \
            100 if k in ("tax_pct", "peak_share_limit_pct", "low_soc_alert") else None
        setattr(t, k, get_float(t.LABELS[k], 0.05 if k == "charging_eff" else 0, hi, f"{getattr(t, k):g}"))
        print("  Updated. (Bills use the new rates when they are regenerated.)")


def all_vehicles(data):
    rows = []
    for v in data.vehicles:
        o = data.get_user(v.owner_id)
        rows.append({"ID": v.vehicle_id, "Owner": o.username if o else "?", "Name": v.name,
                     "Category": v.category, "Battery kWh": v.battery_kwh, "kWh/km": f"{v.efficiency:.3f}",
                     "Max range km": v.max_range_km, "SoC %": v.soc})
    show_table(pd.DataFrame(rows))


def monitor_charging(data):
    sessions = data.sessions
    if not sessions:
        print("  No charging records.")
        return
    u = pick_customer(data, "Filter by customer")
    if u:
        sessions = [s for s in sessions if s.customer_id == u.user_id]
    month = get_text("Month filter YYYY-MM (blank = all)", blank_ok=True)
    if month:
        sessions = [s for s in sessions if s.date.startswith(month)]
    df = pd.DataFrame([s.to_row() for s in sessions])
    if df.empty:
        print("  No matching records.")
        return
    show_table(df.tail(30)[["session_id", "date", "customer_id", "vehicle_name", "start_time",
                            "end_time", "grid_kwh", "peak_kwh", "cost"]])
    print(f"\n  {len(df)} record(s) | {df['grid_kwh'].sum():,.1f} kWh | cost {money(df['cost'].sum())}")


def admin_bills(data):
    generate_all_bills(data)
    rows = []
    for b in sorted(data.bills, key=lambda b: (b.month, b.customer_id)):
        u = data.get_user(b.customer_id)
        rows.append({"Bill": b.bill_id, "Customer": u.username if u else b.customer_id,
                     "Month": b.month, "Total kWh": b.total_units, "Payable": b.total,
                     "Due date": b.due_date})
    show_table(pd.DataFrame(rows))
    bid = get_text("Bill ID to view in detail (blank = skip)", blank_ok=True)
    if bid:
        bill = next((b for b in data.bills if b.bill_id.lower() == bid.lower()), None)
        print(render_bill(data, bill) if bill else "  Bill not found.")


def backup_menu(data):
    def create():
        print(f"  Backup created: {storage.backup_data(data)}")

    def restore():
        name = pick(storage.list_backups(), lambda b: b, "Backup to restore")
        if name and confirm(f"Restore '{name}'? Current data will be replaced"):
            storage.backup_data(data, "pre_restore")
            storage.restore_backup(name)
            fresh = load_all()
            data.__dict__.update(fresh.__dict__)
            print("  Restored.")

    run_menu("Backup and restore", [("Create backup", create), ("Restore a backup", restore)])


DEMO = [  # username, name, budget, target%, [(vehicle, category, kWh, kWh/km, charger kW)]
    ("ali", "Ali Khan", 40000.0, 80.0,
     [("Nissan Leaf", "Hatchback", 40.0, 0.17, 7.4), ("Tesla Model 3", "Sedan", 60.0, 0.15, 11.0)]),
    ("sara", "Sara Ahmed", 15000.0, 90.0, [("Hyundai Kona", "SUV", 64.0, 0.16, 11.0)]),
    ("usman", "Usman Raza", 20000.0, 45.0,
     [("Ather Scooter", "Scooter", 3.7, 0.035, 0.7), ("MG ZS EV", "SUV", 51.0, 0.21, 7.0)]),
]


def load_demo(data):
    vehicles = []
    for username, name, budget, target, cars in DEMO:
        u = data.find_user(username)
        if not u:
            u = User(user_id=data.next_id(data.users, "user_id", "C"), username=username,
                     password_hash="", name=name, email=f"{username}@example.com",
                     budget=budget, target_soc=target)
            u.set_password("pass123")
            data.users.append(u)
        have = {v.name for v in data.vehicles_of(u.user_id)}
        for cn, cat, batt, eff, chg in cars:
            if cn not in have:
                data.vehicles.append(Vehicle(
                    vehicle_id=data.next_id(data.vehicles, "vehicle_id", "V"), owner_id=u.user_id,
                    name=cn, category=cat, battery_kwh=batt, efficiency=eff, charger_kw=chg, soc=target))
        vehicles += data.vehicles_of(u.user_id)
    print("  Demo customers ready (password: pass123). Running a 30-day simulation...")
    EVSimulator(data, seed=42).run(vehicles, date.today().replace(day=1), 30)


def clear_activity(data):
    if get_text("Type CLEAR to delete all trips, charging, bills and alerts", blank_ok=True) != "CLEAR":
        print("  Cancelled.")
        return
    storage.backup_data(data, "pre_clear")
    data.trips, data.sessions, data.bills, data.alerts = [], [], [], []
    for v in data.vehicles:
        o = data.get_user(v.owner_id)
        v.soc = o.target_soc if o else 80.0
    print("  Activity data cleared (a backup was created first).")


def admin_menu(data, uid):
    run_menu("ADMIN DASHBOARD", [
        ("Manage customers (list / add / edit / delete)", lambda: customers_menu(data)),
        ("Manage tariff (rates and limits)", lambda: manage_tariff(data)),
        ("View all vehicles", lambda: all_vehicles(data)),
        ("Monitor charging records", lambda: monitor_charging(data)),
        ("View customer bills", lambda: admin_bills(data)),
        ("Consolidated report", lambda: consolidated_report(data)),
        ("Run driving simulation (all vehicles)", lambda: run_simulation(data, data.vehicles)),
        ("Network graphs", lambda: show_graphs(data)),
        ("Backup and restore", lambda: backup_menu(data)),
        ("Load demo data (3 customers + 30-day simulation)", lambda: load_demo(data)),
        ("Clear all activity data", lambda: clear_activity(data)),
        ("Change my password", lambda: change_password(data, uid)),
    ], after=lambda: save_all(data))


# ============================================================================
# Entry point
# ============================================================================
def main():
    data = load_all()
    print("=" * 62)
    print("   SMART EV CHARGING, BILLING AND DEMAND PREDICTION SYSTEM")
    print("=" * 62)
    try:
        while True:
            c = input("\n 1. Login\n 0. Exit\nChoose: ").strip()
            if c == "0":
                break
            if c != "1":
                print("  Invalid choice.")
                continue
            user = login(data)
            if not user:
                print("  Too many failed attempts.")
                continue
            (admin_menu if user.is_admin else user_menu)(data, user.user_id)
            save_all(data)
            print("\nLogged out.")
    except (EOFError, KeyboardInterrupt):
        print("\nInterrupted - saving data.")
    finally:
        save_all(data)
    print("Goodbye! All data is saved in the 'data' folder.")


if __name__ == "__main__":
    main()
