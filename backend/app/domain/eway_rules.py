"""Pure E-Way Bill rules: validity, vehicle number, pincode, and distance math."""

from __future__ import annotations

import math
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
VEHICLE_NO_RE = re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$")
PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")
TRANSPORTER_ID_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{13}$")


def normalise_vehicle_no(raw: str) -> str:
    """Remove spaces and hyphens and uppercase a vehicle registration number."""
    return re.sub(r"[\s\-]+", "", raw.strip()).upper()


def is_valid_vehicle_no(raw: str) -> bool:
    """Validate Indian vehicle registration format after normalization."""
    return VEHICLE_NO_RE.fullmatch(normalise_vehicle_no(raw)) is not None


def is_valid_pincode(pin: str) -> bool:
    """Validate a 6-digit Indian PIN code."""
    return PINCODE_RE.fullmatch(pin.strip()) is not None


def compute_ewb_validity_days(distance_km: int, km_per_day: int) -> int:
    """Compute EWB validity days per Rule 138(10): max(1, ceil(distance / km_per_day))."""
    if distance_km < 0 or km_per_day <= 0:
        raise ValueError("distance_km must be >= 0 and km_per_day must be > 0")
    if distance_km == 0:
        return 1
    return max(1, (distance_km + km_per_day - 1) // km_per_day)


def compute_ewb_valid_upto_ist(
    generated_at_ist: datetime,
    distance_km: int,
    km_per_day: int,
) -> datetime:
    """Compute exact expiry timestamp (23:59:59 IST on generation_date + days)."""
    local_dt = (
        generated_at_ist.astimezone(IST)
        if generated_at_ist.tzinfo
        else generated_at_ist.replace(tzinfo=IST)
    )
    days = compute_ewb_validity_days(distance_km, km_per_day)
    expiry_date = local_dt.date() + timedelta(days=days)
    return datetime.combine(expiry_date, time(23, 59, 59), tzinfo=IST)


def max_allowed_distance_km(computed_km: int, tolerance_pct: int) -> int:
    """Compute ceil(computed_km * (100 + tolerance_pct) / 100) using integer arithmetic."""
    if computed_km < 0 or tolerance_pct < 0:
        raise ValueError("computed_km and tolerance_pct must be non-negative")
    return (computed_km * (100 + tolerance_pct) + 99) // 100


def haversine_road_km(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Approximate road distance as ceil(haversine_km * 1.2), minimum 1 km."""
    r_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * (
        math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    straight_km = r_km * c
    return max(1, math.ceil(straight_km * 1.2))
