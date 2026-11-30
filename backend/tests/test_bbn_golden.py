"""Golden-snapshot test for the BBN — Step 1.5 of the rebuild plan.

Locks the CURRENT (pre-rebuild) BBN outputs so every later numeric change
(per-organ terciles, empirical CompetingOutcome, etc.) is gated behind an
explicit, reviewed golden update rather than slipping through silently.

BBN inference is exact (no RNG), so outputs are fully deterministic and we can
compare rounded values exactly — no tolerance needed.

Covers both granularities (state, full) across three organs — classic retired (#293).
"full" (248 regions) builds in ~0.4s after the WaitCategory vectorization, so
it is no longer too slow to snapshot.

To regenerate after an INTENTIONAL change: delete the golden file and re-run;
review the diff before committing.

Baseline updated 2026-08-27 for #413 (Rh made inert). All three reference
patients are Rh-POSITIVE, so a naive reading says this file should not have
moved at all. It did, through a real coupling worth knowing about: the
DonorSupply terciles are computed over `scores[organ, :, :].flatten()` — the
whole blood-type x region grid — so collapsing four fabricated Rh rows changes
the empirical distribution the 33.3/66.7 percentiles are drawn from, and
borderline cells get reclassified.

The delta was measured before accepting it: kidney unchanged at both
granularities; liver `state` unchanged; liver `full` 73/148 centers with
max |delta p24| 0.0328; lung 4/74 with max 0.0071. Two rank-5 swaps
(liver MACH->AZMC, lung MNUM->AZSJ). Threshold effects are discontinuous by
nature, which is why one organ moves and another does not.

Baseline updated 2026-11-30 for the SRTR PSR release 2605 (July 2026) data
refresh, which replaced the January 2025 release inputs throughout the data
layer. The BBN parameters are fit from those files, so every center's p24
moved; center counts were unchanged (kidney 233, liver 148, lung 74). The
delta was measured before accepting it: kidney state 233/233 centers changed,
max |delta p24| 0.0500, top-5 unchanged; kidney full 232/233, max 0.2131, one
rank-5 swap (MOCH -> NJHK); liver state 148/148, max 0.0697, top-5 reordered;
liver full 148/148, max 0.1185, top-5 reordered; lung state 74/74, max
0.0535, top-5 reordered; lung full 74/74, max 0.1202, top-5 reordered. Broad
movement is the expected signature of a full input refresh, not a code
change: no BBN code changed in the refresh commit.
"""
import json
from pathlib import Path

import pytest

from models.schemas import PatientProfile
from services.bayesian_network import simulate_bbn

GOLDEN = Path(__file__).parent / "golden" / "bbn_baseline.json"

REFERENCE_PATIENTS = {
    "kidney_O+": dict(organ="kidney", blood_type="O+", age=50, sex="male", urgency=2, cpra=20),
    "liver_A+":  dict(organ="liver",  blood_type="A+", age=55, sex="female", urgency=3, meld=22),
    "lung_O+":   dict(organ="lung",   blood_type="O+", age=60, sex="male", urgency=2, las=50.0),
}
GRANULARITIES = ("state", "full")


def _snapshot() -> dict:
    """Deterministic snapshot: per (patient, granularity), each center's p24
    (rounded) plus the top-5 center ranking."""
    out = {}
    for pname, kw in REFERENCE_PATIENTS.items():
        for g in GRANULARITIES:
            patient = PatientProfile(bbn_granularity=g, **kw)
            res = simulate_bbn(patient)
            p24 = {c.center_code: round(c.p_transplant_24mo, 4) for c in res.cities}
            top5 = [c.center_code for c in res.cities[:5]]
            out[f"{pname}|{g}"] = {"p24": p24, "top5": top5, "n": len(res.cities)}
    return out


def test_bbn_golden_snapshot(data):
    current = _snapshot()
    if not GOLDEN.exists():
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(current, indent=2, sort_keys=True))
        pytest.skip(f"golden baseline created at {GOLDEN} — review & commit it")

    expected = json.loads(GOLDEN.read_text())
    # Compare key-by-key for readable failures.
    assert set(current) == set(expected), "granularity/patient set changed"
    for key in expected:
        assert current[key]["n"] == expected[key]["n"], f"{key}: center count changed"
        assert current[key]["top5"] == expected[key]["top5"], f"{key}: top-5 ranking changed"
        assert current[key]["p24"] == expected[key]["p24"], f"{key}: p24 values changed"
