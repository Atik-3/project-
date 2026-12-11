"""tariff.py - charging tariff: peak/off-peak rates, slab surcharges, fixed charge, tax."""
import calendar
from dataclasses import dataclass, fields
from datetime import date, timedelta


@dataclass
class Tariff:
    peak_rate: float = 48.0          # Rs per kWh
    offpeak_rate: float = 36.0
    peak_start: float = 18.0         # peak window (hours, 0-24)
    peak_end: float = 22.0
    slab1_limit: float = 200.0       # units per month
    slab2_limit: float = 500.0
    slab1_adder: float = 0.0         # extra Rs per unit inside each slab
    slab2_adder: float = 3.0
    slab3_adder: float = 6.0
    fixed_charge: float = 500.0      # Rs per month
    tax_pct: float = 17.0
    charging_eff: float = 0.90       # grid -> battery efficiency
    low_soc_alert: float = 20.0      # %
    daily_charge_limit_kwh: float = 60.0
    peak_share_limit_pct: float = 50.0
    default_budget: float = 20000.0
    bill_due_days: float = 15.0

    LABELS = {
        "peak_rate": "Peak rate (Rs per kWh)",
        "offpeak_rate": "Off-peak rate (Rs per kWh)",
        "peak_start": "Peak window start hour (0-24)",
        "peak_end": "Peak window end hour (0-24)",
        "slab1_limit": "Slab 1 upper limit (units per month)",
        "slab2_limit": "Slab 2 upper limit (units per month)",
        "slab1_adder": "Slab 1 surcharge (Rs per unit)",
        "slab2_adder": "Slab 2 surcharge (Rs per unit)",
        "slab3_adder": "Slab 3 surcharge (Rs per unit)",
        "fixed_charge": "Fixed monthly charge (Rs)",
        "tax_pct": "Tax (%)",
        "charging_eff": "Charging efficiency (0-1)",
        "low_soc_alert": "Low battery alert below (%)",
        "daily_charge_limit_kwh": "Daily charging limit per customer (kWh)",
        "peak_share_limit_pct": "Alert if peak share exceeds (%)",
        "default_budget": "Default monthly budget (Rs)",
        "bill_due_days": "Bill due days after month end",
    }

    @classmethod
    def names(cls):
        return [f.name for f in fields(cls)]

    # ---- rate lookup ----
    def is_peak(self, hour):
        s, e = self.peak_start, self.peak_end
        return (s <= hour < e) if s < e else (hour >= s or hour < e)

    def rate_at(self, hour):
        """Energy rate (Rs/kWh) that applies at a given hour of the day."""
        return self.peak_rate if self.is_peak(hour) else self.offpeak_rate

    def peak_share(self, start_hour, duration_h):
        """Fraction of a charging session (0-1) that falls inside peak hours."""
        total_min = max(1, int(round(duration_h * 60)))
        peak_min = sum(1 for m in range(total_min) if self.is_peak((start_hour + m / 60) % 24))
        return peak_min / total_min

    def energy_cost(self, peak_kwh, off_kwh):
        return peak_kwh * self.peak_rate + off_kwh * self.offpeak_rate

    def slab_surcharge(self, units):
        """Progressive surcharge: each slab of units has its own extra rate."""
        u1 = min(units, self.slab1_limit)
        u2 = min(max(units - self.slab1_limit, 0.0), max(self.slab2_limit - self.slab1_limit, 0.0))
        u3 = max(units - self.slab2_limit, 0.0)
        return u1 * self.slab1_adder + u2 * self.slab2_adder + u3 * self.slab3_adder

    def due_date(self, month):
        y, m = int(month[:4]), int(month[5:])
        last = date(y, m, calendar.monthrange(y, m)[1])
        return (last + timedelta(days=int(self.bill_due_days))).isoformat()
