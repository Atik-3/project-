"""utils.py - input validation and small helper functions."""
import getpass
from datetime import date, datetime

import pandas as pd


# ---------- formatting ----------
def money(x):
    return f"Rs {x:,.2f}"


def hr_str(h):
    """Hour as float (18.5) -> '18:30'."""
    m = int(round(h * 60)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def today_str():
    return date.today().isoformat()


def now_ts():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def show_table(df, rename=None):
    if df is None or df.empty:
        print("  (no records)")
        return
    if rename:
        df = df.rename(columns=rename)
    print(df.to_string(index=False, float_format=lambda v: f"{v:,.2f}"))


# ---------- input ----------
def get_text(prompt, default=None, blank_ok=False):
    while True:
        suffix = f" [{default}]" if default is not None else ""
        s = input(f"{prompt}{suffix}: ").strip()
        if s == "" and default is not None:
            return str(default)
        if s == "" and not blank_ok:
            print("  Input required.")
            continue
        return s


def get_float(prompt, lo=None, hi=None, default=None):
    while True:
        try:
            v = float(get_text(prompt, default))
        except ValueError:
            print("  Please enter a number.")
            continue
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            print(f"  Value must be between {lo} and {hi}.")
            continue
        return v


def get_int(prompt, lo=None, hi=None, default=None):
    return int(get_float(prompt, lo, hi, default))


def get_date(prompt, default=None):
    while True:
        s = get_text(prompt + " (YYYY-MM-DD)", default)
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except ValueError:
            print("  Invalid date.")


def get_month(prompt, default=None):
    while True:
        s = get_text(prompt + " (YYYY-MM)", default)
        try:
            datetime.strptime(s, "%Y-%m")
            return s
        except ValueError:
            print("  Invalid month.")


def get_time(prompt):
    """Hour as float, or None if left blank (= automatic)."""
    while True:
        s = get_text(prompt + " (HH:MM, blank = automatic)", blank_ok=True)
        if s == "":
            return None
        try:
            t = datetime.strptime(s, "%H:%M")
            return t.hour + t.minute / 60
        except ValueError:
            print("  Use 24-hour format like 19:30.")


def get_password(prompt="Password: "):
    try:
        return getpass.getpass(prompt)
    except Exception:
        return input(prompt)


def confirm(prompt):
    return input(f"{prompt} (y/n): ").strip().lower() in ("y", "yes")


def pick(items, label_fn, prompt="Choose number"):
    """Show a numbered list and return the chosen item (None = cancel)."""
    if not items:
        print("  Nothing to choose from.")
        return None
    for i, it in enumerate(items, 1):
        print(f"  {i:>2}. {label_fn(it)}")
    n = get_int(prompt + " (0 = cancel)", 0, len(items))
    return items[n - 1] if n else None


def run_menu(title, items, after=None):
    """items = [(label, function), ...]. `after` runs after every action (e.g. save)."""
    while True:
        print(f"\n===== {title} =====")
        for i, (label, _) in enumerate(items, 1):
            print(f" {i:>2}. {label}")
        print("  0. Back / Logout")
        c = input("Choose: ").strip()
        if c == "0":
            return
        if c.isdigit() and 1 <= int(c) <= len(items):
            try:
                items[int(c) - 1][1]()
            except (EOFError, KeyboardInterrupt):
                raise
            except Exception as e:  # keep the program alive
                print(f"[ERROR] {type(e).__name__}: {e}")
            if after:
                after()
        else:
            print("  Invalid choice.")
