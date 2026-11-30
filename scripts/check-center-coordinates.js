#!/usr/bin/env node
/**
 * Center coordinate sanity check (F-07).
 *
 * Two independent tests over data/srtr-all-centers.json, using only repo
 * data (no network):
 *
 *   A. Same-city median: group centers by the city/state on their contact
 *      record (data/center-contacts.json). For cities with >= 3 centers, a
 *      center more than 25 miles from the group's median lat/lon is a
 *      violation — a hospital cannot be 25+ miles from the median of its
 *      own city's transplant centers. (2026-11-30: this caught ALUA plotted
 *      in Mobile, 207 mi from its Birmingham contact address.)
 *
 *   B. Own-ZIP centroid: the center's stored coordinates must be within
 *      25 miles of the ZCTA centroid of its own contact ZIP
 *      (data/zip-centroids.json). Coarse, but independent of test A and it
 *      covers singleton cities. ZIPs with no ZCTA (unique facility ZIPs)
 *      are skipped and counted.
 *
 * Exits non-zero if any violation is found, so it can run in CI.
 * Usage: node scripts/check-center-coordinates.js [--verbose]
 */
const fs = require('fs');
const path = require('path');

const DATA = path.join(__dirname, '..', 'data');
const THRESHOLD_MI = 25;

function haversineMi(lat1, lon1, lat2, lon2) {
    const R = 3959;
    const p1 = Math.radians(lat1), p2 = Math.radians(lat2);
    const dp = Math.radians(lat2 - lat1), dl = Math.radians(lon2 - lon1);
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(a));
}
Math.radians = d => d * Math.PI / 180;

function median(xs) {
    const s = [...xs].sort((a, b) => a - b);
    const m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

const centersDoc = JSON.parse(fs.readFileSync(path.join(DATA, 'srtr-all-centers.json'), 'utf8'));
const centers = Array.isArray(centersDoc.centers) ? centersDoc.centers : Object.values(centersDoc.centers);
const contacts = JSON.parse(fs.readFileSync(path.join(DATA, 'center-contacts.json'), 'utf8')).contacts;
const zipDoc = JSON.parse(fs.readFileSync(path.join(DATA, 'zip-centroids.json'), 'utf8'));
const zips = zipDoc.zips || {};

const violations = [];

// --- Test A: same-city median ---
const byCity = new Map();
for (const c of centers) {
    const ct = contacts[c.code];
    if (!ct || typeof c.lat !== 'number' || typeof c.lon !== 'number') continue;
    const key = `${ct.city}, ${ct.state}`;
    if (!byCity.has(key)) byCity.set(key, []);
    byCity.get(key).push(c);
}
let testedA = 0;
for (const [city, group] of byCity) {
    if (group.length < 3) continue;
    const mLat = median(group.map(c => c.lat));
    const mLon = median(group.map(c => c.lon));
    for (const c of group) {
        testedA++;
        const d = haversineMi(c.lat, c.lon, mLat, mLon);
        if (d > THRESHOLD_MI) {
            violations.push(`A ${c.code} (${c.name}): ${d.toFixed(1)} mi from ${city} median ` +
                `[stored ${c.lat}, ${c.lon}; median ${mLat.toFixed(4)}, ${mLon.toFixed(4)}; source=${c.geocode_source}]`);
        }
    }
}

// --- Test B: own-ZIP ZCTA centroid ---
let testedB = 0, skippedB = 0;
for (const c of centers) {
    const ct = contacts[c.code];
    if (!ct || typeof c.lat !== 'number' || typeof c.lon !== 'number') continue;
    const zip = String(ct.zip || '').slice(0, 5);
    const centroid = zips[zip];
    if (!centroid) { skippedB++; continue; }
    testedB++;
    const d = haversineMi(c.lat, c.lon, centroid[0], centroid[1]);
    if (d > THRESHOLD_MI) {
        violations.push(`B ${c.code} (${c.name}): ${d.toFixed(1)} mi from own ZIP ${zip} centroid ` +
            `[stored ${c.lat}, ${c.lon}; centroid ${centroid[0]}, ${centroid[1]}; source=${c.geocode_source}]`);
    }
}

console.log(`Checked ${centers.length} centers: test A covered ${testedA} centers in cities with >=3 centers; ` +
            `test B covered ${testedB} centers (${skippedB} skipped: ZIP has no ZCTA).`);
if (violations.length) {
    console.error(`\n${violations.length} coordinate violation(s) (> ${THRESHOLD_MI} mi):`);
    for (const v of violations) console.error(`  - ${v}`);
    process.exit(1);
}
console.log('All center coordinates pass.');
