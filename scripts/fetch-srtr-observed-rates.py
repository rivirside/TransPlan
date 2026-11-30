#!/usr/bin/env python3
"""
Fetch observed SRTR center-level outcome RATES — ground truth for calibration
and temporal validation.

The main SRTR pipeline (parse-srtr-reports.py) reads Table B7 but converts the
1-year transplant rate (SAL_TOTTX_C12) into a volume count and discards the
rate itself. That rate is exactly the ground truth needed to validate the
model's center-level predictions, so this script extracts and persists it.

For each organ × center it stores the observed 12-month:
  - transplant_rate   (SAL_TOTTX_C12)  — % of listed candidates transplanted
  - waitlist_death_rate (SAL_WLDIED_C12)
  - delisting_rate    (sum of SAL_REMDET/REMREC/REFTX_C12 — worsened / improved / refused)
  - n                 (SAL_N_C)        — cohort size (for sparsity weighting)
and the national baselines (…_U12).

DATA SOURCE (verified 2026-06): SRTR migrated to srtr.hrsa.gov.
  - Current release per-organ xls:
      https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables/csrs_final_tables_2605_<ORG>.xls
  - Historical all-organ zip bundles (one per release):
      https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables_all/csrs_final_tables_<CODE>all.zip
  Release codes end in 05/11 (+ early 06); there is NO January release.

SCHEMA ERAS (handled automatically by scanning for the sheet that contains
SAL_TOTTX_C12 rather than hardcoding a sheet name):
  - 2111 → 2511: column lives in a dedicated "Table B7" sheet.
  - 1811 → 2105: no/empty "Table B7"; column lives in "Table B6".
  - 2006 and older: no SAL_* columns at all → transplant_rate unavailable; the
    release is skipped with a logged warning.

Outputs:
  - data/srtr-observed-rates.json             (current release, used by calibration)
  - data/srtr-observed-rates-historical.json  (all releases, keyed by code; for #237)

Usage:
    cd TransPlan && .venv/bin/python scripts/fetch-srtr-observed-rates.py            # current
    cd TransPlan && .venv/bin/python scripts/fetch-srtr-observed-rates.py --historical  # all releases
    cd TransPlan && .venv/bin/python scripts/fetch-srtr-observed-rates.py --organ lung
"""
import argparse
import io
import json
import re
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import xlrd

REPO_ROOT = Path(__file__).parent.parent
OUT_PATH = REPO_ROOT / "data" / "srtr-observed-rates.json"
OUT_HIST_PATH = REPO_ROOT / "data" / "srtr-observed-rates-historical.json"

CURRENT_CODE = "2605"
CURRENT_BASE = "https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables"
ARCHIVE_BASE = "https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables_all"

# Historical release codes → nominal year. 05/11 (+ 06); no January release.
HISTORICAL = {
    "1811": 2018, "1905": 2019, "1911": 2019, "2006": 2020, "2011": 2020,
    "2105": 2021, "2111": 2021, "2205": 2022, "2211": 2022, "2305": 2023,
    "2311": 2023, "2405": 2024, "2411": 2024, "2505": 2025, "2511": 2025,
}

ORGAN_CODES = {
    "kidney": "KI", "liver": "LI", "heart": "HR",
    "lung": "LU", "pancreas": "PA", "intestine": "IN",
}

# Table B7/B6 variable codes (center = _C12, national = _U12)
TX_C, TX_U = "SAL_TOTTX_C12", "SAL_TOTTX_U12"
DIED_C, DIED_U = "SAL_WLDIED_C12", "SAL_WLDIED_U12"
DELIST_C = ["SAL_REMDET_C12", "SAL_REMREC_C12", "SAL_REFTX_C12"]
DELIST_U = ["SAL_REMDET_U12", "SAL_REMREC_U12", "SAL_REFTX_U12"]
N_C = "SAL_N_C"

_UA = {"User-Agent": "Mozilla/5.0 TransPlan/2.0 (research)"}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=180) as resp:
        return resp.read()


def current_xls(organ_code: str) -> bytes:
    # Prefer the locally staged workbook (data/srtr-raw/, staged by
    # fetch-srtr-excel.py or copied from a verified download) so a refresh
    # does not silently re-download; fall back to the archive URL.
    local = (REPO_ROOT / "data" / "srtr-raw" /
             f"csrs_final_tables_{CURRENT_CODE}_{organ_code}.xls")
    if local.exists():
        return local.read_bytes()
    return _get(f"{CURRENT_BASE}/csrs_final_tables_{CURRENT_CODE}_{organ_code}.xls")


def release_members(code: str) -> dict[str, bytes]:
    """Download a release's all-organ zip; return {organ_code: xls_bytes}."""
    zbytes = _get(f"{ARCHIVE_BASE}/csrs_final_tables_{code}all.zip")
    zf = zipfile.ZipFile(io.BytesIO(zbytes))
    out = {}
    for name in zf.namelist():
        m = re.search(r"_(KI|LI|HR|LU|PA|IN)\.xls$", name, re.I)  # skip HL/KP combos
        if m and not name.endswith("/"):
            out[m.group(1).upper()] = zf.read(name)
    return out


def _num(sheet, row: int, col: int):
    try:
        return float(sheet.cell_value(row, col))
    except (ValueError, TypeError):
        return None


# Shared xls helpers (#339)
import importlib.util as _ilu
_sx_spec = _ilu.spec_from_file_location(
    "srtr_xls_utils", Path(__file__).parent / "srtr_xls_utils.py")
sx = _ilu.module_from_spec(_sx_spec)
_sx_spec.loader.exec_module(sx)


def _find_outcomes_sheet(wb):
    """(sheet, headers) for the sheet carrying SAL_TOTTX_C12 (#339: shared
    era-proof scan; Table B7 newer / Table B6 older preferred first)."""
    return sx.find_sheet_with(wb, TX_C, preferred=("Table B7", "Table B6"))


_is_center_code = sx.is_center_code


def extract_rates(xls_bytes: bytes) -> dict | None:
    """Extract per-center observed rates (percentages). None if no SAL_TOTTX_C12."""
    wb = xlrd.open_workbook(file_contents=xls_bytes)
    sh, hdr = _find_outcomes_sheet(wb)
    if sh is None:
        return None  # pre-SAL_* schema (e.g. 2006)

    def col(code: str):
        return hdr.index(code) if code in hdr else None

    code_col = col("CTR_CD")
    if code_col is None:
        return None
    tx_c, died_c = col(TX_C), col(DIED_C)
    delist_cols = [col(c) for c in DELIST_C if col(c) is not None]
    n_col = col(N_C)

    centers = {}
    for r in range(1, sh.nrows):
        if not _is_center_code(sh.cell_value(r, code_col)):
            continue  # skips the label row and any footer rows
        ctr = str(sh.cell_value(r, code_col)).strip()
        tx = _num(sh, r, tx_c) if tx_c is not None else None
        if tx is None:
            continue
        delist = sum((_num(sh, r, c) or 0.0) for c in delist_cols)
        centers[ctr] = {
            "transplant_rate": round(tx, 4),
            "waitlist_death_rate": round(_num(sh, r, died_c) or 0.0, 4) if died_c is not None else None,
            "delisting_rate": round(delist, 4),
            "n": int(_num(sh, r, n_col)) if (n_col is not None and _num(sh, r, n_col)) else None,
        }

    # First data row carries the constant _U12 national baselines.
    first = next((r for r in range(1, sh.nrows) if _is_center_code(sh.cell_value(r, code_col))), 2)
    national = {}
    for label, code in [("transplant_rate", TX_U), ("waitlist_death_rate", DIED_U)]:
        ci = col(code)
        if ci is not None:
            national[label] = round(_num(sh, first, ci) or 0.0, 4)
    du = [col(c) for c in DELIST_U if col(c) is not None]
    if du:
        national["delisting_rate"] = round(sum((_num(sh, first, c) or 0.0) for c in du), 4)

    return {"centers": centers, "national": national, "source_sheet": sh.name}


def fetch_one_release(code: str, organs: list[str], from_zip: bool) -> dict:
    """Return {organ: {centers, national, ...}} for one release."""
    members = release_members(code) if from_zip else None
    out = {}
    for organ in organs:
        oc = ORGAN_CODES[organ]
        try:
            xls = members[oc] if from_zip else current_xls(oc)
        except KeyError:
            print(f"    {organ}: not in bundle", file=sys.stderr)
            continue
        except Exception as e:
            print(f"    {organ}: download error {e}", file=sys.stderr)
            continue
        data = extract_rates(xls)
        if data is None:
            print(f"    {organ}: no SAL_TOTTX_C12 (pre-SAL schema) — skipped")
            continue
        out[organ] = data
        print(f"    {organ}: {len(data['centers'])} centers "
              f"(sheet {data['source_sheet']}, national {data['national'].get('transplant_rate')}%)")
    return out


def merge_with_existing(fresh: dict, fetched: list, path=None) -> dict:
    """Carry forward organs this run did not fetch.

    A --organ run builds its output from the selected organs alone. Writing
    that straight out replaces the calibration ground truth with a file
    covering one organ, and calibration reports a missing organ by skipping
    every center in it rather than by failing. Fifteen modules read this file.

    A run that fetched EVERY organ is authoritative and is passed through
    untouched, so an organ the release genuinely dropped can still be dropped.
    """
    path = OUT_PATH if path is None else path
    if set(fetched) >= set(ORGAN_CODES):
        return fresh
    if not path.exists():
        return fresh
    try:
        existing = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return fresh

    merged = dict(fresh)
    carried = []
    for organ, block in existing.items():
        if organ == "_meta" or organ in fresh:
            continue
        merged[organ] = block
        carried.append(organ)
    if carried:
        merged.setdefault("_meta", {})["carriedForward"] = sorted(carried)
        print(f"  carried forward (not fetched this run): {', '.join(sorted(carried))}")
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--organ", choices=list(ORGAN_CODES), help="One organ (default: all)")
    ap.add_argument("--historical", action="store_true",
                    help="Fetch all releases -> srtr-observed-rates-historical.json")
    args = ap.parse_args()
    organs = [args.organ] if args.organ else list(ORGAN_CODES)

    if not args.historical:
        # Current release only (per-organ xls) — preserves the calibration input.
        out = {"_meta": {
            "source": f"SRTR PSR Table B7, release {CURRENT_CODE} (srtr.hrsa.gov)",
            "fields": "12-month observed rates (%): transplant_rate=SAL_TOTTX_C12, "
                      "waitlist_death_rate=SAL_WLDIED_C12, "
                      "delisting_rate=sum(REMDET,REMREC,REFTX)",
            "fetchedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }}
        print(f"Current release {CURRENT_CODE}:")
        out.update(fetch_one_release(CURRENT_CODE, organs, from_zip=False))
        out = merge_with_existing(out, organs)
        OUT_PATH.write_text(json.dumps(out, indent=2))
        print(f"\nWrote {OUT_PATH.relative_to(REPO_ROOT)}")
        return

    # Historical: every release via zip bundles → keyed by release code.
    out = {"_meta": {
        "source": "SRTR PSR Table B7/B6 all-organ zip bundles (srtr.hrsa.gov)",
        "fields": "12-month observed rates (%) per center; see srtr-observed-rates.json",
        "schema_note": "SAL_TOTTX_C12 in 'Table B7' for 2111+, 'Table B6' for "
                       "1811-2105; absent in 2006 and older (those releases skipped).",
        "releases": list(HISTORICAL.keys()),
        "fetchedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }, "releases": {}}
    for code, year in HISTORICAL.items():
        print(f"Release {code} (year {year}):")
        rel = fetch_one_release(code, organs, from_zip=True)
        if rel:
            out["releases"][code] = {"year": year, "organs": rel}
    OUT_HIST_PATH.write_text(json.dumps(out, indent=2))
    got = sum(len(v["organs"]) for v in out["releases"].values())
    print(f"\nWrote {OUT_HIST_PATH.relative_to(REPO_ROOT)} "
          f"({len(out['releases'])} releases, {got} release×organ tables)")


if __name__ == "__main__":
    main()
