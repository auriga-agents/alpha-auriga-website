# Offline reading build

## Current pages

`tools.navigation` rebuilds the current pages from the closed release snapshots and the reading sources, and writes the difference to the navigation release. Without a change in the sources this is the portrait release, byte for byte (since the correction of 25 December 2026 only with the old sentence on inner speech). With `--without-portraits` it rebuilds the older navigation overlay, which replaces 38 files on the reading release, including the unpublished settings texts. The builder never uses the full website build. From a clean checkout with the locked npm dependencies cached, Quarto and Pandoc available:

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

The builder reuses the closed pages, updates only the selected home tip and timeline labels from source, and renders only the six isolated reading documents. It regenerates the reading copies and `llms.txt` but omits byte-identical replacements. The home pages supply the shared header, search settings, citation dialog and footer. The prepared files must pass `python3 -I tools/deploy.py plan --overlay ../navigation-overlay` before consideration. Never serve `.overlay.json`.

The last step adds what the portrait release changed:

- **Introductions:** `with_portraits` checks the plain page with all reading rules and then adds the disclosure and the three pictures at fixed places. The lines are in `tools/deploy.py`, so that the planner checks the same bytes; the pictures come from `releases/2026-12-24-portraits/images/` and must have the approved digests; `images/` has the current ones. The Markdown copies and the search entries come from the plain page. The original addition-only release has no pictures.
- **Concept page:** the menu entry “Deutsch” leads to `./de/?aaLang=de`. The page has no language script. In the Quarto source the address is in `en/_quarto.yml`.
- **Slides:** the rule for the cookie notice on narrow screens is in `en/_slide-notice.html`. The Quarto source includes the same file.

For a later release, first add the published release to the snapshots of the builder and set the new base. A changed introduction, and every other file without a content rule, needs a new approval in `REVIEWED_FILES`; see `DEPLOYER-DESIGN.md`.

`build-all.sh` uses the same functions in `tools/site.py`, but takes head, header and footer from the new home page instead of the snapshots.

For each reading page, `READING_SHELL` pins the markup outside the JSON-LD and article. The hash is SHA-256 over the canonical JSON array of the three exact strings split by `reading_article`. `READING_SCRIPTS` pins every script and module dependency by path and inventory digest. Both are in `configuration/page-shells.json`; `tools/pins.py` computes them for a complete build. The builders of the closed releases use `releases/earlier-shells.json`. Before updating a pin, independently review the code, compare it with the home pages and inspect both language trees; never generate approvals from a candidate in the planner. Weekly edits inside the articles and JSON-LD need no shell change. A later release still needs a fresh base, replacement map and review.

## History page and bibliography

`tools.collection` builds the release that follows the portraits: `events.html` ("Was geschehen ist" / "What has happened") and `bibliography.html` in both languages, their Markdown copies, both search indexes, `llms.txt` and four files in `/assets/`. It needs only Python and Pandoc.

```sh
python3 -m tools.collection ../history-overlay
# differs from releases/2026-12-25-history-library in the German words for people
python3 -m unittest tests.test_collection
python3 -m tests.test_foreign ../history-overlay
node tools/collection-browser.cjs SNAPSHOT ../history-overlay SCREENSHOTS
```

The browser suite runs in Chromium; a fourth argument names another installed Playwright browser (`firefox`, `webkit`).

- **The addresses stay.** The language switch and the redirect expect the same file name in both languages, so different German and English names would lead to missing pages. All 25 published events are in the new page, and their old anchors (`events.html#inner-speech`) open the new entry.
- **Another base** before the release: change `COLLECTION_BASE` in `tools/deploy.py` and rebuild. Only `.overlay.json` may change, if the files that the release replaces are the same.
- **Data.** `data/history/`: `history.json` (developments and links), `predictions.json`, `people.json` (rows and revisions), `growth.json`, `figures.json` (numbers and texts of the 148 graphics), `text.json` and `labels.json` (texts of the page), `layout.json` (positions in the network). An entry with `eventRef` takes missing fields from `data/reading/events.json`. `data/library/`: `works.json`, `themes.json`, `hosts.json` (hosts that the page may link; an unknown one stops the build) and titles.
- **Changes.** After new developments, links or short names run `python3 -m tools.history_layout 160000 2 3 5`, which searches positions without collisions. Date, target years and status of a statement also stand in `figures.json`; a test compares them. Every new page needs new pins: recompute them separately, never with the planner.
- **Values without a licence.** TOP500 and Nordhaus state no licence. `growth.json` has only rounded positions for our own drawing, no published numbers, and the page names the source instead of a table. Do not add the numbers without permission.
- **Links.** Only `https`, no UUID in an address (it looks like a visitor ID and is refused), no copies on course pages. Prefer the DOI, the publisher or a repository.
- **Quarto sources.** `bibliography.qmd` holds only the title and a place for the article. `events.qmd` is unchanged, because the older releases are rebuilt from it. The planner refuses a plain render of both pages.

The corrected sentence on inner speech is in `data/reading/events.json`. The rebuild tests of the older releases put the published sentence back first. They also put back the German words for people that were used until 25 December 2026 (`tests/earlier_words.py`) and the passages of the bibliography and its introduction before the corrections of 27 December 2026 (`tests/earlier-library.json`, `introduction` in `tests/earlier_words.py`).

`tools.results build` renders both pages again and adds each one that differs from the published page to the release. Shorter words can make a graphic lower, because its lines break in other places.

## Survey results

`tools.results` counts the answers of 2025, draws the charts and builds the release that follows the first results page. It needs only Python, and Quarto for the tests.

```sh
python3 -m tools.results configuration/survey-2025.json count ANSWERS   # private file outside the repository
python3 -m tools.results configuration/survey-2025.json pages           # en/results.qmd and de/results.qmd
python3 -m tools.results configuration/survey-2025.json build ../rings-overlay
# differs from releases/2026-12-26-floating in the sentence on small groups, the literature texts and the menu entry of the projects page
python3 -m unittest tests.test_results tests.test_literals
node tools/results-browser.cjs configuration/survey-2025.json SNAPSHOT ../rings-overlay SCREENSHOTS
```

- **Settings.** Texts, colours, sizes, groups, limits and paths are in `configuration/survey-2025.json`, checked against its JSON Schema. A missing or unknown key is refused by name, and the code has no default values. `assets/rings.css` names its settings as `${name}`. `tests/test_literals.py` finds such values in the code, the style and the script.
- **Small groups.** The sentence under the line with the year is `smallGroups`; its number is `smallestGroup`, the same setting that `check` uses.
- **Role and kind.** `role` (Teilnehmer / participants) names those who took part, `kind` (Menschen / people) what the rings count. They are two settings, so that another kind needs no change of the code.
- **Only counts are public.** `count` writes nothing but `data/survey-2025.json`. Never commit the answers, never print them, and keep free texts, IDs and dates out of every file.
- **The rule for each table** (`check`): at least three people in every group and behind every answer of the charts by group, more than one kind of answer in every group, and charts that add up to the total. The overall chart shows all five answers, also one that a single person gave. The charts by group join the two forms of yes, because there this person could be recognized; `check` refuses the five answers by group. The charts have only the answer in common, so the rule also goes through every combination of their groups: each must leave at least two possible answers.
- **The rule for the count** (`certain`): no answer may be certain for a reader who has all charts and knows who took part and the shown characteristics of everyone, not even if this reader took part too. `count` stops otherwise. Run it again before you add a chart, split a group or split an answer: one more chart can be harmless alone and tell an answer together with the others.
- **Charts.** Static SVG rings with the counts in the parts and the number of people in the middle. The colours of the answers are those of the original charts. The text alternative, the text copy and the search entries have the same counts.
- **Highlight.** `assets/rings.js` makes buttons of the legend. A click or a tap on an answer, in the legend or in a ring, highlights it in all rings and shows its counts by group; a second one removes the highlight. The keyboard uses the legend. The script shows only counts that the rings have too, so it needs no new check. Without it the page has the same content. The browser test measures the contrast of every number with forced colours, in a light and a dark scheme.
- **Background and legend.** The rings have no backdrop except the system canvas in forced colors. The buttons use two equal columns, equal rows and a centered last button. Long labels can wrap on narrow screens. The browser check compares sizes in both languages and samples text contrast at different scroll positions.
- **Large ring on the left.** The style asks for the width of the text column, not of the window, because the column is narrower on a tablet than on a large phone.
- **The release with bars** (`2026-12-25-results`) can no longer be rebuilt, because the code draws rings now. Its files stay in `releases/`.

The rebuild tests of the older releases put the earlier section of `development.qmd` back first.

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

- Weekly updates change `data/reading/events.json` and, since the history release, `data/history/history.json` with a graphic in `figures.json`. Keep the permanent `id` even when correcting a date or title. Enter ISO dates, a primary HTTPS source, kind (`research`, `product`, `policy`, `survey`) and `title`, `summary` and `limits` in both languages. `checkedOn` is the day the source was opened, not the build date. `reviewedOn` at the top is the day a second reviewer finished checking all entries at their sources, in both languages. Leave `draft` true until the release is approved; the build refuses `false` without that review. A build does not verify claims or authorize release.
- Keep author-supplied English introductions in `data/reading/intro-NAME.md` and translations in `intro-NAME.de.md` (lowercase filenames, first line `# Name`). An absent text leaves a marked gap. Use prose and ordinary Markdown links only.
- The first addition is pinned to the settings release recorded in `releases/README.md`. Before considering a different base, review its HTML inventory, closure notices, CSS and assets, then update the snapshot and pin together. A stale base is not a reason to bypass a refusal.

## Overlay contract

Ordinary replacements and deletions still follow `DEPLOYER-DESIGN.md`. A separate, addition-only `.overlay.json` uses the same `baseDeploy`, empty `replace` and `delete` objects, and `add` mapping absolute paths to the **new** file SHA-1 values. Only the six named HTML pages, their Markdown siblings, the existing pages’ Markdown siblings and `/llms.txt` are eligible. Each path must be absent from the pinned live inventory and present, byte-matched, in the overlay. The review fingerprint includes the additions, not an extra API field. Subsequent weekly releases must use normal reviewed replacements bound to the then-current inventory. The deploy tool reads the bytes of every reading file, also in later replacements, and accepts only text, links, structured data and local styles. The builder runs the same check. This tool creates neither those approvals nor a full deploy. All normal site, function, privacy and release checks still apply.

## Commands of the original addition-only release

The plan leaves the market reports as they are. Run both content checks above on the same directory first, then:

```sh
python3 tools/deploy.py plan --host HOST_FILE --overlay ../reading-overlay
python3 tools/deploy.py draft --host HOST_FILE --overlay ../reading-overlay --confirm-plan SHA256
python3 tools/deploy.py plan --host HOST_FILE --overlay ../reading-overlay --for-publish
python3 tools/deploy.py publish --host HOST_FILE --overlay ../reading-overlay --confirm-plan SHA256
```

Each plan must show 30 additions, no replacement, no deletion and no archive file. `draft` and `publish` write to the host and need approval.
