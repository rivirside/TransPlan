/** @jest-environment jsdom */
/**
 * N-05 (#325): the personal report is rendered from the run's own API
 * responses, so the printed page must carry the same numbers as the
 * on-screen table — plus the provenance (release + seed), the data
 * quality note, and the limitations that apply to the profile. A report
 * that quietly dropped the pediatric caveats or the rank-stability
 * state would be worse than no report.
 */
const fs = require('fs');
const path = require('path');

beforeAll(() => {
  const code = fs.readFileSync(path.join(__dirname, '../simulator/report.js'), 'utf8');
  // Execute the IIFE in the jsdom window scope so window.SimReport is defined.
  // eslint-disable-next-line no-eval
  window.eval(code);
});

const VINTAGE = {
  srtr_source: 'SRTR PSR National Center-Level Summary Data (release 2605, July 2026)',
  fetched: '2026-11-30',
  note: 'Estimates reflect the cohorts behind that release.'
};

const DQ = { centers_total: 233, fully_center_level: 191, row_level_degraded: 42 };

function makeScoreResult() {
  return {
    centers: [
      { code: 'TXHI', name: 'Houston Methodist Hospital', state: 'Texas', state_abbr: 'TX', lat: 29.71, lon: -95.40, rank: 1, total: 88.4, breakdown: {}, data_quality: [] },
      { code: 'AZMC', name: 'Mayo Clinic Arizona', state: 'Arizona', state_abbr: 'AZ', lat: 33.58, lon: -111.96, rank: 2, total: 85.1, breakdown: {}, data_quality: [] },
      { code: 'CAGS', name: 'UCSF Medical Center', state: 'California', state_abbr: 'CA', lat: 37.76, lon: -122.46, rank: 3, total: 82.7, breakdown: {}, data_quality: ['wait_time_national_default'] },
      { code: 'NYMS', name: 'Mount Sinai Hospital', state: 'New York', state_abbr: 'NY', lat: 40.79, lon: -73.95, rank: 4, total: 79.3, breakdown: {}, data_quality: [] },
      { code: 'ILNU', name: 'Northwestern Memorial Hospital', state: 'Illinois', state_abbr: 'IL', lat: 41.90, lon: -87.62, rank: 5, total: 77.9, breakdown: {}, data_quality: [] },
      { code: 'FLTG', name: 'Tampa General Hospital', state: 'Florida', state_abbr: 'FL', lat: 27.94, lon: -82.46, rank: 6, total: 74.2, breakdown: {}, data_quality: [] }
    ],
    data_quality: DQ,
    data_vintage: VINTAGE
  };
}

function makeSimResult() {
  const city = (code, name, p6, p12, p24, p36, median, ci, dq) => ({
    center_code: code, center_name: name, city: name, state: '',
    lat: 0, lon: 0,
    p_transplant_6mo: p6, p_transplant_12mo: p12,
    p_transplant_24mo: p24, p_transplant_36mo: p36,
    median_wait_months: median, confidence_interval_95: ci,
    competing_risks: null, outcomes: null, trends: null,
    data_quality: dq || []
  });
  return {
    cities: [
      city('TXHI', 'Houston Methodist Hospital', 0.412, 0.638, 0.845, 0.912, 9.4, [0.79, 0.89]),
      city('AZMC', 'Mayo Clinic Arizona', 0.385, 0.601, 0.812, 0.887, 10.8, [0.75, 0.86]),
      city('CAGS', 'UCSF Medical Center', 0.340, 0.552, 0.764, 0.851, 12.6, [0.70, 0.82], ['wait_time_national_default']),
      city('NYMS', 'Mount Sinai Hospital', 0.298, 0.497, 0.711, 0.809, 15.2, [0.65, 0.77]),
      city('ILNU', 'Northwestern Memorial Hospital', 0.271, 0.463, 0.678, 0.782, 16.9, [0.61, 0.74]),
      city('FLTG', 'Tampa General Hospital', 0.233, 0.410, 0.620, 0.733, 20.4, [0.55, 0.68])
    ],
    seed_used: 42,
    iterations: 10000,
    data_quality: DQ,
    data_vintage: VINTAGE
  };
}

const ADULT_FORM = {
  organ: 'kidney', bloodType: 'O+', age: '45', sex: 'female',
  urgency: '2', cpra: '20'
};

function renderReport(overrides) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const data = Object.assign({
    formData: ADULT_FORM,
    scoreResult: makeScoreResult(),
    simResult: makeSimResult(),
    seed: 42,
    homeLocation: null,
    uncertainty: null,
    generatedAt: new Date(2026, 10, 30)
  }, overrides || {});
  window.SimReport.buildReport(container, data);
  return container;
}

function bodyRows(container) {
  return Array.from(container.querySelectorAll('.sim-report-table tbody tr'));
}

test('top-5 centers and their probabilities match the fixture responses', () => {
  const c = renderReport();
  const rows = bodyRows(c);
  expect(rows.length).toBe(6);
  expect(rows.slice(0, 5).map(r => r.getAttribute('data-center')))
    .toEqual(['TXHI', 'AZMC', 'CAGS', 'NYMS', 'ILNU']);

  const first = rows[0].textContent;
  expect(first).toContain('Houston Methodist Hospital');
  expect(first).toContain('41.2%');   // P(6mo)
  expect(first).toContain('63.8%');   // P(12mo)
  expect(first).toContain('84.5%');   // P(24mo)
  expect(first).toContain('91.2%');   // P(36mo)
  expect(first).toContain('9.4 mo');  // median wait
  expect(first).toContain('79.0%');   // 95% CI low at 24mo
  expect(first).toContain('89.0%');   // 95% CI high at 24mo
});

test('provenance names the release and the seed', () => {
  const c = renderReport();
  expect(c.textContent).toContain('SRTR PSR release 2605 (July 2026)');
  expect(c.textContent).toContain('Simulation seed: 42');
  expect(c.textContent).toContain('November 30, 2026');
});

test('profile shows the entered patient data', () => {
  const c = renderReport();
  expect(c.textContent).toContain('kidney');
  expect(c.textContent).toContain('O+');
  expect(c.textContent).toContain('Status 2');
  expect(c.textContent).toContain('20%');
});

test('data quality note counts degraded centers and marks their rows', () => {
  const c = renderReport();
  expect(c.textContent).toContain('42 of 233 centers use partial national-default inputs');
  const cags = bodyRows(c).find(r => r.getAttribute('data-center') === 'CAGS');
  expect(cags.textContent).toContain('\u2020');
  const txhi = bodyRows(c).find(r => r.getAttribute('data-center') === 'TXHI');
  expect(txhi.textContent).not.toContain('\u2020');
});

test('rank stability is explicit when intervals were never loaded', () => {
  const c = renderReport({ uncertainty: null });
  expect(c.textContent).toContain('Rank stability unavailable');
});

test('rank intervals and the bootstrap explanation appear when loaded', () => {
  const c = renderReport({
    uncertainty: {
      intervals: { TXHI: { rank_lo: 1, rank_hi: 3 } },
      intervalsNational: false,
      weightRanges: null,
      stabilityNote: null
    }
  });
  const txhi = bodyRows(c).find(r => r.getAttribute('data-center') === 'TXHI');
  expect(txhi.textContent).toContain('1\u20133');
  expect(c.textContent).toContain('bootstrap rank intervals');
  expect(c.textContent).not.toContain('Rank stability unavailable');
});

test('a recorded stability failure is carried into the report verbatim', () => {
  const note = 'Rank stability unavailable: bootstrap rank intervals could not be loaded for this run.';
  const c = renderReport({
    uncertainty: { intervals: null, intervalsNational: false, weightRanges: null, stabilityNote: note }
  });
  expect(c.textContent).toContain(note);
});

test('pediatric limitation text is present for an under-18 profile', () => {
  const c = renderReport({
    formData: Object.assign({}, ADULT_FORM, { age: '9' })
  });
  expect(c.textContent).toContain('Pediatric candidates');
  expect(c.textContent).toContain('L-076');
  expect(c.textContent).toContain('L-079');
});

test('pediatric limitation text is absent for an adult profile', () => {
  const c = renderReport();
  expect(c.textContent).not.toContain('Pediatric candidates');
  expect(c.textContent).not.toContain('L-076');
});

test('organ-specific limitation appears for pancreas but not kidney', () => {
  const kidney = renderReport();
  expect(kidney.textContent).not.toContain('reconstructed by the model');
  const pancreas = renderReport({
    formData: Object.assign({}, ADULT_FORM, { organ: 'pancreas' })
  });
  expect(pancreas.textContent).toContain('Pancreas median waits');
  expect(pancreas.textContent).toContain('exceeds 72 months');
});
