"""Speeds: what a curve can carry, what drivers will actually bring to it, and
the advisory speed profile the AageMod co-pilot speaks out.

All constants are named here so a reviewer can see and change every assumption.
"""

from __future__ import annotations

import math

import numpy as np

# IRC:73 / IRC:38 design values. We do not know the actual banking of each
# curve, so we assume the maximum IRC allows on plain/rolling roads (7 %) and
# the standard side-friction factor (0.15). If the real banking is lower, the
# real safe speed is lower than ours, so our warnings err on the late side.
SUPERELEVATION = 0.07
SIDE_FRICTION = 0.15

# Driver behaviour assumptions (literature values used in design-consistency
# studies; see README "Assumptions").
ACCEL_MS2 = 0.85          # typical acceleration out of a curve on a two-lane road
COMFORT_DECEL_MS2 = 1.5   # deceleration a bus driver can apply without alarming passengers
REACTION_S = 2.5          # perception-reaction time used by IRC for stopping sight distance
NAIVE_SIGHT_M = 70.0      # how far ahead a driver sees a hill curve without any sign
NAIVE_BRAKE_MS2 = 3.0     # harder braking once the curve is finally seen

# Lamm design-consistency bands for the drop in speed into a curve (km/h).
LAMM_GOOD = 10.0
LAMM_FAIR = 20.0


def curve_safe_speed(radius_m: float, e: float = SUPERELEVATION, f: float = SIDE_FRICTION) -> float:
    """km/h at which side-friction demand reaches the IRC design value."""
    return math.sqrt(127.0 * max(radius_m, 1.0) * (e + f))


def advisory_speed(radius_m: float, cap_kmh: float) -> int:
    """Rounded down to the nearest 5 km/h, as speed plates are, and never
    above the road's normal speed."""
    v = curve_safe_speed(radius_m)
    return int(min(cap_kmh, 5 * math.floor(v / 5)))


def approach_speed(prev_exit_kmh: float, tangent_m: float, desired_kmh: float,
                   accel: float = ACCEL_MS2) -> float:
    """Speed a driver can reach on the straight before a curve, starting from
    the previous curve's exit speed. Long straight then sharp curve = danger."""
    v0 = prev_exit_kmh / 3.6
    v = math.sqrt(v0 * v0 + 2 * accel * max(tangent_m, 0.0)) * 3.6
    return min(v, desired_kmh)


def consistency_band(delta_v: float) -> str:
    if delta_v <= LAMM_GOOD:
        return "good"
    if delta_v <= LAMM_FAIR:
        return "fair"
    return "poor"


def advisory_profile(s_grid: np.ndarray, limits: list[tuple[float, float, float]],
                     desired_kmh: float, decel: float = COMFORT_DECEL_MS2,
                     accel: float = ACCEL_MS2) -> np.ndarray:
    """Speed (km/h) an informed driver should hold at each chainage.

    `limits` are (s_start, s_end, kmh) zones: curves and villages. We cap the
    speed inside each zone, then sweep backwards so the driver is already
    slowed (at a comfortable deceleration) when the zone starts, and forwards
    so they pick speed up gently after it.
    """
    v = np.full(len(s_grid), desired_kmh / 3.6)
    step = float(np.median(np.diff(s_grid))) if len(s_grid) > 1 else 0.0
    for a, b, kmh in limits:
        # widen by one grid step so a zone starting between two samples is
        # already capped at the sample before it (back-to-back curves)
        m = (s_grid >= a - step) & (s_grid <= b + step)
        v[m] = np.minimum(v[m], kmh / 3.6)
    ds = np.diff(s_grid)
    for i in range(len(v) - 2, -1, -1):          # backward: brake in time
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * decel * ds[i]))
    for i in range(1, len(v)):                   # forward: accelerate gently
        v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * accel * ds[i - 1]))
    return v * 3.6


def warning_distance(v_kmh: float, target_kmh: float, decel: float = COMFORT_DECEL_MS2,
                     reaction_s: float = REACTION_S) -> float:
    """How far before a hazard the co-pilot must speak so that a driver who
    reacts in reaction_s and brakes comfortably arrives at target speed."""
    v, t = v_kmh / 3.6, target_kmh / 3.6
    if v <= t:
        return 0.0
    return v * reaction_s + (v * v - t * t) / (2 * decel)


def naive_entry_speed(v_kmh: float, safe_kmh: float, sight_m: float = NAIVE_SIGHT_M,
                      brake: float = NAIVE_BRAKE_MS2, reaction_s: float = REACTION_S) -> float:
    """Entry speed of a driver who gets no warning: they see the curve only
    sight_m ahead, react, then brake hard. Used only in the simulator."""
    v = v_kmh / 3.6
    braking_room = max(sight_m - v * reaction_s, 0.0)
    best_possible = math.sqrt(max(v * v - 2 * brake * braking_room, 0.0)) * 3.6
    # they stop braking once at the safe speed, but cannot get below best_possible
    return max(best_possible, min(v_kmh, safe_kmh))
