/**
 * N-06: every center is within 25 straight-line miles of its own ZIP.
 *
 * Distances on this site are haversine (straight-line) figures computed
 * from the center's stored coordinates. Before the F-07 corrections, a
 * center could sit nowhere near the address it claims — ALUA was plotted
 * in Mobile, ~207 miles from its Birmingham ZIP — and every "distance"
 * shown for it was fiction. This is the Jest twin of test B in
 * scripts/check-center-coordinates.js: the distance from the ZCTA centroid
 * of the center's own contact ZIP (data/zip-centroids.json) to the stored
 * coordinates must be under 25 miles.
 *
 * ZIPs with no ZCTA (unique facility / PO Box ZIPs) cannot be tested this
 * way and are counted as skipped, never silently passed: the coverage
 * assertion below fails if the tested set shrinks toward vacuous.
 */
const fs = require('fs');
const path = require('path');

const REPO = path.join(__dirname, '..');
const read = (p) => JSON.parse(fs.readFileSync(path.join(REPO, p), 'utf8'));

const CENTERS = read('data/srtr-all-centers.json').centers;
const CONTACTS = read('data/center-contacts.json').contacts;
const ZIPS = read('data/zip-centroids.json').zips || {};

const THRESHOLD_MI = 25;

function haversineMi(lat1, lon1, lat2, lon2) {
    const R = 3959;
    const rad = (d) => d * Math.PI / 180;
    const dp = rad(lat2 - lat1), dl = rad(lon2 - lon1);
    const a = Math.sin(dp / 2) ** 2 +
        Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(a));
}

/** [{code, name, zip, miles}] for every center whose ZIP has a ZCTA. */
function selfDistances(centers) {
    const out = [];
    for (const c of Object.values(centers)) {
        const ct = CONTACTS[c.code];
        if (!ct || typeof c.lat !== 'number' || typeof c.lon !== 'number') continue;
        const zip = String(ct.zip || '').slice(0, 5);
        const centroid = ZIPS[zip];
        if (!centroid) continue;
        out.push({
            code: c.code, name: c.name, zip,
            miles: haversineMi(c.lat, c.lon, centroid[0], centroid[1]),
        });
    }
    return out;
}

describe('center self-distance (own ZIP centroid to stored coordinates)', () => {
    const rows = selfDistances(CENTERS);
    const worst = rows.reduce((a, b) => (b.miles > a.miles ? b : a), rows[0]);
    const total = Object.keys(CENTERS).length;

    // The task asks for the worst offender by name in the output, pass or fail.
    console.log(
        `Self-distance: ${rows.length} of ${total} centers tested ` +
        `(${total - rows.length} skipped: ZIP has no ZCTA). ` +
        `Worst: ${worst.name} (${worst.code}, ZIP ${worst.zip}) at ${worst.miles.toFixed(1)} mi.`);

    test('coverage is not vacuous', () => {
        expect(rows.length).toBeGreaterThanOrEqual(200);
    });

    test('every center is under 25 miles from its own ZIP centroid', () => {
        const over = rows.filter(r => r.miles >= THRESHOLD_MI)
            .map(r => `${r.code} (${r.name}): ${r.miles.toFixed(1)} mi from ZIP ${r.zip}`);
        expect(over).toEqual([]);
    });

    test('the check catches a center plotted in the wrong city', () => {
        // ALUA's pre-F-07 failure mode: Birmingham center, Mobile coordinates.
        const moved = {
            ...CENTERS,
            PROBE: { ...Object.values(CENTERS)[0], code: 'PROBE', lat: 30.6944, lon: -88.0431 },
        };
        CONTACTS.PROBE = { zip: '35233' }; // downtown Birmingham ZCTA
        try {
            const probe = selfDistances(moved).find(r => r.code === 'PROBE');
            expect(probe).toBeTruthy();
            expect(probe.miles).toBeGreaterThan(THRESHOLD_MI);
        } finally {
            delete CONTACTS.PROBE;
        }
    });
});
