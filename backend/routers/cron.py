"""GET /cron/check-srtr — Vercel Cron SRTR release check (F-22).

The owner pays for Vercel, so release detection runs here on Vercel Cron
(see the `crons` array in vercel.json) instead of depending on the GitHub
Actions watcher, which remains as a backup. The route performs the same
archive probe as scripts/check-srtr-updates.js and returns:

    {latest_release, stored_release, update_available}

Protection: Vercel Cron sends `Authorization: Bearer <CRON_SECRET>` when
the CRON_SECRET env var is set, and an `x-vercel-cron-schedule` header on
genuine cron invocations. When CRON_SECRET is set it is enforced. When it
is not set (current web-tier state), the check still runs — it is a
read-only probe of a public archive whose only cost is a handful of HEAD
requests — but the response says so in `auth_note` so the gap is visible
rather than silent.
"""
import logging
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from services.srtr_release_check import check_srtr_release

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/cron/check-srtr")
def cron_check_srtr(request: Request) -> dict:
    secret = os.environ.get("CRON_SECRET")
    if secret:
        if request.headers.get("authorization") != f"Bearer {secret}":
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "detail": "CRON_SECRET mismatch"},
            )
        auth_note = "CRON_SECRET verified"
    elif request.headers.get("x-vercel-cron-schedule"):
        auth_note = "Vercel cron header present; CRON_SECRET not set"
    else:
        auth_note = (
            "UNPROTECTED: no CRON_SECRET set and no Vercel cron header; "
            "check ran anyway (read-only public-archive probe)"
        )
    try:
        result = check_srtr_release()
    except Exception as e:  # archive unreachable etc. — report, don't 500 silently
        logger.exception("SRTR release check failed")
        return {"error": "check_failed", "detail": str(e), "auth_note": auth_note}
    if result["update_available"]:
        logger.warning(
            "New SRTR PSR release available: %s (stored: %s)",
            result["latest_release"], result["stored_release"],
        )
    return {**result, "auth_note": auth_note}
