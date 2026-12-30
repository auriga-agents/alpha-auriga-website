# Alpha Auriga

The bilingual website explores artificial superintelligence and machine consciousness. Quarto renders English (`en/`) at `/` and German (`de/`) at `/de/`. Edit browser modules in `ts/`, not generated `js/`. `ts-types/` declares CDN imports; `data/`, `images/` and the design files are shared. `assets/` has the styles and scripts of the history page and the bibliography, which `python3 -m tools.collection` builds from `data/history/` and `data/library/` (see `tools/READING.md`). `tools/results.py` draws the survey results from `data/survey-2025.json` with the settings in `configuration/survey-2025.json` and writes the style and script in `assets/rings.*` into the page (see `tools/READING.md`). `tools/projects_page.py` builds the bilingual projects page (`en/projects.qmd` and `de/projects.qmd`) from `data/projects/projects.json` with the layout and labels in `configuration/projects.json` and the style and script in `assets/projects.*`. Run `python3 -m tools.projects_page configuration/projects.json pages` to regenerate both pages (`markdown OUT` writes standalone Markdown copies). `tools/survey_page.py` makes the survey page from `configuration/survey-2027.json` and `data/survey-2027/`: run `python3 -m tools.survey_page configuration/survey-2027.json pages`. To change a project text or status, edit `data/projects/projects.json` (or `configuration/projects.json` for shared labels), run that command, and rebuild the site. `netlify/functions/` contains four Go handlers and their shared code. `cmd/sitepub` publishes single pages and the market reports below `en/labs/`, with its settings in `configuration/`. A page can be a QMD file or a finished HTML file with its assets; both ways stay. [The report formats](docs/QMD-REPORT-FORMAT.md) say what a report may contain. [The publisher on a schedule](docs/PUBLISHER-JOB.md) describes `tools/publisher_job.py`, which starts it each minute and tells a person if somebody has to look. A website build leaves `labs/` out.

**German words for people.** The German texts use the common word, not a noun made from a present participle: Forscher, not Forschende. Counted people, and people in contrast to machines, are Menschen. Teilnehmer names a role and says nothing about the kind. Person stays only as a term of law or philosophy. `configuration/german-words.json` lists the words and the passages that stay; `tests/test_german_words.py` checks the sources and the published pages. Quotations, titles of works, the privacy notice and legal terms stay as they are.

## Design

| File | Contents |
|---|---|
| `_brand.yml` | All colours by name, and the font files of Roboto. `theme.scss` uses a colour as `$brand-NAME`. |
| `theme.scss` | The style of the website on top of the Cyborg theme. Quarto compiles both into one Bootstrap style. |
| `quarto-look.scss` | Places that Quarto 1.11 changed and that keep their earlier look, also in the survey concept. The ring that shows the keyboard its place is that of Quarto 1.11, and every page starts with a link that skips the menu. |
| `tools/site.py`, `configuration/site.json` | The step after the render: what a page has beyond its Quarto source. |

The website is dark only, with one style and no switch. That is why both `_quarto.yml` say `brand: { light: _brand.yml }`: "light" is only Quarto's name for the first style. The names `primary`, `link`, `foreground` and `background` in `_brand.yml` would recolour the menu and the dialogs. The survey concept and the presentation have their own themes and say `brand: false`.

While the survey and the discussion are closed, `survey.qmd` and `discussion.qmd` hold the notice; the forms are kept in `_survey-open.qmd` and `_discussion-open.qmd`. `chat.state` in `configuration/publisher.json` is the switch for the chat. To open a part again, bring its form back into the page and take its names out of `pages.closed` and `closed` in `configuration/site.json`. `closed` names the parts that must not come back by accident: their IDs, their scripts and the address of the functions. The build stops if a finished page or script has one of them.

`searchOrder` and `withoutSearch` in `configuration/site.json` name every page of each language. A new page needs its entry there; the build stops at a page that is missing or not named, before it writes anything.

**Soft edges.** No area on the picture of the page has a hard edge. The section "SOFT EDGES" in `theme.scss` has the one rule for this and the lists of the areas. A new area gets a place in a list and names its colour in `--soft-color`; it has no `background`, `border` or `box-shadow` of its own. `tests/test_soft_edges.py` checks this. Buttons, inputs and choices keep their border.

**Images of the survey.** `page.pictures` in `configuration/survey-2027.json` names the file and the motif for each question. An image shows the topic and never an answer. All images load with the page: the time of a late request would tell the host how far somebody has come, or something about an answer.

## Build and test

With Git, Node.js 22+ and npm, Quarto, Python 3 and Go (see `go.mod`), run from the checkout root:

```sh
bash build-all.sh
npm test
go test ./netlify/functions/... ./cmd/...
python3 -m unittest discover -s tests
python3 -m http.server --bind 127.0.0.1 --directory _site
```

The build starts with `npm ci`, compiles TypeScript, renders both languages and completes the pages with `tools/site.py`. It needs Pandoc too. The result has the texts, text copies and search entries of the last releases; `tests/test_site.py` compares them if `_site` is there. In a pipeline (environment variable `CI`) a missing build is an error. No page runs code or reads a database. On Windows use `build-all.ps1` with PowerShell 7. The static server does not run functions: stub `/.netlify/functions/*` locally when testing chat, discussion, and survey submissions. Check both locales in a browser; third-party browser libraries load from CDNs.

`functions/` has the functions in TypeScript, with packages of its own that are only for building. `configuration/functions.json` says what they answer. `tests/test_functions.py` packs and calls them. To pack a commit:

```sh
npm ci --ignore-scripts --prefix functions   # once for each lock file: fills the cache of npm
python3 -m tools.pack_functions configuration/functions.json --host HOST_FILE --commit SHA --output DIRECTORY
```

The packer needs macOS, because it works in the sandbox of `cmd/sitepub`. A new version of a package in `functions/` gives every function a new digest, so it is a release of the functions. Before it, the new digest has to stand first in `approved` in `configuration/publisher.json`, and the package has to lie in the approved directory of the host file.

Never commit credentials. Run `bash tools/make-site-dump.sh` and review the chat context before packaging functions.

## Central functions

Ingo Giebel decides every change to a central function of the site **before** it is built, also when it is part of a small or a security release (2026-12-24). Central functions are the language selection, the chat and its stored history, the cookie notice and its settings, the links to the source repository, the survey, the results, the discussion and the navigation. Name each visible change separately in the request for approval.

- The first visit opens the language of the browser if the site has it; later visits open the language chosen last.
- The chat history stays in the browser across pages, after consent to functional storage. The chat tells visitors about it and has a button that deletes it.
- The cookie notice stays. It names each stored item, and visitors can delete each item separately.
- The pages link to the source repository.
- Altair is not used for new charts. No public file contains single survey answers or browser IDs.
- The pages load nothing from foreign hosts. The site itself serves formula renderers, fonts and libraries. Ordinary links are fine. `tests/test_foreign.py` checks this and lists the source files that do not follow the rule yet; only remove entries from that list. After a build, `python3 -m tests.test_foreign _site` also shows what themes and libraries add.

### Stored settings and languages

`STORED_ENTRIES` in `ts/cookie-consent.ts` is the only list of what the site stores in the browser. The cookie notice and the cookie preferences are built from it. Add a new setting there with its storage keys, its consent level and its name in each language; a test fails if a module stores a key that is not on the list. Name an entry truthfully, also when a library creates it. Entries of an optional level are deleted when the visitor withdraws the consent. The mark `leftover` is for an entry that no page creates any more: remove it for the survey ID before the survey or the discussion opens again.

`LANGUAGES` in `ts/auto-lang-redirect.ts` lists the languages of the site. For a new language, first build its pages at `/<code>/` with `data/i18n.<code>.json`, then add the code to the list, a menu entry in each `_quarto.yml`, and the texts in `ts/cookie-consent.ts`. Until then a visitor with that browser language sees English. The error page `404.html` has the mark `aa-error-page`: from there the language menu leads to the home page.

## Deploy

Two programs publish to the same site. They share one lock and one journal, and neither changes anything without a confirmed plan.

- `cmd/sitepub` publishes named pages (`--page en/about.qmd`, or a finished file such as `--page releases/NAME/events.html`) and new market reports (`--scope mip`). Every other file stays byte for byte.
- `python3 -I tools/deploy.py plan --host HOST_FILE --overlay DIR` is for reviewed overlays, `--source build --expect DEPLOY` for a complete website replacement of the deploy that it was reviewed for. It keeps the market reports that are live. It will be retired after two real releases with `sitepub`.

Every release sends the live functions again. A new or changed function goes live only with `sitepub plan --functions`, and only with its digest in `configuration/publisher.json`. After an alarm, start with the table **At the keyboard** in [the release procedure](DEPLOYER-DESIGN.md).

Never publish `_site` alone or deploy a preview. New code has no settings in the source: addresses, IDs, paths, names, times and limits stand in `configuration/publisher.json`, and tests find them in the sources of both programs.

See [the one-site release procedure](DEPLOYER-DESIGN.md) for configuration, prerequisites, draft approval, read-back and rollback.
