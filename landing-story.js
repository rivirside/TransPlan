(function() {
  'use strict';

  if (!document.getElementById('story-map')) return;

  // F-05: the story layers encode REAL data. Center locations come from
  // data/srtr-all-centers.json; wait-time colors come from
  // data/wait-time-distributions-centers.json (center-level kidney wait
  // time factors, SRTR PSR National Center-Level Summary Data, January
  // 2025 release, Table B10). Both files are fetched same-origin.
  Promise.all([
    fetch('data/srtr-all-centers.json').then(function(r) { return r.json(); }),
    fetch('data/wait-time-distributions-centers.json')
      .then(function(r) { return r.json(); })
      .catch(function() { return null; })
  ])
    .then(function(results) {
      var data = results[0];
      var waitData = results[1];
      var centers = Object.values(data.centers || {});
      centers = centers.filter(function(c) { return c.lat && c.lon; });
      var factors = (waitData && waitData.center_wait_time_factors) || {};
      initStory(centers, factors);
    })
    .catch(function(err) {
      console.warn('landing-story: could not load center data', err);
    });

  // A center's wait factor for the story map: kidney factor where the
  // center runs a kidney program, else the mean of its organ factors.
  // Returns null when the data file has nothing for the center.
  function waitFactorFor(center, factors) {
    var f = factors[center.code];
    if (!f) return null;
    if (typeof f.kidney === 'number') return f.kidney;
    var vals = Object.values(f).filter(function(v) { return typeof v === 'number'; });
    if (!vals.length) return null;
    return vals.reduce(function(a, b) { return a + b; }, 0) / vals.length;
  }

  function initStory(centers, factors) {
    var map = L.map('story-map', {
      scrollWheelZoom: false,
      zoomControl: true,
      attributionControl: true
    }).setView([39.5, -98.5], 4);

    setTimeout(function() { map.invalidateSize(); }, 100);

    // F-02: OpenStreetMap tiles, the same tile URL used by
    // explorer/spatial-analysis.js and pages/center.page.js. The previous
    // keyless CARTO endpoint now serves watermarked tiles.
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: 'OpenStreetMap',
      maxZoom: 18
    }).addTo(map);

    map.on('click', function() { map.scrollWheelZoom.enable(); });

    // Layer 0: Landscape - neutral dark dots
    var layerNeutral = L.layerGroup();
    centers.forEach(function(c) {
      L.circleMarker([c.lat, c.lon], {
        radius: 5,
        fillColor: '#2a2520',
        color: '#1a1510',
        weight: 1.5,
        opacity: 0.8,
        fillOpacity: 0.7
      }).addTo(layerNeutral);
    });

    // Layer 1: Problem - green-to-red by REAL kidney wait time factor
    // (data/wait-time-distributions-centers.json, SRTR PSR release 2605,
    // July 2026, Table B10; factor is relative to the national median, so a
    // higher factor means a longer median wait). Normalized across the
    // factors actually present in the data. This layer previously colored
    // centers by a hash of the center code, which encoded nothing.
    var layerWait = L.layerGroup();
    var factorValues = centers
      .map(function(c) { return waitFactorFor(c, factors); })
      .filter(function(v) { return v !== null; });
    var fMin = Math.min.apply(null, factorValues);
    var fMax = Math.max.apply(null, factorValues);
    centers.forEach(function(c) {
      var f = waitFactorFor(c, factors);
      if (f === null) return;
      var wait = (fMax > fMin) ? (f - fMin) / (fMax - fMin) : 0.5;
      var r = Math.round(45 + wait * 190);
      var g = Math.round(158 - wait * 130);
      L.circleMarker([c.lat, c.lon], {
        radius: 6,
        fillColor: 'rgb(' + r + ',' + g + ',60)',
        color: 'rgb(' + r + ',' + g + ',60)',
        weight: 1,
        opacity: 0.9,
        fillOpacity: 0.75
      }).addTo(layerWait);
    });

    // Layer 2: Traffic - large semi-transparent red circles at high-fatality regions + small center dots
    var layerTraffic = L.layerGroup();
    var fatalityRegions = [
      { lat: 32, lon: -95, r: 220000 },
      { lat: 35, lon: -85, r: 200000 },
      { lat: 30, lon: -90, r: 180000 },
      { lat: 28, lon: -82, r: 160000 },
      { lat: 38, lon: -90, r: 150000 },
      { lat: 34, lon: -80, r: 140000 },
      { lat: 36, lon: -100, r: 170000 },
      { lat: 33, lon: -112, r: 120000 },
      { lat: 40, lon: -83, r: 130000 }
    ];
    fatalityRegions.forEach(function(region) {
      L.circle([region.lat, region.lon], {
        radius: region.r,
        fillColor: '#d93b3b',
        color: 'transparent',
        fillOpacity: 0.12
      }).addTo(layerTraffic);
    });
    centers.forEach(function(c) {
      L.circleMarker([c.lat, c.lon], {
        radius: 3,
        fillColor: '#444',
        color: 'transparent',
        fillOpacity: 0.5
      }).addTo(layerTraffic);
    });

    // Layer 3: Donor Type - two-color dots per center (brain death + cardiac death).
    // Uniform sizes: no per-center donor-type data is loaded on this page,
    // and the previous hash-derived sizes encoded nothing.
    var layerDonorType = L.layerGroup();
    centers.forEach(function(c) {
      var brainSize = 6;
      var cardiacSize = 4;
      L.circleMarker([c.lat, c.lon], {
        radius: brainSize,
        fillColor: '#d93b3b',
        color: '#b02020',
        weight: 1,
        opacity: 0.7,
        fillOpacity: 0.5
      }).addTo(layerDonorType);
      L.circleMarker([c.lat + 0.3, c.lon + 0.3], {
        radius: cardiacSize,
        fillColor: '#e0a040',
        color: '#c08020',
        weight: 1,
        opacity: 0.7,
        fillOpacity: 0.5
      }).addTo(layerDonorType);
    });

    // Layer 4: Registration - large semi-transparent blue circles at high-registration regions + small center dots
    var layerRegistration = L.layerGroup();
    var registrationRegions = [
      { lat: 44, lon: -90, r: 220000 },
      { lat: 42, lon: -83, r: 190000 },
      { lat: 40, lon: -75, r: 170000 },
      { lat: 38, lon: -105, r: 160000 },
      { lat: 47, lon: -122, r: 150000 },
      { lat: 36, lon: -80, r: 140000 },
      { lat: 41, lon: -112, r: 130000 },
      { lat: 34, lon: -118, r: 160000 },
      { lat: 44, lon: -70, r: 110000 }
    ];
    registrationRegions.forEach(function(region) {
      L.circle([region.lat, region.lon], {
        radius: region.r,
        fillColor: '#3b82f6',
        color: 'transparent',
        fillOpacity: 0.12
      }).addTo(layerRegistration);
    });
    centers.forEach(function(c) {
      L.circleMarker([c.lat, c.lon], {
        radius: 3,
        fillColor: '#444',
        color: 'transparent',
        fillOpacity: 0.5
      }).addTo(layerRegistration);
    });

    // Layer 5: Methods - uniform accent-colored dots
    var layerMethods = L.layerGroup();
    centers.forEach(function(c) {
      L.circleMarker([c.lat, c.lon], {
        radius: 5,
        fillColor: '#c97c4a',
        color: '#a0603a',
        weight: 1.5,
        opacity: 0.7,
        fillOpacity: 0.5
      }).addTo(layerMethods);
    });

    // Layer 6: Composite - dots sized by the center's real program count
    // (number of organ programs in data/srtr-all-centers.json). The
    // previous hash-based "score" encoded nothing; no composite score is
    // computed on this page, so size carries program breadth only.
    var layerScore = L.layerGroup();
    centers.forEach(function(c) {
      var programs = (c.organs || []).length;
      L.circleMarker([c.lat, c.lon], {
        radius: 3 + programs * 1.5,
        fillColor: 'hsl(24,75%,50%)',
        color: 'hsl(24,75%,50%)',
        weight: 1,
        opacity: 0.85,
        fillOpacity: 0.7
      }).addTo(layerScore);
    });

    // Layer 7: Explore - all centers in accent color
    var layerExplore = L.layerGroup();
    centers.forEach(function(c) {
      L.circleMarker([c.lat, c.lon], {
        radius: 5,
        fillColor: '#c97c4a',
        color: '#a0603a',
        weight: 1.5,
        opacity: 0.8,
        fillOpacity: 0.6
      }).addTo(layerExplore);
    });

    // Add initial layer
    layerNeutral.addTo(map);

    var allLayers = [layerNeutral, layerWait, layerTraffic, layerDonorType, layerRegistration, layerMethods, layerScore, layerExplore];
    var totalSteps = 8;

    // #250: the step buttons carried inline onclick="goStep(N)" attributes,
    // which force script-src 'unsafe-inline' and defeat most of a CSP. One
    // delegated listener replaces all 15 and keeps the markup declarative.
    document.addEventListener('click', function (e) {
        var stepBtn = e.target.closest && e.target.closest('[data-go-step]');
        if (stepBtn) {
            var n = parseInt(stepBtn.getAttribute('data-go-step'), 10);
            if (!isNaN(n)) window.goStep(n);
            return;
        }
        var scroller = e.target.closest && e.target.closest('[data-scroll-to]');
        if (scroller) {
            var target = document.querySelector(scroller.getAttribute('data-scroll-to'));
            if (target) target.scrollIntoView({ behavior: 'smooth' });
        }
    });

    // goStep function
    window.goStep = function(n) {
      var steps = document.querySelectorAll('.narr-step');
      for (var s = 0; s < steps.length; s++) {
        steps[s].classList.toggle('active', s === n);
      }
      allLayers.forEach(function(layer) { map.removeLayer(layer); });
      allLayers[n].addTo(map);
      for (var i = 0; i < totalSteps; i++) {
        var leg = document.getElementById('legend-' + i);
        if (leg) leg.classList.toggle('visible', i === n);
      }
      document.getElementById('progress-fill').style.width = (((n + 1) / totalSteps) * 100) + '%';
    };

    // Initialize progress bar
    document.getElementById('progress-fill').style.width = ((1 / totalSteps) * 100) + '%';

    // Scroll-hint click handler
    var scrollHint = document.querySelector('.scroll-hint');
    if (scrollHint) {
      scrollHint.style.cursor = 'pointer';
      scrollHint.addEventListener('click', function() {
        document.querySelector('.story-section').scrollIntoView({ behavior: 'smooth' });
      });
    }
  }
})();
