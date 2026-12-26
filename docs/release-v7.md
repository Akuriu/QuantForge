# QuantForge V7 — release candidate

V7 prioritizes reproducibility, safe public access and maintainability. It retains V6 market observation and the existing Rust research engine. This is a project milestone, not a published Rust crate version.

## Distribution

- Source: `cloud/v7`, based on `cloud/v5`.
- Generate the two standalone terminal files with `python3 scripts/public_demo.py`.
- Open `docs/index.html` to choose connected or synthetic mode.
- For GitHub Pages, the repository administrator can select Settings → Pages → Deploy from a branch → `cloud/v7` → `/docs`, then Save. Wait for a successful Pages deployment and validate the resulting URL anonymously. The expected project URL is https://akuriu.github.io/QuantForge/ (not a confirmed deployment).
- Deploy only the static public files. Do not publish private recorder state, credentials, local reports, or provider snapshots.

## Candidate checklist

- [x] Preserve V6 and Rust public APIs.
- [x] Generate source-controlled standalone demo files.
- [x] Verify synthetic paths and connected UI with controlled browser responses.
- [x] Document data limitations, provider dependency and read-only security model.
- [ ] Verify remote CI result and public hosting.
- [ ] Obtain maintainer review and independent usability feedback.
- [ ] Review dependency advisories and provider terms before release.
- [ ] Merge via a reviewed pull request and create a pre-release tag only after maintainer approval.

The source branch is the release candidate. No package publication or GitHub release is required to evaluate it.

## Known limitations

No guaranteed provider latency, universe completeness, deployed 24/7 recorder, independently audited security, learned predictor or proven market edge. Synthetic charts are fictional. The browser signal journal is descriptive. All simulated executions remain virtual.
