# Offline reading build

## Current pages

`tools.navigation` rebuilds the current pages from the closed release snapshots and the reading sources, and writes the difference to the navigation release. Without a change in the sources this is the portrait release, byte for byte. With `--without-portraits` it rebuilds the older navigation overlay, which replaces 38 files on the reading release, including the unpublished settings texts. The builder never uses the full website build. From a clean checkout with the locked npm dependencies cached, Quarto and Pandoc available:

```sh
npm ci --offline --ignore-scripts --no-audit --no-fund
npm test
python3 -m tools.navigation ../overlay
python3 -m unittest discover -s tests
python3 -m tests.test_foreign ../overlay
diff -qr releases/2026-12-24-portraits ../overlay
python3 -m tools.navigation --without-portraits ../navigation-overlay
diff -qr releases/2026-12-24-navigation ../navigation-overlay
```

For Chromium checks install Playwright separately and supply a local snapshot of the published files verified against the read-only plan. `node tools/navigation-browser.cjs SNAPSHOT ../navigation-overlay SCREENSHOTS` intercepts requests and tests both languages and sizes, including new tabs and reading without scripts. No server is needed.

The builder reuses the closed pages, updates only the selected home tip and timeline labels from source, and renders only the six isolated reading documents. It regenerates the reading copies and `llms.txt` but omits byte-identical replacements. The home pages supply the shared header, search settings, citation dialog and footer. The prepared files must pass `python3 -I tools/deploy.py plan --without-mip --overlay ../navigation-overlay` before consideration. Never serve `.overlay.json`.

The last step adds what the portrait release changed:

- **Introductions:** `with_portraits` checks the plain page with all reading rules and then adds the disclosure and the three pictures at fixed places. The lines are in `tools/deploy.py`, so that the planner checks the same bytes; the pictures are in `images/` and must have the approved digests. The Markdown copies and the search entries come from the plain page. The original addition-only release has no pictures.
- **Concept page:** the menu entry “Deutsch” leads to `./de/?aaLang=de`. The page has no language script. In the Quarto source the address is in `en/_quarto.yml`.
- **Slides:** the rule for the cookie notice on narrow screens is in `en/_slide-notice.html`. The Quarto source includes the same file.

For a later release, first add the published release to the snapshots of the builder and set the new base. A changed introduction, and every other file without a content rule, needs a new approval in `REVIEWED_FILES`; see `DEPLOYER-DESIGN.md`.

For each reading page, `READING_SHELL` pins the markup outside the JSON-LD and article. The hash is SHA-256 over the canonical JSON array of the three exact strings split by `reading_article`. `READING_SCRIPTS` pins every script and module dependency by path and inventory digest. Before updating a pin, independently review the code, compare it with the home pages and inspect both language trees; never generate approvals from a candidate in the planner. Weekly edits inside the articles and JSON-LD need no shell change. A later release still needs a fresh base, replacement map and review.

## Original addition-only release

Use Python 3.10+, Quarto (tested with 1.11.10) and Pandoc (3.15). From a clean checkout, give the build a new directory outside the site:

```sh
python3 -m tools.reading ../reading-overlay
python3 -m unittest discover -s tests
python3 -m tests.test_foreign ../reading-overlay
```

Optional: with Playwright available to Node and Chromium installed, run `node tools/reading-browser.cjs ../reading-overlay ../screenshots`. It intercepts all requests, supplies only local fixtures, tests both languages with and without JavaScript and captures German screenshots. The overlay is **not** a server root. Never serve its private `.overlay.json`.

The builder stages only `events`, `development` and `meet` from each language in an isolated Quarto project. It renders without execution and keeps only the articles, using the same Bootstrap and site styles as the published home pages. Do **not** run the full site build to prepare this release. The other reading copies come from the article regions of the reviewed settings release, not older source documents with working forms or results code. They exclude the UI, source dialogs and citation tools. The build leaves existing HTML and search indexes untouched. `llms.txt` lists all Markdown siblings. Never use this builder to convert another publisher's pages.

## Editorial changes

- Weekly updates change only `data/reading/events.json`. Keep the permanent `id` even when correcting a date or title. Enter ISO dates, a primary HTTPS source, kind (`research`, `product`, `policy`, `survey`) and `title`, `summary` and `limits` in both languages. `checkedOn` is the day the source was opened, not the build date. `reviewedOn` at the top is the day a second reviewer finished checking all entries at their sources, in both languages. Leave `draft` true until the release is approved; the build refuses `false` without that review. A build does not verify claims or authorize release.
- Keep author-supplied English introductions in `data/reading/intro-NAME.md` and translations in `intro-NAME.de.md` (lowercase filenames, first line `# Name`). An absent text leaves a marked gap. Use prose and ordinary Markdown links only.
- The first addition is pinned to the settings release recorded in `releases/README.md`. Before considering a different base, review its HTML inventory, closure notices, CSS and assets, then update the snapshot and pin together. A stale base is not a reason to bypass a refusal.

## Overlay contract

Ordinary replacements and deletions still follow `DEPLOYER-DESIGN.md`. A separate, addition-only `.overlay.json` uses the same `baseDeploy`, empty `replace` and `delete` objects, and `add` mapping absolute paths to the **new** file SHA-1 values. Only the six named HTML pages, their Markdown siblings, the existing pages’ Markdown siblings and `/llms.txt` are eligible. Each path must be absent from the pinned live inventory and present, byte-matched, in the overlay. The review fingerprint includes the additions, not an extra API field. Subsequent weekly releases must use normal reviewed replacements bound to the then-current inventory. The deploy tool reads the bytes of every reading file, also in later replacements, and accepts only text, links, structured data and local styles. The builder runs the same check. This tool creates neither those approvals nor a full deploy. All normal site, function, privacy and release checks still apply.

## Commands of the original addition-only release

The Market Intelligence Pulse archive is not part of this release. Without `--without-mip` the plan would add all of its files. Run both content checks above on the same directory first, then:

```sh
python3 tools/deploy.py plan --overlay ../reading-overlay --without-mip
python3 tools/deploy.py draft --overlay ../reading-overlay --without-mip --confirm-plan SHA256
python3 tools/deploy.py plan --overlay ../reading-overlay --without-mip --for-publish
python3 tools/deploy.py publish --overlay ../reading-overlay --without-mip --confirm-plan SHA256
```

Each plan must show 30 additions, no replacement, no deletion and no archive file. `draft` and `publish` write to the host and need approval.
