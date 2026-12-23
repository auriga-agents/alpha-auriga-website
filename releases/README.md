# Small releases

Each directory holds byte-for-byte replacements and a private `.overlay.json` for `tools/deploy.py --overlay`. It pins the live deploy ID and the prior SHA-1 of each replacement and explicit deletion. The tool refuses stale metadata, unlisted files and unmatched deletions. Never serve the directory itself.

| Directory | Base deploy | Change |
|---|---|---|
| `2026-12-23-discussion` | `6877b611cf3e9333a431d8c4` | The discussion page escapes the author name of a post. The TypeScript source has the same fix in `renderPost`. |
| `2026-12-24-interim` | `6b2c3663dc57e89e77762e3d` | Bilingual notices, no raw results or submissions, retired interactive clients, removed `/results_fixed.html`. Pair with the three HTTP 410 functions from this release. |

Release `2026-12-23-discussion` is live since 2026-12-23 22:01 CET as deploy `6b2c3663dc57e89e77762e3d`.

The interim release uses `plan --overlay releases/2026-12-24-interim --without-mip` and, separately, the same plan with `--for-publish`. Results below the minimum group size of 20 are not shown: no counts, charts, quotes, rows or client identifiers. Both search indexes are replaced. No Quarto render is involved. The static check is `python3 -m unittest discover -s tests`.

**Never restore either historical production base above.** Both expose survey data. Recovery requires a new reviewed production deploy of the sanitized interim files and packages; see `DEPLOYER-DESIGN.md`. Old deploy permalinks require separate attention and authorization.

Release `2026-12-24-interim` is live since 2026-12-23 23:08 CET as deploy `6b2c4654d4ab3f86df99a3bb`.
