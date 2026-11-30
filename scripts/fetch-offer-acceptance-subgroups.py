#!/usr/bin/env python3
"""Extract per-center Offer Acceptance Rate Ratios BY DONOR SUBGROUP from
SRTR PSR Table B11 (N-04, the breakdowns behind limitation L-075).

fetch-offer-acceptance.py publishes the overall OARR plus the low-risk
subset. Table B11 carries more strata than that, and the strata are
organ-specific: kidney splits donors by KDRI band, KDPI >= 60, and
hard-to-place offers (sequence number over 100); liver splits by DCD,
HCV, PHS high-risk, distance, and hard-to-place; heart, lung, and
pancreas carry their own donor-risk splits. A single overall average
hides exactly the discretion L-075 is about: a center can look average
overall while declining nearly every hard-to-place or high-risk offer.

This script discovers the strata from the workbook itself (every
OA_<STRATUM>_HR_MN_CENTER column in Table B11) rather than hardcoding
them, takes each stratum's human-readable definition from the sheet's
label row, and writes data/offer-acceptance-subgroups.json:

  {organ: {strata: {STRATUM: label},
           national: {STRATUM: oar},
           centers: {code: {STRATUM: {oar, ci95, offers, accepts,
                                      expected}}}}}

Intestine and heart-lung have no Table B11 in the PSR workbooks, so
they are absent here and recorded in _meta; the UI renders those
programs as "not reported", never a national average (the F-12 rule).
Kidney-pancreas has a B11 but the site folds KP programs under its
kidney/pancreas organs, so it is not emitted either (also in _meta).

Never-shrink guarded like the other fetchers.
"""
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import xlrd

REPO = Path(__file__).parent.parent
RAW = REPO / "data" / "srtr-raw"
OUT = REPO / "data" / "offer-acceptance-subgroups.json"

_sx_spec = importlib.util.spec_from_file_location(
    "srtr_xls_utils", REPO / "scripts" / "srtr_xls_utils.py")
sx = importlib.util.module_from_spec(_sx_spec)
_sx_spec.loader.exec_module(sx)

ORGAN_CODES = {"kidney": "KI", "liver": "LI", "heart": "HR", "lung": "LU",
               "pancreas": "PA", "intestine": "IN"}

STRATUM_RE = re.compile(r"^OA_(.+)_HR_MN_CENTER$")
LABEL_PREFIX = "TX Program offer acceptance ratio:"

# The liver workbook's label cell for OA_PHSHIGHRISK literally contains
# the R export artifact "character(0) character(0) character(0)" in
# release 2605. The identical stratum is labeled "PHS increased risk
# donors" in the same release's heart, lung, and pancreas workbooks, so
# that label is used when a sheet label is missing or is that artifact.
FALLBACK_LABELS = {"PHSHIGHRISK": "PHS increased risk donors"}


def clean_label(stratum: str, raw: str) -> str:
    label = raw.strip()
    if label.startswith(LABEL_PREFIX):
        label = label[len(LABEL_PREFIX):].strip()
    if not label or label.startswith("character(0)"):
        label = FALLBACK_LABELS.get(stratum, stratum)
    return label[:1].upper() + label[1:] if label else label


def extract_organ(path: Path) -> dict | None:
    wb = xlrd.open_workbook(str(path))
    sheet, hdr = sx.find_sheet_with(wb, "OA_OVERALL_HR_MN_CENTER",
                                    preferred=("Table B11 & Figures B10-B14",))
    if sheet is None:
        return None
    labels = [str(sheet.cell_value(1, c)).strip() for c in range(sheet.ncols)]

    strata = []
    for name in hdr:
        m = STRATUM_RE.match(name)
        if m:
            strata.append(m.group(1))
    # OVERALL first, the rest alphabetical, for stable display order.
    strata.sort(key=lambda s: (s != "OVERALL", s))

    cols = {}
    for s in strata:
        cols[s] = {
            "oar": sx.col_index(hdr, f"OA_{s}_HR_MN_CENTER"),
            "lb": sx.col_index(hdr, f"OA_{s}_HR_LB_CENTER"),
            "ub": sx.col_index(hdr, f"OA_{s}_HR_UB_CENTER"),
            "offers": sx.col_index(hdr, f"OA_{s}_OFFERS_CENTER"),
            "accepts": sx.col_index(hdr, f"OA_{s}_ACCEPTS_CENTER"),
            "expected": sx.col_index(hdr, f"OA_{s}_EXP_ACCEPTS_CENTER"),
            "nat": sx.col_index(hdr, f"OA_{s}_HR_MN_NATION"),
        }
    stratum_labels = {s: clean_label(s, labels[cols[s]["oar"]])
                      for s in strata}

    ctr_col = sx.col_index(hdr, "CTR_CD")
    centers = {}
    national = {}
    for r in range(1, sheet.nrows):
        code = str(sheet.cell_value(r, ctr_col)).strip()
        if not sx.is_center_code(code):
            continue
        rec = {}
        for s in strata:
            c = cols[s]
            oar = sx.safe_float(sheet.cell_value(r, c["oar"]))
            if oar is None or oar == sx.CENSORED:
                continue
            entry = {"oar": round(oar, 3)}
            lb = sx.safe_float(sheet.cell_value(r, c["lb"]))
            ub = sx.safe_float(sheet.cell_value(r, c["ub"]))
            if sx.is_valid(lb) and sx.is_valid(ub):
                entry["ci95"] = [round(lb, 3), round(ub, 3)]
            for k in ("offers", "accepts", "expected"):
                if c[k] >= 0:
                    v = sx.safe_float(sheet.cell_value(r, c[k]))
                    if v is not None and v != sx.CENSORED:
                        entry[k] = round(v, 2)
            rec[s] = entry
            if s not in national and c["nat"] >= 0:
                nv = sx.safe_float(sheet.cell_value(r, c["nat"]))
                if sx.is_valid(nv):
                    national[s] = round(nv, 3)
        if rec:
            centers[code] = rec
    return {"strata": stratum_labels, "national": national,
            "centers": centers}


def main():
    result = {"_meta": {
        "source": "SRTR PSR Table B11 (offer acceptance), release 2605",
        "method": "Per-stratum OARR = risk-adjusted acceptances/expected "
                  "(SRTR Bayesian model) with 95% credible bounds. Strata "
                  "are discovered from the OA_*_HR_MN_CENTER columns of "
                  "each organ's Table B11 and defined by the sheet's own "
                  "label row; they differ by organ. N-04: the subgroup "
                  "breakdowns behind L-075's single-average caveat.",
        "label_note": "Stratum labels come from each sheet's label row. "
                      "The liver workbook's PHSHIGHRISK label cell is an "
                      "R export artifact in release 2605; the label shown "
                      "is the one the same release's heart/lung/pancreas "
                      "workbooks give the identical stratum.",
        "organs_without_b11": ["intestine", "heart-lung"],
        "organs_not_emitted": {
            "kidney-pancreas": "Table B11 exists in the KP workbook, but "
                               "the site folds KP programs under its "
                               "kidney/pancreas organs.",
        },
        "fetchedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }}
    total = 0
    for organ, code in ORGAN_CODES.items():
        path = RAW / f"csrs_final_tables_2605_{code}.xls"
        if not path.exists():
            print(f"  {organ}: raw file missing, skipped")
            continue
        block = extract_organ(path)
        if block is None:
            print(f"  {organ}: no Table B11 in workbook, skipped")
            continue
        result[organ] = block
        total += len(block["centers"])
        print(f"  {organ}: {len(block['centers'])} centers, "
              f"strata: {', '.join(block['strata'])}")

    if OUT.exists():
        old = json.loads(OUT.read_text())
        old_total = sum(len(old.get(o, {}).get("centers", {}))
                        for o in ORGAN_CODES)
        if total < 0.9 * old_total:
            print(f"REFUSING to shrink: {total} < 90% of {old_total}")
            return 1
    OUT.write_text(json.dumps(result, indent=1))
    print(f"Wrote {OUT} ({total} center-organ subgroup records)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
