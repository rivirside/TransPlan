/**
 * simulator/results-table.js — Sortable results table with inline row expansion.
 *
 * Replaces city cards + results table from the old script.js.
 * Clicking a row expands an inline detail panel (no modal).
 *
 * Exports window.SimResultsTable with:
 *   render(container, results, options)
 *   sort(column, direction)
 *   getSelectedCenters()
 */
(function () {
  'use strict';

  // ── Constants ──────────────────────────────────────────────────────────────

  var MAX_COMPARE = 3;

  /** Column definitions: key, label, sortable, requiresSim, requiresHome */
  var COLUMNS = [
    { key: 'rank',       label: '#',           sortable: true,  requiresSim: false, requiresHome: false },
    { key: 'center',     label: 'Center',      sortable: true,  requiresSim: false, requiresHome: false },
    { key: 'score',      label: 'Score',       sortable: true,  requiresSim: false, requiresHome: false },
    { key: 'p6',         label: 'P(6mo)',      sortable: true,  requiresSim: true,  requiresHome: false },
    { key: 'p12',        label: 'P(12mo)',     sortable: true,  requiresSim: true,  requiresHome: false },
    { key: 'p24',        label: 'P(24mo)',     sortable: true,  requiresSim: true,  requiresHome: false },
    { key: 'p36',        label: 'P(36mo)',     sortable: true,  requiresSim: true,  requiresHome: false },
    { key: 'medianWait', label: 'Median Wait', sortable: true,  requiresSim: true,  requiresHome: false },
    { key: 'distance',   label: 'Distance (straight-line)', sortable: true, requiresSim: false, requiresHome: true },
    { key: 'compare',    label: '',             sortable: false, requiresSim: false, requiresHome: false }
  ];

  /** Score breakdown category labels (matches algorithm.js CATEGORY_LABELS) */
  var BREAKDOWN_LABELS = {
    medicalCompatibility: 'Medical Compatibility',
    waitTime:             'Wait Time',
    donorAvailability:    'Donor Availability',
    hospitalQuality:      'Hospital Quality',
    geographic:           'Geographic',
    healthDemographics:   'Health Demographics',
    policy:               'Policy',
    socioeconomic:        'Socioeconomic'
  };

  /**
   * #227/#228: plain-language names for the per-center degraded-input tags.
   *
   * ONLY row-level tags belong here. Organ-wide tags (a reconstructed
   * national median, an uncalibrated pediatric model) are true of every row
   * at once, so a badge on all of them would distinguish nothing — those have
   * their own dedicated notes above the table. backend/tests/
   * test_per_center_provenance.py pins this map against
   * provenance.ROW_LEVEL_TAGS, and separately pins that the omitted tags
   * really are center-invariant.
   */
  var DQ_LABELS = {
    wait_time_national_default: 'wait times',
    competing_risks_national_default: 'waitlist outcome risks',
    no_observed_outcomes: 'observed transplant outcomes',
    acceptance_rate_national_default: 'organ offer acceptance',
    no_trend_series: 'year-over-year trends',
    pediatric_small_cohort: 'pediatric cohort size',
    // #447/L-099. Distinct from no_observed_outcomes above: that one is the
    // waitlist rates (srtr-observed-rates), this is post-transplant volume
    // and graft survival. A center missing it is scored as having performed
    // zero transplants, so the row needs to say so.
    no_post_transplant_outcomes: 'post-transplant volume and survival',
    living_donor_volume_substituted: 'living-donor volume'
  };

  // What was actually substituted, per tag.
  //
  // The marker used to end every clause with "so the national average is used
  // instead". That was true of the tags it was written for and became false
  // twice as new ones arrived: post-transplant outcomes substitute a ZERO
  // (#447), and living-donor volume substitutes the MEDIAN measured center
  // — neither is a national average. A generic sentence is wrong by
  // default for anything added later, so each tag now states its own
  // substitute and an unlisted tag falls back to the vaguer, still-true
  // "a substitute value is used".
  var DQ_SUBSTITUTE = {
    wait_time_national_default: 'the national average is used instead',
    competing_risks_national_default: 'the national average is used instead',
    no_observed_outcomes: 'the national average is used instead',
    acceptance_rate_national_default: 'the national average is used instead',
    no_trend_series: 'the national average is used instead',
    pediatric_small_cohort: 'the national average is used instead',
    no_post_transplant_outcomes: 'the model counts it as zero rather than estimating',
    living_donor_volume_substituted: 'the median measured center is used instead'
  };

  // ── Module state ───────────────────────────────────────────────────────────

  var _container = null;
  var _results = [];           // merged result rows
  var _options = {};           // { homeLocation }
  var _sortKey = 'rank';
  // #313/#322: center_code -> {rank_lo, rank_hi} from POST /rank-stability.
  // When present, the rank cell shows the interval under the rank number.
  // The intervals are ALWAYS national-population ranks; when a shortlist is
  // active the table rank is shortlist-relative, so the interval is labeled
  // "US" to avoid reading "rank 1" against "108-149" as a contradiction.
  var _rankIntervals = null;
  var _rankIntervalsNational = false;
  // #386/L-082: rank span across the app's own weighting presets. A DIFFERENT
  // and generally larger source of uncertainty than _rankIntervals, which
  // bootstraps the data while holding the weights fixed.
  var _weightRanges = null;
  // F-03 / #470: when the weight-range or rank-stability request fails,
  // the table must SAY so. Before this, a failed call left a clean table
  // that read as a stable, confident ranking.
  var _stabilityNote = null;
  // L-083: how many centers could actually be #1.
  //
  // Derived from the per-center rank intervals already fetched for #313 —
  // no extra request. The endpoint's own `tie_groups` were tried first and
  // are unusable for this: their overlap test is transitive (A overlaps B,
  // B overlaps C => one group), so the leading group is EVERY center for
  // every organ measured — 74/74 lung, 233/233 kidney, 149/149 heart. "The
  // top 233 centers are indistinguishable" is true in that chaining sense
  // and useless as a statement.
  //
  // Counting intervals that include rank 1 is non-transitive and answers the
  // question a reader actually has: lung 3, heart 7, liver 7, kidney 10.
  var _sortAsc = true;
  var _expandedCode = null;    // currently expanded row center code
  var _selectedCodes = [];     // compare selection (max 3)
  var _hasSim = false;
  var _hasHome = false;
  var _tableEl = null;
  var _tbodyEl = null;
  var _paginationEl = null;
  var _sorted = [];            // last sorted result array (for paging)
  var _page = 0;               // current 0-based page
  var _pageSize = 25;          // rows per page; 0 = show all (#221)

  // ── Public API ─────────────────────────────────────────────────────────────

  /**
   * Render the full results table into a container element.
   * @param {HTMLElement} container - Target element to render into
   * @param {Object} results - { scores, simulation, homeLocation }
   * @param {Object} [options] - Reserved for future use
   */
  function render(container, results, options) {
    _container = container;
    _options = options || {};
    _results = _mergeResults(results);
    _hasSim = !!(results.simulation && results.simulation.length > 0);
    _hasHome = !!(results.homeLocation && results.homeLocation.lat != null);
    if (_hasHome) {
      _options.homeLocation = results.homeLocation;
    }
    if (results.formData) {
      _options.formData = results.formData;
    }
    _expandedCode = null;

    // Clear container safely
    _container.textContent = '';

    // L-083: when more than one center's interval reaches rank 1, "your best
    // center" is not a supportable claim and the table must say so. Ties
    // further down are already conveyed per-row by the intervals themselves.
    var contenders = [];
    if (_rankIntervals) {
      _results.forEach(function (r) {
        var iv = _rankIntervals[r.code];
        if (iv && iv.rank_lo === 1) contenders.push(r.name || r.code);
      });
    }
    if (contenders.length > 1) {
      var shown = contenders.slice(0, 6);
      var note = _createElement('div', 'rank-tie-note');
      note.textContent =
        contenders.length + ' centers could be ranked #1 on this evidence — ' +
        shown.join(', ') +
        (contenders.length > shown.length
          ? ' and ' + (contenders.length - shown.length) + ' more' : '') +
        '. Their rank intervals all reach first place, so the ordering among ' +
        'them is not meaningful; treat the top of this list as a group.';
      _container.appendChild(note);
    }

    if (_stabilityNote) {
      var stabNote = _createElement('div', 'rank-stability-note');
      stabNote.style.cssText = 'font-size: 0.82rem; margin-bottom: 0.5rem; padding: 0.5rem 0.65rem; border-left: 3px solid var(--warning, #d98a1f); background: var(--bg-subtle, rgba(217,138,31,0.07));';
      stabNote.textContent = _stabilityNote;
      _container.appendChild(stabNote);
    }

    // Build wrapper
    var wrapper = _createElement('div', 'results-table-wrapper');

    // Build table
    _tableEl = _createElement('table', 'results-table');
    _tableEl.setAttribute('role', 'grid');

    // Build thead
    var thead = _createElement('thead');
    var headerRow = _createElement('tr');

    _getVisibleColumns().forEach(function (col) {
      var th = _createElement('th');
      th.textContent = col.label;
      if (col.sortable) {
        th.setAttribute('data-sort', col.key);
        th.setAttribute('role', 'columnheader');
        th.setAttribute('aria-sort', 'none');
        th.style.cursor = 'pointer';

        var arrow = _createElement('span', 'sort-arrow');
        arrow.textContent = ' \u25B2';
        th.appendChild(arrow);

        th.addEventListener('click', function () {
          _handleHeaderClick(col.key);
        });
      }
      if (col.key === 'compare') {
        th.style.width = '40px';
        th.style.textAlign = 'center';
      }
      headerRow.appendChild(th);
    });

    thead.appendChild(headerRow);
    _tableEl.appendChild(thead);

    // Build tbody
    _tbodyEl = _createElement('tbody');
    _tableEl.appendChild(_tbodyEl);

    wrapper.appendChild(_tableEl);
    _container.appendChild(wrapper);

    // Pagination controls (rendered/updated by _renderPage) (#221)
    _paginationEl = _createElement('div', 'results-pagination');
    _container.appendChild(_paginationEl);

    // Initial sort and render rows
    _sortAndRender();
  }

  /**
   * Sort the table by a column.
   * @param {string} column - Column key
   * @param {string} [direction] - 'asc' or 'desc'; toggles if omitted
   */
  function sort(column, direction) {
    if (direction) {
      _sortKey = column;
      _sortAsc = direction === 'asc';
    } else {
      _handleHeaderClick(column);
      return;
    }
    _sortAndRender();
  }

  /**
   * Get array of selected center codes for comparison.
   * @returns {string[]}
   */
  function getSelectedCenters() {
    return _selectedCodes.slice();
  }

  // ── Data merging ───────────────────────────────────────────────────────────

  /**
   * Merge scores and simulation arrays into a unified row array.
   * Each row has all fields needed for display and sorting.
   */
  function _mergeResults(results) {
    var scores = results.scores || [];
    var simulation = results.simulation || [];

    // Build simulation lookup by center_code
    var simLookup = {};
    simulation.forEach(function (s) {
      var key = s.center_code || s.city;
      simLookup[key] = s;
    });

    return scores.map(function (sc) {
      var sim = simLookup[sc.code] || simLookup[sc.name] || null;
      return {
        code:     sc.code,
        // Union of both engines' tags (#227): scoring reports what the SCORE
        // rests on, simulation what the probabilities rest on, and the two
        // families barely overlap. A row shows whichever applies to it.
        dataQuality: _unionTags(sc.data_quality, sim && sim.data_quality),
        name:     sc.name,
        state:    sc.state,
        stateAbbr: sc.state_abbr || '',
        lat:      sc.lat,
        lon:      sc.lon,
        score:    sc.total,
        breakdown: sc.breakdown || null,
        rank:     sc.rank,
        // Simulation fields (null if no sim data)
        p24:           sim ? sim.p_transplant_24mo : null,
        p6:            sim && sim.p_transplant_6mo != null ? sim.p_transplant_6mo : null,
        p12:           sim && sim.p_transplant_12mo != null ? sim.p_transplant_12mo : null,
        p36:           sim && sim.p_transplant_36mo != null ? sim.p_transplant_36mo : null,
        ci95:          sim ? sim.confidence_interval_95 : null,
        medianWait:    sim ? sim.median_wait_months : null,
        competingRisks: sim ? sim.competing_risks : null,
        outcomes:      sim ? sim.outcomes : null,
        trends:        sim ? sim.trends : null
      };
    });
  }

  /** Merge two tag arrays, dropping duplicates and anything unlabelable. */
  function _unionTags(a, b) {
    var out = [];
    [a, b].forEach(function (list) {
      if (!list || !list.length) return;
      list.forEach(function (tag) {
        // Unknown or organ-wide tags are skipped, not rendered raw: a badge
        // reading "wait_median_reconstructed" would be worse than none.
        if (!DQ_LABELS[tag]) return;
        if (out.indexOf(tag) === -1) out.push(tag);
      });
    });
    return out;
  }

  /**
   * Build the per-row provenance marker (#227/#228).
   *
   * The aggregate note above the table already says HOW MANY centers use
   * national defaults. For intestine that is 16 of 21, which tells a reader
   * nothing about the ten rows they are actually reading. This says which.
   */
  function _join(names) {
    return names.length === 1
      ? names[0]
      : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1];
  }

  function _buildDataQualityFlag(tags) {
    var flag = _createElement('span', 'rt-dq-flag');
    flag.textContent = '\u2020';   // dagger

    // Group the tags by what was actually substituted, so each clause states
    // the truth for the fields it covers rather than one sentence covering
    // all of them approximately.
    var order = [], byPhrase = {};
    tags.forEach(function (t) {
      if (!DQ_LABELS[t]) return;
      var phrase = DQ_SUBSTITUTE[t] || 'a substitute value is used';
      if (!byPhrase[phrase]) { byPhrase[phrase] = []; order.push(phrase); }
      byPhrase[phrase].push(DQ_LABELS[t]);
    });
    if (!order.length) return flag;

    var n = 0;
    var parts = order.map(function (phrase) {
      var names = byPhrase[phrase];
      n += names.length;
      return 'has no published SRTR data for ' + _join(names) + ', so ' + phrase;
    });

    var msg = 'Not center-specific: this center ' + parts.join('; and it ') +
      '. Its position here rests partly on ' +
      (n === 1 ? 'that substitute' : 'those substitutes') + '.';
    flag.title = msg;
    flag.setAttribute('aria-label', msg);
    return flag;
  }

  // ── Column helpers ─────────────────────────────────────────────────────────

  /** Return only the columns that should be visible given current data. */
  function _getVisibleColumns() {
    return COLUMNS.filter(function (col) {
      if (col.requiresSim && !_hasSim) return false;
      if (col.requiresHome && !_hasHome) return false;
      return true;
    });
  }

  // ── Sorting ────────────────────────────────────────────────────────────────

  function _handleHeaderClick(key) {
    if (_sortKey === key) {
      _sortAsc = !_sortAsc;
    } else {
      _sortKey = key;
      // Default ascending for most columns
      _sortAsc = true;
    }
    _sortAndRender();
  }

  /** Sort _results in place and re-render tbody rows. */
  function _sortAndRender() {
    var sorted = _results.slice();
    sorted.sort(function (a, b) {
      var va, vb;
      switch (_sortKey) {
        case 'rank':
          // Lower rank number = better = higher score
          va = a.rank; vb = b.rank;
          return _sortAsc ? va - vb : vb - va;

        case 'center':
          va = (a.name || '').toLowerCase();
          vb = (b.name || '').toLowerCase();
          return _sortAsc ? va.localeCompare(vb) : vb.localeCompare(va);

        case 'score':
          va = a.score != null ? a.score : -1;
          vb = b.score != null ? b.score : -1;
          return _sortAsc ? va - vb : vb - va;

        case 'p6':
        case 'p12':
        case 'p24':
        case 'p36':
          va = a[_sortKey] != null ? a[_sortKey] : -1;
          vb = b[_sortKey] != null ? b[_sortKey] : -1;
          return _sortAsc ? va - vb : vb - va;

        case 'medianWait':
          // Sort by raw numeric months — fixes #208 item 1
          va = a.medianWait != null ? a.medianWait : Infinity;
          vb = b.medianWait != null ? b.medianWait : Infinity;
          return _sortAsc ? va - vb : vb - va;

        case 'distance':
          va = _computeDistance(a);
          vb = _computeDistance(b);
          return _sortAsc ? va - vb : vb - va;

        default:
          return 0;
      }
    });

    _sorted = sorted;
    _page = 0;            // reset to first page on (re)sort
    _renderPage();
    _updateSortIndicators();
  }

  /** Render the current page of sorted rows + the pagination controls (#221). */
  function _renderPage() {
    var total = _sorted.length;
    var pageSize = (_pageSize && _pageSize > 0) ? _pageSize : total;
    var pageCount = Math.max(1, Math.ceil(total / pageSize));
    if (_page >= pageCount) _page = pageCount - 1;
    if (_page < 0) _page = 0;
    var start = _page * pageSize;
    _renderRows(_sorted.slice(start, start + pageSize));
    _renderPaginationControls(total, pageSize, pageCount, start);
  }

  /** Build the prev/next/show-all pagination bar. */
  function _renderPaginationControls(total, pageSize, pageCount, start) {
    if (!_paginationEl) return;
    _paginationEl.textContent = '';
    // Nothing to page through — show a simple count.
    if (total <= 25 && _pageSize !== 0) {
      var count = _createElement('span', 'results-pagination-info');
      count.textContent = total + (total === 1 ? ' center' : ' centers');
      _paginationEl.appendChild(count);
      return;
    }

    var showingAll = (_pageSize === 0) || (pageCount === 1);
    var info = _createElement('span', 'results-pagination-info');
    if (showingAll) {
      info.textContent = 'Showing all ' + total + ' centers';
    } else {
      var end = Math.min(start + pageSize, total);
      info.textContent = 'Showing ' + (start + 1) + '–' + end + ' of ' + total +
        ' centers · page ' + (_page + 1) + ' of ' + pageCount;
    }
    _paginationEl.appendChild(info);

    if (!showingAll) {
      var prev = _createElement('button', 'results-pagination-btn');
      prev.type = 'button';
      prev.textContent = '‹ Prev';
      prev.disabled = _page === 0;
      prev.addEventListener('click', function () { _page--; _renderPage(); });
      _paginationEl.appendChild(prev);

      var next = _createElement('button', 'results-pagination-btn');
      next.type = 'button';
      next.textContent = 'Next ›';
      next.disabled = _page >= pageCount - 1;
      next.addEventListener('click', function () { _page++; _renderPage(); });
      _paginationEl.appendChild(next);
    }

    // Show-all / paginate toggle
    var toggle = _createElement('button', 'results-pagination-btn results-pagination-toggle');
    toggle.type = 'button';
    toggle.textContent = (_pageSize === 0) ? 'Paginate' : 'Show all';
    toggle.addEventListener('click', function () {
      _pageSize = (_pageSize === 0) ? 25 : 0;
      _page = 0;
      _renderPage();
    });
    _paginationEl.appendChild(toggle);
  }

  /** Compute distance in miles from homeLocation to a center. */
  function _computeDistance(row) {
    if (!_options.homeLocation || row.lat == null || row.lon == null) return 99999;
    if (window.TransPlanGeo && window.TransPlanGeo.haversineMiles) {
      return window.TransPlanGeo.haversineMiles(
        _options.homeLocation.lat, _options.homeLocation.lon,
        row.lat, row.lon
      );
    }
    return 99999;
  }

  /** Update header sort arrow indicators. */
  function _updateSortIndicators() {
    if (!_tableEl) return;
    var ths = _tableEl.querySelectorAll('thead th[data-sort]');
    for (var i = 0; i < ths.length; i++) {
      var th = ths[i];
      var key = th.getAttribute('data-sort');
      var arrow = th.querySelector('.sort-arrow');
      if (key === _sortKey) {
        th.classList.add('sort-active');
        if (arrow) arrow.textContent = _sortAsc ? ' \u25B2' : ' \u25BC';
        th.setAttribute('aria-sort', _sortAsc ? 'ascending' : 'descending');
      } else {
        th.classList.remove('sort-active');
        if (arrow) arrow.textContent = ' \u25B2';
        th.setAttribute('aria-sort', 'none');
      }
    }
  }

  // ── Row rendering ──────────────────────────────────────────────────────────

  /** Render all table body rows (data rows + any expanded detail row). */
  function _renderRows(sorted) {
    _tbodyEl.textContent = '';
    var visibleCols = _getVisibleColumns();

    sorted.forEach(function (row) {
      var tr = _buildDataRow(row, visibleCols);
      _tbodyEl.appendChild(tr);

      // If this row is expanded, insert the detail row right after
      if (_expandedCode === row.code) {
        var detailTr = _buildDetailRow(row, visibleCols.length);
        _tbodyEl.appendChild(detailTr);
      }
    });
  }

  /** Build a single data row <tr>. */
  function _buildDataRow(row, visibleCols) {
    var tr = _createElement('tr');
    tr.setAttribute('data-center', row.code);
    if (_expandedCode === row.code) {
      tr.classList.add('rt-row-expanded');
    }

    visibleCols.forEach(function (col) {
      var td = _createElement('td');

      switch (col.key) {
        case 'rank':
          td.className = 'rank-cell';
          if (row.rank <= 3) td.classList.add('rank-' + row.rank);
          td.textContent = row.rank;
          var iv = _rankIntervals && _rankIntervals[row.code];
          if (iv && iv.rank_hi > iv.rank_lo) {
            var ivSpan = _createElement('span', 'rank-interval');
            ivSpan.style.cssText = 'display:block;font-size:0.68rem;color:var(--text-muted,#888);font-weight:normal;white-space:nowrap;';
            ivSpan.textContent = (_rankIntervalsNational ? 'US ' : '') +
              iv.rank_lo + '\u2013' + iv.rank_hi;
            ivSpan.title = '90% NATIONAL rank interval given this center\'s observed SRTR cohort size \u2014 centers with overlapping intervals are statistically tied';
            td.appendChild(ivSpan);
          }
          var wr = _weightRanges && _weightRanges[row.code];
          if (wr && wr.rank_max > wr.rank_min) {
            var wrSpan = _createElement('span', 'rank-weight-range');
            wrSpan.style.cssText = 'display:block;font-size:0.68rem;color:var(--warm-accent,#c97c4a);font-weight:normal;white-space:nowrap;';
            wrSpan.textContent = 'w ' + wr.rank_min + '\u2013' + wr.rank_max;
            wrSpan.title = 'Rank range across the four scoring-weight presets ' +
              'this tool offers (Balanced, Clinical Focus, Speed Priority, ' +
              'Quality of Life). This reflects how much the ordering depends ' +
              'on which weighting you choose \u2014 a judgement about what ' +
              'matters to you, not a measurement error. It is usually wider ' +
              'than the sampling interval above, which holds the weights fixed.';
            td.appendChild(wrSpan);
          }
          break;

        case 'center':
          td.className = 'city-cell';
          td.textContent = row.name;
          if (row.dataQuality && row.dataQuality.length) {
            td.appendChild(_buildDataQualityFlag(row.dataQuality));
          }
          var stateSpan = _createElement('span', 'city-state');
          stateSpan.textContent = row.stateAbbr || row.state;
          td.appendChild(stateSpan);
          break;

        case 'score':
          td.className = 'score-cell metric-cell';
          if (row.score != null) {
            var scoreVal = row.score;
            td.classList.add(_scoreClass(scoreVal));
            // Score bar container
            var barWrap = _createElement('span', 'rt-score-bar-wrap');
            var barFill = _createElement('span', 'rt-score-bar-fill');
            barFill.style.width = Math.min(100, Math.max(0, scoreVal)) + '%';
            barWrap.appendChild(barFill);
            // Score number
            var scoreNum = _createElement('span', 'rt-score-num');
            scoreNum.textContent = scoreVal.toFixed(1);
            td.textContent = '';
            td.appendChild(scoreNum);
            td.appendChild(barWrap);
          } else {
            td.textContent = '\u2014';
          }
          break;

        case 'p6':
        case 'p12':
        case 'p24':
        case 'p36':
          // F-04: all four horizons the API returns (6/12/24/36 months)
          // are table columns, not only P(24mo).
          td.className = 'metric-cell';
          var pval = row[col.key];
          if (pval != null) {
            td.classList.add(_probClass(pval));
            td.textContent = _formatPct(pval);
            td.setAttribute('data-sort-value', pval);
          } else {
            td.textContent = '\u2014';
          }
          break;

        case 'medianWait':
          td.className = 'metric-cell';
          if (row.medianWait != null) {
            // Store raw months as data attribute for correct sorting (#208 fix)
            td.setAttribute('data-sort-value', row.medianWait);
            td.textContent = _formatWait(row.medianWait);
            td.classList.add(_waitClass(row.medianWait));
          } else {
            td.textContent = '\u2014';
          }
          break;

        case 'distance':
          td.className = 'metric-cell';
          var dist = _computeDistance(row);
          if (dist < 99999) {
            var distRounded = Math.round(dist);
            td.setAttribute('data-sort-value', distRounded);
            td.textContent = distRounded + ' mi';
            td.classList.add(distRounded < 200 ? 'good' : distRounded < 500 ? 'moderate' : 'poor');
          } else {
            td.textContent = '\u2014';
          }
          break;

        case 'compare':
          td.className = 'rt-compare-cell';
          td.style.textAlign = 'center';
          var label = _createElement('label', 'compare-check');
          var cb = _createElement('input');
          cb.type = 'checkbox';
          cb.checked = _selectedCodes.indexOf(row.code) !== -1;
          cb.setAttribute('aria-label', 'Compare ' + row.name);
          cb.addEventListener('change', function (e) {
            e.stopPropagation();
            _handleCompareToggle(row.code, cb);
          });
          // Prevent row click when clicking checkbox
          label.addEventListener('click', function (e) {
            e.stopPropagation();
          });
          label.appendChild(cb);
          td.appendChild(label);
          break;
      }

      tr.appendChild(td);
    });

    // Row click → expand/collapse
    tr.addEventListener('click', function () {
      _toggleExpansion(row.code);
    });

    // Row hover → dispatch custom event for map highlighting
    tr.addEventListener('mouseenter', function () {
      _dispatchHover(row.code);
    });
    tr.addEventListener('mouseleave', function () {
      _dispatchHover(null);
    });

    return tr;
  }

  // ── Inline expansion (detail panel) ────────────────────────────────────────

  /** Toggle row expansion. Only one row expanded at a time. */
  function _toggleExpansion(code) {
    if (_expandedCode === code) {
      _expandedCode = null;
    } else {
      _expandedCode = code;
    }
    _sortAndRender();
  }

  /** Build the expanded detail <tr> that spans all columns. */
  function _buildDetailRow(row, colSpan) {
    var tr = _createElement('tr', 'rt-detail-row');
    var td = _createElement('td');
    td.setAttribute('colspan', colSpan);

    var panel = _createElement('div', 'rt-detail-panel');

    // Close button
    var closeBtn = _createElement('button', 'rt-detail-close');
    closeBtn.textContent = '\u00D7';
    closeBtn.setAttribute('aria-label', 'Close details');
    closeBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      _expandedCode = null;
      _sortAndRender();
    });
    panel.appendChild(closeBtn);

    // Header
    var header = _createElement('div', 'rt-detail-header');
    var title = _createElement('h3', 'rt-detail-title');
    title.textContent = row.name;
    header.appendChild(title);
    if (row.stateAbbr || row.state) {
      var stateLabel = _createElement('span', 'rt-detail-state');
      stateLabel.textContent = row.state + (row.stateAbbr ? ' (' + row.stateAbbr + ')' : '');
      header.appendChild(stateLabel);
    }
    if (row.score != null) {
      var scoreBadge = _createElement('span', 'rt-detail-score');
      scoreBadge.textContent = row.score.toFixed(1) + ' / 100';
      header.appendChild(scoreBadge);
    }

    // "Show calculations" button — opens provenance modal
    if (window.ExplainModal && _options.formData) {
      var explainBtn = _createElement('button', 'rt-detail-explain-btn');
      explainBtn.textContent = 'Show calculations';
      explainBtn.setAttribute('type', 'button');
      explainBtn.setAttribute(
        'title',
        'See exactly how this score was computed: inputs, weights, and data sources'
      );
      explainBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        window.ExplainModal.showForCenter(
          row.code,
          row.name,
          row.state + (row.stateAbbr ? ' (' + row.stateAbbr + ')' : ''),
          _options.formData
        );
      });
      header.appendChild(explainBtn);
    }

    panel.appendChild(header);

    // Content grid: left = breakdown, right = simulation data
    var grid = _createElement('div', 'rt-detail-grid');

    // ── Left column: Score breakdown ──
    if (row.breakdown) {
      var breakdownSection = _createElement('div', 'rt-detail-section');
      var breakdownTitle = _createElement('h4', 'rt-detail-section-title');
      breakdownTitle.textContent = 'Score Breakdown';
      breakdownSection.appendChild(breakdownTitle);

      var breakdownKeys = Object.keys(BREAKDOWN_LABELS);
      breakdownKeys.forEach(function (key) {
        var raw = row.breakdown[key] || 0;
        var barRow = _createElement('div', 'rt-breakdown-row');

        var labelSpan = _createElement('span', 'rt-breakdown-label');
        labelSpan.textContent = BREAKDOWN_LABELS[key];
        barRow.appendChild(labelSpan);

        var valueSpan = _createElement('span', 'rt-breakdown-value');
        valueSpan.textContent = raw.toFixed(1);
        barRow.appendChild(valueSpan);

        var barTrack = _createElement('div', 'rt-breakdown-bar');
        var barFill = _createElement('div', 'rt-breakdown-bar-fill');
        barFill.style.width = Math.min(100, Math.max(0, raw)) + '%';
        // Color the bar based on score
        if (raw >= 70) {
          barFill.classList.add('rt-bar-good');
        } else if (raw >= 40) {
          barFill.classList.add('rt-bar-moderate');
        } else {
          barFill.classList.add('rt-bar-poor');
        }
        barTrack.appendChild(barFill);
        barRow.appendChild(barTrack);

        breakdownSection.appendChild(barRow);
      });

      grid.appendChild(breakdownSection);
    }

    // ── Right column: Simulation data ──
    if (row.p24 != null) {
      var simSection = _createElement('div', 'rt-detail-section');

      // Probability details
      var probTitle = _createElement('h4', 'rt-detail-section-title');
      probTitle.textContent = 'Transplant Probability';
      simSection.appendChild(probTitle);

      var probGrid = _createElement('div', 'rt-prob-grid');
      var timepoints = [
        ['6 mo',  row.p6],
        ['12 mo', row.p12],
        ['24 mo', row.p24],
        ['36 mo', row.p36]
      ];
      timepoints.forEach(function (tp) {
        if (tp[1] == null) return;
        var item = _createElement('div', 'rt-prob-item');
        var label = _createElement('div', 'rt-prob-label');
        label.textContent = tp[0];
        item.appendChild(label);
        var value = _createElement('div', 'rt-prob-value');
        value.textContent = _formatPct(tp[1]);
        value.classList.add(_probClass(tp[1]));
        item.appendChild(value);
        probGrid.appendChild(item);
      });

      // Median wait
      if (row.medianWait != null) {
        var waitItem = _createElement('div', 'rt-prob-item');
        var waitLabel = _createElement('div', 'rt-prob-label');
        waitLabel.textContent = 'Median Wait';
        waitItem.appendChild(waitLabel);
        var waitValue = _createElement('div', 'rt-prob-value');
        waitValue.textContent = _formatWait(row.medianWait);
        waitItem.appendChild(waitValue);
        probGrid.appendChild(waitItem);
      }

      simSection.appendChild(probGrid);

      // Confidence interval
      if (row.ci95 && row.ci95.length === 2) {
        var ciDiv = _createElement('div', 'rt-ci-text');
        ciDiv.textContent = '95% CI at 24 mo: ' + _formatPct(row.ci95[0]) + ' \u2013 ' + _formatPct(row.ci95[1]);
        simSection.appendChild(ciDiv);
      }

      // Competing risks bar
      if (row.competingRisks) {
        var riskWrapper = _createElement('div', 'rt-risk-section');
        var riskTitle = _createElement('h4', 'rt-detail-section-title');
        riskTitle.textContent = '24-Month Waitlist Outcomes';
        riskWrapper.appendChild(riskTitle);
        riskWrapper.appendChild(_buildCompetingRisksBar(row.competingRisks));
        simSection.appendChild(riskWrapper);
      }

      // Post-transplant outcomes
      if (row.outcomes) {
        var outcomeSection = _createElement('div', 'rt-outcome-section');
        var outcomeTitle = _createElement('h4', 'rt-detail-section-title');
        outcomeTitle.textContent = 'Post-Transplant Outcomes';
        outcomeSection.appendChild(outcomeTitle);
        outcomeSection.appendChild(_buildOutcomes(row.outcomes));
        simSection.appendChild(outcomeSection);
      }

      grid.appendChild(simSection);
    }

    panel.appendChild(grid);
    td.appendChild(panel);
    tr.appendChild(td);

    // Prevent row click on the detail row itself
    tr.addEventListener('click', function (e) {
      e.stopPropagation();
    });

    return tr;
  }

  // ── Competing risks bar ────────────────────────────────────────────────────

  function _buildCompetingRisksBar(cr) {
    var frag = document.createDocumentFragment();

    var bar = _createElement('div', 'prob-risks');
    var segments = [
      { value: cr.p_transplant_24mo || 0, color: '#27ae60' },
      { value: cr.p_still_waiting_24mo || 0, color: '#bdc3c7' },
      { value: cr.p_delisting_24mo || 0, color: '#e67e22' },
      { value: cr.p_mortality_24mo || 0, color: '#e74c3c' }
    ];

    segments.forEach(function (seg) {
      var div = _createElement('div');
      div.style.width = (seg.value * 100).toFixed(1) + '%';
      div.style.background = seg.color;
      div.style.height = '100%';
      div.style.borderRadius = 'var(--radius-full)';
      bar.appendChild(div);
    });
    frag.appendChild(bar);

    var legend = _createElement('div', 'prob-risk-legend');
    var legendItems = [
      ['risk-transplant', 'Transplant', cr.p_transplant_24mo || 0],
      ['risk-waiting',    'Waiting',    cr.p_still_waiting_24mo || 0],
      // F16: this bundles SRTR REMDET (worsened) + REMREC (IMPROVED) +
      // REFTX (refused). "Delisted" told a candidate that all of it was a
      // bad outcome, when part of it is "you got better".
      ['risk-delisted',   'Removed (other)', cr.p_delisting_24mo || 0],
      ['risk-mortality',  'Mortality',  cr.p_mortality_24mo || 0]
    ];
    legendItems.forEach(function (item) {
      var span = _createElement('span', item[0]);
      span.textContent = item[1] + ' ' + _formatPct(item[2]);
      if (item[0] === 'risk-delisted') {
        span.title = 'Removed from the waitlist without a transplant — condition worsened, condition improved, or transplant refused. SRTR reports these three together (REMDET + REMREC + REFTX), and they are not all bad outcomes.';
      }
      legend.appendChild(span);
    });
    frag.appendChild(legend);

    return frag;
  }

  // ── Outcomes section ───────────────────────────────────────────────────────

  function _buildOutcomes(outcomes) {
    var grid = _createElement('div', 'rt-outcome-grid');
    var items = [];

    if (outcomes.graft_survival_1yr != null) {
      items.push(['1yr Graft', _formatPct(outcomes.graft_survival_1yr)]);
    }
    if (outcomes.graft_survival_3yr != null) {
      items.push(['3yr Graft', _formatPct(outcomes.graft_survival_3yr)]);
    }
    if (outcomes.patient_survival_1yr != null) {
      items.push(['1yr Patient', _formatPct(outcomes.patient_survival_1yr)]);
    }
    if (outcomes.patient_survival_3yr != null) {
      items.push(['3yr Patient', _formatPct(outcomes.patient_survival_3yr)]);
    }
    if (outcomes.compound_success != null) {
      items.push(['Overall', _formatPct(outcomes.compound_success)]);
    }

    items.forEach(function (item) {
      var div = _createElement('div', 'rt-outcome-item');
      var label = _createElement('div', 'rt-outcome-label');
      label.textContent = item[0];
      div.appendChild(label);
      var value = _createElement('div', 'rt-outcome-value');
      value.textContent = item[1];
      div.appendChild(value);
      grid.appendChild(div);
    });

    return grid;
  }

  // ── Compare checkbox ───────────────────────────────────────────────────────

  function _handleCompareToggle(code, checkbox) {
    var idx = _selectedCodes.indexOf(code);
    if (checkbox.checked) {
      if (idx === -1) {
        if (_selectedCodes.length >= MAX_COMPARE) {
          // At max — uncheck and don't add
          checkbox.checked = false;
          return;
        }
        _selectedCodes.push(code);
      }
    } else {
      if (idx !== -1) {
        _selectedCodes.splice(idx, 1);
      }
    }
  }

  // ── Hover event dispatch ───────────────────────────────────────────────────

  function _dispatchHover(code) {
    var event;
    try {
      event = new CustomEvent('sim-center-hover', { detail: { code: code }, bubbles: true });
    } catch (e) {
      // IE11 fallback
      event = document.createEvent('CustomEvent');
      event.initCustomEvent('sim-center-hover', true, true, { code: code });
    }
    document.dispatchEvent(event);
  }

  // ── Formatting helpers ─────────────────────────────────────────────────────

  /** Format a probability (0-1) as a percentage string. */
  function _formatPct(v) {
    if (v == null) return '\u2014';
    return (v * 100).toFixed(1) + '%';
  }

  /**
   * Format a median wait time (in months) for display.
   * Converts to years if >= 24 months, otherwise shows months.
   */
  function _formatWait(months) {
    if (months == null) return '\u2014';
    if (months >= 24) {
      return (months / 12).toFixed(1) + ' yr';
    }
    return months.toFixed(1) + ' mo';
  }

  /** Return CSS class based on a score value (0-100). */
  function _scoreClass(val) {
    if (val >= 80) return 'good';
    if (val >= 60) return 'moderate';
    return 'poor';
  }

  /** Return CSS class for a probability value (0-1). */
  function _probClass(v) {
    if (v >= 0.5) return 'good';
    if (v >= 0.2) return 'moderate';
    return 'poor';
  }

  /** Return CSS class for a wait time in months. */
  function _waitClass(months) {
    if (months <= 6) return 'good';
    if (months <= 18) return 'moderate';
    return 'poor';
  }

  // ── DOM helpers ────────────────────────────────────────────────────────────

  /**
   * Safe element creation (no innerHTML with dynamic data).
   * @param {string} tag - Element tag name
   * @param {string} [className] - CSS class name(s)
   * @returns {HTMLElement}
   */
  function _createElement(tag, className) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    return el;
  }

  // ── Expose public API ──────────────────────────────────────────────────────

  window.SimResultsTable = {
    render: render,
    sort: sort,
    getSelectedCenters: getSelectedCenters,
    setRankIntervals: function (byCode, opts) {
      _rankIntervals = byCode || null;
      _rankIntervalsNational = !!(opts && opts.national);
    },

    setWeightRanges: function (byCode) {
      _weightRanges = byCode || null;
    },

    /**
     * N-05 (#325): snapshot of the rank-uncertainty state for the
     * personal report, so the printed page carries the same intervals
     * (or the same explicit unavailability) as the on-screen table
     * instead of silently dropping them.
     * @returns {{intervals: Object|null, intervalsNational: boolean,
     *            weightRanges: Object|null, stabilityNote: string|null}}
     */
    getRankUncertainty: function () {
      return {
        intervals: _rankIntervals,
        intervalsNational: _rankIntervalsNational,
        weightRanges: _weightRanges,
        stabilityNote: _stabilityNote
      };
    },

    /**
     * F-03 / #470: record that a rank-uncertainty disclosure failed, so
     * the next render shows "Rank stability unavailable" instead of a
     * clean table. Call clearStabilityUnavailable at the start of a run.
     */
    setStabilityUnavailable: function (sourceLabel) {
      _stabilityNote = 'Rank stability unavailable: ' + sourceLabel +
        ' could not be loaded for this run, so rank ranges are not shown. ' +
        'Treat the ordering below as a point estimate.';
    },

    clearStabilityUnavailable: function () {
      _stabilityNote = null;
    }
  };

})();
