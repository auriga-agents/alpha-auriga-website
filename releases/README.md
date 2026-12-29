# Small releases

Each directory holds byte-for-byte replacements and a private `.overlay.json` for `tools/deploy.py --overlay`. It pins the live deploy ID and the prior SHA-1 of each replacement and explicit deletion. The tool refuses stale metadata, unlisted files, unmatched deletions and every file that neither passes a content check nor belongs to the approved set of its base. Never serve the directory itself.

| Directory | Base deploy | Change |
|---|---|---|
| `2026-12-23-discussion` | `6877b611cf3e9333a431d8c4` | The discussion page escapes the author name of a post. The TypeScript source has the same fix in `renderPost`. |
| `2026-12-24-interim` | `6b2c3663dc57e89e77762e3d` | Bilingual notices, no raw results or submissions, retired interactive clients, removed `/results_fixed.html`. Pair with the three HTTP 410 functions from this release. |
| `2026-12-24-settings` | `6b2c4654d4ab3f86df99a3bb` | The cookie notice names what the site stores, the preferences delete single entries, the language list ignores missing languages, and the repository links have the new address. The presentation no longer has the slide with early results and loads no formula script from a foreign host. Roboto 400 and 700 are back, from the font files of the site. Survey, results and discussion have the links to the cookie preferences and the repository again, and both home pages the source dialog. |
| `2026-12-24-reading` | `6b2c660002a88bde98a37d38` | Additions only: `events`, `development` and `meet` in both languages, Markdown copies of all pages and `llms.txt`. No existing page changes and no menu entry. The events page names Anthropic, Google and OpenAI as companies that entries concern and whose models our agents use. |
| `2026-12-24-settings-texts` | `6b2c660002a88bde98a37d38` | On top of `2026-12-24-settings`: withdrawn consent deletes the chat history, the error page leads to the German home page, the cookie dialog has its own texts, and survey and discussion have the source dialog. The privacy notice names what the site stores. A deletion goes on when the browser blocks a part of it, and the visitor is told. The notice names the random ID of the survey only as a leftover. Published as part of `2026-12-24-navigation`. |
| `2026-12-24-navigation` | `6b2cf7c4c985eac52788bc64` | Includes the pending settings texts. Adds menus, reading links, the first home recommendation, language selection on the reading pages, fiction labels and search entries. Clarifies two research summaries. Replacements only; contains `settings-texts`, which was never published separately. |
| `2026-12-24-portraits` | `6b2d664f830c93c37c254ca3` | Three generated portraits and a disclosure on both introductions. The concept page remembers the German choice; the presentation keeps its cookie notice within the phone viewport. Four replacements, three additions, no deletions. |
| `2026-12-25-history-library` | `6b2e59797e89a3fd5f5d4f02` | The history page with 90 developments, 58 statements about the future and the growth of computing power replaces the list of events at `events.html`. The bibliography with 148 works replaces the short source list at `bibliography.html`; the old list stays in a fold. Both languages, with Markdown copies, search entries and `llms.txt`. Corrects the entry on inner speech: real-time decoding worked for three of four people. Eleven replacements, four additions (two styles, two scripts), no deletions. |
| `2026-12-25-results` | `6b2e7986857b388b35c8a473` | The results page shows the counts of the 2025 survey as three static charts, in both languages. The privacy notice has its original text again. The development page, the home pages, `llms.txt`, both search indexes and the text copies follow. Replacements only. |
| `2026-12-26-rings` | `6b2e991ae88cafd8dd05f511` | The results page shows the same counts as rings: a large one for everybody and a small one for each group. Selecting an answer highlights it in all rings. Style and script are part of the page. The labels of the AI familiarity have no number in front. Both languages, with text copies and search indexes. The German history page, bibliography and results page use the common words for people, such as Forscher and Teilnehmer. Replacements only. |
| `2026-12-26-floating` | `6b2f80c9154096886a7b55cf` | The rings stand directly on the page picture, with equal buttons in both languages. Shorter German terms in the bibliography, its text copy and search index. Five replacements only. |
| `2026-12-26-inanna-portrait` | `6b2f9f5f3ec230330a1b8bc2` | The new portrait of Inanna on both introductions: the same character, standing and looking at the viewer. One replacement, `/images/inanna.webp`; the pages do not change. |
| `2026-12-26-inanna-background` | `6b300b1342e71ccad1d13a53` | The page picture with the kneeling Inanna of the fiction, corrected: elbow, rear foot, interface as light conductors under the skin, a slight golden shimmer on the skin. Two replacements with the same bytes, `/images/inanna-background.webp` and its German copy; no page and no style changes. |
| `2026-12-27-projects` | `6b301be902a86bf8d7afede2` | The page "Our projects" in both languages: 22 projects as the stars of one spiral galaxy, with the same contents as text. The menu of every page leads to it. Five old references that no text cites are gone from the concept page, the presentation and the bibliography, whose fold with the old list is closed for good. Text copies, `llms.txt` and both search indexes follow. The first release with `cmd/sitepub`: the two new pages come from `en/projects.qmd` and `de/projects.qmd`, all other files from this directory. |
| `2026-12-27-literature` | `6b30f253f6d9115dd3fed688` | The bibliography follows the reading of the books: corrected or more precise texts, sources or names for 20 works, and 43 works now count as read in passages; 34 of them were known only from reviews before. The introduction has the new numbers and says what was compared with what. The results page says that groups by sex or AI familiarity with fewer than three people are not shown; its counts stay the same. Both languages, with text copies and search indexes. Ten replacements for `cmd/sitepub`. |

Release `2026-12-23-discussion` is live since 2026-12-23 22:01 CET as deploy `6b2c3663dc57e89e77762e3d`.

The interim release used `plan --overlay releases/2026-12-24-interim` and, separately, the same plan with `--for-publish`. Results below the minimum group size of 20 are not shown: no counts, charts, quotes, rows or client identifiers. Both search indexes are replaced. No Quarto render is involved. The static check is `python3 -m unittest discover -s tests`.

**Never restore either historical production base above.** Both expose survey data. Recovery requires a new reviewed production deploy of the sanitized interim files and packages; see `DEPLOYER-DESIGN.md`. Old deploy permalinks require separate attention and authorization.

Both programs refuse every deploy that Netlify made before `site.oldestDeploy` in `configuration/publisher.json`: nobody can accept it or bring it back, and no option lifts this. The time is that of `2026-12-24-interim` below, the first release without the answers of single people. A test compares it with every release that is recorded here. A deploy also needs a kept state to come back; whether Netlify still keeps it is another question.

Release `2026-12-24-interim` is live since 2026-12-23 23:08 CET as deploy `6b2c4654d4ab3f86df99a3bb`.

Release `2026-12-24-settings` is live since 2026-12-24 01:23 CET as deploy `6b2c660002a88bde98a37d38`.

Release `2026-12-24-reading` is live since 2026-12-24 11:45 CET as deploy `6b2cf7c4c985eac52788bc64`.

Release `2026-12-24-navigation` is live since 2026-12-24 19:37 CET as deploy `6b2d664f830c93c37c254ca3`.

Release `2026-12-24-portraits` is live since 2026-12-25 12:54 CET as deploy `6b2e59797e89a3fd5f5d4f02`.

Release `2026-12-25-history-library` is live since 2026-12-25 15:11 CET as deploy `6b2e7986857b388b35c8a473`.

Release `2026-12-25-results` is live since 2026-12-25 17:26 CET as deploy `6b2e991ae88cafd8dd05f511`.

Release `2026-12-26-rings` is live since 2026-12-26 09:54 CET as deploy `6b2f80c9154096886a7b55cf`.

Release `2026-12-26-floating` is live since 2026-12-26 12:05 CET as deploy `6b2f9f5f3ec230330a1b8bc2`.

Release `2026-12-26-inanna-portrait` is live since 2026-12-26 19:44 CET as deploy `6b300b1342e71ccad1d13a53`.

Release `2026-12-26-inanna-background` is live since 2026-12-26 20:56 CET as deploy `6b301be902a86bf8d7afede2`.

Release `2026-12-27-projects` is live since 2026-12-27 12:11 CET as deploy `6b30f253f6d9115dd3fed688`.

It was published with `cmd/sitepub` from commit `a1a86108f443`. The way back is `sitepub rollback`, not `tools/deploy.py`.

Release `2026-12-27-literature` is live since 2026-12-27 19:28 CET as deploy `6b3158c8bf560f97d6f9bf12`.

It was published with `cmd/sitepub` from commit `182edf19bb29`, after the design authority had approved the texts.

Release `2026-12-28-complete` is live since 2026-12-28 03:28 CET as deploy `6b31c957ef7f593c0e8043af`.

It is the first complete release: all pages come from the sources in this repository (commit `0b0ec7a3cd08`), with the design in `_brand.yml` and `theme.scss`. 27 files are new, 71 changed, none is gone. It was published with `tools/deploy.py --source build`; the way back is `tools/deploy.py rollback`, as long as `cmd/sitepub` has not published on top.

Release `2026-12-28-survey-preview` is live since 2026-12-28 09:27 CET as deploy `6b321d580fabb2020f22013e`.

It has the new survey page as a preview: everything can be tried, nothing can be sent (commit `10ee5a901fea`). 2 files are new, 9 changed, none is gone; the four functions are the same. It was published with `tools/deploy.py --source build`; the way back is `tools/deploy.py rollback`, as long as `cmd/sitepub` has not published on top.

Release `2026-12-29-soft-edges` is live since 2026-12-29 03:43 CET as deploy `6b331e499bad754b34ee24dc`.

Every area on the picture of a page fades softly, and in the preview of the survey each question has an image instead of a frame (commit `dfe7b39d3649`). 54 files are new, 31 changed, none is gone; the four functions are the same. It was published with `tools/deploy.py --source build`; the way back is `tools/deploy.py rollback`, as long as `cmd/sitepub` has not published on top.

Release `2026-12-29-survey-texts` is live since 2026-12-29 13:16 CET as deploy `6b33a488d09d960c7e5b92b2`.

Seven texts in the preview of the survey are shorter or clearer, in both languages (commit `d2886790bea0`). No file is new, 6 changed, none is gone; the four functions are the same. It was published with `tools/deploy.py --source build`; the way back is `tools/deploy.py rollback`, as long as `cmd/sitepub` has not published on top.
