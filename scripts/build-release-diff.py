#!/usr/bin/env python3
"""Build a per-center diff between two SRTR PSR releases (N-01).

Compares the program roster (Table B1), SRTR's official tier ratings
(Tiers sheet), the Table B10 wait-time factor, and Table B1 transplant
volume between two releases, and writes data/release-diff-<FROM>-<TO>.json
for the "What changed in this SRTR release" view on centers.html.

Each side is given as one of:
  * a 4-digit release code (e.g. 2511) resolved to
    data/srtr-archive/csrs_final_tables_<CODE>all.zip
  * a path to a csrs_final_tables_*all.zip archive
  * a path to a directory holding csrs_final_tables_*_<ORG>.xls workbooks

Volume is Table B1's two-year waitlist-activity cohort: transplants
performed at the center (WLA_REMTXC_* + WLA_REMTXL_*, the NC1 + NC2
cohort-year counts; the PCZ/PRZ/PUZ columns are percentages, not counts).
The wait factor is the site's own derivation
(srtr_xls_utils.wait_factor_from_percentiles: center vs national Table
B10 P50 ratio, P25 fallback, clamped), so a diff of factors is a diff of
exactly what the site displays. Tier fields reuse fetch-srtr-tiers.py's
extraction, so tiers here are identical to data/srtr-tiers-centers.json.

Regression property: diffing a release against itself yields no new or
closed programs, no tier changes, and zero deltas everywhere.
"""
import argparse
import importlib.util
import json
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import xlrd

REPO = Path(__file__).parent.parent
ARCHIVE = REPO / "data" / "srtr-archive"

_sx_spec = importlib.util.spec_from_file_location(
    "srtr_xls_utils", REPO / "scripts" / "srtr_xls_utils.py")
sx = importlib.util.module_from_spec(_sx_spec)
_sx_spec.loader.exec_module(sx)

_tiers_spec = importlib.util.spec_from_file_location(
    "fetch_srtr_tiers", REPO / "scripts" / "fetch-srtr-tiers.py")
tiers_mod = importlib.util.module_from_spec(_tiers_spec)
_tiers_spec.loader.exec_module(tiers_mod)

# All eight PSR workbooks (the six site organs plus KP and HL, which have
# B1/Tiers/B10 sheets even though the site models them under kidney/heart).
ORGAN_CODES = {"KI": "kidney", "LI": "liver", "HR": "heart", "LU": "lung",
               "PA": "pancreas", "IN": "intestine",
               "KP": "kidney-pancreas", "HL": "heart-lung"}

B1_COUNT_COLS = {
    "transplants": ("WLA_REMTXC_NC1", "WLA_REMTXC_NC2",
                    "WLA_REMTXL_NC1", "WLA_REMTXL_NC2"),
    "new_listings": ("WLA_ADDCEN_NC1", "WLA_ADDCEN_NC2"),
}
B10_COLS = {"p25": "TTT_25_C", "p50": "TTT_50_C"}
B10_NAT_COLS = {"p25": "TTT_25_U", "p50": "TTT_50_U"}


def resolve_source(spec: str) -> tuple[str, list[Path]]:
    """(label, [workbook paths]) for a release code, zip path, or dir."""
    p = Path(spec)
    if spec.isdigit() and len(spec) == 4:
        z = ARCHIVE / f"csrs_final_tables_{spec}all.zip"
        if not z.exists():
            raise SystemExit(f"archive zip not found: {z}")
        return spec, extract_zip(z)
    if p.is_dir():
        files = sorted(p.glob("csrs_final_tables_*.xls"))
        if not files:
            raise SystemExit(f"no csrs_final_tables_*.xls in {p}")
        label = files[0].name.split("_")[-2] if "_" in files[0].name else spec
        return label, files
    if p.suffix == ".zip" and p.exists():
        return p.stem, extract_zip(p)
    raise SystemExit(f"cannot resolve release source: {spec}")


def extract_zip(zpath: Path) -> list[Path]:
    tmp = Path(tempfile.mkdtemp(prefix="srtr-diff-"))
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(tmp)
    return sorted(tmp.glob("*.xls"))


def organ_of(path: Path) -> str | None:
    code = path.stem.rsplit("_", 1)[-1].upper()
    return code if code in ORGAN_CODES else None


def extract_b1(path: Path) -> dict:
    """{code: {name, transplants, new_listings}} from Table B1."""
    wb = xlrd.open_workbook(str(path))
    sheet, hdr = sx.find_sheet_with(wb, "WLA_ADDCEN_NC1",
                                    preferred=("Table B1",))
    if sheet is None:
        return {}
    name_col = sx.col_index(hdr, "ENTIRE_NAME")
    ctr_col = sx.col_index(hdr, "CTR_CD")
    cols = {k: [sx.col_index(hdr, c) for c in names]
            for k, names in B1_COUNT_COLS.items()}
    out = {}
    for r in range(1, sheet.nrows):
        code = str(sheet.cell_value(r, ctr_col)).strip()
        if not sx.is_center_code(code):
            continue
        rec = {"name": str(sheet.cell_value(r, name_col)).strip()}
        for k, idxs in cols.items():
            total = 0.0
            seen = False
            for i in idxs:
                v = sx.safe_float(sheet.cell_value(r, i)) if i >= 0 else None
                if v is not None and v != sx.CENSORED:
                    total += v
                    seen = True
            rec[k] = int(total) if seen else None
        out[code] = rec
    return out


def extract_wait(path: Path) -> dict:
    """{code: {wait_factor, median_months, median_censored}} from B10."""
    wb = xlrd.open_workbook(str(path))
    sheet, hdr = sx.find_sheet_with(wb, "TTT_50_C",
                                    preferred=("Table B10", "Table B9"))
    if sheet is None:
        return {}
    ctr = {k: sx.col_index(hdr, c) for k, c in B10_COLS.items()}
    nat = {k: sx.col_index(hdr, c) for k, c in B10_NAT_COLS.items()}
    ctr_col = sx.col_index(hdr, "CTR_CD")
    nat_data = None
    rows = {}
    for r in range(1, sheet.nrows):
        code = str(sheet.cell_value(r, ctr_col)).strip()
        if not sx.is_center_code(code):
            continue
        cvals = {k: sx.safe_float(sheet.cell_value(r, i))
                 for k, i in ctr.items()}
        if nat_data is None:
            nat_data = {k: sx.safe_float(sheet.cell_value(r, i))
                        for k, i in nat.items()}
        rows[code] = cvals
    if nat_data is None:
        return {}
    out = {}
    for code, cvals in rows.items():
        factor = sx.wait_factor_from_percentiles(cvals, nat_data)
        p50 = cvals.get("p50")
        out[code] = {
            "wait_factor": round(factor, 3) if factor is not None else None,
            "median_months": (round(p50, 1)
                              if sx.is_valid(p50) else None),
            "median_censored": p50 == sx.CENSORED,
        }
    return out


def extract_release(files: list[Path]) -> dict:
    """{organ_code: {code: {name, tiers, wait_factor, ...}}} for a release."""
    release = {}
    for path in files:
        oc = organ_of(path)
        if oc is None:
            continue
        b1 = extract_b1(path)
        tiers = tiers_mod.extract(path)
        waits = extract_wait(path)
        programs = {}
        for code, rec in b1.items():
            merged = dict(rec)
            merged["tiers"] = tiers.get(code, {})
            merged.update(waits.get(code, {"wait_factor": None,
                                           "median_months": None,
                                           "median_censored": False}))
            programs[code] = merged
        release[oc] = programs
        print(f"  {oc}: {len(programs)} programs")
    return release


def pair_change(a, b):
    """{from, to, delta} for two numeric-or-None values, else None."""
    if a is None and b is None:
        return None
    delta = None
    if a is not None and b is not None:
        delta = round(b - a, 3)
    return {"from": a, "to": b, "delta": delta}


def build_diff(old: dict, new: dict) -> dict:
    programs = []
    new_programs = []
    closed_programs = []
    tier_field_changes = {}
    n_tier_change_programs = 0
    counts = {"from": 0, "to": 0, "continuing": 0}

    for oc, organ in ORGAN_CODES.items():
        old_p = old.get(oc, {})
        new_p = new.get(oc, {})
        counts["from"] += len(old_p)
        counts["to"] += len(new_p)
        for code in sorted(set(new_p) - set(old_p)):
            new_programs.append({"code": code, "organ": organ,
                                 "name": new_p[code]["name"]})
        for code in sorted(set(old_p) - set(new_p)):
            closed_programs.append({"code": code, "organ": organ,
                                    "name": old_p[code]["name"]})
        for code in sorted(set(old_p) & set(new_p)):
            counts["continuing"] += 1
            o, n = old_p[code], new_p[code]
            tier_changes = {}
            for field in tiers_mod.FIELDS:
                ov, nv = o["tiers"].get(field), n["tiers"].get(field)
                if ov != nv:
                    tier_changes[field] = {"from": ov, "to": nv}
                    tier_field_changes[field] = \
                        tier_field_changes.get(field, 0) + 1
            if tier_changes:
                n_tier_change_programs += 1
            wf = pair_change(o["wait_factor"], n["wait_factor"])
            med = pair_change(o["median_months"], n["median_months"])
            vol = pair_change(o["transplants"], n["transplants"])
            lst = pair_change(o["new_listings"], n["new_listings"])
            changed = bool(tier_changes) or \
                (wf and wf["delta"] not in (0, None)) or \
                (vol and vol["delta"] not in (0, None))
            programs.append({
                "code": code, "organ": organ, "name": n["name"],
                "tier_changes": tier_changes,
                "wait_factor": wf, "median_months": med,
                "transplants": vol, "new_listings": lst,
                "changed": changed,
            })

    return {
        "summary": {
            "programs_from": counts["from"],
            "programs_to": counts["to"],
            "continuing_programs": counts["continuing"],
            "new_programs": len(new_programs),
            "closed_programs": len(closed_programs),
            "programs_with_tier_change": n_tier_change_programs,
            "tier_field_changes": tier_field_changes,
            "programs_with_any_change":
                sum(1 for p in programs if p["changed"]),
        },
        "new_programs": new_programs,
        "closed_programs": closed_programs,
        "programs": programs,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="from_spec", default="2511",
                    help="release code, archive zip, or workbook dir")
    ap.add_argument("--to", dest="to_spec", default="2605",
                    help="release code, archive zip, or workbook dir")
    ap.add_argument("--out", default=None,
                    help="output path (default data/release-diff-"
                         "<from>-<to>.json)")
    args = ap.parse_args()

    from_label, from_files = resolve_source(args.from_spec)
    to_label, to_files = resolve_source(args.to_spec)
    print(f"From release {from_label}:")
    old = extract_release(from_files)
    print(f"To release {to_label}:")
    new = extract_release(to_files)

    diff = build_diff(old, new)
    out = {
        "_meta": {
            "source": f"SRTR PSR National Center-Level Summary Data, "
                      f"releases {from_label} and {to_label} "
                      f"(Tables B1, B10, and the Tiers sheet)",
            "method": "Program rosters joined on center code per organ. "
                      "Tier changes use SRTR's official 1-5 ratings via "
                      "scripts/fetch-srtr-tiers.py. Wait factors use the "
                      "site's Table B10 derivation "
                      "(srtr_xls_utils.wait_factor_from_percentiles). "
                      "Volume is Table B1 transplants at the center "
                      "(deceased + living donor, two-year cohort counts "
                      "WLA_REMTXC/WLA_REMTXL NC1+NC2).",
            "from_release": from_label,
            "to_release": to_label,
            "generatedAt": datetime.now(timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "generator": "scripts/build-release-diff.py",
        },
        **diff,
    }
    out_path = Path(args.out) if args.out else REPO / "data" / \
        f"release-diff-{from_label}-{to_label}.json"
    out_path.write_text(json.dumps(out, indent=1))
    s = diff["summary"]
    print(f"Wrote {out_path}")
    print(f"  programs {s['programs_from']} -> {s['programs_to']} "
          f"({s['new_programs']} new, {s['closed_programs']} closed, "
          f"{s['programs_with_tier_change']} with tier changes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
