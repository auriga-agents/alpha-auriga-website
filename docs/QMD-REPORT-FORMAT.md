# Formats of a market report

A market report can be a **finished HTML file** or a **QMD file**. Both formats are supported side by side: QMD is there in addition to HTML, and nothing has to be converted. `configuration/publisher.json` says for each scope which formats it takes. One landing page, in either format, can link reports of both formats.

- A finished HTML file and its figures are published byte for byte.
- A QMD file is rendered with the menu and the footer of the website. The style in use is `adapted`: a dark page with the text in a panel, claim cards, and wide tables with a fixed first column, like the finished reports. `style` of the scope in `configuration/publisher.json` names it; the styles themselves are there under `styles`. A finished HTML file keeps its own look.

`cmd/sitepub` publishes reports without a person reading them first. So a report may contain only what this page describes. Everything else stops the whole run, and nothing is published. Synthetic examples of both formats are in `cmd/sitepub/testdata/`; the tests publish them. The lists of allowed elements, attributes and names are in the configuration under `rules`.

## Files

| File in this repository | Address |
|---|---|
| `en/labs/market-intelligence-pulse/index.html` or `index.qmd` | `/labs/market-intelligence-pulse/` (landing page) |
| `…/reports/YYYY/MM/DD/index.html` or `index.qmd` | `/labs/market-intelligence-pulse/reports/YYYY/MM/DD/` |
| `…/reports/YYYY/MM/DD/KEY/index.html` or `index.qmd` | the same with `KEY/`, for example `security-stock-isin-…` |
| `…/assets/figure-N-<sha256>.svg` next to the page | the same directory |
| `.json`, `.jsonl`, `.md` and `.yaml` files below a report | the same path, byte for byte |

- `KEY` has only `a-z`, `0-9`, `.`, `_` and `-`, and starts with a letter or digit.
- A page has one source: `index.html` and `index.qmd` in the same directory are refused.
- There is no other file in this area, no link and no submodule. Each figure belongs to a report that shows it.
- A report and the landing page that names it are in the same commit, on the branch that `branch` of the scope names.
- **A published report never changes.** If its source or a file changes, disappears or is added, the run stops. A correction is a separate manual release with `--page`.

## Finished HTML

This is the HTML that IDAO writes. The rules only make sure that it cannot run or load anything:

- complete tags, no comments, no element or attribute outside the list `rules.report.finished`, no event handlers, forms or frames,
- no script except the two known ones of the old pages, which are allowed by their digest,
- no load except the figures of the page,
- in `<style>` no comment, no backslash, only `@media`, and only the functions `calc clamp min minmax not repeat rgba var`,
- no control characters except line ends and tabs,
- `<link>` only as `rel="canonical"` with the address of the page itself,
- the two markers `idao-assembly-digest` and `idao-claim-ledger-count`, and as many `class="claim-card"` as the count says. The landing page and the two reports from July 2026 are listed as pages without markers.
- A figure is an `<img>` with its file as `src`. `data-asset-digest` stands in the `<img>` or in the `<figure>` around it. The rules for the drawing are below under Figures.
- Links to our own site are relative, also the one to the landing page; they work in a draft, too. Only the canonical address is complete. `fullOwnLinks` in the configuration can allow full addresses for a format.

The landing page follows the section Landing page; there `data-assembly-digest` stands in the `<li>`.

The rest of this page is about QMD, except for Figures (the drawing), Landing page and Limits.

## Encoding

UTF-8, line ends `\n`, no tabs. Control characters and invisible characters (Unicode classes Cc and Cf, for example U+200B, U+00AD, U+FEFF or a joiner in an emoji) are refused: remove them before writing the file.

## Metadata of a QMD report

```yaml
---
title: "Example report: Alpha & Beta"
description: "One sentence for search engines."
date: 2026-12-28
idao-assembly-digest: "sha256:<64 hexadecimal digits>"
idao-claim-ledger-count: 2
source-count: 2
---
```

- One field per line, `name: value`, no other field, no comment, no nesting. `description` is optional, all others are required.
- `title` and `description` are plain text in double quotes, written as a JSON string (`\"`, `\\`). Markdown has no effect there.
- `date` is the date of the directory.
- `idao-claim-ledger-count` is the number of claim cards, without leading zeros. `source-count` is the number of different sources; the program cannot check it.

The program does not pass this block on. It writes its own settings and the two markers:

```html
<meta name="idao-assembly-digest" content="sha256:…">
<meta name="idao-claim-ledger-count" content="2">
```

Above the text, the program writes one line from this block. Do not repeat it in the report:

> [Market Intelligence Pulse](the landing page) · Report date 2026-12-28 · 2 claims · 2 sources

So every report has a way back to the landing page. The wording is `introduction` of the style in the configuration.

The landing page has only `title` and, optionally, `description`, and no such line.

## Text

Allowed: headings, paragraphs, `*emphasis*`, `**strong**`, `` `code` ``, links, lists, quotes, pipe tables, `***` as a line, and code blocks with three backticks and **no** language. A page has at least one `##` heading, because the table of contents is part of its frame. Headings below it are allowed. The table of contents shows `##` and `###`; deeper ones stand only in the text.

Links go to `https://…`, `http://…`, a place on the same page (`#…`, which must exist) or a page of the site by a relative address. Such a page must be live already or be published in the same run. A full address of our own site is refused. `<https://…>` is allowed.

| Not allowed | Write instead |
|---|---|
| `<` before a letter, `/`, `!` or `?` | `\<`; in a data block `\u003c` |
| `{{`, also escaped or as `&#123;` | Nothing. Quarto runs commands in it. In a data block write `\u007b` for both braces. |
| A code block with a language or options, `` `{ `` , `{=` | A code block without a language |
| A numbered list that starts above 999999 | A lower number |
| A colon in a relative address, for example in `../01/#a:b` | `%3A`; a place on the same page (`#a:b`) can have one |
| A line that ends with a separate `---`, or has only `...` | `***`; a table row ends with `\|` |
| `:::` except for claim cards | |
| Pictures except the figures below | |
| Formulas, footnotes, citations, task lists | `$`, `@` and `[^1]` are plain text |
| Attributes in `{…}` except those below | |

**Data block.** The canonical data of a security report is one code block. JSON has `\u007b`, `\u007d`, `\u003c` and `\u003e` as other spellings of `{`, `}`, `<` and `>`. The writer uses them where the characters are not allowed, and the page shows the original characters again: `\u007b\u007bclaim:x}}` becomes `{{claim:x}}`. This applies only to code blocks.

Quotes, dashes and dots stay as written: `"`, `--` and `...` do not become typographic characters. Characters with a meaning in Markdown (`* _ [ ] ` `` ` `` ` # |`) need a backslash where they are meant as text.

## Claims

A reference in the text, and one card for each claim:

```markdown
Alpha gained 4% [analysis-1:clm.alpha](#claim-analysis-1:clm.alpha){.claim-ref}.

::: {#claim-analysis-1:clm.alpha .claim-card}
[analysis-1:clm.alpha](#claim-analysis-1:clm.alpha)

Alpha rose from 100 to 104.

fact · confidence high

- [Example Source — Alpha table](https://example.org/alpha) · ref.alpha · issued 2026-12-28
:::
```

The opening line has exactly this form. The ID after `claim-` starts with a letter or digit and has only letters, digits, `.`, `_`, `:` and `-`. Cards are not nested. The rendered page has `class="claim-card"` exactly once per card.

## Figures

One line for each figure, with an empty line before and after:

```markdown
![Figure 1: Caption](assets/figure-1-<sha256>.svg){fig-alt="Alternative text" data-asset-digest="sha256:<sha256>" width="640" height="360"}
```

- Numbers start at 1 and have no gaps. The digest is the SHA-256 of the file and is the same in the name and in the attribute.
- In the caption, escape Markdown characters with a backslash, also `$`, `<`, `[` and `]`. In `fig-alt`, escape only `"` and `\`. The page then has the texts as IDAO searches for them: `Figure 1: …` with `&amp; &lt; &gt;`, and `alt="…"` also with `&quot;` and `&#39;`. If a text comes out differently, the run stops.
- The figure is an SVG drawing with the elements `svg title desc metadata defs g rect line polyline polygon path circle ellipse text tspan`. It has only the attributes under `rules.report.figure.attributes`, each with the listed form of values: plain numbers, `none` or a color such as `#315fba`, simple transforms, and free text only in `data-…` and `aria-label`. It has no script, style, link, comment or DOCTYPE. The renderer `idao-svg-line-chart/v1` meets this.

## Landing page

The landing page links **every** report that is live or new, also the older ones, by its relative directory. The entry of a report with an assembly digest names it:

```markdown
- [2026-12-28](reports/2026/12/28/){data-assembly-digest="sha256:<64 hexadecimal digits>"} [2 claims]{.report-info} [posted]{.report-badge}
- [2026-07-02](reports/2026/07/02/)
```

Each entry is its own list item and has one link to the report. `[text]{.report-info}` and `[text]{.report-badge}` are optional: details and a badge.

The configuration can leave out single old reports (`omit`). They are not published, a finished landing page loses their entries, and a link on another finished page becomes plain text. A landing page in QMD must not link them.

## Limits

A rendered page has at most 1 MiB (1,048,576 bytes), a figure at most 512 KiB, another file next to a report at most 1 MiB. The frame of the page takes about 30 KiB of that. The limits are in the configuration, but the read-back of IDAO has the same ones.

## Check a file

```sh
go run ./cmd/sitepub plan --config configuration/publisher.json --host HOST_FILE --commit SHA --scope mip
```

This needs a pushed commit and the host file described in `DEPLOYER-DESIGN.md`, and it changes nothing. It names the first problem of the first file that it refuses.
