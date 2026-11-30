#!/usr/bin/env node
/**
 * Check the SRTR archive for a new PSR release.
 * Creates a GitHub Issue if a newer release than the stored one appears.
 *
 * F-22 rewrite (2026-11-30): the previous version hashed the reports page
 * on www.srtr.org. SRTR migrated to srtr.hrsa.gov in June 2026, so that
 * check failed every scheduled run from 2026-10-01 onward and two release
 * cycles (2511, 2605) went unnoticed. This version probes the archive
 * directly: per-organ workbooks live at
 *
 *   https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables/csrs_final_tables_<CODE>_<ORG>.xls
 *
 * where <CODE> is the semi-annual release code (YY05 / YY11, e.g. 2511,
 * 2605). A HEAD request returns 200 for a published release and 404
 * otherwise (verified 2026-11-30; the archive serves no listing). The
 * newest existing code is compared against `srtrLatestRelease` in
 * data/srtr-release.json (a tracked state file; data/metadata.json is
 * gitignored fetch metadata and previously made the workflow's commit
 * step fail on every run).
 *
 * The same check runs on Vercel Cron via GET /cron/check-srtr (primary);
 * this script remains the GitHub Actions backup.
 *
 * Exit codes: 0 = check completed (whether or not an update exists),
 * 1 = the check itself failed. Source: srtr.hrsa.gov (public archive).
 * Auth: None (GITHUB_TOKEN for issue creation).
 */

const { fetchWithRetry, updateMetadata, reportError } = require('./utils');
const fs = require('fs');
const path = require('path');

const ARCHIVE_BASE = 'https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables';
const PROBE_ORGAN = 'KI'; // kidney workbook: published with every release
const META_PATH = path.join(__dirname, '..', 'data', 'metadata.json');
const RELEASE_PATH = path.join(__dirname, '..', 'data', 'srtr-release.json');
const DEFAULT_STORED_RELEASE = '2605'; // newest release known at the F-22 fix
const MAX_PROBES = 12;

/** Semi-annual release codes (YY05, YY11) newer than `stored`, newest first. */
function candidateCodes(stored, now = new Date()) {
    const codes = [];
    const startYear = parseInt(stored.slice(0, 2), 10);
    const endYear = now.getFullYear() - 2000 + 1;
    for (let year = startYear; year <= endYear; year++) {
        for (const month of ['11', '05']) {
            const code = `${String(year).padStart(2, '0')}${month}`;
            if (code > stored) codes.push(code);
        }
    }
    return codes.sort().reverse().slice(0, MAX_PROBES);
}

async function releaseExists(code) {
    const url = `${ARCHIVE_BASE}/csrs_final_tables_${code}_${PROBE_ORGAN}.xls`;
    try {
        await fetchWithRetry(url, { method: 'HEAD' }, 1);
        return true;
    } catch (err) {
        if (/HTTP 404/.test(err.message)) return false;
        throw err;
    }
}

async function detectLatestRelease(stored) {
    for (const code of candidateCodes(stored)) {
        if (await releaseExists(code)) return code;
    }
    return stored;
}

function readStoredRelease() {
    // Tracked state file first; gitignored fetch metadata as local fallback.
    for (const p of [RELEASE_PATH, META_PATH]) {
        try {
            const metadata = JSON.parse(fs.readFileSync(p, 'utf-8'));
            const code = metadata.srtrLatestRelease;
            if (typeof code === 'string' && /^\d{4}$/.test(code)) return code;
        } catch {
            // Missing/invalid — try the next source.
        }
    }
    return DEFAULT_STORED_RELEASE;
}

async function checkSRTR() {
    console.log('Checking SRTR archive for new PSR releases...');

    const stored = readStoredRelease();
    const latest = await detectLatestRelease(stored);
    console.log(`Detected latest SRTR PSR release: ${latest} (stored: ${stored})`);

    if (latest > stored) {
        console.log(`New SRTR release available: ${latest} (stored: ${stored}).`);

        // Record the detection in the TRACKED state file so the workflow
        // commit step can persist it. The stored release itself is only
        // bumped by the data-refresh commit that actually parses the new
        // release; here we note the pending update so it is visible in git.
        try {
            let state = { srtrLatestRelease: stored };
            try {
                state = JSON.parse(fs.readFileSync(RELEASE_PATH, 'utf-8'));
            } catch { /* start fresh from the stored release */ }
            state.srtrReleaseAvailable = latest;
            fs.writeFileSync(RELEASE_PATH, JSON.stringify(state, null, 2) + '\n');
        } catch (err) {
            console.error(`Could not record detection in srtr-release.json: ${err.message}`);
        }

        if (process.env.GITHUB_TOKEN && process.env.GITHUB_REPOSITORY) {
            await createGitHubIssue(latest, stored);
        } else {
            console.log('Not running in GitHub Actions. Skipping issue creation.');
        }
    } else {
        console.log('No new SRTR release. Stored release is current.');
    }

    updateMetadata('srtr-reports', 'SRTR Archive Release Check');
    return { latest_release: latest, stored_release: stored, update_available: latest > stored };
}

async function createGitHubIssue(latest, stored) {
    const token = process.env.GITHUB_TOKEN;
    const repo = process.env.GITHUB_REPOSITORY;

    if (!token || !repo) return;

    const title = `[Manual Update] New SRTR release ${latest} available`;

    // Check for existing open issue with same title
    try {
        const searchUrl = `https://api.github.com/repos/${repo}/issues?state=open&labels=data-pipeline`;
        const searchResponse = await fetchWithRetry(searchUrl, {
            headers: {
                'Authorization': `Bearer ${token}`,
                'Accept': 'application/vnd.github.v3+json'
            }
        });
        const existingIssues = await searchResponse.json();
        const duplicate = existingIssues.find(i => i.title === title);
        if (duplicate) {
            console.log(`Issue already exists: #${duplicate.number}. Skipping.`);
            return;
        }
    } catch {
        // Continue with creation if search fails
    }

    const body = `## New SRTR PSR Release Detected

The SRTR archive now publishes release **${latest}**; the site data is built
from release **${stored}**.

### Action Items
- [ ] Download the ${latest} workbooks from [SRTR PSR archive](https://srtr.hrsa.gov/Archives/PSRdownloads/csrs_tables/)
- [ ] Re-run the SRTR parse pipeline (\`scripts/fetch-srtr-excel.py\`, \`scripts/parse-srtr-reports.py\`)
- [ ] Re-pin data-vintage fixtures and verify center counts per organ against Table B1
- [ ] Set \`srtrLatestRelease\` to \`${latest}\` in \`data/srtr-release.json\` and remove \`srtrReleaseAvailable\`
- [ ] Verify all SRTR centers have current data (never-shrink guards in scripts/validate-data.js)
- [ ] Commit and push updates

*This issue was automatically created by the SRTR check (GitHub Actions backup of the Vercel cron check).*`;

    try {
        const createUrl = `https://api.github.com/repos/${repo}/issues`;
        await fetchWithRetry(createUrl, {
            method: 'POST',
            headers: {
                'Authorization': `Bearer ${token}`,
                'Accept': 'application/vnd.github.v3+json',
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                title,
                body,
                labels: ['data-pipeline', 'manual-update']
            })
        });
        console.log('GitHub Issue created successfully.');
    } catch (err) {
        console.error(`Failed to create GitHub Issue: ${err.message}`);
    }
}

if (require.main === module) {
    checkSRTR()
        .then(() => process.exit(0))
        .catch(err => {
            reportError('SRTR Check', err);
            process.exit(1);
        });
}

module.exports = { candidateCodes, detectLatestRelease, readStoredRelease, checkSRTR };
