# Offline reading build

Use Python 3.10+, Quarto (tested with 1.11.10) and Pandoc (3.15). From a clean checkout, give the build a new directory outside the site:

```sh
python3 tools/reading.py ../reading-overlay
python3 -m unittest discover -s tests
python3 -m tests.test_foreign ../reading-overlay
```

Optional: with Playwright available to Node and Chromium installed, run `node tools/reading-browser.cjs ../reading-overlay ../screenshots`. It intercepts all requests, supplies only local fixtures, tests both languages with and without JavaScript and captures German screenshots. The overlay is **not** a server root. Never serve its private `.overlay.json`.

The builder stages only `events`, `development` and `meet` from each language in an isolated Quarto project. It renders without execution and keeps only the articles, using the same Bootstrap and site styles as the published home pages. Do **not** run the full site build to prepare this release. The other reading copies come from the article regions of the reviewed settings release, not older source documents with working forms or results code. They exclude the UI, source dialogs and citation tools. The build leaves existing HTML and search indexes untouched. `llms.txt` lists all Markdown siblings. Never use this builder to convert another publisher's pages.

## Editorial changes

- Weekly updates change only `data/reading/events.json`. Keep the permanent `id` even when correcting a date or title. Enter ISO dates, a primary HTTPS source, kind (`research`, `product`, `policy`, `survey`) and `title`, `summary` and `limits` in both languages. `checkedOn` is the actual source review date, not the build date. Leave `draft` true until reviewed. A build does not verify claims or authorize release.
- Keep author-supplied English introductions in `data/reading/intro-NAME.md` and translations in `intro-NAME.de.md` (lowercase filenames, first line `# Name`). An absent text leaves a marked gap. Use prose and ordinary Markdown links only.
- The first addition is pinned to the settings release recorded in `releases/README.md`. Before considering a different base, review its HTML inventory, closure notices, CSS and assets, then update the snapshot and pin together. A stale base is not a reason to bypass a refusal.

## Overlay contract

Ordinary replacements and deletions still follow `DEPLOYER-DESIGN.md`. A separate, addition-only `.overlay.json` uses the same `baseDeploy`, empty `replace` and `delete` objects, and `add` mapping absolute paths to the **new** file SHA-1 values. Only the six named HTML pages, their Markdown siblings, the existing pages’ Markdown siblings and `/llms.txt` are eligible. Each path must be absent from the pinned live inventory and present, byte-matched, in the overlay. The review fingerprint includes the additions, not an extra API field. Subsequent weekly releases must use normal reviewed replacements bound to the then-current inventory. This tool creates neither those approvals nor a full deploy. All normal site, function, privacy and release checks still apply.
