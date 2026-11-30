#!/usr/bin/env python3
"""Build per-center OPO service-area population profiles (N-07).

For each transplant center, aggregates public population data over the
counties in its OPO's service area (data/opo-service-areas.json, built by
scripts/build-opo-layers.py from the HRSA workbook):

  * Total population            Census ACS 2024 5-year, table B01003
  * Health insurance coverage   Census ACS 2024 5-year, table B27001
                                (% of the civilian noninstitutionalized
                                population with / without coverage; the
                                table's sex-by-age layout was verified
                                arithmetically at build time: every age
                                group total equals with + without coverage,
                                and the sex totals sum to the overall total)
  * Median household income     Census ACS 2024 5-year, table B19013
                                (population-weighted average of county
                                medians; an approximation, labeled as such)
  * Adults without insurance    CDC PLACES 2025 release, measure ACCESS2
                                (crude prevalence, adults 18-64, 2023 data)
  * Lack of transportation      CDC PLACES 2025 release, measure LACKTRPT
                                (crude prevalence, adults, 2023 data)

These are service-area POPULATION COMPOSITION figures. They describe the
people who live in the counties an OPO serves, not transplant patients and
not patient outcomes; the output _meta and the Equity page both carry that
guardrail.

Aggregation is population-weighted throughout. Counties the HRSA workbook
lists but the ACS 2024 files do not carry (Connecticut's legacy counties,
superseded by planning regions in ACS 2024; US Virgin Islands; Alaska's
pre-2019 Valdez-Cordova Census Area) are excluded from the ACS aggregates
and counted in countiesWithoutAcsData so the gap is visible, not silent.
PLACES covers 2,958 of the 3,222 ACS counties; per-measure coverage counts
are recorded the same way.

Inputs are the audit's downloaded extracts (see the audit inventory);
canonical sources:
  ACS:  https://www2.census.gov/programs-surveys/acs/summary_file/2024/
        table-based-SF/data/5YRData/acsdt5y2024-{b01003,b27001,b19013}.dat
        (table B27010 was also downloaded; its E001 county totals match
        B27001's exactly and it is not needed for the coverage rate)
  PLACES: https://data.cdc.gov/resource/swc5-untb.csv (2025 release extract)

Usage:
    python3 scripts/build-service-area-profiles.py \
        --acs-dir /path/to/census --places /path/to/cdc_places.csv
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA_DIR = REPO / "data"

# B27001 layout (ACS 2024 5-year, verified by identity checks when this
# builder was written): E001 total; E002 male total followed by 9 age
# groups of (total, with coverage, without coverage); E030 female total
# followed by the same 9 groups. The "without coverage" columns:
B27001_NO_COVERAGE_COLS = [5, 8, 11, 14, 17, 20, 23, 26, 29,
                           33, 36, 39, 42, 45, 48, 51, 54, 57]
B27001_AGE_TOTALS = [3, 6, 9, 12, 15, 18, 21, 24, 27,
                     31, 34, 37, 40, 43, 46, 49, 52, 55]


def load_acs_table(path, value_cols):
    """{county_fips: {col: float}} for county rows (GEO_ID prefix 050)."""
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="|"):
            geo = row["GEO_ID"]
            if not geo.startswith("050"):
                continue
            fips = geo[-5:]
            vals = {}
            for col in value_cols:
                raw = row.get(col)
                try:
                    vals[col] = float(raw) if raw not in (None, "") else None
                except ValueError:
                    vals[col] = None
            out[fips] = vals
    return out


def verify_b27001_layout(path):
    """Fail loudly if the B27001 column layout is not what we documented."""
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="|"):
            if not row["GEO_ID"].startswith("050"):
                continue
            e = lambda n: float(row[f"B27001_E{n:03d}"])
            checks = [
                e(1) - e(2) - e(30),
                e(2) - sum(e(n) for n in B27001_AGE_TOTALS[:9]),
                e(30) - sum(e(n) for n in B27001_AGE_TOTALS[9:]),
            ] + [e(t) - e(t + 1) - e(t + 2) for t in B27001_AGE_TOTALS]
            if any(abs(c) > 0.5 for c in checks):
                print(f"ERROR: B27001 layout check failed for {row['GEO_ID']}")
                sys.exit(1)
            return  # one county is enough; identities are structural


def load_places(path):
    """{measureid: {fips: (value_pct, totalpop18plus)}} for county rows."""
    out = {"ACCESS2": {}, "LACKTRPT": {}}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            measure = row["measureid"]
            if measure not in out:
                continue
            fips = row["locationid"]
            if len(fips) != 5 or not fips.isdigit():
                continue  # a state-level artifact row carries locationid '59'
            if row["datavaluetypeid"] != "CrdPrv":
                continue
            try:
                value = float(row["data_value"])
                pop18 = float(row["totalpop18plus"])
            except (TypeError, ValueError):
                continue
            out[measure][fips] = (value, pop18)
    return out


def aggregate(counties, pop, insurance, income, places):
    total_pop = 0
    universe = 0
    no_coverage = 0
    income_weighted = 0.0
    income_pop = 0
    acs_counties = 0
    result = {}
    for fips in counties:
        p = pop.get(fips)
        if p is None or p.get("B01003_E001") is None:
            continue
        acs_counties += 1
        total_pop += int(p["B01003_E001"])
        ins = insurance.get(fips)
        if ins and ins.get("B27001_E001"):
            universe += int(ins["B27001_E001"])
            no_coverage += int(sum(ins[f"B27001_E{n:03d}"]
                                   for n in B27001_NO_COVERAGE_COLS))
        inc = income.get(fips)
        if inc and inc.get("B19013_E001") is not None:
            income_weighted += inc["B19013_E001"] * p["B01003_E001"]
            income_pop += int(p["B01003_E001"])
    result["countyCount"] = len(counties)
    result["countiesWithAcsData"] = acs_counties
    result["countiesWithoutAcsData"] = len(counties) - acs_counties
    result["totalPopulation"] = total_pop
    if universe:
        pct_without = 100.0 * no_coverage / universe
        result["insuranceUniversePopulation"] = universe
        result["pctWithoutInsuranceCoverage"] = round(pct_without, 1)
        result["pctWithInsuranceCoverage"] = round(100.0 - pct_without, 1)
    if income_pop:
        result["medianHouseholdIncome"] = int(round(income_weighted / income_pop))
    for measure, key, label in [
            ("ACCESS2", "placesAccess2", "pctUninsuredAdults"),
            ("LACKTRPT", "placesLacktrpt", "pctLackingTransportation")]:
        num = den = covered = 0
        for fips in counties:
            cell = places[measure].get(fips)
            if cell is None:
                continue
            covered += 1
            num += cell[0] * cell[1]
            den += cell[1]
        if den:
            result[key] = {
                label: round(num / den, 1),
                "countiesCovered": covered,
                "countiesInServiceArea": len(counties),
            }
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acs-dir", required=True,
                    help="Directory holding the ACS 2024 .dat extracts")
    ap.add_argument("--places", required=True,
                    help="CDC PLACES 2025 county extract CSV")
    args = ap.parse_args()
    acs_dir = Path(args.acs_dir)

    verify_b27001_layout(acs_dir / "acsdt5y2024-b27001.dat")
    pop = load_acs_table(acs_dir / "acsdt5y2024-b01003.dat", ["B01003_E001"])
    insurance = load_acs_table(
        acs_dir / "acsdt5y2024-b27001.dat",
        ["B27001_E001"] + [f"B27001_E{n:03d}" for n in B27001_NO_COVERAGE_COLS])
    income = load_acs_table(acs_dir / "acsdt5y2024-b19013.dat", ["B19013_E001"])
    places = load_places(Path(args.places))
    print(f"ACS counties loaded: pop={len(pop)} insurance={len(insurance)} "
          f"income={len(income)}; PLACES ACCESS2={len(places['ACCESS2'])} "
          f"LACKTRPT={len(places['LACKTRPT'])}")

    service_areas = json.loads((DATA_DIR / "opo-service-areas.json").read_text())
    center_opo = json.loads((DATA_DIR / "center-opo.json").read_text())["centers"]

    opo_profiles = {}
    for name_raw, opo in service_areas["opos"].items():
        counties = opo["serviceAreaCounties"]
        agg = aggregate(counties, pop, insurance, income, places)
        agg["opo"] = opo["code"]
        agg["opoName"] = name_raw
        opo_profiles[opo["code"]] = agg

    profiles = {}
    for code in sorted(center_opo):
        rec = center_opo[code]
        if rec["opo"] is None:
            continue
        profile = dict(opo_profiles[rec["opo"]])
        profile["centerCode"] = code
        profiles[code] = profile

    doc = {
        "_meta": {
            "description": "Population composition of each center's OPO "
                           "service area. Describes the population living "
                           "in the service area, NOT transplant patient "
                           "outcomes.",
            "sources": {
                "serviceAreas": "HRSA Organ Donation and Transplantation "
                                "Data workbook, 'OPO Service Area by "
                                "County' (refreshed November 16, 2026), "
                                "via data/opo-service-areas.json",
                "population": "US Census Bureau, ACS 2024 5-year estimates "
                              "(2020-2024), table B01003",
                "insurance": "US Census Bureau, ACS 2024 5-year estimates, "
                             "table B27001 (health insurance coverage by "
                             "sex by age; civilian noninstitutionalized "
                             "population)",
                "income": "US Census Bureau, ACS 2024 5-year estimates, "
                          "table B19013 (median household income)",
                "places": "CDC PLACES 2025 release, county data year 2023, "
                          "crude prevalence: ACCESS2 (adults 18-64 without "
                          "health insurance), LACKTRPT (adults reporting "
                          "lack of transportation)",
            },
            "methods": "Population-weighted aggregation over the counties "
                       "the HRSA workbook lists for the center's OPO "
                       "(shared counties count toward both OPOs). Median "
                       "household income is the population-weighted average "
                       "of county medians, an approximation. PLACES "
                       "measures are weighted by the PLACES adult "
                       "population (totalpop18plus).",
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "totalCenters": len(profiles),
        },
        "profiles": profiles,
    }
    (DATA_DIR / "service-area-profiles.json").write_text(
        json.dumps(doc, indent=2) + "\n")
    print(f"wrote data/service-area-profiles.json: {len(profiles)} centers, "
          f"{len(opo_profiles)} OPO service areas")


if __name__ == "__main__":
    main()
