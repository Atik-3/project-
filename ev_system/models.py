"""models.py - core data classes (every class can turn itself into a CSV row)."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass, fields

from utils import hr_str, money


class Record:
    """Base class: converts an object to / from a CSV row."""

    @classmethod
    def columns(cls):
        return [f.name for f in fields(cls)]

    @classmethod
    def from_row(cls, row):
        kwargs = {}
        for f in fields(cls):
            v = row.get(f.name) or ""
            if f.type is float:
                try:
                    v = float(v)
                except ValueError:
                    v = 0.0
            kwargs[f.name] = v if f.type is float else str(v)
        return cls(**kwargs)

    def to_row(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class User(Record):
    user_id: str
    username: str
    password_hash: str
    role: str = "customer"          # "admin" or "customer"
    name: str = ""
    email: str = ""
    budget: float = 0.0             # monthly budget (Rs)
    target_soc: float = 80.0        # charge up to this % after each trip

    @property
    def is_admin(self):
        return self.role == "admin"

    @staticmethod
    def make_hash(password):
        salt = secrets.token_hex(8)
        return f"{salt}${hashlib.sha256((salt + password).encode()).hexdigest()}"

    def set_password(self, password):
        self.password_hash = self.make_hash(password)

    def check_password(self, password):
        salt, _, stored = self.password_hash.partition("$")
        calc = hashlib.sha256((salt + password).encode()).hexdigest()
        return hmac.compare_digest(calc, stored)


@dataclass
class Vehicle(Record):
    vehicle_id: str
    owner_id: str
    name: str
    category: str
    battery_kwh: float
    efficiency: float               # kWh per km
    charger_kw: float
    max_range_km: float = 0.0
    soc: float = 80.0               # state of charge, %

    def __post_init__(self):
        if self.max_range_km <= 0 and self.efficiency > 0:
            self.max_range_km = self.battery_kwh / self.efficiency

    def energy_available(self):
        return self.soc / 100 * self.battery_kwh

    def remaining_range(self):
        return self.energy_available() / self.efficiency

    def energy_to_reach(self, target_soc):
        return (target_soc - self.soc) / 100 * self.battery_kwh

    def drive(self, distance):
        """Drive up to `distance` km (limited by remaining range). Returns (km, kWh used)."""
        km = min(distance, self.remaining_range())
        used = km * self.efficiency
        self.soc = max(0.0, self.soc - used / self.battery_kwh * 100)
        return km, used


@dataclass
class Trip(Record):
    date: str
    customer_id: str
    vehicle_id: str
    vehicle_name: str
    category: str
    requested_km: float
    distance_km: float
    energy_used_kwh: float
    soc_before: float
    soc_after: float


@dataclass
class ChargingSession(Record):
    session_id: str
    date: str
    customer_id: str
    vehicle_id: str
    vehicle_name: str
    category: str
    start_time: str
    end_time: str
    duration_h: float
    soc_start: float
    soc_end: float
    grid_kwh: float
    peak_kwh: float
    offpeak_kwh: float
    cost: float

    @classmethod
    def plan(cls, session_id, vehicle, day, start_hour, target_soc, tariff):
        """Work out a session that charges `vehicle` to `target_soc`. None if not needed."""
        if vehicle.soc >= target_soc - 1e-9:
            return None
        grid = vehicle.energy_to_reach(target_soc) / tariff.charging_eff
        duration = grid / vehicle.charger_kw
        share = tariff.peak_share(start_hour, duration)
        peak, off = grid * share, grid * (1 - share)
        return cls(session_id=session_id, date=day, customer_id=vehicle.owner_id,
                   vehicle_id=vehicle.vehicle_id, vehicle_name=vehicle.name,
                   category=vehicle.category, start_time=hr_str(start_hour),
                   end_time=hr_str(start_hour + duration), duration_h=duration,
                   soc_start=vehicle.soc, soc_end=target_soc, grid_kwh=grid,
                   peak_kwh=peak, offpeak_kwh=off, cost=tariff.energy_cost(peak, off))

    def describe(self):
        return (f"  Charging {self.session_id}: {self.start_time} -> {self.end_time} "
                f"({self.duration_h:.2f} h)\n"
                f"    SoC {self.soc_start:.1f}% -> {self.soc_end:.1f}% | grid {self.grid_kwh:.2f} kWh "
                f"(peak {self.peak_kwh:.2f}, off-peak {self.offpeak_kwh:.2f}) | {money(self.cost)}")


@dataclass
class Bill(Record):
    bill_id: str = ""
    customer_id: str = ""
    month: str = ""
    peak_units: float = 0.0
    offpeak_units: float = 0.0
    total_units: float = 0.0
    peak_charge: float = 0.0
    offpeak_charge: float = 0.0
    slab_charge: float = 0.0
    fixed_charge: float = 0.0
    tax: float = 0.0
    total: float = 0.0
    due_date: str = ""
    generated_on: str = ""


@dataclass
class Alert(Record):
    alert_id: str
    date: str
    customer_id: str
    vehicle_id: str
    type: str
    message: str
