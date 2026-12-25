# Alpha Auriga

The bilingual website explores artificial superintelligence and machine consciousness. Quarto renders English (`en/`) at `/` and German (`de/`) at `/de/`. Edit browser modules in `ts/`, not generated `js/`. `ts-types/` declares CDN imports; `data/`, `images/`, and `styles.css` are shared. `assets/` has the styles and scripts of the history page and the bibliography, which `python3 -m tools.collection` builds from `data/history/` and `data/library/` (see `tools/READING.md`). Python helpers in `py/` prepare survey results. `netlify/functions/` contains four Go handlers and their shared code.

## Build and test

With Git, Node.js 22+ and npm, Quarto, Python 3 and Go (see `go.mod`), run from the checkout root:

```sh
bash build-all.sh --preview
npm test
go test ./netlify/functions/...
python3 -m unittest discover -s tests
python3 -m http.server --bind 127.0.0.1 --directory _site
```

Preview starts with `npm ci`, compiles TypeScript, and renders both languages **without** the results notebooks. The results links will not work. The static server does not run functions: stub `/.netlify/functions/*` locally when testing chat, discussion, and survey submissions. Check both locales in a browser; third-party browser libraries load from CDNs.

For an authorized full render use `bash build-all.sh` (or `build-all.ps1` on Windows with PowerShell 7). It needs the `python-alpha-auriga` Jupyter kernel with `python-environment.yml` dependencies and `FIREBASE_SERVICE_ACCOUNT_JSON` supplied securely for Firestore reads. Never commit credentials. Run `bash tools/make-site-dump.sh` and review the chat context before packaging functions.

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

`python3 -I tools/deploy.py plan` reads the published inventory and combines it with the MIP `pages` archive. It makes no remote changes. Use `--source build` to check a complete website replacement. Never publish `_site` alone or deploy a preview. See [the one-site release procedure](DEPLOYER-DESIGN.md) for prerequisites, draft approval, read-back and rollback.
