/**
 * shared/geo-utils.js — Geocoding and distance utilities.
 * Used by simulator, centers page, and other tools.
 *
 * F-01 (audit 2026-11-30): geocoding is fully LOCAL. The previous version
 * fetched the Nominatim API from the browser, which the site's own CSP
 * (connect-src 'self', in vercel.json and backend/security.py) blocks, so
 * every lookup silently failed and the UI reported "Zip not found".
 *
 * Resolution now uses data/zip-centroids.json (same-origin, CSP-safe):
 *   - 5-digit ZIP -> ZCTA centroid from the US Census Bureau 2024
 *     Gazetteer ZCTA file.
 *   - ZIPs that are not ZCTAs (unique facility / PO Box ZIPs, e.g. 44195,
 *     Cleveland Clinic's own ZIP) -> centroid of the numerically nearest
 *     ZCTA sharing the same 3-digit prefix (then 2-digit), flagged
 *     `approximate: true` so callers can say so honestly.
 *   - "City, ST" / "City, State" / "City" -> centroid of the transplant
 *     centers in that city, from the center directory (city index built
 *     from data/srtr-all-centers.json + data/center-contacts.json and
 *     shipped inside zip-centroids.json).
 * No external request is made for any lookup.
 */
(function () {
  'use strict';

  var _geoDataPromise = null;

  function _loadGeoData() {
    if (!_geoDataPromise) {
      _geoDataPromise = fetch('data/zip-centroids.json')
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; })
        .then(function (data) {
          if (data) return data;
          // Pages are served from the site root, but retry absolute so a
          // future nested page does not silently lose geocoding.
          return fetch('/data/zip-centroids.json')
            .then(function (r) { return r.ok ? r.json() : null; })
            .catch(function () { return null; });
        });
    }
    return _geoDataPromise;
  }

  // US state name -> abbreviation, for "City, State" queries. Only used to
  // normalize the query against the city index keys ("city|ST").
  var STATE_ABBR = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR',
    'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT',
    'delaware': 'DE', 'district of columbia': 'DC', 'florida': 'FL',
    'georgia': 'GA', 'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL',
    'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY',
    'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD',
    'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN',
    'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT',
    'nebraska': 'NE', 'nevada': 'NV', 'new hampshire': 'NH',
    'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
    'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH',
    'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA',
    'rhode island': 'RI', 'south carolina': 'SC', 'south dakota': 'SD',
    'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT',
    'virginia': 'VA', 'washington': 'WA', 'west virginia': 'WV',
    'wisconsin': 'WI', 'wyoming': 'WY', 'puerto rico': 'PR'
  };

  function _zipLookup(zips, zip) {
    var exact = zips[zip];
    if (exact) {
      return { lat: exact[0], lon: exact[1], display: 'ZIP ' + zip, approximate: false };
    }
    // Not a ZCTA (unique / PO Box ZIP): nearest ZCTA by ZIP-number distance
    // within the same 3-digit prefix, widening to 2 digits if needed.
    var target = parseInt(zip, 10);
    var prefixes = [zip.slice(0, 3), zip.slice(0, 2)];
    for (var p = 0; p < prefixes.length; p++) {
      var best = null, bestDiff = Infinity;
      for (var z in zips) {
        if (z.indexOf(prefixes[p]) !== 0) continue;
        var diff = Math.abs(parseInt(z, 10) - target);
        if (diff < bestDiff) { bestDiff = diff; best = zips[z]; }
      }
      if (best) {
        return { lat: best[0], lon: best[1], display: 'ZIP ' + zip + ' (approximate location)', approximate: true };
      }
    }
    return null;
  }

  function _cityLookup(cities, query) {
    var parts = query.split(',');
    var city = parts[0].trim().toLowerCase();
    if (!city) return null;
    var state = null;
    if (parts.length > 1) {
      var rawState = parts[parts.length - 1].trim();
      state = STATE_ABBR[rawState.toLowerCase()] || rawState.toUpperCase();
    }
    if (state) {
      var hit = cities[city + '|' + state];
      if (hit) {
        return { lat: hit[0], lon: hit[1], display: parts[0].trim() + ', ' + state, approximate: false };
      }
      return null;
    }
    // No state given: exact city match. If several states have centers in a
    // city of this name, use the one with the most centers and say it is
    // approximate rather than guessing silently.
    var matches = [];
    for (var key in cities) {
      if (key.split('|')[0] === city) matches.push([key, cities[key]]);
    }
    if (!matches.length) return null;
    matches.sort(function (a, b) { return b[1][2] - a[1][2]; });
    var top = matches[0];
    return {
      lat: top[1][0], lon: top[1][1],
      display: parts[0].trim() + ', ' + top[0].split('|')[1],
      approximate: matches.length > 1
    };
  }

  /**
   * Geocode a location string locally (US only). Accepts a 5-digit ZIP,
   * "City, ST", "City, State", or a bare city name with transplant centers.
   * @param {string} query - ZIP or place name
   * @returns {Promise<{lat: number, lon: number, display: string, approximate: boolean}|null>}
   */
  async function geocodeLocation(query) {
    if (!query) return null;
    var q = String(query).trim();
    var data = await _loadGeoData();
    if (!data) return null;
    try {
      if (/^\d{5}$/.test(q)) return _zipLookup(data.zips || {}, q);
      if (/^\d{5}-\d{4}$/.test(q)) return _zipLookup(data.zips || {}, q.slice(0, 5));
      return _cityLookup(data.cities || {}, q);
    } catch (e) {
      console.warn('Geocoding failed:', e.message);
      return null;
    }
  }

  /**
   * Haversine distance between two points in miles.
   * @param {number} lat1
   * @param {number} lon1
   * @param {number} lat2
   * @param {number} lon2
   * @returns {number} Distance in miles
   */
  function haversineMiles(lat1, lon1, lat2, lon2) {
    var R = 3959;
    var dLat = (lat2 - lat1) * Math.PI / 180;
    var dLon = (lon2 - lon1) * Math.PI / 180;
    var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
            Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
            Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  window.TransPlanGeo = {
    geocodeLocation: geocodeLocation,
    haversineMiles: haversineMiles
  };
})();
