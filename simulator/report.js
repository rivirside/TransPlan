/**
 * simulator/report.js — Personal report (N-05 / #325).
 *
 * One click turns the simulation the user just ran into a printable
 * report (the browser's "Save as PDF" is the PDF export; no PDF library
 * is bundled and none is fetched). The report is built entirely from the
 * in-memory results of that run — no new network calls — and rendered
 * into the print-only #sim-print-report container in simulator.html.
 * While printing, the container replaces the interactive results view
 * (see the @media print block in styles.css); the classes that switch
 * the two are added by openReport() and removed on afterprint.
 *
 * Exports window.SimReport with:
 *   buildReport(container, data)  Render a report from explicit data
 *   buildRows(scoreResult, simResult)  Merge API responses into rows
 *   openReport()                  Build from current simulator state + print
 *
 * `data` for buildReport:
 *   { formData, scoreResult, simResult, seed, homeLocation,
 *     uncertainty, generatedAt }
 * where uncertainty is SimResultsTable.getRankUncertainty()'s shape
 * ({intervals, intervalsNational, weightRanges, stabilityNote}) or null.
 */
(function () {
  'use strict';

  // Provenance for every report. The backend's data_vintage string is
  // printed alongside when the response carries one, but the release is
  // named here in full so the report can never ship a vaguer claim.
  var DATA_RELEASE = 'SRTR PSR release 2605 (July 2026)';

  // ── Data merging ───────────────────────────────────────────────────────────

  /**
   * Merge a /score response and a /simulate response into report rows,
   * mirroring the fields SimResultsTable renders on screen.
   */
  function buildRows(scoreResult, simResult) {
    var scores = (scoreResult && scoreResult.centers) || [];
    var cities = (simResult && simResult.cities) || [];

    var simLookup = {};
    cities.forEach(function (s) {
      simLookup[s.center_code || s.city] = s;
    });

    if (scores.length) {
      return scores.map(function (sc) {
        var sim = simLookup[sc.code] || simLookup[sc.name] || null;
        return {
          code: sc.code,
          name: sc.name,
          state: sc.state,
          stateAbbr: sc.state_abbr || '',
          rank: sc.rank,
          score: sc.total,
          dataQuality: _unionTags(sc.data_quality, sim && sim.data_quality),
          p6:  sim ? sim.p_transplant_6mo : null,
          p12: sim ? sim.p_transplant_12mo : null,
          p24: sim ? sim.p_transplant_24mo : null,
          p36: sim ? sim.p_transplant_36mo : null,
          ci95: sim ? sim.confidence_interval_95 : null,
          medianWait: sim ? sim.median_wait_months : null
        };
      }).sort(function (a, b) { return (a.rank || 0) - (b.rank || 0); });
    }

    // Simulation-only run (no scoring): rank by response order, as the
    // on-screen table does in the same situation.
    return cities.map(function (c, i) {
      return {
        code: c.center_code || '',
        name: c.center_name || c.city,
        state: c.state,
        stateAbbr: '',
        rank: i + 1,
        score: null,
        dataQuality: _unionTags(null, c.data_quality),
        p6: c.p_transplant_6mo,
        p12: c.p_transplant_12mo,
        p24: c.p_transplant_24mo,
        p36: c.p_transplant_36mo,
        ci95: c.confidence_interval_95,
        medianWait: c.median_wait_months
      };
    });
  }

  function _unionTags(a, b) {
    var out = [];
    [a, b].forEach(function (list) {
      if (!list || !list.length) return;
      list.forEach(function (tag) {
        if (out.indexOf(tag) === -1) out.push(tag);
      });
    });
    return out;
  }

  // ── Report rendering ───────────────────────────────────────────────────────

  function buildReport(container, data) {
    data = data || {};
    var fd = data.formData || {};
    var simResult = data.simResult || null;
    var scoreResult = data.scoreResult || null;
    var seed = (data.seed != null) ? data.seed
      : (simResult && simResult.seed_used != null) ? simResult.seed_used : null;
    var generatedAt = data.generatedAt || new Date();
    var rows = buildRows(scoreResult, simResult);
    var dq = (simResult && simResult.data_quality) ||
             (scoreResult && scoreResult.data_quality) || null;
    var vintage = (simResult && simResult.data_vintage) ||
                  (scoreResult && scoreResult.data_vintage) || null;

    container.textContent = '';
    container.classList.add('sim-report');

    // Header
    var title = _el('h1', 'sim-report-title');
    title.textContent = 'Personal Transplant Center Report';
    container.appendChild(title);

    var meta = _el('div', 'sim-report-meta');
    var metaLines = ['Generated: ' + _formatDate(generatedAt)];
    metaLines.push('Data source: ' + DATA_RELEASE + '.');
    if (vintage && vintage.srtr_source) {
      metaLines.push('Source detail: ' + vintage.srtr_source + '.');
    }
    if (seed != null) metaLines.push('Simulation seed: ' + seed + '.');
    if (simResult && simResult.iterations) {
      metaLines.push('Simulation iterations: ' + simResult.iterations + '.');
    }
    if (data.homeLocation && data.homeLocation.display) {
      metaLines.push('Your location: ' + data.homeLocation.display + '.');
    }
    metaLines.forEach(function (line) {
      var p = _el('div', 'sim-report-meta-line');
      p.textContent = line;
      meta.appendChild(p);
    });
    container.appendChild(meta);

    // Profile
    var profileTitle = _el('h2', 'sim-report-heading');
    profileTitle.textContent = 'Your profile';
    container.appendChild(profileTitle);
    var dl = _el('dl', 'sim-report-profile');
    _profileItems(fd).forEach(function (item) {
      var dt = _el('dt');
      dt.textContent = item[0];
      dl.appendChild(dt);
      var dd = _el('dd');
      dd.textContent = item[1];
      dl.appendChild(dd);
    });
    container.appendChild(dl);

    // Ranked centers
    var tableTitle = _el('h2', 'sim-report-heading');
    tableTitle.textContent = 'Ranked centers';
    container.appendChild(tableTitle);
    container.appendChild(_buildTable(rows, data.uncertainty || null));

    var dqText = _dataQualityText(dq);
    if (dqText) {
      var dqNote = _el('p', 'sim-report-note');
      dqNote.textContent = dqText;
      container.appendChild(dqNote);
    }

    // Rank stability / CI disclosure
    var stabTitle = _el('h2', 'sim-report-heading');
    stabTitle.textContent = 'Rank stability';
    container.appendChild(stabTitle);
    var stab = _el('p', 'sim-report-note');
    stab.textContent = _stabilityText(data.uncertainty || null);
    container.appendChild(stab);

    // Limitations
    var limTitle = _el('h2', 'sim-report-heading');
    limTitle.textContent = 'Limitations';
    container.appendChild(limTitle);
    _limitationTexts(fd).forEach(function (text) {
      var p = _el('p', 'sim-report-note');
      p.textContent = text;
      container.appendChild(p);
    });

    var footer = _el('div', 'sim-report-footer');
    footer.textContent = 'Generated by TransPlan (transplant.today) for ' +
      'informational purposes only. Not a substitute for medical advice.';
    container.appendChild(footer);

    return container;
  }

  function _buildTable(rows, uncertainty) {
    var intervals = uncertainty && uncertainty.intervals;
    var table = _el('table', 'sim-report-table');
    var thead = _el('thead');
    var hr = _el('tr');
    ['#', 'Center', 'Score', 'Median wait', 'P(6mo)', 'P(12mo)', 'P(24mo)',
     'P(36mo)', '95% CI (24mo)'].forEach(function (label) {
      var th = _el('th');
      th.textContent = label;
      hr.appendChild(th);
    });
    thead.appendChild(hr);
    table.appendChild(thead);

    var tbody = _el('tbody');
    rows.forEach(function (row) {
      var tr = _el('tr');
      tr.setAttribute('data-center', row.code || '');

      var rankTd = _el('td', 'sim-report-rank');
      rankTd.textContent = row.rank;
      var iv = intervals && intervals[row.code];
      if (iv && iv.rank_hi > iv.rank_lo) {
        var ivSpan = _el('span', 'sim-report-rank-sub');
        ivSpan.textContent = (uncertainty.intervalsNational ? 'US ' : '') +
          iv.rank_lo + '\u2013' + iv.rank_hi;
        rankTd.appendChild(ivSpan);
      }
      var wr = uncertainty && uncertainty.weightRanges &&
               uncertainty.weightRanges[row.code];
      if (wr && wr.rank_max > wr.rank_min) {
        var wrSpan = _el('span', 'sim-report-rank-sub');
        wrSpan.textContent = 'weights ' + wr.rank_min + '\u2013' + wr.rank_max;
        rankTd.appendChild(wrSpan);
      }
      tr.appendChild(rankTd);

      var centerTd = _el('td');
      centerTd.textContent = (row.name || row.code || '') +
        (row.dataQuality && row.dataQuality.length ? ' \u2020' : '');
      var stateSpan = _el('span', 'sim-report-center-state');
      stateSpan.textContent = row.stateAbbr || row.state || '';
      centerTd.appendChild(stateSpan);
      tr.appendChild(centerTd);

      tr.appendChild(_td(row.score != null ? row.score.toFixed(1) : '\u2014'));
      tr.appendChild(_td(_formatWait(row.medianWait)));
      tr.appendChild(_td(_formatPct(row.p6)));
      tr.appendChild(_td(_formatPct(row.p12)));
      tr.appendChild(_td(_formatPct(row.p24)));
      tr.appendChild(_td(_formatPct(row.p36)));
      tr.appendChild(_td(row.ci95 && row.ci95.length === 2
        ? _formatPct(row.ci95[0]) + ' \u2013 ' + _formatPct(row.ci95[1])
        : '\u2014'));

      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    return table;
  }

  function _td(text) {
    var td = _el('td');
    td.textContent = text;
    return td;
  }

  // ── Text sections ──────────────────────────────────────────────────────────

  function _profileItems(fd) {
    var items = [];
    function add(label, v) {
      if (v !== undefined && v !== null && v !== '') items.push([label, String(v)]);
    }
    add('Organ', fd.organ);
    add('Blood type', fd.bloodType);
    add('Age', fd.age);
    add('Sex', fd.sex);
    add('Urgency', (fd.urgency !== undefined && fd.urgency !== null && fd.urgency !== '')
      ? 'Status ' + fd.urgency : '');
    add('cPRA', (fd.cpra !== undefined && fd.cpra !== null && fd.cpra !== '')
      ? fd.cpra + '%' : '');
    add('MELD', fd.meld);
    add('PELD', fd.peld);
    add('LAS', fd.las);
    add('CAS', fd.cas);
    add('Months already waiting', fd.monthsWaiting);
    add('Insurance', fd.insurance);
    add('Home center', fd.homeCenter);
    add('Location', fd.patientLocation);
    return items;
  }

  function _dataQualityText(dq) {
    if (!dq || !dq.centers_total) return null;
    var degraded = (dq.row_level_degraded != null)
      ? dq.row_level_degraded
      : dq.centers_total - (dq.fully_center_level || 0);
    if ((dq.fully_center_level || 0) === dq.centers_total) {
      return 'Data quality: center-level SRTR inputs for all ' +
        dq.centers_total + ' centers.';
    }
    if (degraded > 0) {
      return 'Data quality: ' + degraded + ' of ' + dq.centers_total +
        ' centers use partial national-default inputs. Those centers are ' +
        'marked \u2020 in the table above.';
    }
    return 'Data quality: center-level SRTR inputs for all ' +
      dq.centers_total + ' centers, subject to the organ-level caveats ' +
      'in the limitations below.';
  }

  function _stabilityText(u) {
    if (u && u.stabilityNote) return u.stabilityNote;
    if (u && u.intervals) {
      var text = 'Ranks carry 90% bootstrap rank intervals, shown under ' +
        'each rank in the table. Centers whose intervals overlap are ' +
        'statistically tied, so the ordering among them is not meaningful.';
      if (u.weightRanges) {
        text += ' Each rank also shows the range it takes across the ' +
          'scoring-weight presets this tool offers, which reflects how ' +
          'much the ordering depends on the weights chosen.';
      }
      return text;
    }
    return 'Rank stability unavailable: rank intervals were not loaded ' +
      'for this run, so the ordering in this report is a point estimate ' +
      'without an uncertainty range.';
  }

  function _limitationTexts(fd) {
    var texts = [
      'Not clinically validated. Scores are relative comparisons based ' +
        'on publicly available SRTR/UNOS data. They are not individual ' +
        'clinical assessments and should not guide medical decisions. ' +
        'Consult a transplant team.',
      'What the simulation cannot account for: HLA typing and crossmatch ' +
        'compatibility, specific disease etiology and comorbidities, ' +
        'current functional status, individual OPO performance, or your ' +
        'relationship with specific transplant programs.'
    ];
    if (fd.organ === 'pancreas') {
      texts.push(
        'Pancreas median waits: SRTR does not publish a national median ' +
        'for pancreas; it reports only that the median exceeds 72 months. ' +
        'The median waits in this report are reconstructed by the model ' +
        'from the 25th percentile, so treat them as indicative rather ' +
        'than registry figures. The transplant probabilities are ' +
        'calibrated against observed transplant rates.');
    }
    if (fd.organ === 'lung') {
      texts.push(
        'Lung scoring: lung allocation has used the Composite Allocation ' +
        'Score (CAS) since March 2023. The model takes your CAS and maps ' +
        'it onto LAS-era multiplier tables through a documented ' +
        'statistical mapping; native CAS-era tables do not yet exist, ' +
        'so lung figures carry that approximation.');
    }
    var age = Number(fd.age);
    if (fd.age !== undefined && fd.age !== null && fd.age !== '' &&
        !isNaN(age) && age < 18) {
      texts.push(
        'Pediatric candidates: these results cover only centers with a ' +
        'pediatric program for this organ, using SRTR pediatric cohort ' +
        'data. Children are allocated under different rules than adults, ' +
        'and pediatric cohorts are far smaller, so intervals are wider. ' +
        'SRTR publishes no age-stratified wait-time percentiles, so ' +
        'pediatric median waits are derived by the model rather than ' +
        'observed (limitation L-076). Only the Monte Carlo engine ' +
        're-anchors waits to observed pediatric transplant rates; the ' +
        'Bayesian and MCMC engines restrict the center list to pediatric ' +
        'programs but apply adult wait rates (limitation L-079).');
    }
    return texts;
  }

  // ── Print flow ─────────────────────────────────────────────────────────────

  /**
   * Build the report from the simulator's current in-memory state and
   * open the print dialog. Returns false when there is nothing to report.
   */
  function openReport() {
    var container = document.getElementById('sim-print-report');
    if (!container || !window.SimResults) return false;

    var data = {
      formData: window.SimResults.getFormData(),
      scoreResult: window.SimResults.getScoreResults(),
      simResult: window.SimResults.getSimResults(),
      seed: window.SimResults.getLastSeed(),
      homeLocation: window.SimResults.getHomeLocation(),
      uncertainty: (window.SimResultsTable &&
                    window.SimResultsTable.getRankUncertainty)
        ? window.SimResultsTable.getRankUncertainty() : null,
      generatedAt: new Date()
    };
    if (!data.formData || (!data.scoreResult && !data.simResult)) return false;

    buildReport(container, data);

    var section = document.getElementById('sim-results-section');
    container.classList.add('report-active');
    if (section) section.classList.add('report-suppressed');

    var cleaned = false;
    function cleanup() {
      if (cleaned) return;
      cleaned = true;
      container.classList.remove('report-active');
      if (section) section.classList.remove('report-suppressed');
      window.removeEventListener('afterprint', cleanup);
    }
    window.addEventListener('afterprint', cleanup);
    // Fallback: a cancelled dialog does not fire afterprint everywhere.
    setTimeout(cleanup, 60000);

    window.print();
    return true;
  }

  // ── Formatting / DOM helpers ───────────────────────────────────────────────

  function _formatPct(v) {
    if (v == null) return '\u2014';
    return (v * 100).toFixed(1) + '%';
  }

  function _formatWait(months) {
    if (months == null) return '\u2014';
    if (months >= 24) return (months / 12).toFixed(1) + ' yr';
    return months.toFixed(1) + ' mo';
  }

  function _formatDate(d) {
    try {
      return d.toLocaleDateString('en-US', {
        year: 'numeric', month: 'long', day: 'numeric'
      });
    } catch (e) {
      return d.toISOString().slice(0, 10);
    }
  }

  function _el(tag, className) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    return el;
  }

  window.SimReport = {
    buildReport: buildReport,
    buildRows: buildRows,
    openReport: openReport,
    DATA_RELEASE: DATA_RELEASE
  };

})();
