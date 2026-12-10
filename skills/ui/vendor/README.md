# Vendored: axe-core

`axe.min.js` is axe-core 4.13.0, the accessibility engine `gate.py` injects into the page under
audit. Vendored rather than fetched so the gate gives the same verdict offline, and because a CDN
fetch inside a page load is one more way for the gate to not run.

- Source: the npm package `axe-core@4.13.0`, as installed by pnpm (lockfile integrity
  `sha512-UzGt8zg7Ny8djbYMhxl2zuEevVa7r2gJjYY5Lwr1xM7+XU2nd6CkIWFTVcCIbAP63vSz71NaVyyuSk9lHKcy0A==`).
- sha256 of this file: `c24f097bd2f451d4f933e8bc7d8d539f8672a2ebcb5cc9f9f3eec8ca9470a0c1`
- Licence: Mozilla Public License 2.0, © Deque Systems. The header at the top of the file is the
  notice; keep it.

To update: copy `node_modules/axe-core/axe.min.js` from a project that installs the newer version,
then change the version, integrity and sha256 above. Nothing else names the version.
