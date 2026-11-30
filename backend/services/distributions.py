"""
Wait-time distribution models per organ/blood type/city.

Models wait times as log-normal distributions parameterized by:
  - National median wait time (months) per organ
  - Blood type multipliers (O waits longest, AB shortest)
  - City-level factors (relative to national average)
  - Organ-specific clinical multipliers (cPRA for kidney, MELD for liver, LAS for lung)

Data source: data/wait-time-distributions.json (OPTN/SRTR 2023 Annual Data Report + literature)
"""
import json
import logging
import threading
from pathlib import Path

import numpy as np
import scipy.stats

from config import DATA_DIR

logger = logging.getLogger(__name__)

_DISTRIBUTIONS: dict | None = None
_lock = threading.Lock()


def _load_distributions() -> dict:
    """Load distribution parameters from JSON. Called once at first use.

    (#293: the 22-city city_wait_time_factors block was retired — location
    adjustment is center-code-based only.)
    """
    path = DATA_DIR / "wait-time-distributions.json"
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    organs = {}
    for organ in ("kidney", "liver", "heart", "lung", "pancreas", "intestine"):
        if organ in raw:
            organs[organ] = raw[organ]

    logger.info("Distribution params loaded for %d organs", len(organs))
    return organs


def _ensure_loaded() -> None:
    """Lazy-load distribution data on first call (thread-safe)."""
    global _DISTRIBUTIONS
    if _DISTRIBUTIONS is None:
        with _lock:
            if _DISTRIBUTIONS is None:  # double-checked locking
                _DISTRIBUTIONS = _load_distributions()


# Issue #64: Use shared implementation from stats_utils
from services.stats_utils import get_range_multiplier as _get_range_multiplier


def _age_sex_multiplier(organ: str, age: int | None, sex: str | None) -> float:
    """
    Compute a wait-time multiplier based on age and sex.

    Based on OPTN/SRTR 2023 Annual Data Report demographic analyses:
    - Age: younger adults (18-34) ~5% shorter waits; 55+ ~10% longer
      (fewer size-matched donors, comorbidity screening delays).
    - Sex: males ~5% longer kidney waits (larger body → fewer matches);
      neutral for most other organs.
    """
    mult = 1.0

    if age is not None:
        if age < 35:
            mult *= 0.95
        elif age >= 55:
            mult *= 1.10

    if sex is not None and organ == "kidney":
        # Males have ~5% longer kidney waits (OPTN data)
        if sex.lower() == "male":
            mult *= 1.05
        elif sex.lower() == "female":
            mult *= 0.95

    return mult


def get_wait_time_distribution(
    organ: str,
    blood_type: str,
    city: str = "",
    cpra: int | None = None,
    meld: int | None = None,
    las: float | None = None,
    age: int | None = None,
    sex: str | None = None,
    center_code: str = "",
) -> scipy.stats.rv_continuous:
    """
    Return a log-normal distribution for wait time in months.

    The distribution's median (50th percentile) is the national median adjusted
    by blood type, city factor, organ-specific clinical score, and demographics.

    Parameters
    ----------
    organ : str
        One of: kidney, liver, heart, lung, pancreas, intestine.
    blood_type : str
        ABO/Rh blood type, e.g. "O+", "AB-".
    city : str
        Display label only — the location factor comes from center_code (#293).
    cpra : int, optional
        Calculated Panel Reactive Antibody (kidney only, 0-100).
    meld : int, optional
        Model for End-Stage Liver Disease score (liver only, 6-40).
    las : float, optional
        Lung Allocation Score (lung only, 0-100).
    age : int, optional
        Patient age (affects wait time via demographic multiplier).
    sex : str, optional
        Patient sex ("male" or "female").

    Returns
    -------
    scipy.stats.rv_continuous
        A frozen log-normal distribution. Call .rvs(size=N) to sample,
        .median() for median, .ppf(q) for percentiles.
    """
    _ensure_loaded()

    if _DISTRIBUTIONS.get(organ) is None:
        # Fallback: generic 24-month median
        logger.warning("No distribution params for organ '%s', using fallback", organ)
        return scipy.stats.lognorm(s=0.8, scale=24.0)

    # (city is display-only — the location factor comes from center_code, #293)
    sigma, adjusted_median = get_wait_time_params(
        organ, blood_type, cpra=cpra, meld=meld, las=las,
        age=age, sex=sex, center_code=center_code,
    )
    # scipy.stats.lognorm(s=sigma, scale=exp(mu)) has median = scale = exp(mu)
    # So scale = adjusted_median gives the desired median directly
    return scipy.stats.lognorm(s=sigma, scale=adjusted_median)


def cas_to_effective_las(cas: float) -> float:
    """Map a lung Composite Allocation Score to an effective LAS (#303).

    OPTN replaced LAS with CAS on 2023-03-09; the multiplier tables are
    LAS-era. This mapping quantile-matches the AT-TRANSPLANT score
    distributions from the OPTN/SRTR 2023 Annual Data Report, Table LU 7:
      CAS 29 -> LAS 35  (~21st percentile of transplanted candidates)
      CAS 31 -> LAS 43  (~51st percentile)
      CAS 36 -> LAS 60  (~77th percentile)
    Piecewise-linear through the anchors, clamped to [0, 100]. Documented
    approximation (register DATA-41): it equates urgency PERCENTILES among
    transplanted candidates, which is the quantity the wait multiplier bands
    encode.

    Above the top anchor the mapping HOLDS at LAS 60 rather than
    extrapolating (changed 2026-11-30, F-14): the anchors end at the ~77th
    percentile of transplanted candidates, and extrapolating the last
    segment's slope (3.4 LAS per CAS) sent a mid-scale CAS 50 to LAS 100,
    the maximum, which saturated every lung prediction (release-2605
    calibration: mean P(12mo) 0.99 vs mean observed 0.81, all 73 matched
    centers predicted > 0.90; see docs/lung-calibration-2605.md). No
    at-transplant evidence supports effective LAS values above the top
    anchor, so CAS >= 36 maps to LAS 60 until native CAS-era tables land
    (#303).
    """
    anchors = [(29.0, 35.0), (31.0, 43.0), (36.0, 60.0)]
    if cas <= anchors[0][0]:
        slope = (anchors[1][1] - anchors[0][1]) / (anchors[1][0] - anchors[0][0])
        las = anchors[0][1] - slope * (anchors[0][0] - cas)
    elif cas >= anchors[-1][0]:
        las = anchors[-1][1]
    else:
        (x0, y0), (x1, y1) = (anchors[0], anchors[1]) if cas <= anchors[1][0] \
            else (anchors[1], anchors[2])
        las = y0 + (y1 - y0) * (cas - x0) / (x1 - x0)
    return float(min(100.0, max(0.0, las)))


def get_wait_time_params(
    organ: str,
    blood_type: str,
    cpra: int | None = None,
    meld: int | None = None,
    las: float | None = None,
    age: int | None = None,
    sex: str | None = None,
    center_code: str = "",
) -> tuple[float, float]:
    """(sigma, adjusted_median) of the wait-time lognormal.

    Single source of the multiplier chain: national median × blood type ×
    center factor × clinical score × age/sex. get_wait_time_distribution
    freezes a scipy lognorm from these; hot vectorized paths (equity's
    48-profiles × 248-centers sweep) evaluate lognorm.pdf directly instead —
    freezing ~11k distributions per request was the dominant cost
    (2026-08 review).
    """
    _ensure_loaded()
    organ_params = _DISTRIBUTIONS.get(organ)
    if organ_params is None:
        return 0.8, 24.0
    median = organ_params["national_median_months"]
    sigma = organ_params["log_sigma"]
    # #413/L-088: ABO group only. The tables' Rh entries are a hand-set
    # constant and allocation does not use Rh.
    from services.blood_type import model_key
    bt_mult = organ_params.get("blood_type_multipliers", {}).get(
        model_key(blood_type), 1.0)
    city_mult = 1.0
    if center_code:
        from services.data_loader import get_data
        center_factors = get_data().center_wait_times.get("center_wait_time_factors", {})
        city_mult = center_factors.get(center_code, {}).get(organ, 1.0)
    clinical_mult = 1.0
    clinical_multipliers = organ_params.get("clinical_multipliers", {})
    if organ == "kidney" and cpra is not None and "cpra" in clinical_multipliers:
        clinical_mult = _get_range_multiplier(cpra, clinical_multipliers["cpra"])
    if organ == "liver" and meld is not None and "meld" in clinical_multipliers:
        clinical_mult = _get_range_multiplier(meld, clinical_multipliers["meld"])
    if organ == "lung" and las is not None and "las" in clinical_multipliers:
        clinical_mult = _get_range_multiplier(las, clinical_multipliers["las"])
    demo_mult = _age_sex_multiplier(organ, age, sex)
    return sigma, median * bt_mult * city_mult * clinical_mult * demo_mult


def get_drift_adjusted_multiplier(
    organ: str,
    meld: int | None = None,
    las: float | None = None,
    expected_wait_months: float = 0.0,
) -> float:
    """Return ratio of drifted vs static clinical multiplier for MELD/LAS progression.

    If MELD drifts from 20→25 over the wait, the average is ~22.5. We look up the
    clinical multiplier for the average score and divide by the static multiplier.
    A ratio < 1.0 means the patient gets higher priority (shorter effective wait).

    Returns 1.0 for non-liver/lung organs or when no drift applies.
    """
    from config import SCORE_DRIFT_CAPS, SCORE_DRIFT_RATES

    _ensure_loaded()
    organ_params = _DISTRIBUTIONS.get(organ)
    if organ_params is None:
        return 1.0

    clinical_multipliers = organ_params.get("clinical_multipliers", {})

    if organ == "liver" and meld is not None and "meld" in clinical_multipliers:
        drift_rate = SCORE_DRIFT_RATES.get("liver", {}).get("meld", 0)
        if drift_rate <= 0 or expected_wait_months <= 0:
            return 1.0
        cap = SCORE_DRIFT_CAPS.get("meld", 40)
        eff_meld = min(meld + drift_rate * expected_wait_months / 12.0, cap)
        avg_meld = (meld + eff_meld) / 2.0
        static_mult = _get_range_multiplier(meld, clinical_multipliers["meld"])
        drift_mult = _get_range_multiplier(avg_meld, clinical_multipliers["meld"])
        return drift_mult / static_mult if static_mult > 0 else 1.0

    if organ == "lung" and las is not None and "las" in clinical_multipliers:
        drift_rate = SCORE_DRIFT_RATES.get("lung", {}).get("las", 0)
        if drift_rate == 0 or expected_wait_months <= 0:
            return 1.0
        cap = SCORE_DRIFT_CAPS.get("las", 0)
        # LAS drift is negative (function declines), but LAS values floor at 0
        eff_las = max(las + drift_rate * expected_wait_months / 12.0, cap)
        avg_las = (las + eff_las) / 2.0
        static_mult = _get_range_multiplier(las, clinical_multipliers["las"])
        drift_mult = _get_range_multiplier(avg_las, clinical_multipliers["las"])
        return drift_mult / static_mult if static_mult > 0 else 1.0

    return 1.0


def get_piecewise_drift_lookup(
    organ: str,
    meld: int | None = None,
    las: float | None = None,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Return a piecewise drift ratio lookup table for per-sample adjustment.

    Builds monthly-resolution arrays from 0 to 60 months.  For each month *t*,
    the score at time *t* is computed using the organ's drift rate, then the
    clinical multiplier at that score is looked up.  A cumulative time-weighted
    average multiplier from 0 to *t* is computed and the ratio is::

        ratio(t) = cumulative_avg_multiplier(0..t) / static_multiplier(t=0)

    Returns ``(times, ratios)`` as numpy arrays suitable for ``np.interp``,
    or ``(None, None)`` when no drift applies (non-liver/lung organs, missing
    score, zero drift rate, etc.).
    """
    from config import SCORE_DRIFT_CAPS, SCORE_DRIFT_RATES

    _ensure_loaded()
    organ_params = _DISTRIBUTIONS.get(organ)
    if organ_params is None:
        return None, None

    clinical_multipliers = organ_params.get("clinical_multipliers", {})

    # Determine which score key and initial value to use
    if organ == "liver" and meld is not None and "meld" in clinical_multipliers:
        score_key = "meld"
        initial_score = float(meld)
        drift_rate = SCORE_DRIFT_RATES.get("liver", {}).get("meld", 0)
        if drift_rate <= 0:
            return None, None
        cap = SCORE_DRIFT_CAPS.get("meld", 40)
        # MELD drifts upward, cap is a ceiling
        clamp = lambda s: min(s, cap)  # noqa: E731
    elif organ == "lung" and las is not None and "las" in clinical_multipliers:
        score_key = "las"
        initial_score = float(las)
        drift_rate = SCORE_DRIFT_RATES.get("lung", {}).get("las", 0)
        if drift_rate == 0:
            return None, None
        cap = SCORE_DRIFT_CAPS.get("las", 0)
        # LAS drifts downward (negative rate), cap is a floor
        clamp = lambda s: max(s, cap)  # noqa: E731
    else:
        return None, None

    ranges = clinical_multipliers[score_key]
    static_mult = _get_range_multiplier(initial_score, ranges)
    if static_mult <= 0:
        return None, None

    # Build monthly resolution from 0 to 60 months
    max_months = 60
    times = np.arange(0, max_months + 1, dtype=float)  # 0, 1, 2, ..., 60
    ratios = np.ones_like(times)

    # Precompute the multiplier at each month
    monthly_mults = np.empty(len(times))
    for i, t in enumerate(times):
        score_at_t = clamp(initial_score + drift_rate * t / 12.0)
        monthly_mults[i] = _get_range_multiplier(score_at_t, ranges)

    # ratios[0] = 1.0 (no drift at t=0)
    # For t > 0, cumulative average multiplier from 0..t via trapezoidal rule
    for i in range(1, len(times)):
        cumulative_avg = np.trapezoid(monthly_mults[:i + 1], times[:i + 1]) / times[i]
        ratios[i] = cumulative_avg / static_mult

    return times, ratios


def get_lognorm_params(dist) -> tuple[float, float, float]:
    """
    Safely extract (s, loc, scale) from a frozen lognorm distribution.

    Handles both positional-arg and keyword-arg construction patterns
    used by scipy.stats.lognorm. Centralises the fragile introspection
    so callers don't depend on frozen-dist internals.
    """
    # Shape 's' may be in args[0] (positional) or kwds (keyword)
    if dist.args:
        s = dist.args[0]
    else:
        s = dist.kwds.get('s', 1.0)
    loc = dist.kwds.get('loc', 0)
    scale = dist.kwds.get('scale', 1.0)
    return s, loc, scale


def get_organ_params(organ: str) -> dict | None:
    """Return raw distribution parameters for an organ (for inspection/testing)."""
    _ensure_loaded()
    return _DISTRIBUTIONS.get(organ)
