# N-02 Assessment: Can a CAS-Native Lung Multiplier Path Be Built From Downloaded Public Data?

_Measured 2026-11-30. Analysis only: no engine code was changed. All
evaluation runs used the local backend via TestClient with throwaway
scripts; multiplier patches were applied in memory and restored._

## Question

Issue #303 asks for native CAS wait-multiplier tables for lung, replacing
the current path in which a candidate's Composite Allocation Score is
mapped to an effective LAS (`distributions.cas_to_effective_las`, anchors
CAS 29 to LAS 35, 31 to 43, 36 to 60, clamped flat above CAS 36 since the
F-14 fix of 2026-11-30) and then priced with LAS-era multiplier bands
(0-39: 2.0, 40-49: 1.0, 50-69: 0.5, 70-100: 0.2). This assessment asks
whether the downloaded public data can support deriving and validating
such a table to a standard that justifies the swap.

## 1. Inventory: CAS-stratified evidence in the downloaded data

Every downloaded source was searched for CAS stratification (cell text,
headers, captions, and, for the ADR report, full text). Result: **no
downloaded source publishes any waitlist outcome stratified by CAS.**

| Source | What was searched | What it actually stratifies by | CAS content |
|---|---|---|---|
| SRTR PSR release 2605, lung workbook `csrs_final_tables_2605_LU.xls` (36 sheets) | Full text scan of the waitlist sheets (Tables B2-B3, B4-B5, B6, B7, B10) plus header scan of all 36 sheets | Center, region, nation. Table B1: 77 program rows. Table B7: 73 center rows with overall 12-month transplant rates (`SAL_TOTTX_C12`) | Zero mentions of CAS, LAS, or allocation score anywhere in the workbook |
| SRTR PSR release 2511, lung workbook (35 sheets, from the downloaded archive zip) | Full-workbook text scan | Same layout as 2605 (Table B1: 77 rows, Table B7: 73 rows) | Zero mentions |
| OPTN/SRTR ADR 2024 figure data, `Lung_Figures_Supporting_Information.xlsx` (90 sheets, 5,613 rows) | All sheet names, captions, alt text; full-text search for CAS and LAS | Transplant rates per 100 patient-years (sheets LU-F13 to LU-F18) by: overall, age, race and ethnicity, diagnosis group, blood type, height. Distributions and mortality by WLAUC (LU-F12, LU-F28); transplants by WLAUC at transplant (LU-F42) | Zero mentions of CAS or LAS in the entire workbook |
| OPTN/SRTR ADR 2024 full report PDF (613 pages) | Full-text search | Lung Tables LU 1 to LU 17. Table LU 2 gives waiting-list composition by WLAUC and PTAUC bands (Dec 31, 2019 vs 2024); Table LU 4 gives pretransplant mortality rates by PTAUC (2023, 2024) | 6 mentions of CAS total: a glossary entry, lung-chapter narrative, and table footnotes. No table of outcomes by CAS |
| HRSA Data Warehouse workbook, `Organ_Donation_and_Transplantation_Data.xlsx` (12 sheets) | Headers and first rows of every sheet | Year, state, organ, center (name only), OPO, demographics | No CAS or any allocation score |
| The 2023 ADR Table LU 7 anchors already in the code | n/a (the 2023 ADR file itself was not downloaded) | At-transplant score percentiles: CAS 29, 31, 36 align with LAS 35, 43, 60 | The only CAS numbers in hand: 3 at-transplant quantiles, already in use |

Two near-misses deserve explicit note:

- **WLAUC and PTAUC are not CAS.** The ADR 2024 reports waitlist and
  posttransplant area-under-the-curve values, which are two ingredients
  of the CAS formula, but it never reports the composite, and it reports
  no transplant rate by WLAUC or PTAUC band (LU-F42 is a distribution of
  transplants across WLAUC bands, not a rate among waiting candidates).
  A candidate's CAS cannot be reconstructed from published WLAUC/PTAUC
  marginals, so these tables cannot be turned into CAS multipliers.
- **CAS input marginals are not a CAS gradient.** Diagnosis group, blood
  type, and height transplant rates (LU-F16, LU-F17, LU-F18) are rates
  averaged over all CAS values within each stratum. Composing them into
  a CAS-band table would require the joint distribution of CAS with its
  inputs among waiting candidates, which is not published. Any such
  composition would manufacture the gradient it claims to measure.

## 2. Why Table B7 cannot identify a CAS gradient

The validation target (release 2605 Table B7) is one overall 12-month
transplant rate per center, averaged over that center's real case mix.
In the model, the score enters as a single multiplier applied to every
center's median wait for a given profile. So for any fixed profile, B7
provides exactly one usable constraint on the score axis: the overall
level. It contains no variation that distinguishes one CAS value from
another. Two consequences, both demonstrated numerically in section 4:

- Ranking cannot arbitrate between CAS tables. A profile-wide multiplier
  shifts all centers together, so Spearman correlation against B7 is
  nearly invariant to the score mapping (0.669 to 0.671 across every
  configuration tested here).
- Fitting a CAS table to B7 is underdetermined. The best-fitting
  "CAS table" against B7 is a constant (section 4), because a constant
  is all B7 can see. A non-constant table fitted this way would be
  unconstrained invention wearing a calibration's clothes.

## 3. The current clamped path on a CAS grid

Same construction as the F-14 measurement in
`docs/lung-calibration-2605.md`: `POST /simulate` (local TestClient),
profile lung, blood type O+, age 55, male, urgency 2, seed 42, 1000
iterations, predicted P(12mo) per center joined to release 2605 Table B7
observed rates from `data/srtr-observed-rates.json` (73 matched centers,
mean observed rate 0.8088). The CAS 50 row reproduces the F-14
post-clamp numbers exactly (mean predicted 0.9614, mean signed error
+0.1526, Spearman 0.6693, 69 of 73 centers above 0.90), which validates
the method before the grid is read.

| CAS | Effective LAS | LAS band | Multiplier | Mean predicted P(12mo) | Mean signed error | MAE | Spearman | Centers > 0.90 | Centers > 0.99 |
|---|---|---|---|---|---|---|---|---|---|
| 25 | 19.0 | 0-39 | 2.0 | 0.7752 | -0.0336 | 0.0983 | 0.6707 | 17 | 0 |
| 35 | 56.6 | 50-69 | 0.5 | 0.9614 | +0.1526 | 0.1595 | 0.6693 | 69 | 16 |
| 50 | 60.0 | 50-69 | 0.5 | 0.9614 | +0.1526 | 0.1595 | 0.6693 | 69 | 16 |
| 65 | 60.0 | 50-69 | 0.5 | 0.9614 | +0.1526 | 0.1595 | 0.6693 | 69 | 16 |

Findings:

- **CAS 35, 50, and 65 produce identical predictions at every center.**
  All three land in the LAS 50-69 band, so the model currently cannot
  distinguish a CAS-35 candidate from a CAS-65 candidate at all. Across
  the full CAS range the current path yields only three distinct
  prediction levels (multipliers 2.0, 1.0, 0.5 for CAS below ~30.3,
  ~30.3 to ~33.1, and above ~33.1), and the fastest LAS band (70-100,
  multiplier 0.2) is unreachable from CAS input since the F-14 clamp.
- The CAS 25 profile sits much closer to the B7 level (mean signed error
  -0.0336). This is expected arithmetic, not evidence the low end is
  right: B7 averages over a case mix whose transplanted candidates
  cluster at CAS 29 to 36 (the at-transplant anchors), so a low-CAS
  profile's slower modeled waits happen to land near the all-comer
  average.
- The worst over-predictions at CAS 35 and above remain the small
  pediatric cohorts flagged in F-14 (PACH +0.866 at n=1, OHCM +0.714 at
  n=5, TXHS +0.573 at n=6).

## 4. The oracle diagnostic: what B7 fitting would actually produce

As a diagnostic, the LAS band table was replaced in memory by a single
flat multiplier and bisected until the mean signed error against B7
reached zero (400 iterations per probe, tolerance 0.006). The result is
the same at every CAS, by construction, because a flat table deletes
the score input entirely:

| Configuration | Flat multiplier | Mean predicted | Mean signed error | MAE | Spearman | Centers > 0.99 |
|---|---|---|---|---|---|---|
| Oracle (any CAS) | 1.76 | 0.8030 | -0.0058 | 0.0885 | 0.6712 | 1 |

This is **not a candidate table** and is not proposed for adoption. It
is the proof of section 2 made concrete: the best CAS table B7 can fit
is no CAS table. Adopting it would zero the headline error by making
the model CAS-blind, telling a CAS-25 and a CAS-65 candidate identical
waits, which contradicts the design of the allocation system the score
exists to encode. The remaining MAE of 0.0885 even for the oracle also
shows the per-center spread is driven by center factors and case mix,
not by the score axis.

## 5. Acceptance bar, applied

The audit's bar for a replacement: Spearman at least comparable to the
current path, a material reduction in mean signed error, and no center
predicted above 0.99 unless its observed rate supports it.

| Criterion | Current clamped path (CAS 50) | Oracle flat table | A CAS-native candidate |
|---|---|---|---|
| Spearman vs B7 (current path: 0.6693) | 0.6693 (is the baseline) | 0.6712, comparable | Cannot be run: no derivable candidate exists |
| Mean signed error (current: +0.1526) | +0.1526 | -0.0058, material reduction | Cannot be run |
| No center > 0.99 without observed support | Fails in the strict reading: 16 centers predicted > 0.99, of which 3 have observed rates >= 0.99 (INIM 1.000, n=37; WIUW 1.000, n=60; KYUK 1.000, n=4); the other 13 sit at observed 0.901 to 0.963, so the overshoot there is real but small (predicted 0.991 to 1.000) | Passes: 1 center > 0.99 (ILNM, predicted 0.995, observed 0.963) | Cannot be run |
| Is actually a CAS table | Yes (via LAS mapping) | No: deletes the CAS gradient | n/a |

## 6. Verdict

**Cannot be determined from public aggregates. Do not adopt a
CAS-native multiplier table yet.**

There is no defensible derivation to evaluate: no downloaded source
publishes transplant rates, wait times, or any waitlist outcome by CAS
band for waiting candidates, and the one validation target in hand
(Table B7) is structurally incapable of identifying a CAS gradient
(sections 2 and 4). Building a table anyway would mean inventing the
gradient and then "validating" it against data that cannot see it. The
clamped quantile mapping, with its saturation disclosed on the Model
Card, remains the least-bad option: its anchors are real published
quantiles, and its known defect (flatness across CAS 35 to 65, section
3) is a resolution limit, not a fabrication.

What would settle it, exactly:

1. **Candidate-level CAS with waitlist outcomes.** The SRTR Standard
   Analysis Files (lung candidate file: CAS at listing and its
   components, listing dates, removal reasons) under the SRTR data use
   agreement, or equivalently the OPTN STAR files. Neither is a public
   download (SAF: signed DUA plus fee; STAR: form request), and neither
   is in the downloaded inventory. With CAS-era listings (on or after
   2023-03-09), the derivation is direct: estimate the transplant-rate
   or wait-time multiplier by CAS band relative to a reference band,
   then validate on Table B7 with exactly the construction used here
   and in F-14.
2. **Or a published CAS stratifier.** If SRTR/OPTN add transplant rates
   by CAS band to the ADR figure data (alongside the existing LU-F13 to
   LU-F18 stratifiers) or a CAS breakdown to a PSR national table, the
   same derivation works from public data. The 2024 ADR does not
   contain one; its score tables are WLAUC and PTAUC only.
3. A lesser improvement that public data could support: refreshing the
   at-transplant quantile anchors if a future ADR publishes an updated
   equivalent of the 2023 Table LU 7. The 2024 ADR has no such table, so
   the current anchors stand as the newest published quantiles in hand.

## 7. Recommendation for issue #303

Keep #303 open and rescope it as **blocked on CAS-stratified outcome
data**, with two named unblocking routes (SAF/STAR access, or a future
SRTR publication with a CAS stratifier). Do not close it as done via a
B7-fitted table: section 4 shows that route produces a CAS-blind
constant. Interim state is acceptable and already shipped: the F-14
clamp removed the LAS-100 saturation, and the Model Card discloses the
remaining optimism. One disclosure worth adding when the Model Card is
next edited: predictions are currently flat across CAS 35 to 65 (all
three values land in one LAS band), so users in that range should read
the output as a single urgency tier, not a per-point estimate.
