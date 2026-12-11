"""simulation.py - trips, state-of-charge tracking, charging kWh and alert detection."""
import random
from datetime import timedelta

import pandas as pd

from billing import generate_bill
from models import Alert, ChargingSession, Trip
from utils import money, show_table

DAILY_KM = {"Scooter": 25, "Hatchback": 45, "Sedan": 55, "SUV": 65, "Van": 90}


# ---------- alerts ----------
def add_alert(data, day, cust_id, veh_id, typ, msg, replace_prefix=None, verbose=True):
    """Record an alert. Identical alerts are not repeated; `replace_prefix` swaps an old one."""
    if replace_prefix:
        data.alerts = [a for a in data.alerts if not (
            a.customer_id == cust_id and a.type == typ and a.message.startswith(replace_prefix))]
    elif any(a.customer_id == cust_id and a.vehicle_id == veh_id and a.type == typ
             and a.message == msg for a in data.alerts):
        return
    data.alerts.append(Alert(alert_id=data.next_id(data.alerts, "alert_id", "AL", 5), date=day,
                             customer_id=cust_id, vehicle_id=veh_id, type=typ, message=msg))
    if verbose:
        print(f"  [ALERT - {typ}] {msg}")


def detect_alerts(data, cust_id, day, trip=None, month=None, verbose=True):
    """Check the alert rules and record whatever is triggered.
    - trip given  : range exceeded, low battery, excess daily charging
    - month given : budget exceeded, too much peak-hour charging (needs the month's bill)"""
    t = data.tariff
    if trip:
        if trip.requested_km > trip.distance_km + 1e-9:
            add_alert(data, day, cust_id, trip.vehicle_id, "RANGE_EXCEEDED",
                      f"{day}: Trip of {trip.requested_km:.1f} km is more than the range left in "
                      f"{trip.vehicle_name}. Trip limited to {trip.distance_km:.1f} km.",
                      verbose=verbose)
        if trip.soc_after < t.low_soc_alert:
            add_alert(data, day, cust_id, trip.vehicle_id, "LOW_BATTERY",
                      f"{day}: {trip.vehicle_name} battery is low ({trip.soc_after:.1f}%).",
                      verbose=verbose)
        day_kwh = sum(s.grid_kwh for s in data.sessions
                      if s.customer_id == cust_id and s.date == day)
        if day_kwh > t.daily_charge_limit_kwh:
            add_alert(data, day, cust_id, "", "EXCESS_CHARGING",
                      f"{day}: Charged {day_kwh:.1f} kWh today, above the daily limit of "
                      f"{t.daily_charge_limit_kwh:.0f} kWh.",
                      replace_prefix=f"{day}: Charged", verbose=verbose)
    if month:
        bill = next((b for b in data.bills if b.customer_id == cust_id and b.month == month), None)
        user = data.get_user(cust_id)
        if bill and user and user.budget > 0 and bill.total > user.budget:
            add_alert(data, day, cust_id, "", "BUDGET_EXCEEDED",
                      f"[{month}] Bill {money(bill.total)} exceeds your budget {money(user.budget)}.",
                      replace_prefix=f"[{month}] Bill", verbose=verbose)
        if bill and bill.total_units > 0:
            share = bill.peak_units / bill.total_units * 100
            if share > t.peak_share_limit_pct:
                add_alert(data, day, cust_id, "", "HIGH_PEAK_SHARE",
                          f"[{month}] {share:.0f}% of your charging was in peak hours "
                          f"(limit {t.peak_share_limit_pct:.0f}%).",
                          replace_prefix=f"[{month}] ", verbose=verbose)


# ---------- simulator ----------
class EVSimulator:
    """Drives vehicles, tracks their battery and charges them back up."""

    def __init__(self, data, seed=None):
        self.data = data
        self.rng = random.Random(seed)

    def auto_start_hour(self):
        r = self.rng.random()
        if r < 0.45:
            return self.rng.uniform(18, 21.5)    # evening (mostly peak)
        if r < 0.85:
            return self.rng.uniform(22, 23.9)    # night (off-peak)
        return self.rng.uniform(0, 5)            # early morning (off-peak)

    def random_distance(self, category, day):
        mean = DAILY_KM.get(category, 50) * (0.7 if day.weekday() >= 5 else 1.0)
        if self.rng.random() < 0.08:
            return 0.0                           # day off
        km = max(0.0, self.rng.gauss(mean, mean * 0.3))
        if self.rng.random() < 0.05:
            km *= 2.5                            # occasional long trip
        return round(km, 1)

    def charge(self, vehicle, day, start_hour, target):
        """Charge a vehicle to `target` % and record the session (None if not needed)."""
        d = self.data
        session = ChargingSession.plan(d.next_id(d.sessions, "session_id", "S", 6),
                                       vehicle, day, start_hour, target, d.tariff)
        if session:
            d.sessions.append(session)
            vehicle.soc = session.soc_end
        return session

    def drive_and_charge(self, vehicle, day, distance, start_hour=None, verbose=True):
        """Drive, update the battery, raise alerts, then recharge to the owner's target SoC."""
        d = self.data
        owner = d.get_user(vehicle.owner_id)
        target = owner.target_soc if owner else 80.0
        soc_before = vehicle.soc
        km, used = vehicle.drive(distance)
        trip = Trip(date=day, customer_id=vehicle.owner_id, vehicle_id=vehicle.vehicle_id,
                    vehicle_name=vehicle.name, category=vehicle.category, requested_km=distance,
                    distance_km=km, energy_used_kwh=used, soc_before=soc_before,
                    soc_after=vehicle.soc)
        d.trips.append(trip)
        session = None
        if vehicle.soc < target - 1e-9:
            if start_hour is None:
                start_hour = self.auto_start_hour()
            session = self.charge(vehicle, day, start_hour, target)
        detect_alerts(d, vehicle.owner_id, day, trip=trip, verbose=verbose)
        return trip, session

    def run(self, vehicles, start, days):
        """Simulate `days` days for the given vehicles, then create the monthly bills."""
        d = self.data
        end = start + timedelta(days=days - 1)
        s_iso, e_iso = start.isoformat(), end.isoformat()
        vids = {v.vehicle_id for v in vehicles}
        owners = {v.owner_id for v in vehicles}

        # replace old records of these vehicles in the period
        d.trips = [t for t in d.trips if not (t.vehicle_id in vids and s_iso <= t.date <= e_iso)]
        d.sessions = [s for s in d.sessions if not (s.vehicle_id in vids and s_iso <= s.date <= e_iso)]
        d.alerts = [a for a in d.alerts if not (
            s_iso <= a.date <= e_iso and (a.vehicle_id in vids or a.customer_id in owners))]
        for v in vehicles:
            owner = d.get_user(v.owner_id)
            v.soc = owner.target_soc if owner else 80.0

        for i in range(days):
            day = start + timedelta(days=i)
            for v in vehicles:
                self.drive_and_charge(v, day.isoformat(), self.random_distance(v.category, day),
                                      verbose=False)

        months = sorted({(start + timedelta(days=i)).isoformat()[:7] for i in range(days)})
        for cid in owners:
            for m in months:
                if generate_bill(d, cid, m):
                    detect_alerts(d, cid, e_iso, month=m, verbose=False)
        self.print_summary(vehicles, s_iso, e_iso)

    def print_summary(self, vehicles, s_iso, e_iso):
        d = self.data
        rows = []
        for v in vehicles:
            km = sum(t.distance_km for t in d.trips
                     if t.vehicle_id == v.vehicle_id and s_iso <= t.date <= e_iso)
            kwh = sum(s.grid_kwh for s in d.sessions
                      if s.vehicle_id == v.vehicle_id and s_iso <= s.date <= e_iso)
            rows.append({"vehicle": f"{v.name} ({v.vehicle_id})", "distance_km": km, "grid_kwh": kwh})
        print(f"\nSimulation complete: {s_iso} to {e_iso}, {len(vehicles)} vehicle(s).")
        show_table(pd.DataFrame(rows))
        counts = {}
        for a in d.alerts:
            if s_iso <= a.date <= e_iso:
                counts[a.type] = counts.get(a.type, 0) + 1
        print("Alerts: " + (", ".join(f"{k}: {n}" for k, n in sorted(counts.items())) or "none"))
