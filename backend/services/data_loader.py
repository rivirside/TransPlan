"""
Load all TransPlan data/ JSON files into memory at startup.
Mirrors the DEFAULTS pattern from data-loader.js but in Python.
"""
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from config import DATA_DIR

logger = logging.getLogger(__name__)


@dataclass
class TransPlanData:
    # data/*.json
    air_quality: dict = field(default_factory=dict)
    cost_of_living: dict = field(default_factory=dict)
    donor_registration: dict = field(default_factory=dict)
    health_demographics: dict = field(default_factory=dict)
    traffic_fatalities: dict = field(default_factory=dict)
    # data/manual/*.json
    climate_scores: dict = field(default_factory=dict)
    center_climate: dict = field(default_factory=dict)
    living_donors: dict = field(default_factory=dict)
    center_trauma: dict = field(default_factory=dict)
    county_trauma: dict = field(default_factory=dict)
    policy_tiers: dict = field(default_factory=dict)
    srtr_reports: dict = field(default_factory=dict)
    # M2: Cause-of-death by region (organ-specific donor availability)
    cause_of_death: dict = field(default_factory=dict)
    # Phase 4 M2: Post-transplant graft/patient survival by center
    post_transplant_outcomes: dict = field(default_factory=dict)
    # Phase 4 M3: Historical SRTR trends for multi-year analysis
    historical_trends: dict = field(default_factory=dict)
    center_trends: dict = field(default_factory=dict)
    # Phase 5 M1: Wait-time distributions (log-normal params, blood type multipliers)
    wait_time_distributions: dict = field(default_factory=dict)
    # Phase 5 M1: Competing risks (mortality/delisting rates, multipliers)
    competing_risks: dict = field(default_factory=dict)
    # Phase 6B: Dense spatial data (county/monitor level)
    health_demographics_counties: dict = field(default_factory=dict)
    air_quality_monitors: dict = field(default_factory=dict)
    # Phase 6A: All SRTR centers (~250) with coordinates and organ programs
    all_centers: dict = field(default_factory=dict)
    # Phase 6A: Center-level data (all ~250 centers)
    center_wait_times: dict = field(default_factory=dict)
    center_competing_risks: dict = field(default_factory=dict)
    center_outcomes: dict = field(default_factory=dict)
    # Phase 7: Center contact info (address, phone, website) from SRTR report API
    center_contacts: dict = field(default_factory=dict)
    # Acceptance rate factors per center per organ (derived from n_1yr volumes)
    acceptance_rates: dict = field(default_factory=dict)
    # BBN rebuild (#206): per-center observed 12-month outcome rates from SRTR
    # Table B7 (transplant/death/delisting + cohort n). Uncapped raw rates —
    # the keystone for grounding the BBN CompetingOutcome CPT (#211, #226).
    srtr_observed_rates: dict = field(default_factory=dict)
    # Cost-of-living upgrade (#205): center → CBSA mapping (static, Census
    # geocoder) and metro-area centroids (static, Census gazetteer). Together
    # with the BEA RPP snapshot in cost_of_living these give every center an
    # exact metro-area cost index instead of a 22-city interpolation.
    center_cbsa_map: dict = field(default_factory=dict)
    cbsa_centroids: dict = field(default_factory=dict)
    # Offer acceptance ratios (SRTR Table B11, #320) + official tier ratings
    offer_acceptance: dict = field(default_factory=dict)
    # Offer acceptance by donor subgroup (SRTR Table B11 strata, N-04)
    offer_acceptance_subgroups: dict = field(default_factory=dict)
    pediatric: dict = field(default_factory=dict)
    waitlist_composition: dict = field(default_factory=dict)
    srtr_tiers: dict = field(default_factory=dict)
    # freshness metadata keyed by logical name
    freshness: dict = field(default_factory=dict)
    # {name: {source, fetched}} from each file's _meta (#334 vintage disclosure)
    sources: dict = field(default_factory=dict)

    @property
    def wait_time_factors(self) -> dict[str, float]:
        """Per-city wait time relative factors (from SRTR PSR Table B10)."""
        return self.srtr_reports.get("waitTimeFactors", {})

    @property
    def center_volumes(self) -> dict[str, dict[str, int]]:
        """Shortcut to organ → city → annual volume."""
        return self.srtr_reports.get("centerVolumes", {})

    def srtr_vintage(self) -> dict:
        """Which SRTR release the model inputs come from (#334).

        Results reflect the cohorts behind that release (typically 1-3 years
        old) — surfaced on responses so users never mistake them for
        current-day allocation behavior.
        """
        wt = self.sources.get("wait_time_distributions", {}) or {}
        return {
            "srtr_source": wt.get("source", ""),
            "fetched": wt.get("fetched", ""),
            "note": (
                "Estimates are built from SRTR program-specific report data; "
                "they reflect the patient cohorts behind that release "
                "(typically 1-3 years before its date), not real-time "
                "allocation behavior."
            ),
        }

    def observed_outcome(self, organ: str, center_code: str) -> dict | None:
        """Per-center observed 12-month outcome rates (%) from SRTR Table B7.

        Returns {transplant_rate, waitlist_death_rate, delisting_rate, n} or
        None if the center/organ has no observed record. Source of truth for
        the BBN CompetingOutcome CPT rebuild (#211). See also the national
        baseline via observed_national(organ).
        """
        return (
            self.srtr_observed_rates.get(organ, {})
            .get("centers", {})
            .get(center_code)
        )

    def observed_national(self, organ: str) -> dict:
        """National 12-month outcome baseline (%) for *organ* (shrinkage prior)."""
        return self.srtr_observed_rates.get(organ, {}).get("national", {})

    def centers_for_organ(self, organ: str) -> list[dict]:
        """Return centers that perform *organ*, sorted by code.

        Each dict has: code, name, state, state_abbr, lat, lon.
        """
        all_c = self.all_centers.get("centers", {})
        return sorted(
            [info for info in all_c.values() if organ in info.get("organs", [])],
            key=lambda c: c.get("code", ""),
        )

    def center_by_code(self, center_code: str) -> dict | None:
        """Return the center record for *center_code*, or None if unknown.

        Records have: code, name, state, state_abbr, organs, lat, lon.
        """
        return self.all_centers.get("centers", {}).get(center_code)

    def resolve_center(self, center_code: str, organ: str | None = None) -> dict:
        """Validate a center code and return its record (#348).

        Single source for the lookup/validation ritual that was triplicated
        across what_if and sensitivity with divergent semantics. Raises
        ValueError (-> 400 at the routers) on: empty code, unknown code, or
        — when *organ* is given — a center that does not perform it.
        """
        if not center_code:
            raise ValueError(
                "center_code is required — the legacy 22-city mode was retired "
                "(#285). Pick a center code from GET /centers."
            )
        center = self.center_by_code(center_code)
        if center is None:
            raise ValueError(f"Unknown center code: '{center_code}'")
        if organ is not None and organ not in center.get("organs", []):
            raise ValueError(
                f"Center {center_code} ({center.get('name', '')}) does not "
                f"perform {organ} transplants"
            )
        return center

    def cost_of_living_for_center(self, center_code: str, state_abbr: str | None = None) -> float | None:
        """Cost-of-living index (BEA RPP, national = 100) for a center.

        Exact-match chain (#205): the center's metro-area RPP when it sits in
        an MSA covered by BEA MARPP, else its state RPP (covers micropolitan
        and rural centers), else the US nonmetro RPP. Returns None only when
        the RPP snapshot or CBSA map is missing entirely — callers should then
        fall back to 100.0 (the national average) and say so.
        """
        col = self.cost_of_living
        mapping = self.center_cbsa_map.get("centers", {}).get(center_code, {})

        cbsa = mapping.get("cbsa")
        msa = col.get("msas", {}).get(cbsa) if cbsa else None
        if msa and isinstance(msa.get("rpp"), (int, float)):
            return float(msa["rpp"])

        state = mapping.get("state_abbr") or state_abbr
        state_rpp = col.get("states", {}).get(state) if state else None
        if isinstance(state_rpp, (int, float)):
            return float(state_rpp)

        nonmetro = col.get("nonmetroUS")
        if isinstance(nonmetro, (int, float)):
            return float(nonmetro)
        return None

    @property
    def state_full_names(self) -> dict[str, str]:
        """
        State abbreviation → full name, derived from all_centers data.
        Used for cause-of-death lookups.
        """
        centers = self.all_centers.get("centers", {})
        return {c["state_abbr"]: c["state"] for c in centers.values() if "state_abbr" in c and "state" in c}


_DATA: TransPlanData | None = None


def _load_json(path: Path, name: str, data: TransPlanData) -> dict:
    """Load a single JSON file; log a warning and return {} on failure."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        meta = raw.get("_meta", {})
        data.freshness[name] = meta.get("fetchedAt", "unknown")
        data.sources[name] = {
            "source": meta.get("source", ""),
            "fetched": meta.get("fetchedAt", ""),
        }
        # Strip _meta so callers get clean dicts
        return {k: v for k, v in raw.items() if k != "_meta"}
    except FileNotFoundError:
        logger.warning("Data file not found: %s — using empty dict", path)
        data.freshness[name] = "missing"
        return {}
    except json.JSONDecodeError as exc:
        logger.error("JSON parse error in %s: %s — using empty dict", path, exc)
        data.freshness[name] = "parse_error"
        return {}


def load_all() -> TransPlanData:
    """Load all data files and return a TransPlanData singleton."""
    global _DATA
    # Drop derived caches keyed on the previous snapshot (tests reload data)
    try:
        from services.trends import get_center_trend_projection
        get_center_trend_projection.cache_clear()
    except ImportError:
        pass
    data = TransPlanData()

    data.air_quality        = _load_json(DATA_DIR / "air-quality.json",         "air_quality",        data)
    data.cost_of_living     = _load_json(DATA_DIR / "cost-of-living.json",      "cost_of_living",     data)
    data.donor_registration = _load_json(DATA_DIR / "donor-registration.json",  "donor_registration", data)
    data.health_demographics= _load_json(DATA_DIR / "health-demographics.json", "health_demographics",data)
    data.offer_acceptance   = _load_json(DATA_DIR / "offer-acceptance-centers.json", "offer_acceptance", data)
    data.offer_acceptance_subgroups = _load_json(DATA_DIR / "offer-acceptance-subgroups.json", "offer_acceptance_subgroups", data)
    data.pediatric          = _load_json(DATA_DIR / "pediatric-centers.json", "pediatric",        data)
    data.waitlist_composition = _load_json(DATA_DIR / "waitlist-composition.json", "waitlist_composition", data)
    data.srtr_tiers         = _load_json(DATA_DIR / "srtr-tiers-centers.json",  "srtr_tiers",         data)
    data.traffic_fatalities = _load_json(DATA_DIR / "traffic-fatalities.json",  "traffic_fatalities", data)
    data.climate_scores     = _load_json(DATA_DIR / "manual/climate-scores.json",  "climate_scores",  data)
    data.center_climate     = _load_json(DATA_DIR / "climate-scores-centers.json", "center_climate", data)
    data.living_donors      = _load_json(DATA_DIR / "living-donor-centers.json", "living_donors", data)
    data.center_trauma      = _load_json(DATA_DIR / "trauma-scores-centers.json",  "center_trauma",  data)
    data.county_trauma      = _load_json(DATA_DIR / "trauma-scores-counties.json", "county_trauma",  data)
    data.policy_tiers       = _load_json(DATA_DIR / "manual/policy-tiers.json",    "policy_tiers",    data)
    data.srtr_reports       = _load_json(DATA_DIR / "manual/srtr-reports.json",    "srtr_reports",    data)
    data.cause_of_death     = _load_json(DATA_DIR / "cause-of-death-by-region.json", "cause_of_death", data)
    data.post_transplant_outcomes = _load_json(DATA_DIR / "post-transplant-outcomes.json", "post_transplant_outcomes", data)
    data.historical_trends = _load_json(DATA_DIR / "srtr-historical.json", "historical_trends", data)
    data.center_trends = _load_json(DATA_DIR / "srtr-trends-centers.json", "center_trends", data)
    data.wait_time_distributions = _load_json(DATA_DIR / "wait-time-distributions.json", "wait_time_distributions", data)
    data.competing_risks = _load_json(DATA_DIR / "competing-risks.json", "competing_risks", data)
    # Phase 6B: Dense spatial data (county/monitor level)
    data.health_demographics_counties = _load_json(DATA_DIR / "health-demographics-counties.json", "health_demographics_counties", data)
    data.air_quality_monitors = _load_json(DATA_DIR / "air-quality-monitors.json", "air_quality_monitors", data)
    # Phase 6A: All centers + center mapping + center-level data
    data.all_centers = _load_json(DATA_DIR / "srtr-all-centers.json", "all_centers", data)
    data.center_wait_times = _load_json(DATA_DIR / "wait-time-distributions-centers.json", "center_wait_times", data)
    data.center_competing_risks = _load_json(DATA_DIR / "competing-risks-centers.json", "center_competing_risks", data)
    data.center_outcomes = _load_json(DATA_DIR / "post-transplant-outcomes-centers.json", "center_outcomes", data)
    data.center_contacts = _load_json(DATA_DIR / "center-contacts.json", "center_contacts", data)
    data.acceptance_rates = _load_json(DATA_DIR / "acceptance-rates-centers.json", "acceptance_rates", data)
    data.srtr_observed_rates = _load_json(DATA_DIR / "srtr-observed-rates.json", "srtr_observed_rates", data)
    # Cost-of-living upgrade (#205): static center→CBSA map + metro centroids
    data.center_cbsa_map = _load_json(DATA_DIR / "center-cbsa-map.json", "center_cbsa_map", data)
    data.cbsa_centroids = _load_json(DATA_DIR / "cbsa-centroids.json", "cbsa_centroids", data)

    loaded = sum(1 for v in data.freshness.values() if v not in ("missing", "parse_error"))
    logger.info("TransPlan data loaded: %d/%d files OK", loaded, len(data.freshness))

    _DATA = data
    return data


def get_data() -> TransPlanData:
    """Return the singleton; raises RuntimeError if load_all() was never called."""
    if _DATA is None:
        raise RuntimeError("Data not loaded — call load_all() at startup")
    return _DATA


def get_historical_data(organ: str, city: str = "", year_range: tuple[int, int] | None = None) -> dict:
    """
    Return historical SRTR trend data for a given organ and city, optionally filtered by year range.

    Returns a dict with keys: years, wait_time_medians, volumes, graft_survival_rates.
    Returns empty dict if historical data not available.
    """
    data = get_data()
    trends = data.historical_trends

    # Try organ+city lookup
    city_trends = trends.get("city_trends", {})
    organ_key_patterns = [
        city_trends.get(city, {}).get(organ, {}),       # city → organ
        trends.get(organ, {}).get(city, {}),             # organ → city
        trends.get(organ, {}),                           # organ-level only
    ]

    raw: dict = {}
    for candidate in organ_key_patterns:
        if candidate:
            raw = candidate
            break

    if not raw:
        return {}

    # Apply year_range filter if requested
    if year_range is None:
        return raw

    start_year, end_year = year_range
    years = raw.get("years", [])
    if not years:
        return raw

    filtered: dict = {}
    for key, values in raw.items():
        if key == "years":
            filtered["years"] = [y for y in years if start_year <= y <= end_year]
        elif isinstance(values, list) and len(values) == len(years):
            filtered[key] = [v for y, v in zip(years, values) if start_year <= y <= end_year]
        else:
            filtered[key] = values

    return filtered
