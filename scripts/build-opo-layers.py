#!/usr/bin/env python3
"""Build the OPO service-area layers (N-03) from the HRSA workbook.

Outputs (committed, consumed by the center page and the profiles build):
  data/opo-service-areas.json  county FIPS -> OPO, plus per-OPO county lists
  data/opo-rates.json          per-OPO Procured Organ Transplant Rates
  data/center-opo.json         SRTR center code -> OPO, county, method

Source: HRSA Data Warehouse, "Organ Donation and Transplantation Data"
(OPTN data via HRSA), sheets "OPO Service Area by County" and "OPO - POTR".
  https://data.hrsa.gov/DataDownload/DD_Files/Organ_Donation_and_Transplantation_Data.xlsx
Workbook vintage used for the committed outputs: Last Refresh Date
November 16, 2026; coverage January 1, 2021 - July 31, 2026 (read from the
workbook itself at build time and stamped into each file's _meta).

Suppression: HRSA replaces small cells with the literal string "Suppressed".
Those cells are emitted as rate=null with suppressed=true, never as 0.

OPO codes: the workbook identifies OPOs by name + HQ state only. Codes are
assigned by a county-modal crosswalk against data/opo-mapping.json (the
repo's existing county->code map): for each workbook OPO, the code that the
repo map assigns to the largest share of that OPO's listed counties wins.
The agreement share is recorded in _meta so a future refresh that scrambles
the crosswalk is visible instead of silent.

Center -> county method (documented, no external geocoder):
  1. The center's ZIP (data/center-contacts.json) is looked up in the Census
     2024 Gazetteer ZCTA centroids (data/zip-centroids.json). The ZCTA
     centroid is placed in a county by point-in-polygon against the repo's
     county polygons (data/geo/us-counties.topojson, Census TIGER-derived).
     Method: "zip_zcta_centroid_point_in_polygon".
  2. ZIPs that are not ZCTAs (unique facility ZIPs, e.g. Cleveland Clinic's
     44195) and ZIPs whose centroid lands outside every polygon fall back to
     the center's own SRTR coordinates (data/srtr-all-centers.json) with the
     same point-in-polygon test. Method: "center_latlon_point_in_polygon".
  3. If that also fails, the nearest county centroid from the Census 2024
     Gazetteer counties file is used. Method: "nearest_county_centroid".
County FIPS are validated against the same Gazetteer counties file.

Usage:
    python3 scripts/build-opo-layers.py \
        --excel /path/to/Organ_Donation_and_Transplantation_Data.xlsx \
        --gazetteer /path/to/2024_Gaz_counties_national.txt

    --excel omitted: downloads the workbook from HRSA (as in
    build-opo-mapping-hrsa.py). --gazetteer omitted: downloads the 2024
    Gazetteer counties zip from www2.census.gov.
"""

import argparse
import io
import json
import sys
import tempfile
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    import openpyxl
except ImportError:
    print("ERROR: openpyxl required. Install with: pip install openpyxl")
    sys.exit(1)

REPO = Path(__file__).resolve().parent.parent
DATA_DIR = REPO / "data"
HRSA_URL = ("https://data.hrsa.gov/DataDownload/DD_Files/"
            "Organ_Donation_and_Transplantation_Data.xlsx")
GAZETTEER_URL = ("https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
                 "2024_Gazetteer/2024_Gaz_counties_national.zip")


# ── Inputs ──────────────────────────────────────────────────────────────

def load_workbook(path):
    return openpyxl.load_workbook(path, read_only=True, data_only=True)


def sheet_rows(wb, sheet):
    ws = wb[sheet]
    rows = [r for r in ws.iter_rows(values_only=True)]
    header = rows[0]
    data = [r for r in rows[1:] if r[0] is not None]
    return header, data


def coverage_from(rows, refresh_i, start_i, end_i):
    """Coverage strings are repeated on every row; read them off the first."""
    r = rows[0]
    return {
        "lastRefreshDate": str(r[refresh_i]),
        "dateRangeStart": str(r[start_i]),
        "dateRangeEnd": str(r[end_i]),
    }


def parse_opo_name(raw):
    """'Legacy of Hope (AL)' -> ('Legacy of Hope', 'AL')."""
    raw = str(raw).strip()
    if raw.endswith(")") and " (" in raw:
        name, state = raw.rsplit(" (", 1)
        return name, state[:-1]
    return raw, None


# ── OPO code crosswalk ──────────────────────────────────────────────────

def assign_opo_codes(opo_counties, repo_county_to_opo):
    """Modal repo code over each OPO's listed counties.

    Returns {workbook_name: (code, matched, total)}.
    """
    out = {}
    for name, fips_list in opo_counties.items():
        codes = Counter(repo_county_to_opo.get(f) for f in fips_list)
        codes.pop(None, None)
        if not codes:
            out[name] = (None, 0, len(fips_list))
            continue
        code, matched = codes.most_common(1)[0]
        out[name] = (code, matched, len(fips_list))
    return out


# ── TopoJSON county polygons ────────────────────────────────────────────

def decode_county_polygons(topo):
    """Decode us-counties.topojson to {fips: [(bbox, [rings, ...]), ...]}.

    A geometry is a list of polygons; a polygon is a list of rings
    (outer ring first, then holes). Rings are (lon, lat) point lists.
    """
    scale = topo["transform"]["scale"]
    translate = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        pts = []
        x = y = 0
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * scale[0] + translate[0], y * scale[1] + translate[1]))
        arcs.append(pts)

    def arc_pts(idx):
        if idx >= 0:
            return arcs[idx]
        return list(reversed(arcs[~idx]))

    def ring_pts(ring):
        pts = []
        for idx in ring:
            seg = arc_pts(idx)
            pts.extend(seg[1:] if pts else seg)
        return pts

    counties = {}
    for geom in topo["objects"]["counties"]["geometries"]:
        polys = []
        if geom["type"] == "Polygon":
            raw_polys = [geom["arcs"]]
        elif geom["type"] == "MultiPolygon":
            raw_polys = geom["arcs"]
        else:
            continue
        for raw_poly in raw_polys:
            rings = [ring_pts(r) for r in raw_poly]
            if not rings:
                continue
            xs = [p[0] for p in rings[0]]
            ys = [p[1] for p in rings[0]]
            bbox = (min(xs), min(ys), max(xs), max(ys))
            polys.append((bbox, rings))
        if polys:
            counties[geom["id"]] = polys
    return counties


def _ring_contains(ring, lon, lat):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and \
                (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def point_in_county(polys, lon, lat):
    for bbox, rings in polys:
        if not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            continue
        if not _ring_contains(rings[0], lon, lat):
            continue
        if any(_ring_contains(hole, lon, lat) for hole in rings[1:]):
            continue
        return True
    return False


def locate_county(counties, lon, lat):
    for fips, polys in counties.items():
        if point_in_county(polys, lon, lat):
            return fips
    return None


# ── Gazetteer counties ──────────────────────────────────────────────────

def load_gazetteer(path):
    """{fips: {name, state, lat, lon}} from the 2024 Gazetteer counties file."""
    out = {}
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        idx = {name.strip(): i for i, name in enumerate(header)}
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(header):
                continue
            fips = parts[idx["GEOID"]].strip()
            out[fips] = {
                "name": parts[idx["NAME"]].strip(),
                "state": parts[idx["USPS"]].strip(),
                "lat": float(parts[idx["INTPTLAT"]]),
                "lon": float(parts[idx["INTPTLONG"]]),
            }
    return out


def nearest_gazetteer_county(gazetteer, lon, lat):
    best, best_d2 = None, None
    for fips, g in gazetteer.items():
        d2 = (g["lon"] - lon) ** 2 + (g["lat"] - lat) ** 2
        if best_d2 is None or d2 < best_d2:
            best, best_d2 = fips, d2
    return best


# ── Build: service areas ────────────────────────────────────────────────

def build_service_areas(wb, code_map):
    header, rows = sheet_rows(wb, "OPO Service Area by County")
    coverage = coverage_from(rows, 5, 6, 7)

    counties = {}
    opo_counties = defaultdict(list)       # workbook name -> [fips] (all rows)
    for r in rows:
        name_raw, fips = str(r[0]).strip(), str(r[1]).zfill(5)
        opo_counties[name_raw].append(fips)
        entry = counties.get(fips)
        if entry is None:
            counties[fips] = {
                "fips": fips,
                "countyName": r[3],
                "stateName": r[2],
                "opoName": name_raw,
                "shared": False,
                "overlapOpoNames": [],
                "overlapOpos": [],
            }
        else:
            # County listed under a second OPO: shared service area. The
            # first-listed OPO stays primary; this one is recorded as overlap.
            entry["shared"] = True
            if name_raw not in entry["overlapOpoNames"]:
                entry["overlapOpoNames"].append(name_raw)

    opos = {}
    for name_raw, fips_list in sorted(opo_counties.items()):
        name, hq_state = parse_opo_name(name_raw)
        code, matched, total = code_map[name_raw]
        primary = [f for f in dict.fromkeys(fips_list)
                   if counties[f]["opoName"] == name_raw]
        shared_here = [f for f in primary if counties[f]["shared"]]
        overlap_in = [f for f, c in counties.items()
                      if name_raw in c["overlapOpoNames"]]
        opos[name_raw] = {
            "code": code,
            "name": name,
            "nameWithState": name_raw,
            "hqState": hq_state,
            "countyCount": len(primary),
            "sharedCountyCount": len(shared_here),
            "counties": sorted(primary),
            "serviceAreaCounties": sorted(set(primary) | set(overlap_in)),
            "codeCrosswalk": {
                "matchedCounties": matched,
                "totalCounties": total,
            },
        }
        for f in primary:
            counties[f]["opo"] = code
        for f in overlap_in:
            counties[f]["overlapOpos"] = sorted(
                code_map[n][0] for n in counties[f]["overlapOpoNames"])

    shared_n = sum(1 for c in counties.values() if c["shared"])
    doc = {
        "_meta": {
            "description": "OPO service areas by county, from the HRSA "
                           "Organ Donation and Transplantation Data workbook "
                           "(OPTN data via HRSA Data Warehouse), sheet "
                           "'OPO Service Area by County'.",
            "source": HRSA_URL,
            "sheet": "OPO Service Area by County",
            "lastRefreshDate": coverage["lastRefreshDate"],
            "coverage": f"{coverage['dateRangeStart']} - {coverage['dateRangeEnd']}",
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "totalCounties": len(counties),
            "totalOpos": len(opos),
            "sharedCounties": shared_n,
            "notes": "Counties listed under two OPOs in the workbook are "
                     "shared service areas: 'opo' is the first-listed "
                     "(primary) OPO and 'overlapOpos' names the other. "
                     "Per-OPO 'serviceAreaCounties' includes shared counties "
                     "for both OPOs. OPO codes come from a county-modal "
                     "crosswalk against data/opo-mapping.json; the workbook "
                     "itself carries names only (see 'codeCrosswalk').",
        },
        "opos": opos,
        "counties": counties,
    }
    return doc, coverage


# ── Build: OPO rates ────────────────────────────────────────────────────

def parse_rate(value):
    """Workbook cell -> (rate_percent_or_None, suppressed_bool)."""
    if value is None:
        return None, False
    if isinstance(value, (int, float)):
        return float(value), False
    s = str(value).strip()
    if s.lower().startswith("suppressed"):
        return None, True
    if s in (".", ""):
        return None, False
    if s.endswith("%"):
        return float(s[:-1]), False
    return float(s), False


def build_rates(wb, code_map):
    header, rows = sheet_rows(wb, "OPO - POTR")
    coverage = coverage_from(rows, 4, 5, 6)
    field = header[3]

    years = sorted({int(r[1]) for r in rows})
    organs = sorted({str(r[2]) for r in rows})
    opos = {}
    national = {}
    suppressed_cells = 0
    for r in rows:
        name_raw, year, organ = str(r[0]).strip(), int(r[1]), str(r[2])
        rate, suppressed = parse_rate(r[3])
        if suppressed:
            suppressed_cells += 1
        cell = {"rate": rate, "suppressed": suppressed}
        if name_raw == "Average of All OPOs":
            national.setdefault(organ, {})[str(year)] = cell
            continue
        entry = opos.setdefault(name_raw, {"rates": {}})
        entry["rates"].setdefault(organ, {})[str(year)] = cell

    opos_out = {}
    for name_raw, entry in sorted(opos.items()):
        name, hq_state = parse_opo_name(name_raw)
        code, _, _ = code_map[name_raw]
        opos_out[name_raw] = {
            "code": code,
            "name": name,
            "nameWithState": name_raw,
            "hqState": hq_state,
            "rates": entry["rates"],
        }

    doc = {
        "_meta": {
            "description": "Procured Organ Transplant Rate by OPO, year and "
                           "organ, from the HRSA Organ Donation and "
                           "Transplantation Data workbook (OPTN data via "
                           "HRSA Data Warehouse), sheet 'OPO - POTR'.",
            "source": HRSA_URL,
            "sheet": "OPO - POTR",
            "field": field,
            "definition": "Procured Organ Transplant Rate (Organ Utilization "
                          "Rate) = deceased donor organs transplanted / "
                          "deceased donor organs recovered, per the "
                          "workbook's READ ME FIRST sheet. Rates can exceed "
                          "100% for liver (split livers).",
            "lastRefreshDate": coverage["lastRefreshDate"],
            "coverage": f"{coverage['dateRangeStart']} - {coverage['dateRangeEnd']}",
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "totalOpos": len(opos_out),
            "suppressedCells": suppressed_cells,
            "notes": "Rates are percentages as printed in the workbook. "
                     "Cells HRSA suppressed are rate=null with "
                     "suppressed=true; they are never zero-filled. The "
                     "final coverage year is partial (data through "
                     "July 31, 2026). 'Average of All OPOs' rows are kept "
                     "separately under nationalAverage.",
        },
        "years": years,
        "organs": organs,
        "nationalAverage": national,
        "opos": opos_out,
    }
    return doc


# ── Build: center -> OPO ────────────────────────────────────────────────

def build_center_opo(service_areas, gazetteer):
    centers = json.loads((DATA_DIR / "srtr-all-centers.json").read_text())["centers"]
    contacts = json.loads((DATA_DIR / "center-contacts.json").read_text())["contacts"]
    zips = json.loads((DATA_DIR / "zip-centroids.json").read_text())["zips"]
    topo = json.loads((DATA_DIR / "geo" / "us-counties.topojson").read_text())
    counties_geo = decode_county_polygons(topo)
    repo_map = json.loads((DATA_DIR / "opo-mapping.json").read_text())
    repo_center_opo = repo_map.get("centerOpoMap", {})

    sa_counties = service_areas["counties"]
    out = {}
    method_counts = Counter()
    agree = disagree = 0
    disagreements = []
    for code in sorted(centers):
        center = centers[code]
        contact = contacts.get(code, {})
        zip_full = contact.get("zip") or ""
        zip5 = zip_full[:5]
        fips = None
        method = None
        zip_not_zcta = bool(zip5) and zip5 not in zips

        if zip5 and not zip_not_zcta:
            zlat, zlon = zips[zip5]
            fips = locate_county(counties_geo, zlon, zlat)
            if fips:
                method = "zip_zcta_centroid_point_in_polygon"
        if fips is None and center.get("lat") and center.get("lon"):
            fips = locate_county(counties_geo, center["lon"], center["lat"])
            if fips:
                method = "center_latlon_point_in_polygon"
        if fips is None and center.get("lat") and center.get("lon"):
            fips = nearest_gazetteer_county(gazetteer, center["lon"], center["lat"])
            method = "nearest_county_centroid"
        method_counts[method] += 1

        sa = sa_counties.get(fips) if fips else None
        record = {
            "code": code,
            "opo": sa["opo"] if sa else None,
            "opoName": sa["opoName"] if sa else None,
            "countyFips": fips,
            "countyName": (sa["countyName"] if sa
                           else (gazetteer.get(fips, {}).get("name") if fips else None)),
            "stateAbbr": center.get("state_abbr"),
            "zip": zip_full or None,
            "zipNotZcta": zip_not_zcta,
            "method": method,
            "sharedCounty": bool(sa and sa["shared"]),
            "overlapOpos": sa["overlapOpos"] if sa else [],
        }
        out[code] = record

        repo_code = repo_center_opo.get(code)
        if repo_code is not None and record["opo"] is not None:
            if repo_code == record["opo"]:
                agree += 1
            else:
                disagree += 1
                disagreements.append(
                    {"center": code, "built": record["opo"], "repo": repo_code})

    doc = {
        "_meta": {
            "description": "Transplant center -> OPO assignment. The county "
                           "serving each center is found from downloaded "
                           "data only (see 'method' per center), then mapped "
                           "to its OPO via data/opo-service-areas.json "
                           "(HRSA workbook).",
            "source": HRSA_URL,
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "totalCenters": len(out),
            "methods": dict(method_counts),
            "crossCheckVsRepoOpoMapping": {
                "agree": agree,
                "disagree": disagree,
                "note": "Comparison against data/opo-mapping.json "
                        "centerOpoMap (built March 2026 from an earlier "
                        "workbook vintage via the FCC Census Area API). "
                        "Disagreements are listed; the HRSA November 2026 "
                        "workbook is the source of truth here.",
                "disagreements": disagreements,
            },
        },
        "centers": out,
    }
    return doc


# ── Main ────────────────────────────────────────────────────────────────

def fetch_default(url, suffix):
    tmp = Path(tempfile.mkdtemp()) / ("download" + suffix)
    urllib.request.urlretrieve(url, tmp)
    return tmp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--excel", help="Path to the HRSA workbook "
                                    "(default: download from HRSA)")
    ap.add_argument("--gazetteer", help="Path to 2024_Gaz_counties_national.txt "
                                        "(default: download from Census)")
    args = ap.parse_args()

    if args.excel:
        excel_path = Path(args.excel)
    else:
        excel_path = fetch_default(HRSA_URL, ".xlsx")
    if args.gazetteer:
        gaz_path = Path(args.gazetteer)
    else:
        zip_path = fetch_default(GAZETTEER_URL, ".zip")
        with zipfile.ZipFile(zip_path) as z:
            name = [n for n in z.namelist() if n.endswith(".txt")][0]
            gaz_path = Path(tempfile.mkdtemp()) / name
            gaz_path.write_bytes(z.read(name))

    wb = load_workbook(excel_path)

    # Code crosswalk needs each OPO's county list first.
    _, sa_rows = sheet_rows(wb, "OPO Service Area by County")
    opo_counties = defaultdict(list)
    for r in sa_rows:
        opo_counties[str(r[0]).strip()].append(str(r[1]).zfill(5))
    repo_map = json.loads((DATA_DIR / "opo-mapping.json").read_text())
    repo_county_to_opo = {f: v["opo"] for f, v in repo_map["countyToOpo"].items()}
    code_map = assign_opo_codes(opo_counties, repo_county_to_opo)
    for name, (code, matched, total) in sorted(code_map.items()):
        print(f"code crosswalk: {name} -> {code} ({matched}/{total} counties)")

    service_areas, _ = build_service_areas(wb, code_map)
    rates = build_rates(wb, code_map)
    gazetteer = load_gazetteer(gaz_path)
    center_opo = build_center_opo(service_areas, gazetteer)

    for filename, doc in [("opo-service-areas.json", service_areas),
                          ("opo-rates.json", rates),
                          ("center-opo.json", center_opo)]:
        (DATA_DIR / filename).write_text(json.dumps(doc, indent=2) + "\n")
        print(f"wrote data/{filename}")

    print(f"service areas: {service_areas['_meta']['totalCounties']} counties, "
          f"{service_areas['_meta']['totalOpos']} OPOs, "
          f"{service_areas['_meta']['sharedCounties']} shared counties")
    print(f"rates: {rates['_meta']['totalOpos']} OPOs, "
          f"{rates['_meta']['suppressedCells']} suppressed cells")
    print(f"centers: {center_opo['_meta']['totalCenters']} mapped, "
          f"methods={center_opo['_meta']['methods']}, "
          f"cross-check agree={center_opo['_meta']['crossCheckVsRepoOpoMapping']['agree']} "
          f"disagree={center_opo['_meta']['crossCheckVsRepoOpoMapping']['disagree']}")


if __name__ == "__main__":
    main()
