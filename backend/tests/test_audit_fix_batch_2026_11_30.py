"""Tests for the 2026-11-30 audit fix batch: F-16, F-22, F-23.

F-16: heart accepts allocation Status 1-6, mapped onto the internal 1-4
urgency scale; other organs keep the 1-4 bound.
F-22: SRTR release-candidate generation and stored-release parsing.
F-23: /simulate response shaping slims per-center trends by default and
restores them with ?include=trends.
"""
import pytest
from pydantic import ValidationError

from models.schemas import (
    HEART_STATUS_TO_INTERNAL_URGENCY,
    CityProbability,
    PatientProfile,
    SimulationResult,
)


def _heart(urgency: int) -> PatientProfile:
    return PatientProfile(
        organ="heart", blood_type="O+", age=55, sex="male", urgency=urgency)


class TestHeartStatusMapping:
    def test_status_5_accepted_and_mapped(self):
        p = _heart(5)
        assert p.heart_status == 5
        assert p.urgency == HEART_STATUS_TO_INTERNAL_URGENCY[5] == 4

    def test_status_6_accepted_and_mapped(self):
        p = _heart(6)
        assert p.heart_status == 6
        assert p.urgency == HEART_STATUS_TO_INTERNAL_URGENCY[6] == 4

    def test_statuses_1_to_4_pass_through_unchanged(self):
        for status in (1, 2, 3, 4):
            p = _heart(status)
            assert p.urgency == status
            assert p.heart_status == status

    def test_map_is_monotonic_in_allocation_priority(self):
        mapped = [HEART_STATUS_TO_INTERNAL_URGENCY[s] for s in range(1, 7)]
        assert mapped == sorted(mapped)
        assert set(mapped) <= {1, 2, 3, 4}

    def test_heart_status_7_rejected(self):
        with pytest.raises(ValidationError):
            _heart(7)

    def test_non_heart_organs_still_capped_at_4(self):
        for organ in ("kidney", "liver", "lung", "pancreas", "intestine"):
            with pytest.raises(ValidationError):
                PatientProfile(organ=organ, blood_type="O+", age=45,
                               sex="male", urgency=5)

    def test_non_heart_heart_status_does_not_remap(self):
        p = PatientProfile(organ="kidney", blood_type="O+", age=45,
                           sex="male", urgency=3)
        assert p.urgency == 3


def _city(trends):
    return CityProbability(
        city="Pittsburgh", state="Pennsylvania", center_code="PAPT",
        center_name="UPMC", p_transplant_6mo=0.1, p_transplant_12mo=0.3,
        p_transplant_24mo=0.5, p_transplant_36mo=0.6,
        confidence_interval_95=(0.4, 0.6), median_wait_months=12.0,
        trends=trends,
    )


_FULL_TRENDS = {
    "overall_direction": "improving",
    "wait_time_trend": {"slope": -0.1},
    "sparklines": {"years": [2020, 2021], "wait_time": [10.0, 9.0]},
    "national": {"years": [2020, 2021], "wait_time": [11.0, 10.5]},
}


def _result(trends):
    patient = PatientProfile(organ="kidney", blood_type="O+", age=45,
                             sex="male", urgency=2, cpra=0)
    return SimulationResult(
        patient=patient, cities=[_city(trends)], iterations=1000,
        elapsed_seconds=1.0, seed_used=42,
    )


class TestPayloadShaping:
    def test_default_slims_trends_to_overall_direction(self):
        from routers.simulate import _shape_result
        out = _shape_result(_result(dict(_FULL_TRENDS)), None)
        assert out.cities[0].trends == {"overall_direction": "improving"}

    def test_include_trends_restores_full_payload(self):
        from routers.simulate import _shape_result
        out = _shape_result(_result(dict(_FULL_TRENDS)), "trends")
        assert out.cities[0].trends == _FULL_TRENDS

    def test_probabilities_and_intervals_preserved(self):
        from routers.simulate import _shape_result
        out = _shape_result(_result(dict(_FULL_TRENDS)), None)
        c = out.cities[0]
        assert (c.p_transplant_6mo, c.p_transplant_12mo,
                c.p_transplant_24mo, c.p_transplant_36mo) == (0.1, 0.3, 0.5, 0.6)
        assert c.confidence_interval_95 == (0.4, 0.6)

    def test_none_trends_stay_none(self):
        from routers.simulate import _shape_result
        out = _shape_result(_result(None), None)
        assert out.cities[0].trends is None


class TestSrtrReleaseCheck:
    def test_candidate_codes_newest_first(self):
        from datetime import date
        from services.srtr_release_check import _release_codes_between
        codes = _release_codes_between("2605", date(2026, 11, 30))
        assert codes[0] == "2711"
        assert "2611" in codes
        assert all(c > "2605" for c in codes)

    def test_stored_release_reads_tracked_state_file(self):
        from services.srtr_release_check import stored_release
        # data/srtr-release.json (tracked) ships with srtrLatestRelease =
        # 2605 (F-22); data/metadata.json is gitignored and cannot be the
        # committed source of this state.
        assert stored_release() == "2605"

    def test_cron_route_reports_check(self, monkeypatch):
        import routers.cron as cron_router
        monkeypatch.setattr(
            cron_router, "check_srtr_release",
            lambda: {"latest_release": "2605", "stored_release": "2605",
                     "update_available": False})
        monkeypatch.delenv("CRON_SECRET", raising=False)
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app = FastAPI()
        app.include_router(cron_router.router)
        r = TestClient(app).get("/cron/check-srtr")
        assert r.status_code == 200
        body = r.json()
        assert body["latest_release"] == "2605"
        assert body["update_available"] is False
        assert "auth_note" in body

    def test_cron_route_enforces_secret_when_set(self, monkeypatch):
        import routers.cron as cron_router
        monkeypatch.setenv("CRON_SECRET", "s3cret")
        monkeypatch.setattr(
            cron_router, "check_srtr_release",
            lambda: {"latest_release": "2611", "stored_release": "2605",
                     "update_available": True})
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app = FastAPI()
        app.include_router(cron_router.router)
        client = TestClient(app)
        assert client.get("/cron/check-srtr").status_code == 401
        ok = client.get("/cron/check-srtr",
                        headers={"authorization": "Bearer s3cret"})
        assert ok.status_code == 200
        assert ok.json()["update_available"] is True
