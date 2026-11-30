"""SRTR PSR release detection (F-22).

SRTR migrated from www.srtr.org to srtr.hrsa.gov in June 2026. The old
watcher hashed a marketing page on the retired domain, which is why the
scheduled check failed silently through the 2511 and 2605 cycles. This
module instead probes the SRTR archive directly: per-organ workbooks live
at

    https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables/csrs_final_tables_<CODE>_<ORG>.xls

where <CODE> is the release code (YY05 / YY11 for the semi-annual May and
November releases, e.g. 2511, 2605). A HEAD request returns 200 for a
published release and 404 otherwise (verified 2026-11-30; the archive
serves no directory listing). Detection = probe candidate codes newer
than the stored one, newest first, and report the first that exists.

The stored release ships in data/srtr-release.json (`srtrLatestRelease`,
a tracked state file; data/metadata.json is gitignored fetch metadata)
so the check works on Vercel's read-only filesystem: the cron route
reports whether an update exists; updating the stored value is a repo
commit, same as a data refresh.
"""
import json
import logging
import urllib.request
from datetime import date
from pathlib import Path

from config import DATA_DIR

logger = logging.getLogger(__name__)

ARCHIVE_BASE = "https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables"
PROBE_ORGAN = "KI"  # kidney workbook: published with every release
DEFAULT_STORED_RELEASE = "2605"  # newest release known at the F-22 fix
MAX_PROBES = 12
_UA = {"User-Agent": "TransPlan/2.0 SRTR release check (transplant.today)"}


def _release_codes_between(stored: str, today: date) -> list[str]:
    """All semi-annual release codes > stored, up to next year's YY11,
    newest first. Codes are YY05 (May) and YY11 (November)."""
    codes = []
    for year in range(int(stored[:2]), today.year - 2000 + 2):
        for month in ("11", "05"):
            code = f"{year:02d}{month}"
            if code > stored:
                codes.append(code)
    return sorted(codes, reverse=True)[:MAX_PROBES]


def _release_exists(code: str) -> bool:
    url = f"{ARCHIVE_BASE}/csrs_final_tables_{code}_{PROBE_ORGAN}.xls"
    req = urllib.request.Request(url, method="HEAD", headers=_UA)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def stored_release() -> str:
    """The release code recorded in data/srtr-release.json (the tracked
    watcher state file; data/metadata.json is gitignored fetch metadata
    and is only a local fallback). Final fallback: the newest release
    known when this check was written."""
    for name in ("srtr-release.json", "metadata.json"):
        try:
            meta = json.loads((Path(DATA_DIR) / name).read_text())
            code = meta.get("srtrLatestRelease")
            if isinstance(code, str) and len(code) == 4 and code.isdigit():
                return code
        except (OSError, ValueError):
            continue
    return DEFAULT_STORED_RELEASE


def check_srtr_release(stored: str | None = None, today: date | None = None) -> dict:
    """Probe the archive for the newest published PSR release.

    Returns {latest_release, stored_release, update_available}.
    latest_release is the newest code that exists (which is the stored
    code itself when nothing newer has been published).
    """
    stored = stored or stored_release()
    today = today or date.today()
    latest = stored
    for code in _release_codes_between(stored, today):
        if _release_exists(code):
            latest = code
            break
    return {
        "latest_release": latest,
        "stored_release": stored,
        "update_available": latest > stored,
    }
