"""storage.py - all CSV read/write operations and backups.

data/
  users.csv  vehicles.csv  trips.csv  alerts.csv  tariff.csv
  charging_logs/YYYY-MM.csv     (one file per month)
  bills/YYYY-MM.csv             (one file per month)
"""
import csv
import os
import shutil
from dataclasses import asdict

from models import Alert, Bill, ChargingSession, Trip, User, Vehicle
from tariff import Tariff
from utils import now_ts

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(DATA_DIR, "charging_logs")
BILL_DIR = os.path.join(DATA_DIR, "bills")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
GRAPH_DIR = os.path.join(BASE_DIR, "graphs")
REPORT_DIR = os.path.join(BASE_DIR, "reports")


# ---------- the in-memory database ----------
class Data:
    """Everything the program works on, loaded from the CSV files."""

    def __init__(self):
        self.users, self.vehicles, self.trips = [], [], []
        self.sessions, self.bills, self.alerts = [], [], []
        self.tariff = Tariff()

    def get_user(self, uid):
        return next((u for u in self.users if u.user_id == uid), None)

    def find_user(self, username):
        return next((u for u in self.users if u.username.lower() == username.lower()), None)

    def customers(self):
        return [u for u in self.users if not u.is_admin]

    def vehicles_of(self, uid):
        return [v for v in self.vehicles if v.owner_id == uid]

    def next_id(self, items, attr, prefix, width=3):
        mx = 0
        for it in items:
            try:
                mx = max(mx, int(getattr(it, attr)[len(prefix):]))
            except ValueError:
                pass
        return f"{prefix}{mx + 1:0{width}d}"


# ---------- low-level CSV helpers ----------
def _read(path, cls):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [cls.from_row(r) for r in csv.DictReader(f)]


def _write(path, cls, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cls.columns())
        w.writeheader()
        for r in rows:
            row = r.to_row()
            w.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})
    os.replace(tmp, path)


def _read_folder(folder, cls):
    if not os.path.isdir(folder):
        return []
    rows = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".csv"):
            rows += _read(os.path.join(folder, name), cls)
    return rows


def _write_folder(folder, cls, rows, month_of):
    """One CSV per month; files of months that no longer have rows are deleted."""
    by_month = {}
    for r in rows:
        by_month.setdefault(month_of(r), []).append(r)
    for month, items in by_month.items():
        _write(os.path.join(folder, f"{month}.csv"), cls, items)
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.endswith(".csv") and name[:-4] not in by_month:
                os.remove(os.path.join(folder, name))


# ---------- load / save per table ----------
def load_users():
    return _read(os.path.join(DATA_DIR, "users.csv"), User)


def save_users(users):
    _write(os.path.join(DATA_DIR, "users.csv"), User, users)


def load_vehicles():
    return _read(os.path.join(DATA_DIR, "vehicles.csv"), Vehicle)


def save_vehicles(vehicles):
    _write(os.path.join(DATA_DIR, "vehicles.csv"), Vehicle, vehicles)


def load_trips():
    return _read(os.path.join(DATA_DIR, "trips.csv"), Trip)


def save_trips(trips):
    _write(os.path.join(DATA_DIR, "trips.csv"), Trip, trips)


def load_alerts():
    return _read(os.path.join(DATA_DIR, "alerts.csv"), Alert)


def save_alerts(alerts):
    _write(os.path.join(DATA_DIR, "alerts.csv"), Alert, alerts)


def load_logs():
    return _read_folder(LOG_DIR, ChargingSession)


def save_logs(sessions):
    _write_folder(LOG_DIR, ChargingSession, sessions, lambda s: s.date[:7])


def load_bills():
    return _read_folder(BILL_DIR, Bill)


def save_bills(bills):
    _write_folder(BILL_DIR, Bill, bills, lambda b: b.month)


def load_tariff():
    t, path = Tariff(), os.path.join(DATA_DIR, "tariff.csv")
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("key") in Tariff.names():
                    try:
                        setattr(t, r["key"], float(r["value"]))
                    except ValueError:
                        pass
    return t


def save_tariff(tariff):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "tariff.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "value", "description"])
        for k, v in asdict(tariff).items():
            w.writerow([k, v, Tariff.LABELS[k]])


# ---------- everything at once ----------
def load_all():
    d = Data()
    d.users, d.vehicles, d.trips = load_users(), load_vehicles(), load_trips()
    d.sessions, d.bills, d.alerts = load_logs(), load_bills(), load_alerts()
    d.tariff = load_tariff()
    if not any(u.is_admin for u in d.users):
        d.users.append(User(user_id="A001", username="admin", role="admin", name="Administrator",
                            password_hash=User.make_hash("admin123"), target_soc=0.0))
        print("[INFO] Default admin created -> username: admin  password: admin123")
    save_all(d)
    return d


def save_all(d):
    try:
        save_users(d.users)
        save_vehicles(d.vehicles)
        save_trips(d.trips)
        save_alerts(d.alerts)
        save_logs(d.sessions)
        save_bills(d.bills)
        save_tariff(d.tariff)
    except PermissionError:
        print("[WARN] Could not save - close the CSV files if they are open in Excel.")


# ---------- backups ----------
def backup_data(data, tag="backup"):
    save_all(data)
    dest = os.path.join(BACKUP_DIR, f"{tag}_{now_ts()}")
    shutil.copytree(DATA_DIR, dest)
    return dest


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    return sorted(d for d in os.listdir(BACKUP_DIR) if os.path.isdir(os.path.join(BACKUP_DIR, d)))


def restore_backup(name):
    """Replace the data folder with a backup. Caller should call load_all() afterwards."""
    src = os.path.join(BACKUP_DIR, name)
    shutil.rmtree(DATA_DIR, ignore_errors=True)
    shutil.copytree(src, DATA_DIR)
