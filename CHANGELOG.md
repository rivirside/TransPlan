# Changelog

All notable changes to TransPlan are documented in this file.

## [2.0.0-alpha] - 2026-11-30

Fix batch from the 2026-11-30 transplant.today audit. The site remains
pre-release (alpha) by design until 2028; this entry unifies the version
string across the backend, package.json, and this changelog rather than
promoting the release.

### Fixed
- **SRTR release watcher (F-22)**: `scripts/check-srtr-updates.js` no longer
  polls the retired www.srtr.org page (SRTR migrated to srtr.hrsa.gov in
  June 2026, which is why the scheduled check failed every run since
  2026-10-01). It now probes the SRTR archive for the newest PSR release
  code and compares it against `data/metadata.json`. The same check also
  runs on Vercel Cron via `GET /cron/check-srtr`, so release detection no
  longer depends on GitHub Actions.
- **Heart urgency scale (F-16)**: the heart allocation system uses Status
  1-6, but the API schema capped urgency at 1-4 for every organ. Heart now
  accepts urgency 1-6, mapped onto the model's internal 1-4 scale by a
  documented percentile-equating map (`HEART_STATUS_TO_INTERNAL_URGENCY`
  in `backend/models/schemas.py`); the submitted status is preserved on
  the profile. Other organs are unchanged.

### Changed
- **Simulate payload diet (F-23)**: `POST /simulate` no longer returns the
  full per-center trend series by default (446,945 of the 570,725 bytes of
  a kidney response). Each center's `trends` is reduced to its
  `overall_direction` summary, the only field the frontend reads; pass
  `?include=trends` to restore the full payload (e.g. for exports).
- **Version and contact unification (F-24)**: version is `2.0.0-alpha` in
  `backend/config.py`, `package.json`, and this changelog; the API
  description contact is now contact@rivir.social, matching the site
  footer.

### Added
- `docs/lung-calibration-2605.md`: lung calibration measurement against
  SRTR PSR release 2605 observed 12-month transplant rates (F-14).

## [2.0.0] - 2026-04-11

### Added
- **248-center coverage**: Expanded from 22 cities to all 248 SRTR-registered transplant centers
- **Three inference engines**: Monte Carlo (competing risks), Bayesian Belief Network (exact inference), MCMC (hierarchical survival)
- **Seven interactive tools**: Simulator, Equity Audit, Sensitivity Analysis, Scenario Lab, Explorer, Model Validation, Centers
- **Spatial interpolation**: RBF/IDW across 24 data layers from 2,956 counties and 4,000+ EPA monitors
- **Policy scenario engine**: Five UNOS policy simulations with literature-backed parameters
- **Equity audit**: 48-profile demographic matrix with Gini coefficient decomposition
- **Clayton copula**: Organ-specific correlated competing risks (theta 0.8-1.8)
- **MCMC model**: Three-level Bayesian hierarchy with LKJ-Cholesky correlated random effects
- **Acceptance modeling**: Thinned Poisson process using per-center volume-derived acceptance rates
- **Score drift**: Piecewise MELD/LAS progression during wait
- **Trend projection**: Historical trend slopes projected forward from 14 biannual SRTR releases
- **Seed parametrization**: All stochastic endpoints support reproducible runs
- **Tier system**: Web vs local deployment capability gating
- **Automated data pipeline**: Weekly refresh from 6 federal data sources via GitHub Actions
- **CI pipeline**: pytest, Jest, and data validation on every commit
- **Docker support**: Single-container deployment
- **macOS app**: Double-click launcher (`TransPlan.app`)

### Changed
- Modular frontend architecture (simulator/, shared/, components/, explorer/)
- FastAPI backend replaces standalone scripts
- Vercel serverless deployment replaces static hosting

## [1.0.0] - 2026-03-15

### Added
- Initial release with 22-city scoring algorithm
- 8-category weighted scoring (Medical, Wait Time, Donor, Hospital, Geographic, Health, Policy, Socioeconomic)
- Monte Carlo simulation engine
- Interactive Leaflet map
- Landing page and simulator
