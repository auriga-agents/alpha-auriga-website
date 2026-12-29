# One site, one deploy

The only target is Netlify `alpha-auriga` (`alpha-auriga.com`). The market reports are at `/labs/market-intelligence-pulse/` of the same site. No rewrite, redirect, second site, or independent static-only publish. A deploy is a **replacement**, not a patch: its manifest names every file of the site. Netlify decides which bytes it needs after seeing the complete manifest.

| Program | For | Source |
|---|---|---|
| `cmd/sitepub` | named pages and new market reports, each as QMD or as finished HTML | a pushed commit |
| `tools/deploy.py` | reviewed overlays, complete website builds | `releases/`, `_site` |

Both take the same lock and write to the same journal in the state directory that the host file names. The journal says which tool made a deploy, and each tool takes back only its own releases. The deploy that then comes back can be one of the other tool, if the own release replaced it. `tools/deploy.py rollback` refuses if the journal is missing or empty, if it does not name the program that made the live release, or if it does not say what that release replaced. Both keep the last good states of the site in the state directory, see **Kept states**, and both send the live functions again with every release, see **Functions**. `tools/deploy.py` will be retired after two real releases with `sitepub`.

## At the keyboard: what to do after a message

**One way out always works,** whatever ended in the middle, got no answer, or was damaged:

1. Look at the site. If it is wrong, put a deploy with a kept state live, with `rollback` or in the interface of Netlify.
2. Say `sitepub resolve --live DEPLOY`. If the message names `tools/deploy.py`, say it with that program.
3. If it answers that the deploy is not the one that was released, and the site is good as it is: the same with `--as-served`.
4. If it names a function that is not approved any more, or one that is missing before its time, and the site is good all the same: add `--back-despite FUNCTION`, once for each function that it names.
5. If it names a damaged line of the journal, or a clock that is before the last line: add the option that the message names, `--mend-journal` or `--clock-is-right`.
6. If it says that the journal is too large: add `--new-journal`. A message can name one option after the other; keep those from before.

It refuses only two deploys for good: one from before `site.oldestDeploy`, and one with a function that no kept state and no entry of the configuration knows. Then another deploy has to be live. No entry of the other program and no damaged file stops it.

Look at the site first, always. No command here repeats a release by itself. "TOOL" is the program that the message names; its `rollback` never takes back a release of the other one.

| Message | What it means | Command |
|---|---|---|
| `ALARM: the release failed its check (…); DEPLOY is live again` | the release went back by itself | none for the site. Look into the cause, then remove `STOP` |
| `ALARM: the release failed its check (…) and was not rolled back` | the new release is live, and something is wrong with it | wrong: `sitepub rollback`. Good after all: `sitepub resolve --live DEPLOY` |
| `… is live again, but it is not as it was kept` | a rollback worked, and Netlify did not bring everything back: a file, a setting or a schedule is other, or a function answers something else | the site is good as it is: `resolve --live DEPLOY --as-served`. Otherwise put another deploy with a kept state live |
| `… is live again, but it could not be compared` | the same rollback, and an answer was missing | start the same `rollback` again: it only looks |
| `ALARM: no clear result of the release` | an answer was lost; the request can still have an effect for `unclearWait` | wait, then any run that may publish reads the result. Or `sitepub rollback`, if the release is live and wrong |
| `ALARM: rollback without a clear result` | the same for a rollback | wait, then the same `rollback` again |
| `the site is in doubt since a … of TOOL` | an earlier run ended without a good result | its release is live and wrong: `rollback` of TOOL. The site is good: `resolve --live DEPLOY` of TOOL |
| `the last … of TOOL has no result yet` | a run ended in the middle | as the line before. For `sitepub`, the next run that may publish reads it by itself |
| `tools/deploy.py` ends with `Refused:` after `Deploy created:` | something was sent; `STOP` is set and the entry is open | wrong: `tools/deploy.py rollback --expect LIVE --to BEFORE --despite-stop`. Good: `tools/deploy.py resolve --live LIVE` |
| `no kept state of deploy DEPLOY; … use adopt` | neither program knows this deploy: somebody made it at Netlify, or the program is new here | find out who made it. Good: `sitepub adopt --live DEPLOY`. Not good: decide at Netlify first |
| `no kept state …; use resolve`, `the kept state … is damaged` | files of the state directory are lost or changed | find out why. Then `sitepub resolve --live DEPLOY` |
| `unexpected function`, `its package is not approved`, `its settings are not the approved ones`, `is not the one that was sent last`, `a function is missing`, `other files than its kept state` | the live site is not what we released, or the configuration has lost an entry that is live | compare with the configuration first. If nobody of us changed it, treat it as a break-in: `rollback`, and look at the account |
| `no way back to DEPLOY: …` | the release would have no way back, or this `rollback` would break a rule | read the reason. Correct the release. `--back-despite FUNCTION` only if you accept that this function stops, or comes back unapproved or although it was taken away |
| `is from before … and can have the answers of single people` | the deploy is older than the first one without these answers | nobody can lift this. Put another deploy live, at once if this one is live |
| `may not disappear before`, `may not change before`, `may not end before` | a function is protected until a time, for example the hourly deletion of survey entries | no release lifts this. Correct the configuration. If the live deploy is without it already: `resolve --live DEPLOY --back-despite FUNCTION`, then bring it back with `sitepub publish --functions --back-despite FUNCTION` |
| `Function … runs and stands in removed` | it came back with a rollback, or its removal is prepared | `sitepub plan --functions` takes it away |
| `The journal ended in the middle of a line` | the disk was full, or the computer lost its power, while a line was written. What the line was about never began | nothing: the half line is gone |
| `Before the next release: no approved package …` | the live deploy is accepted, but its package is on this computer no more | put the package back into the approved directory |
| `line … of the journal is damaged` | a bad disk or a person has changed the journal; the programs cannot make such a line | find out why. Then `resolve --live DEPLOY --mend-journal`, and look at the site first: the lost line could have been the result of a release |
| `The journal has … of … bytes; before it is full, …` | the journal has reached the share `limits.journalShare` of `limits.journal`. Everything still works | when it suits: `resolve --live DEPLOY --new-journal` |
| `the journal has … bytes, and … are possible` | the journal is full; no command goes on, so that no release stops in the middle | the same command |
| `the lines that still count have … bytes` | also a new journal would be too large | raise `limits.journal` in the configuration |
| `The content of release DEPLOY is not known` | the line with the result of this release is lost, and a later release was built on it. Nobody knows whether it was as planned | none. What is live comes from the kept state of the live deploy |
| `… has more than one name` | a file of the state directory has a second name (a hard link): a change of the one would also change the other | find out who made it. Then `cp -p FILE FILE.copy && mv FILE.copy FILE` in the state directory |
| `the clock is before the last line of the journal` | the clock of this computer is wrong, or was wrong when a line was written | correct the clock. If it is right now: `resolve --live DEPLOY --clock-is-right` |
| `the clock of this computer differs by … from the one of Netlify` | the clock is wrong now | correct the clock, then the same command again |
| `Busy` | another release is running | wait |
| `Refused:` and nothing else (exit code 1) | nothing was sent | correct the cause and make a new plan |

`STOP` stays until a person removes it. While it exists, `sitepub watch` does nothing, and `tools/deploy.py` changes nothing without `--despite-stop`.

## Kept states

Netlify does not know everything that a release means: not until when a function must stay, and not how it must answer. So after each good release the program that made it writes what it knows into the state directory:

```
good/DEPLOY.DIGEST.json       a good release: files, functions with all settings, the deploy before, time, tool
good/FINGERPRINT.pending      the same before the release, as long as it has no result
packages/DIGEST.zip           each function package once
```

`DIGEST` in the name of a state is the SHA-256 of its content. So a deploy that a person accepts again with other settings or files gets a second state, and the first one stays. The last one says what the deploy is; an earlier one counts only for each `keepUntil` in it that is still to come, and it stays as long as it has one.

The names stand in the configuration (`state`). **Order of a release:** packages, pending state, `started`, request, `created`, uploads, live, comparison and read-back and the answers of the functions, state, `live`, tidying up. Each file is written under a temporary name and gets its right name when it is complete. So an end of the program at any moment leaves a state that the next run can read. The journal has the digest of each state (`good`), of its files and packages (`manifest`) and of the settings of its functions (`settings`).

- **The state directory belongs to the programs alone.** It is a directory with the rights 0700, and `journal.jsonl`, `site.lock` and `STOP` are regular files with 0600: no links, no second name (hard link), not larger than `limits.file`, and the journal not larger than `limits.journal`. Anything else is refused, and a `STOP` that others could write stops all the same, without its text.
- **What this does not protect against:** every program of the same account of this computer can read the token, change the journal and the kept states with the right digests, remove `STOP`, and change the configuration and the approved packages. "Only its owner" means this account. The checks are against mistakes, broken files and other accounts, not against such a program. Only the sandbox of the render is a wall for programs of the same account.
- **Both programs read the same states**, whoever wrote them. A state has exactly one form; another one, a link, or a file that others could read is refused.
- **Without the state of the live deploy nothing goes on:** nobody would know whether a function is missing. `sitepub adopt --live DEPLOY` writes the first one with the word of a person, and shows what it accepts. The deploy before has none then, so there is no way back behind it.
- **A deploy without a kept state is no way back**, for neither program. There is no list of safe deploys: the kept state is the proof that a deploy belongs to the time after the answers of single people were removed.
- **A deploy from before `site.oldestDeploy` never counts as good and never comes back**, whatever a state says. `adopt`, `resolve`, `rollback` and every plan refuse it, by the time that Netlify names (`created_at`), and no option lifts this. If one is live, put another deploy live in the interface of Netlify.
- **A state is never made again from the answers of Netlify** without a person, because that would trust the place that it checks.
- **A file that cannot be trusted** is moved into the directory `set-aside` of the state directory by the `resolve` that a person starts, which names it. Nobody deletes it.
- **A damaged line in the middle of the journal** stops every command of both programs. `resolve --live DEPLOY --mend-journal` puts the whole old journal unchanged into `set-aside`. The new one gets every line that can be read, in the old order, and then the line of this `resolve` with the numbers of the lost ones. It takes the place of the old one as a whole, so an end at any step leaves the old or the new one. The lost line could have been the result of a release, or the one that names a kept state. So this `resolve` closes what is open or in doubt in both programs, and the states that no line names any more go to `set-aside`, too. Before it moves them, it names each one, and a function in it that had to stay until a time that is still to come: **this time protects nothing any more**, so look at it. The list `moved-states.json.N` beside the old journal has the same names and times, so a repetition after an end says them again.
- **Which lines are damaged:** both programs call the same ones damaged, and the cases stand in one file that the tests of both read (`cmd/sitepub/testdata/journal-lines.json`). A line needs the fields without which no later step can use it: `started` and `created` of a release its `previous`, a rollback `deploy` and `previous`, `created`, `live` and `accepted` the `deploy`, and a line with a kept state its three digests, before the result also the fingerprint. A time has the form `YYYY-MM-DDTHH:MM:SS`, up to nine digits of a second, and `Z`; both programs write only this.
- **No new journal without a look at it:** before a new journal takes the place of the old one, the program reads it as the next run would, with all states that it names. If that run could not go on, the old journal stays.
- **The journal has a limit of its own,** `limits.journal`, larger than `limits.file`. The size is checked once at the start of a command, so a run that has begun can always write how it ends. From the share `limits.journalShare` (percent) on, every command that reads the journal says so. Above the limit only `resolve --live DEPLOY --new-journal` goes on. It puts the whole old journal unchanged into `set-aside`. The new one gets the old lines without drafts, and without a step (`started`, `created`, `unclear`) whose next line already says what became of it. So it says the same as the old one: the program compares both, and in doubt it leaves out only the drafts. It closes no more than any `resolve`. Together with `--mend-journal` it does both in one step.
- **`resolve` and `adopt` change nothing before the last question:** they read, compare and check first. Then they ask once more whether the named deploy is still live, and only then they write. If another deploy is live by then, nothing on the disk has changed.
- **The clock** may not be before the latest time in the journal, in whole seconds; no release, rollback or closing goes on otherwise. If a line has a time in the future and the clock is right now, a person says so with `resolve --live DEPLOY --clock-is-right`. The program compares the clock with the time that Netlify names in its answer, and refuses if both are further apart than `times.clockDifference`. The accepted line says that the clock was confirmed (`clockIsRight`): from then on only this line and those after it count, and nobody waits for an entry with a time in the future.
- **Kept:** the newest `goodStates` (releases that were taken back do not count, and stay only as long as they are among the newest), those of the live deploy and of the one before, all with a `keepUntil` that is still to come, and all without a result. Everything else goes after the next good release, never after a result in doubt, and nothing goes while a pending state is lost or damaged. A file with another name is not touched.

## Functions

Every deploy names all functions, with their packages and settings. So every release of both programs sends the live ones again. What may be sent stands under `functions` in `configuration/publisher.json`:

- `approved`: for each function the package (its digest) **and** every setting together, and in addition `keepUntil` and `probe`. The first entry is the wanted one, the others may be live. A live function that is not here stops everything; that is the way to withdraw a bad package.
- `removed`: packages that may still be live, and that the next function release takes away.
- `keepUntil`: until then the function stays, with its schedule. The time counts from every kept state, so a change of the configuration cannot take it back.
- `probe`: GET requests after each draft, release and rollback. The status and the named headers must be these, and the body exactly one of `bodies`. So a function that says whether something is open can name both answers, and a third one still fails. Never an address that writes. A function with a schedule has exactly one: its address is closed (403).

**A new or changed function** goes live with a release of its own, without pages: `sitepub plan --functions`, then `draft` and `publish` with the fingerprint. `tools/deploy.py` never changes a function. A change in `functions/` gives **every** function in TypeScript a new package, so its digest in `approved` changes in the same step, and the live entry stays below it until the release is accepted.

**Packages** lie as `DIGEST.zip` in the approved directory of the host file (`packages`). It belongs to a person, and nobody else may be able to change it; the programs only read it, and it may not overlap `packages` in the state directory. If a file there is broken, a link or too large, the programs say so and use their own copy. `python3 -m tools.pack_functions` makes those in TypeScript. The ones in Go are kept from their release; nobody builds them again.

**The way back is checked before a release and before every `rollback`:** the deploy that would come back must still be approved, and no protected function may stop. A function that stands in `removed` and does not run now does not come back by hand either. Only the automatic way back of a failed release brings it back, because it ran a moment ago; the plan says so in advance, and `watch` names it in each run afterwards. `--back-despite FUNCTION` lifts this for one function and one run, and the journal names it. It never lifts the time of a kept state, with two exceptions: a release that was itself made with it, that is live and has no good result, can be taken back by `sitepub rollback --back-despite FUNCTION`; and if the live deploy is without this function already, with the word of a person, a release that brings it back needs no better way back than this deploy.

**Before the request, a rollback says what it changes:** how many files are other, come back or go, and each function that comes back, goes, or gets another package or other settings. **After it,** also after the automatic one, the program compares files and functions with the kept state, asks the functions, and looks whether the deploy is still live. If something differs, the rollback is `unclear`, `STOP` is set, and nothing is tidied up.

## States of the journal

Both programs follow this section, and `TestStates` runs both through it on one server and one journal. A release or a rollback is one **entry**; it can have several lines, and the last one counts. `deploy` is the deploy that a release made or that a rollback takes away. `previous` is the one that was live before, or that comes back. Drafts have lines of their own (`draft`), which change nothing here.

| State | Written when | Counts as |
|---|---|---|
| `started` | on the disk before the first request that writes | open |
| `created` | the ID of the new deploy is known, from a complete and correct answer. If this line cannot be written, the run stops with an alarm and sends nothing more that writes; the entry stays `started` | open |
| `live` | the release is live, its complete list was compared, its functions have answered, and its state is kept; `sitepub` has also read the pages back | good |
| `rolled-back` | `previous` is live again | the release of `deploy` does not count any more, also if it was open or in doubt |
| `abandoned` | the request had no effect | nothing: whatever was true before is true again |
| `failed` | only `tools/deploy.py`: the run ended before the first request that writes | nothing, as above |
| `unclear` | another deploy is live than expected, or the right one with a wrong list, wrong pages or wrong answers, also after a rollback | in doubt |
| `accepted` | a person looked at the site and named the live deploy (`resolve`, `adopt`); its state is kept | the release of this deploy is good, everything else open or in doubt of this program is closed; if the line has `also`, that of the other program too. Releases behind this deploy count as taken back |

A release on which a later one was built is not in doubt any more, also if the line with its result is lost: nobody releases on top of a deploy in doubt. But this says nothing about its content, because a person may have accepted other files than the planned ones. So its state, its digests and the digests of its files count as unknown. `check`, `watch` and a plan take what is live from the kept state of the live deploy, and say that the content of this release is not known. If the deploy is live again and a person accepts it, its content is known again.

An open entry gets its result from the live deploy:

| Open entry | Live now | Result |
|---|---|---|
| any | what was live before the request | for `unclearWait` nothing: the request can still have an effect. After that `abandoned` |
| release | its own deploy, with the files, functions and settings of its pending state, good pages and good answers | `live` |
| release | its own deploy, something is wrong, or the pending state is lost | `STOP`, alarm, `unclear` |
| release without an ID | another deploy than before, which the journal does not know, with exactly the files, packages and settings of this release | it is the deploy of this release: `created`, then as above |
| release without an ID | another deploy, and something in it is other | nobody knows who made it: `STOP`, alarm, `unclear`. No program takes it back; a person puts a good deploy live at Netlify, or accepts it |
| rollback | the deploy that should come back, as its kept state says, with good answers | `rolled-back` |
| rollback | the same deploy, something is wrong | `STOP`, alarm, `unclear`; an open release that it took away becomes `unclear`, too |
| any | another deploy | `STOP`, alarm, `unclear` |

`sitepub` reads this itself at the start of `publish`, `watch --publish` and `rollback`. `tools/deploy.py` reads it for its own open rollback at the start of `rollback`. Its open release is closed by a person: with `resolve` if the site is good, or with `rollback` if that release is live and wrong. The rules for both:

1. **No request while the result of the last one is not clear**, also not from the other program. A `rollback` also waits while an entry of the other program is in doubt: `resolve --live DEPLOY` closes both.
2. **An `unclear` entry blocks until a person closes it.** It does not matter which program wrote it, whether it is a release or a rollback, and which deploy it names or is live now. `plan`, `publish`, `watch` and `check` of `sitepub` and `draft` and `publish` of `tools/deploy.py` refuse, also without `STOP` and with `--despite-stop`. `watch` raises an alarm. The entry is closed by `resolve` of the program that wrote it, or by a rollback that takes this release back.
3. **There is always a way out.** `rollback` of the program that made the live deploy takes it back, also if the entry of this deploy is open or unclear. It never goes on to an older release by itself: `sitepub rollback` refuses while an own entry is unclear and another deploy than the one of this entry is live. To take back that older release, use `resolve --live DEPLOY` and then `rollback`, two steps that a person names. `rollback` of `tools/deploy.py` always names both deploys (`--expect`, `--to`), so it needs no such rule. An open rollback is closed by its own program: `sitepub` reads the result in its next run that may publish, `tools/deploy.py` when the same `rollback` is started again. `resolve --live DEPLOY` accepts the live deploy: a person names the deploy after looking at the site, and it must really be live. It sends nothing to Netlify, and `watch` never uses it. The deploy must be the one that was released, or the person adds `--as-served`. The rules of the functions hold, also the time of a kept state (`keepUntil`), or the person names the function with `--back-despite`; the state with this time stays, and every plan names the function until it is back. If a wrong deploy cannot be taken back, because Netlify does not keep the one before it or because that one belongs to the other program, accept it and publish a corrected release. If a deploy is live that neither program made, decide about it in the interface of Netlify first. Then use `resolve` if an entry is open or unclear, otherwise `sitepub adopt`.

After the first request that writes, every error leaves the entry of a release or rollback open and sets `STOP`, also Ctrl-C. A crash leaves the open entry. Remove `STOP` after looking into the cause.

A release by hand in the interface of Netlify, at the moment when an answer with an ID is lost, counts as the own deploy only if it has exactly the same files and functions.

# Publish single pages: `cmd/sitepub`

## Rules

1. **Only the selection changes.** The manifest starts as a copy of the live one. A last check compares both: nothing disappears, no other path changes, and the functions stay with all settings. A new name with capital letters is refused, because Netlify stores names in lower case. Netlify can ask for the function packages again, so all of them must be there, otherwise there is no plan.
2. **The source is a pushed commit**, never the working tree. The selected sources come from the named commit. `repository.branch` must have it, and for a scope the `branch` of that scope. Menu, styles and scripts come from the last released website commit (`shellCommit`). All other pages are only stubs during the render, so their changes cannot reach the output. A link to a page that is neither live nor selected is refused.
3. **No live shared file is replaced.** If all shared files of a page are live with the same bytes, the page uses them there. Otherwise all of them go into one new directory `/shared/<digest of the content>/`, with their relative places, and the page links to it. The program follows styles, fonts and module imports. For scripts that request files themselves, `scripts` in the configuration says which ones; a new script with a request is refused until it is listed. `/search.json` stays at its place.
4. **No code of a page runs, and two walls make sure of it.** First, a QMD page has one metadata block with only the keys and values that the configuration lists (`pageMetadata`), no cells, no code blocks with options and no shortcodes. Files that are selected in the same run never replace a file of the released commit, and the render sees only pictures of them. Second, npm, the compiler and Quarto run in a sandbox (`sandbox-exec` of macOS): no network, no system services, no look at other processes, no file except the programs and a temporary directory. Only npm can also read its cache. The program refuses a host file that would let the sandbox read the home directory, the clone, the state, the packages, the token or the host file itself. npm works offline: if a package is missing, the run stops before any write. Only the process that talks to Netlify reads the token.
   **What a selected page could write is never trusted.** First, the released website is rendered with an empty page: this is the clean render. All shared files and the reference page come from it. Then each selected page gets a copy of its own, and its sandbox can write only there. The program reads each result once and uses these bytes for every check and for the upload, and it follows no link out of the directory. If a page brings a shared file that differs from the clean render, the run stops. A file that the clean render does not have is refused in a scope. For an ordinary page it is allowed, and the plan names it.
   **A rendered page loads nothing from another host, and what the program does not understand is refused.** In a style, every `url(` and `@import` counts, also in a comment or a string, and must have a simple form without escaped characters. An embedded style sheet (`data:text/css`) is read in the same way and may load only what is embedded. In every attribute of a page a foreign address is refused, except the `href` of `<a>` and of canonical and alternate links, and the texts of `<meta>` with `name` or `property`. `<link>` has only the kinds in `linkKinds`; `<meta http-equiv>`, animations in a drawing and scripts in a `data:` address are refused.
5. **A write without a clear answer is never repeated.** See **States of the journal**.
6. **A finished page is published byte for byte.** Its bytes are checked, never changed. The only exception is `omit`, see below.
7. **No setting stands in the source**, and the program has no defaults. A missing or unknown field is refused with its name.

**Two ways for every page.** A page can come from a QMD source or be a finished HTML file with its assets. Both ways stay. `sources` in the configuration says which directory belongs to which address, for example `releases/NAME/events.html` to `/events.html`.

- Every public page can be published as a finished file, also one that is not live yet. This includes the pages that Quarto alone does not make: the history page, the bibliography and the introductions come from the builders in `tools/`.
- From QMD, the program publishes what Quarto renders without running code. It refuses a page with executable cells, filters or loads from a foreign host, and a source that is only a part of its page (`partialSources`). Publish the finished file of such a page. The same is true for `survey-presentation`: its scripts are embedded as `data:` addresses, and its theme imports fonts from another host, which the render cannot embed without a network.

Rendered pages have the public address of the site where the source still names a former one. The chat is a setting (`chat.state`); at present it is closed, so rendered pages leave it out. Only the owner of the site changes that. A page without a translation has the mark `aa-error-page`, and its language menu leads to the home page. The site map and the search indexes only change when a manual release names them.

## Market reports: `--scope mip`

A scope is an area that the program may publish without a person reading each page. Its source directory, address, formats, landing page, rules, look, and what may be new or change stand in the configuration, so another scope needs no change of code. `branch` names the branch with its commits. It can be a branch of its own, which needs no common history with the website: then whoever may write only there can bring no other page and no menu, style or script, and a push to the website brings no report. One selection with pages of both needs a commit that both branches have. Choose it before the first publication: `watch` refuses as long as the branch lacks the commit of an earlier release of the scope. The scope `mip` takes finished HTML and QMD. It may change the landing page, add new reports with their files, and add directories below `/shared/`. It never changes a published report: if the source of one differs from the live file (HTML) or from the journal (QMD), or is gone, the run stops. A report has to follow [the report formats](docs/QMD-REPORT-FORMAT.md). Finished HTML is checked against a list of allowed elements. QMD is checked three times: the source, the rendered text against such a list, and the page around the text against a reference page from the same render. The markers that IDAO reads must be in the page and in the landing page.

Finished reports lie in the source directory of the scope next to the QMD ones. Quarto neither renders nor copies them, also not in a website build. **This repository is mirrored in public:** every file in the history of a pushed branch is public, also one that `omit` leaves out of the website. So a report that must not be public may not be committed here at all.

`omit` leaves out single finished reports, as patterns of their names. Set it before the first publication: a published report cannot be left out. With it, the landing page and pages with a link to such a report are not byte for byte: exactly the entry or the link is missing.

The look of QMD pages is a style of the configuration: options of Quarto, for example style sheets or template parts, their files in `configuration/styles/`, and the line above the text. `style` of the scope names the one in use: `adapted`, which has the menu and footer of the website and follows the finished reports in the text. `website`, the design of the website with four rules for narrow screens, stays selectable. Published QMD reports keep the look that they were published with.

## Commands

```sh
go build -o sitepub ./cmd/sitepub
# Every command also needs: --config configuration/publisher.json --host HOST_FILE
sitepub plan     --commit SHA --page en/about.qmd --page releases/NAME/events.html
sitepub publish  --commit SHA --page en/about.qmd --page releases/NAME/events.html --confirm FINGERPRINT
sitepub plan     --functions                      # a release of functions, without pages
sitepub draft    (as plan) --confirm FINGERPRINT  # only the draft; nothing goes live
sitepub publish  --functions --confirm FINGERPRINT
sitepub check    [--all]
sitepub rollback
sitepub resolve  --live DEPLOY [--as-served] [--back-despite FUNCTION ...] [--mend-journal] [--new-journal] [--clock-is-right]
sitepub adopt    --live DEPLOY
sitepub watch    --scope NAME [--publish]
```

- `plan` writes nothing. It shows new, replaced and unchanged counts, every changed path and the fingerprint. With `--functions` it shows each changed function, old and new, with every setting. An approved function that is not live yet is a line in every plan.
- `draft` makes and checks the draft of exactly this plan and ends there. It never writes `STOP`. The draft stays reachable at its own address.
- `publish` makes the plan again and needs the same fingerprint. It creates a draft, compares its complete inventory, reads the changed files from the draft address, asks the functions (`probe`), checks that production has not moved, creates a **new production deploy** of the same files, compares it, and reads the public pages. A draft is never promoted, because its functions have other variables.
- `check` compares the live deploy with its kept state, opens the files of the last release of `sitepub`, or of all its releases, compares status, bytes, markers and local links, and asks the functions. If `tools/deploy.py` has changed one of these files since then, it says "other bytes than planned" for that file: then the state is right, and only this comparison is out of date.
- `rollback` restores the deploy that the last release of this program replaced, only if that release is live. It also takes back a release without a clear result, if that one is live; if another one is live then, it refuses and names `resolve`. `STOP` and the journal entry are on the disk before the request. If another deploy is live, it names the tool that made it. It also stops `watch`.
- `resolve` closes what is open or in doubt with the word of a person, see **States of the journal**. It always compares what is served with the plan or the kept state, checks the clock and the times of the functions, and names a package that is missing. With `--as-served` it accepts a live deploy that is other than planned: the kept state is made from what is served, and the journal says in words what is other. If the live deploy has a kept state, it also closes an entry of the other program; the line names both. Releases behind the accepted deploy count as taken back. It is also the way out when a kept state is lost or damaged, or a line of the journal (`--mend-journal`), when the journal is too large (`--new-journal`), and when a line has a time in the future (`--clock-is-right`); see **Kept states**. An option that was not needed is no reason to refuse, and it says so. If it takes away an older damaged state, the times in it do not protect a function any more; it says which one.
- `adopt` writes the first kept state of a live deploy that neither program knows. It sends nothing.
- `plan`, `draft`, `publish` and `rollback` take `--back-despite FUNCTION`, see **Functions**. `resolve` takes it, too, also for several functions: a name that was not needed is no reason to refuse, and it says so.
- `watch` is one pass of the automatic path. It fetches the branch of the scope and first checks every release that touched the scope: its commit must still be in that branch, and its files must still be live. A live deploy without a kept state, functions that are not the approved ones, and every rule of the functions that refuses are an alarm. Then it compares the branch with the last published state and only shows the plan. With `--publish` it publishes. No job is installed by this repository.

If the public read-back fails, the program restores the replaced deploy, only if its own is live, and raises an alarm. After any failure behind the first request for production it creates the file `STOP`; `watch` also after a failed draft. As long as `STOP` exists in the state directory, `watch` does nothing; a run that is already making its draft does not go live. A person can create the file at any time, and removes it after looking into the cause. The alarm and every stopped pass name the file.

| Exit code | Meaning |
|---|---|
| 0 | done, nothing new, or stopped by `STOP` |
| 1 | refused; nothing was sent |
| 2 | wrong command line |
| 3 | alarm: a person has to look at the site, see **At the keyboard** |
| 75 | another release holds the lock |

A scheduler should report every code except 0. It should report 75 only if it stays.

## Limits of the method

- **One computer, and no release by hand in the interface of Netlify while this runs.** The lock works on one computer. Netlify has no request that publishes only if nothing has changed, so a release from somewhere else in the seconds between the last check and the end of the upload would be overwritten.
- **An automatic run uses a reviewed copy of the configuration**, not the one in the branch that it publishes. Otherwise a push could change the rules that check it. Keep the copy with its schemas and styles outside the clone and update it by hand after a review. The host file names the only address that may receive the token (`secret.address`), so that a changed configuration alone cannot send it elsewhere.

- **A person reads the scripts of an ordinary page.** For `--page` the program does not check what an inline script or an event attribute does: it could load from another host. The person who names the page has read it. In a scope, both are refused.
- **The sandbox is the second wall, not a perfect one.** Code in it can learn that a file exists and how large it is, and can read the directories under `sandbox.read`, so these must not have anything private. A process that leaves its group can stay until it ends itself; it can still write only to its own copy, which nobody reads any more.

## Configuration

Two JSON files, each with a schema in the form of `tools/settings.py`. All fields are required.

- `configuration/publisher.json` is committed and holds everything that belongs to the site: IDs, addresses, functions, branch, languages, sources, scopes, rules, styles, times and limits. `configuration/publisher.schema.json` explains each field. After each website release, set `repository.shellCommit` to its commit. `shell.files` and `shell.copies` describe the files of that commit, so they change in the same step and not before: from `styles.css` to `_brand.yml` and `quarto-look.scss` with the first release that has the design in its sources. Until then the market reports need the old names.
- The host file is private and holds only what belongs to the computer: the clone, the state directory, the approved packages, the place of the token, the programs and the npm cache. It cannot override the committed file. The host file and the token file must be regular files that only their owner can read (`chmod 600`), no links. `sandbox.read` lists the directories of the system, of Quarto and of node that the render needs, on a Mac with Homebrew also `/opt/homebrew/bin`, `lib`, `opt`, `Cellar` and `etc/openssl@4`. `sandbox.sysctl` lists the system values that these programs read. It is the shortest list with which npm, the compiler and Quarto work; a value of the processes (`kern.proc…`) is refused. `configuration/host.example.json` shows both. Use a clone of its own, because the program fetches there. State, packages, token and the host file itself must be outside the clone, and no directory of `sandbox.read` may lie in the state, the packages or the clone.

The function packages are `DIGEST.zip`, see **Functions**. Both programs read both files, check them against their schemas, and check the rules for the functions and the limits that need only the configuration, before they connect to anything. The cases for these rules stand in one file for the tests of both programs (`cmd/sitepub/testdata/configuration-cases.json`). The switch from the programs without kept states is described in [docs/PUBLISHER-SWITCH.md](docs/PUBLISHER-SWITCH.md).

## Tests

`go test ./cmd/sitepub` runs against a server on the loopback interface. `-short` leaves out the tests with the real website source, npm and Quarto, and most cases of `TestStates`. The complete run needs `-timeout 90m`. `SITEPUB_SEED` and `SITEPUB_SEQUENCES` choose other and more random sequences of `TestStatesTwoFaults`. `TestNoSettingsInTheSource` finds settings in the source; `SITEPUB_SOURCE=DIR` points it at another version. For the browser:

```sh
SITEPUB_OUT=/tmp/site go test -count=1 -run TestRealSite ./cmd/sitepub   # SITEPUB_STYLE=website for the other look
node tools/publisher-browser.cjs configuration/publisher-test.json /tmp/site /tmp/screenshots
```

# Overlays and website builds: `tools/deploy.py`

## What the tool does

Run `python3 -I tools/deploy.py plan --host HOST_FILE` from the website checkout. Every command needs the private file of `sitepub`: for the lock, the journal, the kept states, the packages and the token. `draft`, `publish` and `rollback` refuse while a release of either program has no result, and while `STOP` is set; `--despite-stop` says that a person has looked into the cause. `rollback` refuses to go back across a release of `sitepub`. After an error or a crash, look at the site. If it is wrong and the own release is live, use `rollback`; if it is good, run `python3 -I tools/deploy.py resolve --live DEPLOY --host HOST_FILE`. See **States of the journal**. `plan` reads only Netlify control-plane metadata (GET).

The tool reads the token inside the process, from the place that the host file names (`secret`), and only if the host file allows it for the service address of the configuration. Never put it in a command, environment variable, artifact, report or trace. HTTPS goes only to that address, and without the token to the site itself for the probes of the functions; no redirects or response-body logging. All times come from `times` in the configuration; `request` covers the whole upload of a function package. The plan JSON contains the previous deploy ID, source, the functions with all settings, the full proposed digest manifest, counts and review fingerprint, not credentials. The new-vs-live digest count is **not** an upload count.

There are two sources for the same deployment:

- **`--source live` (default):** reuse every file of the published deploy, except for the changes of an overlay. No Firestore render.
- **`--source build` (website release):** use an approved clean `_site`. The functions stay the live ones; this tool builds none. Run the full build first. Reuse older non-HTML asset paths not emitted by Quarto, including `/netlify.toml`. Require all live HTML in the actual render or approved release inputs. The interim overlay explicitly retires `/results_fixed.html`; never reintroduce it. The historical Quarto source is not an interim release input: it can restore forms or raw data. Do not publish a full render without a new privacy review: a build has no approved set, only the reading pages and the portraits are checked. `build-all.sh` completes the render with `tools/site.py`, so it has the closed pages, introductions, events and pictures of the releases. The planner takes a build only with the reviewed values in `configuration/page-shells.json` (shells and scripts of the reading pages) and `configuration/site-files.json`, see **Values of a complete build**. Review the build file list for unintended additions.

**Values of a complete build.** `tools/pins.py` computes both files from a clean build and uses nothing of `tools/deploy.py`:

```sh
git clone . ../release && cd ../release && git checkout COMMIT && bash build-all.sh
python3 -I tools/pins.py _site COMMIT releases/live-files.json configuration/publisher.json configuration/page-shells.json configuration/site-files.json
python3 -m unittest tests.test_complete_release   # the plan of the release against a fake server with the live file list
```

The values go into a commit of their own, whose parent is COMMIT. A second person makes the same clone and compares the two files before anything is published. `commit` in `page-shells.json` names COMMIT; `none` stands for the values of pages that were published as finished files. `releases/earlier-shells.json` keeps the values before the first complete release, for the builders and tests of the closed releases. From the commit with new values until the release is live, `tools/deploy.py` refuses every overlay, because the live files still are the earlier ones. After the release, `releases/live-files.json` gets the new deploy and its file list.

**Styles, search indexes and scripts.** Every plan of `tools/deploy.py`, for an overlay and for a build, compares the styles, both search indexes and all scripts that `READING_SCRIPTS` and `COLLECTION_FILES` do not cover with `configuration/site-files.json`. A missing or changed file stops the plan and is named, and so does a new style, script or `search.json` in any directory that no list names. A release that changes one of them brings the new SHA-1 in the same commit, after the review of the file. `files` are the files of the build: the build itself must have them, a live file does not stand in for a missing one. `kept` are the live files that no build writes any more; they stay unchanged, because an open window or a saved copy can still ask for them. The check has no exception. The way back to an older state is `rollback`, which needs no plan. If a plan for an older state is ever needed, name that state by its deploy, not by a page that it has or lacks. `cmd/sitepub` does not need it: it changes no live shared file.

The planner checks site ID, domain, name, region and Pretty URLs, reads every live file page (100 records per request), checks file identity, rejects duplicates, and keeps the market reports and `/shared/` as they are live. It refuses a build with files at the address of the reports. Require **every old path** to appear in the candidate, except exact, digest-bound overlay deletions. The missing set must equal the deletion set. For website builds, check content changes separately: path coverage cannot prove a page is correct. Reject a missing, extra or duplicate function. Inspect the old and proposed manifests before approval; record the exact website SHA, build provenance, review fingerprint and previous deploy ID outside the public tree.

## Function and settings continuity

See **Functions**. The tool takes the entries of the functions from the kept state of the live deploy and sends them again unchanged, with the packages from the approved directory or, if one is not there any more, from the state directory. It refuses before the first request if a package is missing or has other bytes, if a function is not approved, if a new page would be hidden by a route, or if the live deploy is not exactly what was sent last.

Functions belong in `functions` (SHA-256 of ZIP bytes), never under static `files` (SHA-1 of uncompressed file bytes). Region and memory in the inventory are effective values, not settings of this site: Netlify refused a draft on 2026-12-23 because the plan does not support an explicit region. The tool sends neither and refuses a function with another region or other memory, region overrides and edge functions. Site environment, domain, processing and account settings are not copied as files or edited. If the provider rejects a runtime or changes defaults, stop for a reviewed migration.

**Function packages can be requested at any time.** On 2026-12-23 Netlify asked for all four packages, although they were unchanged; on 2026-12-28 only for new ones. Static files are different: Netlify keeps them by digest. So all packages must be there for every release.

## Draft and release procedure

**Never publish a draft of this site.** A draft has the context `deploy-preview`, and Netlify fixes the variables of the functions at deploy time. `SERVER_MODE` differs between the contexts (read on 2026-12-23), so a published draft would run with the preview value, and the discussion page would not show the existing posts. A release needs a new production deploy with the same reviewed manifest. `publish` creates it; this replaces the publish action in step 5.

**One release, one predecessor.** A website build replaces the ordinary pages, so it is only right for the site that it was reviewed against. `plan`, `draft` and `publish` therefore take `--expect DEPLOY` and refuse if another deploy is live; with `--source build` it is required. The order of a website release:

1. Pause every other publication, above all `sitepub watch`, until the read-back of step 5 is accepted or the way back is done. The lock counts for one command only, not for the time between them.
2. Check that the journal names the live deploy and its program. Keep the settings and the live list of the last commit; the program keeps the packages and the state.
3. `plan --source build --expect LIVE`, approve, `draft --source build --expect LIVE --confirm-plan SHA256`, look at the draft.
4. `plan --source build --expect LIVE --for-publish`. It must have the same files, functions and previous deploy as the first plan. Approve this fingerprint separately, then `publish --source build --expect LIVE --confirm-plan SHA256`.
5. Read the inventory and the static pages back on the public address.
6. Only after that switch the publisher: `repository.shellCommit` and the lists of files in `configuration/publisher.json`, `releases/live-files.json`, and the record in `releases/README.md`. The functions are the same as before. Then end the pause.

If another deploy is live in between, stop and review the release again for it.

**The way back after the publisher was switched.** Pause other publications again, and check which deploy is live. Then `rollback --expect NEW --to LIVE` first, and read the site back. Then restore what belongs to the deploy that is live again, in this order: the settings in `configuration/publisher.json`, then `releases/live-files.json`. A wrong `shellCommit` would render the pages of `sitepub` with the wrong shell. The record of the release and its ID stay in the repository. End the pause after `sitepub check` and a `plan` without a finding.

**Publish and roll back.** `plan --for-publish` makes the plan of a production deploy; it has another fingerprint than the draft plan. `publish --confirm-plan SHA256` sends it. Netlify puts it live when the last upload is complete, so test the same files and function packages in a draft first. The tool then waits for the deploy, compares its complete inventory, confirms that it is live, asks the functions and keeps the state. It does not read the pages: that is step 5. `rollback --expect LIVE --to PREVIOUS` restores the earlier production deploy, only if the expected one is live, the target has a kept state and is not older than `site.oldestDeploy`, and the rules of the functions allow it. The part of the tool that sends requests lets only this one target through, after all checks. A kept state does not mean that Netlify still keeps that deploy. After a release, Netlify protects only the new deploy from its cleanup, and older deploys may be deleted after 30 days: decide on a rollback in the same session, and save the static files of every release outside the public tree. The tool polls for publication, and after a write error attempts a fresh GET of the published ID. If `publish` reports an error, independently verify `published_deploy.id` first, because the release can be live anyway. Do not repeat the run.

**Interim recovery.** Never roll back to `6877b611cf3e9333a431d8c4` or `6b2c3663dc57e89e77762e3d`: both publish raw survey data, and both programs refuse them by their age (`site.oldestDeploy`). Retain the sanitized static inventory, files and reviewed packages privately. To recover, create a **new** deploy of those interim files and functions. If the unsafe base never moved, recheck and re-plan the interim overlay against it. Otherwise compare the current live inventory with the saved safe one, prepare a fresh digest-bound repair overlay against the actual live ID, and review both plans again. Do not reuse stale approvals or resurrect deleted files. If paths outside the exceptions in **Small releases** must be added, stop for a separately reviewed clean build from safe artifacts. Recheck all privacy and read-back gates before and after the new publication. An earlier deploy permalink may still expose data; removing it is a separate authorized operation.

**Small releases.** `--overlay DIR` replaces existing live files with the bytes in `DIR`. The ordinary addition-only exception covers the reading pages and their Markdown copies: a separate `add` map lists their new digests, each name comes from a fixed list and must be absent from the live site, and such an overlay contains nothing else. The tool reads the bytes of every supplied reading file. The article rejects scripts, forms, images, foreign loads, function addresses, visitor IDs and unknown fields in structured data. The only active wrapper allowed on the six pages is the reviewed navigation shell: a SHA-256 per path binds the complete wrapper including inline scripts; the effective static inventory must also match every local script path and SHA-1, including module imports. This applies even to a script-only follow-up. See `tools/READING.md`. No pattern can recognize a single survey answer; whoever reviews the files must read them. The non-public `.overlay.json` pins `baseDeploy`, and maps absolute paths to old SHA-1 digests under `replace` and `delete`. All maps are part of the approval fingerprint, not additional API fields. Every listed replacement must be present and different, every deletion absent. No core entry point, MIP path or special file may be deleted. Overlays live in `releases/`.

**Every file is checked.** The planner sorts each supplied file of an overlay in one place, `check_contents`:

- **Checked by content:** the reading pages and Markdown copies (`check_reading`) and both search indexes (`check_search`). An index entry has exactly the five known fields, all plain text. Its address must be a page in the same directory that exists after the release. Function addresses, visitor IDs, markup, invisible characters and repeated entries are refused, and an address may only occur in the text of an entry; a bare domain is recognized by common endings only.
- **Everything else needs a review:** older HTML, scripts, styles, images, data files, the site map and any other path. `REVIEWED_FILES` binds the base deploy to the SHA-256 of `encoded({path: sha256(bytes), ...})` for the whole set of these files, with absolute paths. One changed byte, one missing or one additional file refuses the overlay.

A browser and the parser of the check can read the same text differently: a browser ignores the slash in `<title />` and takes everything up to `</title>` as text, also the start of an attribute. The rules for the reading pages and for the history page therefore share `StrictPage`: every `<` must start a tag that the parser reports, and only empty elements may end with a slash. An address has no spaces, quotes or angle brackets; write them as percent codes.

A content check cannot recognize a survey answer in ordinary prose, neither on a reading page nor in a search entry; whoever reviews the release must read the changed texts. For the other files a reviewer compares each file with the safe base, looks for foreign loads, forms, individual answers and visitor identifiers, runs the foreign-load tests and computes the set digest separately from the overlay. Never infer approval from the candidate itself. After each publication the new deploy ID has no approval yet, so the next overlay with such a file needs a new entry. Keep the old entries: they are only valid against their own base.

**What an approval binds.** `REVIEWED_FILES` binds the bytes of these other files and nothing else. In `2026-12-25-history-library` these are eight of fifteen files: the four pages, two styles and two scripts. The Markdown copies, `llms.txt` and both search indexes only pass a content check, so another harmless-looking sentence there does not change the approval. `.overlay.json` does not close this gap: `replace` and `delete` hold the digests of the old files, only `add` holds new ones. Only `planSha256` binds the new digest of every file, the files that stay, the function packages and the base. So review the exact files that the plan was made from, and confirm that plan with `--confirm-plan`.

The sole mixed overlay exception is `2026-12-24-portraits`. It permits exactly the three new, previously absent WebP paths, and exactly the four named replacements on the navigation base; all seven files belong to the approved set of that base. Later overlays cannot replace or delete the portraits, with one exception: `2026-12-26-inanna-portrait` replaces exactly `/images/inanna.webp` on its own base (`PORTRAIT_CHANGE`) and contains nothing else. An introduction must have the disclosure and all three pictures, in exactly the approved lines, once the pictures are published, and none before that. Without these lines it must pass all normal reading checks. A changed introduction with pictures also needs a new approval. `PORTRAITS` has the SHA-256 of the first pictures, from which the builder makes that release again; `CURRENT_PORTRAITS` has those of `images/` for the website build. Run `python3 -m unittest discover -s tests`, `python3 -m tests.test_foreign releases/2026-12-24-portraits` and, with Playwright, `node tools/portraits-browser.cjs SNAPSHOT releases/2026-12-24-portraits SCREENSHOTS` against a verified local copy of that base. The browser test intercepts all requests. Use the read-only plan.

**History page and bibliography.** `events.html` and `bibliography.html` in both languages have drawings, folds, filters, one style and one script each. The rule for the plain reading pages does not allow that and stays as it is. `check_collection` is a separate rule for these four paths, and every page also needs an approval for its base, as the introductions do. The rule pins the whole shell per path (`COLLECTION_SHELL`), lists the allowed elements per page and a pattern for every attribute, and accepts as addresses only `https://`, the fiction timeline and jumps to an ID that exists. It refuses forms, images, scripts, inline styles, event handlers, comments and markup inside the title of a drawing. Drawing elements are allowed only inside a drawing, and there only they and links. `COLLECTION_FILES` pins the styles and scripts by their inventory digest; a follow-up that changes one of them is refused. No overlay can delete one of these files or one of the four pages. A test shows that the shell of `events.html` is the reviewed one of the reading pages with three named differences.

The second mixed overlay exception is `2026-12-25-history-library`: exactly the four files in `/assets/`, which must not be published yet, and exactly the eleven replacements in `COLLECTION_CHANGES`, on `COLLECTION_BASE`, the deploy of the portrait release. After the release the four pages, styles and scripts exist only together, and an old plain page cannot come back by accident. A website build must then contain the same pages.

**Survey results.** `2026-12-25-results` has only replacements. Six pages (results, about and home in both languages) belong to the approved set of its base, all other files pass a content check. The planner cannot tell whether a chart says too much about one person. `Survey.check` in `tools/results.py` does that for the table behind the charts, and `tests/test_results.py` compares the charts with the table. `2026-12-26-rings` shows the same table as rings. An overlay can add no style or script for the results page, so both are inside `results.html` and the approval covers them. The release also replaces the German history page and bibliography, because some of their words changed; both pass `check_collection` and belong to the approved set.

The following steps require an authorized operator or a separately approved publisher. **Draft is an external write and its URL may be reachable.**

1. The tool takes the site lock for each command that writes. Do not start another release between the draft and the publication. Check the custom-domain DNS and valid TLS/SAN, deploy permissions, processing (no rewriting/minification/snippet injection) and retention of the previous deploy. Do not rely on the Netlify fallback certificate. Ensure draft access and environment isolation **before** creating a draft. A draft can share production Firebase/Firestore and Gemini credentials; a visitor or browser test could write real data or incur costs. If isolation is not assured, block function traffic and restrict draft access, or stop.
2. After explicit approval, use the same source with `draft --confirm-plan <reviewed-planSha256>`. The tool recomputes the plan, rechecks production and posts `draft: true` to `/sites/{id}/deploys`. Require a different, unpublished draft ID. Upload only the returned `required` and `required_functions` digests, once each, to the draft's file or function endpoint. Unknown or unavailable bytes, mismatched IDs or a production move stop the run; an incomplete draft is never a release. Inspect the draft list after ambiguous failures, never retry a write blindly.
3. Poll control-plane GET `/deploys/{draft}` until ready or fail on error/deadline. Re-list **all** files and functions and compare exact paths, digests and effective settings to the approved plan. Confirm production is unchanged. Read static assets at the draft HTTPS permalink with a plain HTTP reader, no script execution, no redirects, no token on the content host, no form submissions, and no function addresses except the probes of the configuration, which the program sends itself. Check English/German entry points, results, discussion, survey and their assets; compare the market reports with the inventory. Browser interactions belong on loopback with function stubs only.
4. Check cache freshness, trailing slashes and canonical links. Require HTTPS 200 with no postprocessing. Fail closed on any mismatch.
5. With separate publish authorization, recheck production equals `previous` and the intended Git head has not moved. Use a fresh production `publish` with the separately confirmed production fingerprint and the same reviewed content, never a draft promotion. Confirm `published_deploy.id`, repeat the inventory and static read-back on the custom domain, and record the outcome. If publication or read-back fails, stop downstream work; if production changed to the candidate, use `rollback` under rollback authority only for an independently verified safe target. For the interim release follow **Interim recovery** above instead. Verify the restored ID and baseline paths/functions. Never overwrite an unrelated intervening release. This restores deploy contents with their functions and schedules, not database writes or changed site settings.

# IDAO handoff (design, not enabled)

IDAO writes finished HTML as before and supports QMD in addition; each output has its own configured target. For this site it pushes the report and the landing page, in either format, to this repository. `sitepub watch --scope mip --publish` then publishes them under the approved release policy: a publication happens only if nothing outside the reports changes, no published report changes, and the functions stay the same.

Use `https://alpha-auriga.com/labs/market-intelligence-pulse/reports/` in **both** daily and security `fullReport.baseUrl` settings. The older `/mip/` and `/labs/market-intelligence/` proposals are obsolete. Promote through the IDAO configuration gate and sync or retire the deployment seed so it cannot revert the base. Keep scheduling paused until an attended end-to-end pass.

IDAO receives success only after public read-back of the exact assembly, not merely a Git push or draft URL. The interval of `watch`, the render, the draft and the release together have to stay well below the read-back time of IDAO (180 attempts, one per second, at most five minutes). Otherwise IDAO reports a retryable failure. No job, schedule, token or IDAO change is installed by this repository.
