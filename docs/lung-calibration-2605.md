# Lung Calibration vs SRTR PSR Release 2605 (F-14)

_Measured 2026-11-30. No model parameters were changed; this is the
measurement the F-14 fix requires before any calibration work._

## Method

Same construction as `scripts/run-center-calibration.py` (the repo's
calibration machinery), with the ground truth moved to the current SRTR
release and a value-error view added, because F-14 is about headline
probabilities, not only ranking.

- **Observed**: `SAL_TOTTX_C12` — percent of listed candidates
  transplanted within 12 months — from the **Table B7** sheet of
  `csrs_final_tables_2605_LU.xls` (SRTR PSR release 2605, July 2026),
  extracted with the same sheet-scan and center-code logic as
  `scripts/fetch-srtr-observed-rates.py` (`srtr_xls_utils.find_sheet_with`,
  preferred sheets Table B7/Table B6; cohort size from `SAL_N_C`).
  73 centers extracted.
- **Predicted**: `POST /simulate` (local TestClient), standard profile:
  lung, blood type O+, age 55, male, urgency 2, **CAS 50**, seed 42,
  1000 iterations (the web-tier cap; 2000 requested). The API maps CAS to
  an effective LAS via `distributions.cas_to_effective_las` (see below).
  Note this profile differs from the repo reference patient in
  `scripts/reference_patients.py` (age 50, LAS 50 entered directly).
- **Join**: on SRTR center code. 73 of the model's 74 lung centers
  matched an observed row. The one unmatched model center is **PATJ**
  (present in the site's January-2025-based center data, no Table B7 row
  in release 2605). No observed center was missing from the model output.

## Results

| Metric | All matched (n=73) | Cohort n>=10 (n=61) |
|---|---|---|
| Spearman ρ, predicted P(12mo) vs observed tx rate | **0.6894** (p = 1.5e-11) | **0.7897** (p = 3.9e-14) |
| Mean signed error (predicted − observed) | **+0.1817** | +0.1452 |
| Mean absolute error | 0.1829 | — |
| Median signed error | +0.1417 | — |
| Mean predicted P(12mo) | 0.9906 | — |
| Mean observed 12-month tx rate | 0.8088 | — |

For comparison, the repo's previous lung calibration (older release,
LAS-50 reference patient) reported ρ = 0.6808 over 73 centers
(`docs/center-calibration-report.md`). Rank agreement at release 2605 is
in line with that and with the other organs' range.

**The ranking is fine. The values are not.** Every one of the 73 matched
centers is predicted above 0.90 for 12-month transplant probability, 56
of 73 are predicted above 0.99 at 24 months, and every matched center's
predicted median wait is under one month (range 0.09-0.97 months). There
are effectively no under-predictions: the worst is −0.018. A CAS-50
patient is told, at essentially every lung program in the country, that
transplant within a year is a near-certainty. The observed rates say the
average program transplants about 81% of listed candidates within 12
months, and the spread is wide.

## Worst over-predictions (predicted P(12mo) − observed rate)

| Center | Code | Predicted | Observed | Error | Cohort n |
|---|---|---|---|---|---|
| UPMC Children's Hospital of Pittsburgh | PACH | 0.962 | 0.000 | +0.962 | 1 |
| Children's Hospital Medical Center (Cincinnati) | OHCM | 0.985 | 0.200 | +0.785 | 5 |
| Methodist Specialty and Transplant Hospital | TXHS | 0.976 | 0.333 | +0.643 | 6 |
| Henry Ford Hospital | MIHF | 0.959 | 0.422 | +0.537 | 45 |
| University of North Carolina Hospitals | NCMH | 0.997 | 0.500 | +0.497 | 6 |
| Froedtert Memorial Lutheran Hospital | WISE | 0.984 | 0.500 | +0.484 | 4 |
| University of Chicago Medical Center | ILUC | 0.966 | 0.500 | +0.466 | 6 |
| North Shore University Hospital/Northwell Health | NYNS | 0.964 | 0.556 | +0.408 | 18 |
| Boston Children's Hospital | MACH | 0.966 | 0.600 | +0.366 | 5 |
| University of Alabama Hospital | ALUA | 0.976 | 0.640 | +0.336 | 25 |

The top three rest on tiny cohorts (n = 1, 5, 6) and should be read with
that caution. The substantive cases are **MIHF** (n = 45, +0.537),
**NYNS** (n = 18, +0.408), and **ALUA** (n = 25, +0.336): real programs
where the model promises ~0.96-0.98 against observed rates of 0.42-0.64.

## Mechanism (why the values saturate)

`cas_to_effective_las` quantile-matches the **at-transplant** score
distributions (OPTN/SRTR 2023 ADR Table LU 7), whose CAS anchors are
29 -> LAS 35, 31 -> LAS 43, 36 -> LAS 60. CAS values among transplanted
candidates cluster in the high 20s to mid 30s, so a CAS of 50 — which a
user naturally reads as mid-scale on a 0-100 score — is far above the top
anchor. The function extrapolates linearly at the last segment's slope
(3.4 LAS points per CAS point) and clamps: **CAS 50 maps to effective
LAS 100.0, the maximum.** The profile is then modeled as the most urgent
possible lung candidate at every center, waits collapse below a month
everywhere, and probabilities saturate near 1.0. The mapping is
documented (register DATA-41) and is not an arithmetic error; the defect
is that extrapolation beyond the anchor range converts an ordinary CAS
into a ceiling LAS, silently. The live-site F-14 observation (top centers
at P(24mo) 99.9%, 0.1-month median waits) is this same mechanism.

## What this does and does not show

- Predicted P(12mo) is one reference patient's probability; the observed
  rate is a population rate over each center's real case mix. Exact value
  equality is not expected (the calibration report makes the same point).
  A +0.18 mean signed error with zero meaningful under-predictions is,
  however, far outside that caveat: it is a systematic upward shift, and
  its mechanism is identified above.
- This run does NOT support a parameter change by itself. Candidate
  remedies for the follow-up work (not applied here): clamp or re-anchor
  the CAS->LAS extrapolation, model lung natively on CAS-era tables
  (issue #303), or present lung probabilities with an explicit saturation
  disclosure. Choosing among them is a modeling decision for the owner.
- No calibration toggle was added: the existing machinery has no
  runtime calibration switch for the Monte Carlo path (calibration lives
  in offline scripts and reports), so there was nothing to flag-toggle
  without inventing new model surface, which this task excluded.

## Remediation applied 2026-11-30 (F-14): CAS extrapolation clamp

`cas_to_effective_las` no longer extrapolates above its top anchor: CAS >= 36
now holds at LAS 60 instead of climbing the last segment's slope (3.4) to the
LAS 100 ceiling (a CAS of 50 previously mapped to LAS 100, the most urgent
possible candidate). Re-measurement with the identical profile and method
(local TestClient, lung, O+, 55, male, urgency 2, CAS 50, seed 42, observed
rates from the regenerated release-2605 observed-rates file):

- Mean predicted P(12mo): 0.9906 -> 0.9614 (mean observed 0.8088)
- Mean signed error: +0.1817 -> +0.1526
- Centers predicted > 0.90 at 12 months: 73 of 73 -> 69 of 73
- Worst substantive over-prediction (Henry Ford, MIHF, n=45): +0.537 -> +0.459
- Spearman rho: 0.6894 -> 0.6693 (slightly lower: clamping compresses the top
  of the CAS range into ties at LAS 60, trading a little rank resolution for
  much better calibration)

The remaining optimism is structural, not a mapping bug: the release-2605
national lung median wait is 1.3 months and the LAS-era multiplier band for
LAS 50-69 is 0.5, so a mid-scale CAS still models as fast at most centers.
Closing the rest requires native CAS-era multiplier tables (issue #303),
which remains open and is the fellowship-scope item. The saturation behavior
is disclosed on the Model Card.
