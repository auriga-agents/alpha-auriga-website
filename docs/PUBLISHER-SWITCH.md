# Switch to the publishers with kept states

For one time: from the programs that know only the journal to `sitepub` and `tools/deploy.py` with kept states and approved functions. Both change **together**, because each reads what the other one writes. Nothing of the public site changes in steps 1 to 9. The first new publication is step 10 and needs its own approval.

"Reads" in the title of a step means: no file and no site changes. "Local" means: only files of this computer change. No step before 10 sends anything to Netlify but questions (GET). This guide was written without a look at the real computer. `TestSwitchGuide` runs the commands of steps 1 to 9 as they are written here, against the test server, with an invented state directory and a journal of the older program; only the part of step 4 with `npm` is left out.

## Before

Set these four places in the shell. The first two are private; do not write them into a file of the repository.

```sh
HOST_FILE=…    # the private host file
PROGRAMS=…     # the directory from which this computer runs both programs, with their reviewed configuration
NEXT=…         # an empty place beside PROGRAMS, on the same disk
COMMIT=…       # the reviewed commit of this repository
STATE=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["state"])' "$HOST_FILE")
```

If the program, the configuration for `watch` and `tools/` lie in different places on this computer, steps 5 and 6 are done for each of them, in the same pause.

```sh
git clone . "$NEXT" && git -C "$NEXT" checkout --detach "$COMMIT"
(cd "$NEXT" && go build -o sitepub ./cmd/sitepub)
```

`sitepub` below stands for the program with its two files, in this order: `sitepub COMMAND --config DIRECTORY/configuration/publisher.json --host "$HOST_FILE" …`. `DIRECTORY` is `$NEXT` up to step 5 and `$PROGRAMS` from step 7 on.

## Steps

### 1. Pause (local)

```sh
(umask 077; echo "switch of the publishers" > "$STATE/STOP")
```

Right: `watch --scope mip` of the old program answers `Stopped: switch of the publishers`. A schedule may stay on, but wait until a pass that has begun is over: step 3 sees it only if it has a release open. `STOP` does not hold back a `publish` by hand, so nobody else releases during the switch. **Way back:** `rm "$STATE/STOP"`. If `STOP` is there already, stop here: somebody still has to look into its cause.

The new programs refuse a state directory that others could use, and files in it that others could read. The older programs make them with the right rights, so normally the first command shows `drwx------` and `-rw-------`, and the others change nothing:

```sh
ls -ld "$STATE" "$STATE/journal.jsonl" "$STATE/site.lock" "$STATE/STOP"
chmod 700 "$STATE"
chmod 600 "$STATE/journal.jsonl" "$STATE/site.lock" "$STATE/STOP"
```

If the first command shows a link (`->`), or another owner, stop here: `state` in the host file must name the directory itself. The number after the rights must be 1 for each of the three files. With 2 or more the file has another name somewhere (a hard link), and the new programs refuse it: find out who made that name, then make a copy under a temporary name and rename it, for example `cp -p "$STATE/journal.jsonl" "$STATE/journal.copy" && mv "$STATE/journal.copy" "$STATE/journal.jsonl"`. **Way back:** the rights that the first command has shown; the older programs work with both.

### 2. The host file fits the new programs (reads)

```sh
(cd "$NEXT" && python3 -B - "$HOST_FILE" <<'END'
import sys
from tools import deploy
try:
    host = deploy.host_file(sys.argv[1])
    deploy.require(host['secret']['address'] == deploy.SETTINGS['service']['api'], 'secret.address is not the service of the configuration')
    print('The host file is right')
except deploy.Refusal as error:
    print('Wrong:', error)
END
)
```

Right: `The host file is right`. Otherwise it names the field and never its value. Usual causes: a field is missing, the file is readable for others (`chmod 600`), or `packages` overlaps `packages` in the state directory. **Way back:** nothing changed.

### 3. Nothing is open or in doubt (reads)

```sh
(cd "$NEXT" && python3 -B - "$HOST_FILE" <<'END'
import sys
from pathlib import Path
from tools import deploy
host = deploy.host_file(sys.argv[1])
state = Path(host['state'])
try:
    deploy.check_journal(state)
    deploy.check_state(host, True, '', 'plan')
    live = [entry for entry in deploy.operations(deploy.journal(state)) if entry['state'] == 'live']
    deploy.require(live, 'nothing is open or in doubt, but the journal names no release that is live')
    print('Nothing is open or in doubt. Last good release:', live[-1]['deploy'], 'of', live[-1]['tool'])
except (deploy.Refusal, OSError) as error:
    print('Wrong:', error)
END
)
```

Right: the first text, with the release that `releases/README.md` names last. If something is open or in doubt, close it with the **old** program first and begin again. If the journal is missing, or names no release that is live, stop: the host file probably names another state directory than the one of this site. **Way back:** nothing changed.

### 4. The packages of the live functions are there (reads)

```sh
(cd "$NEXT" && python3 -B - "$HOST_FILE" <<'END'
import sys
from tools import deploy
known = deploy.knowledge(deploy.host_file(sys.argv[1]))
for name, entries in known.functions['approved'].items():
    for f in entries:
        try:
            known.package(name, f)
            print(name, f['runtime'], f['package'], 'is there')
        except deploy.Refusal as error:
            print(name, f['runtime'], f['package'], error)
END
)
```

Right: for each function, the entry that is live says `is there`. If it says that the directory must be one that only its owner can change: `chmod go-w` for the directory `packages` of the host file. These are the entries with `provided.al2`; of `version` it is the one that begins with `a432303b`. The entry of `version` with `nodejs24.x` is needed only for step 9 and 10:

```sh
(cd "$NEXT" && npm ci --ignore-scripts --prefix functions && python3 -m tools.pack_functions configuration/functions.json --host "$HOST_FILE" --commit "$COMMIT" --output "$NEXT.packages")
```

It must print exactly the digest of the configuration (local; `npm ci` loads the packages from the npm registry). Copy `$NEXT.packages/DIGEST.zip` into the approved directory. Leave the older files `NAME.zip` there: the way back needs them. **Way back:** take the copied files away again.

### 5. The new program sees the live site (reads)

```sh
"$NEXT/sitepub" check --config "$NEXT/configuration/publisher.json" --host "$HOST_FILE"
(cd "$NEXT" && python3 -I tools/deploy.py plan --host "$HOST_FILE")
```

Right: **both refuse** with `no kept state of deploy DEPLOY; look at the site, then use sitepub adopt --live DEPLOY`, and DEPLOY is the release of step 3. So the token works, the site is the right one, and nothing is known yet. `the sandbox may not read …` means that `sandbox.read` or `npmCache` in the host file names a part of the state, the packages or the clone: correct the host file. Any other text: stop. **Way back:** nothing changed.

### 6. The new programs in one step (local)

```sh
mv "$PROGRAMS" "$PROGRAMS.before" && mv "$NEXT" "$PROGRAMS"
```

Right: `"$PROGRAMS/sitepub"` shows `adopt` in its usage. **Way back,** also after steps 7 to 9:

```sh
mv "$PROGRAMS" "$NEXT" && mv "$PROGRAMS.before" "$PROGRAMS"
```

The old programs read the journal with the new lines without a complaint, and do not look at the states. **But after step 7 they must not write into this journal any more:** each new line carries a check of its bytes, theirs have none, and the new programs call a line without it behind a new one damaged. So if you go back after step 7 and publish or roll back with the old programs, the new ones need `sitepub resolve --live DEPLOY --mend-journal` the next time, `times.unclearWait` after the last line of the old ones. A look with them (`plan`, `check`) writes nothing.

### 7. Take over the live deploy (local)

Look at the site first: this is your word that it is good.

```sh
sitepub adopt --live DEPLOY
```

Right: one line for each of the four functions, `version` with the package `a432303b…`, then `Accepted: DEPLOY`. **From this line on, the old programs must not write into this journal,** see the way back in step 6. It writes `good/DEPLOY.DIGEST.json` (`DIGEST` is the SHA-256 of its content), four packages and one line in the journal, and sends nothing. **Way back:** step 6; the state may stay, nobody else reads it. **From here on there is no rollback behind this deploy,** because nobody kept a state of the one before. If the live site had a mistake, the way would be a corrected release. If it answers that the deploy is from before `site.oldestDeploy`, stop: then the wrong site is live.

### 8. Check (reads)

```sh
sitepub check
```

Right: either `N files are correct`, or `Refused: FILE: other bytes than planned`, if a complete website build has replaced a file of the last release of `sitepub` since then. Both come only after the live deploy was compared with its kept state, files and functions. Wrong: every text with `kept state`, `function` or `doubt`. **Way back:** nothing changed.

### 9. A first plan with both programs (reads)

```sh
sitepub plan --functions
(cd "$PROGRAMS" && python3 -I tools/deploy.py plan --host "$HOST_FILE")
rm "$STATE/STOP"    # local; only if the first two are right
sitepub watch --scope mip
```

Without `--publish`, `watch` changes nothing on the site. But with `STOP` gone, the next pass of a schedule runs. It publishes no waiting report by itself: `adopt` in step 7 was a decision about what is live, so it raises an alarm, and a person uses `publish --scope mip` once. If nothing waits, the same comes with the first new report. Right:

- The first shows one change, `~ version`, from `a432303b…` to the new package with `nodejs24.x`, and a fingerprint.
- The second prints a plan. Its `previous` is DEPLOY, `counts.newVsLiveDigests` is 0, and `functions` has the four live entries.
- The last says `Nothing new.` or shows the plan of the next reports, with a line `Not released: function version`.

**Way back:** put `STOP` back as in step 1, then step 6. If all three are right, the pause is over.

### If a step after 6 ends in the middle

Nothing is lost: every message names its way out, and the way out is `resolve --live DEPLOY` with the program that the message names, `sitepub` or `tools/deploy.py`, see "At the keyboard" in `DEPLOYER-DESIGN.md`. It takes further options only when a message names them: `--as-served` if the live deploy is good, but other than planned, or if nobody can compare it, `--back-despite FUNCTION` if a function is not approved any more or missing before its time, `--mend-journal` for a damaged line of the journal, `--new-journal` for a journal that is too large, and `--clock-is-right` for a line with a time in the future.

### 10. The first new publication: `version` (writes, needs its own approval)

Pause as in step 1. Then, with the fingerprint of step 9:

```sh
sitepub draft   --functions --confirm FINGERPRINT
sitepub publish --functions --confirm FINGERPRINT
```

Right: `Draft: …`, then `Live: NEW, before: DEPLOY`. After it, `/.netlify/functions/version` answers as before. If the check fails, the program goes back to DEPLOY by itself and raises an alarm. **Way back later:** `sitepub rollback`, as long as no other release came on top. It says before the request what it changes, here `Function version gets package a432303b…, an older entry`, and compares the site with the kept state afterwards. Keep `$PROGRAMS.before` and the files `NAME.zip` until a market report and an overlay or a website build went through with the new programs.
