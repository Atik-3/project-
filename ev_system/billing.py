"""billing.py - bill computation and consolidated reports."""
import os
from datetime import datetime

import pandas as pd

from models import Bill
from storage import REPORT_DIR
from utils import money, now_ts, today_str


class BillingEngine:
    """Turns peak / off-peak units into a Bill using a Tariff."""

    def __init__(self, tariff):
        self.tariff = tariff

    def calculate(self, peak, off, customer_id="", month="", bill_id=""):
        t = self.tariff
        energy = t.energy_cost(peak, off)
        slab = t.slab_surcharge(peak + off)
        tax = (energy + slab + t.fixed_charge) * t.tax_pct / 100
        return Bill(bill_id=bill_id, customer_id=customer_id, month=month,
                    peak_units=peak, offpeak_units=off, total_units=peak + off,
                    peak_charge=peak * t.peak_rate, offpeak_charge=off * t.offpeak_rate,
                    slab_charge=slab, fixed_charge=t.fixed_charge, tax=tax,
                    total=energy + slab + t.fixed_charge + tax,
                    due_date=t.due_date(month) if month else "")


def generate_bill(data, cust_id, month):
    """Create (or refresh) a customer's bill for `month`. Returns a Bill or None."""
    rows = [s for s in data.sessions if s.customer_id == cust_id and s.date.startswith(month)]
    if not rows:
        return None
    old = next((b for b in data.bills if b.customer_id == cust_id and b.month == month), None)
    bill_id = old.bill_id if old else data.next_id(data.bills, "bill_id", "B", 5)
    data.bills = [b for b in data.bills if not (b.customer_id == cust_id and b.month == month)]
    bill = BillingEngine(data.tariff).calculate(
        sum(s.peak_kwh for s in rows), sum(s.offpeak_kwh for s in rows), cust_id, month, bill_id)
    bill.generated_on = today_str()
    data.bills.append(bill)
    return bill


def generate_all_bills(data):
    for cid, month in sorted({(s.customer_id, s.date[:7]) for s in data.sessions}):
        if data.get_user(cid):
            generate_bill(data, cid, month)


def month_km(data, cust_id, month):
    return sum(t.distance_km for t in data.trips
               if t.customer_id == cust_id and t.date.startswith(month))


def render_bill(data, bill):
    """Printable bill as a string."""
    t, user = data.tariff, data.get_user(bill.customer_id)
    km = month_km(data, bill.customer_id, bill.month)
    line = "=" * 56
    subtotal = bill.peak_charge + bill.offpeak_charge + bill.slab_charge + bill.fixed_charge
    out = ["", line, "            ELECTRICITY BILL - EV CHARGING", line,
           f" Customer : {user.name if user else bill.customer_id} ({bill.customer_id})",
           f" Month    : {bill.month}      Bill ID: {bill.bill_id}",
           f" Due date : {bill.due_date or t.due_date(bill.month)}", "-" * 56,
           f" Peak units      : {bill.peak_units:>10,.2f} kWh",
           f" Off-peak units  : {bill.offpeak_units:>10,.2f} kWh",
           f" TOTAL UNITS     : {bill.total_units:>10,.2f} kWh", "-" * 56,
           f" Peak charge  (@ {t.peak_rate:.2f}) : {money(bill.peak_charge):>16}",
           f" Off-peak charge (@ {t.offpeak_rate:.2f}): {money(bill.offpeak_charge):>16}",
           f" Slab surcharge       : {money(bill.slab_charge):>16}",
           f" Fixed charge         : {money(bill.fixed_charge):>16}",
           f" Sub-total            : {money(subtotal):>16}",
           f" Tax ({t.tax_pct:.1f}%)         : {money(bill.tax):>16}", "-" * 56,
           f" FINAL PAYABLE AMOUNT : {money(bill.total):>16}"]
    if km > 0:
        out.append(f" Distance driven      : {km:>12,.1f} km")
        out.append(f" Cost per km          : {money(bill.total / km):>16}")
    out.append(line)
    if user and user.budget > 0:
        diff = bill.total - user.budget
        out.append(f" [WARNING] Over your budget of {money(user.budget)} by {money(diff)}."
                   if diff > 0 else
                   f" Within your budget of {money(user.budget)} ({money(-diff)} remaining).")
    return "\n".join(out)


def consolidated_report(data):
    """Network-wide report: totals, top vehicles, per-customer summary. Saved to reports/."""
    generate_all_bills(data)
    ch = pd.DataFrame([s.to_row() for s in data.sessions], columns=data.sessions[0].columns()
                      if data.sessions else None)
    if ch.empty:
        print("  No charging data yet.")
        return
    total_kwh = ch["grid_kwh"].sum()
    total_km = sum(t.distance_km for t in data.trips)
    revenue = sum(b.total for b in data.bills)
    lines = ["=" * 60, " CONSOLIDATED REPORT - SMART EV CHARGING NETWORK",
             f" Generated: {datetime.now():%Y-%m-%d %H:%M}", "=" * 60,
             f" Customers              : {len(data.customers())}",
             f" Vehicles               : {len(data.vehicles)}",
             f" Total electricity used : {total_kwh:,.1f} kWh",
             f" Total distance driven  : {total_km:,.1f} km",
             f" Total revenue (bills)  : {money(revenue)}",
             f" Peak charging share    : {ch['peak_kwh'].sum() / total_kwh * 100:.1f}%",
             f" Network efficiency     : {(total_kwh / total_km if total_km else 0):.3f} kWh/km",
             "", " TOP 5 ENERGY-CONSUMING VEHICLES"]
    top = ch.groupby(["vehicle_id", "vehicle_name"])["grid_kwh"].sum().nlargest(5)
    for (vid, name), kwh in top.items():
        lines.append(f"   {vid} {name:<22} {kwh:>10,.1f} kWh")
    rows = [{"customer": u.username,
             "vehicles": len(data.vehicles_of(u.user_id)),
             "km": sum(t.distance_km for t in data.trips if t.customer_id == u.user_id),
             "kwh": sum(s.grid_kwh for s in data.sessions if s.customer_id == u.user_id),
             "billed": sum(b.total for b in data.bills if b.customer_id == u.user_id)}
            for u in data.customers()]
    per = pd.DataFrame(rows)
    lines += ["", " PER-CUSTOMER SUMMARY", per.to_string(index=False, float_format=lambda v: f"{v:,.2f}")]
    text = "\n".join(lines)
    print("\n" + text)
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"consolidated_{now_ts()}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"\n  Report saved: {path}")
