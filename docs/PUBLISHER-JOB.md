# The page publisher on a schedule

`tools/publisher_job.py` starts one pass of `sitepub watch` each time a LaunchAgent calls it, and sends a message if a person has to look. It decides nothing about pages: that stays in `cmd/sitepub`. This repository installs no job.

## What it does in one pass

1. It compares the program, its settings and itself with the digest in the private configuration. A changed copy never starts.
2. It runs the publisher with a time limit and only the variables that the configuration names.
3. It looks for the stop file. The publisher ends with 0 as long as this file exists, so its exit code alone would tell of an alarm once and then look good for ever.
4. It writes down the result, and tells a person if it is time.

| Result | Cause | Message |
|---|---|---|
| `fine` | exit code 0, no stop file | none; the all-clear, if somebody was told and all passes were good for a while |
| `refused` | exit code 1, for example without a network | if it stays |
| `busy` | exit code 75, another release runs | if it stays |
| `stopped` | exit code 3, or a stop file | at once, and again for each new or rewritten stop file |
| `broken` | every other end, the time limit, a changed or missing file | at once |

"If it stays" and "for a while" are `patienceSeconds`. Until the all-clear, each kind of result is told once, so a fault that comes and goes sends no message each minute. A message that could not be sent stays owed, also if all is well again, and is tried again after `retrySeconds`. Until then no other message is sent either, so "at once" can become that long. One is sent in each pass, and after a failure the next one has its turn, so a text that is never accepted holds back no other. If the job ends during a message, the message can come twice.

**Answers of `watch` that need a person** end with exit code 3 and a stop file (in a dry run only with the code), so the message comes at once and has the way out in it:

| Answer | What to do |
|---|---|
| `a person has decided what is live, … so nothing is published by itself` | it comes after each `rollback`, `resolve` and `adopt`, also after the automatic way back, for each scope whose branch has something that is not live. The next step is either `plan --scope` and `publish --scope`, or a change of the branch. If it says `another source than the live one`: `publish` with `--page FILE`, or change the branch |
| `the kept state of deploy … is missing, and only it says what must be live …` | look at the site, then `resolve --live DEPLOY --as-served` with the live deploy that it names; `publish --scope` does not end it |
| `line … of the journal is damaged` | look at the site, then `resolve --live DEPLOY --mend-journal`. It refuses until `times.unclearWait` has passed since the journal was written last, and says how many seconds are left. Nothing reminds you: run it again then |
| `the journal has … bytes, and … are possible` | look at the site, then `resolve --live DEPLOY --new-journal` |
| `no line of the journal named a kept state, so its times protect nothing any more` | look at the functions that it names; the state is in `set-aside` |

The rest is in "At the keyboard" in `DEPLOYER-DESIGN.md`. `resolve` and `publish` of `sitepub` work beside a stop file. Remove it last: the next pass then shows whether the cause is gone.

## Settings

`configuration/publisher-job.example.json` shows the private file, and `configuration/publisher-job.schema.json` explains each field. There are no default values. The private file names a person's address, so it stays outside the repository; its `$schema` is the full path of the schema in the copy. `limitSeconds` must be longer than the longest release: a pass that is ended in the middle leaves a release in doubt, and the publisher then asks for a person.

Leave `--publish` out of `arguments` for a trial: then every pass is a dry run.

## Install (needs its own approval)

```sh
JOB=…      # the private configuration, for example a copy of the example with your values
COPY=…     # copy.directory in it: a clone at the reviewed commit, with sitepub built in it
AGENT=…    # the file of the LaunchAgent in ~/Library/LaunchAgents, with the name of its label

/usr/bin/python3 -I "$COPY/tools/publisher_job.py" digest --config "$JOB"    # goes into copy.digest
/usr/bin/python3 -I "$COPY/tools/publisher_job.py" pass --config "$JOB"      # one pass by hand
/usr/bin/python3 -I "$COPY/tools/publisher_job.py" state --config "$JOB"     # "kind": "fine"
/usr/bin/python3 -I "$COPY/tools/publisher_job.py" agent --config "$JOB" > "$AGENT"
launchctl bootstrap "gui/$(id -u)" "$AGENT"
```

`digest` prints what is there. It proves nothing about the review: run it on a copy that you have just made from the reviewed commit.

## Pause, exchange, remove

Never end the LaunchAgent while a pass may publish: that leaves a release in doubt. First stop the publisher, then the job. Nobody releases by hand from the copy meanwhile.

1. Write a reason with the time into the stop file of the publisher, in its state directory. `set -C` refuses if the file is there already:

   ```sh
   (umask 077; set -C; echo "$(date -u +%FT%TZ) pause for the exchange of the publisher" > "$STATE/STOP")
   ```

   If it refuses, stop here: the file can be an alarm of the publisher. Somebody has to look into its cause first; never write over it and never remove it as a part of this procedure.
2. Wait for the message with this reason. It shows that the messages arrive.
3. Wait until `state` shows exactly this reason and nothing beside it, `told` is not empty, and `owed` is empty. `"kind": "stopped"` alone is not enough: it can be an older stop, while a pass that began before your file still publishes. When your reason is there, that pass is over, and every later one ends at the stop file. If there is more text, the publisher has said something beside it, for example an alarm: look into it first.
4. `launchctl bootout "gui/$(id -u)/LABEL"`.

**Exchange:** first compare `state.stop` in the settings of the old and the new copy, and `state` in the private host file. If one of them changes, the new copy would not see your stop file: then make it at the new place, too. Put the new copy in place and write its digest into the private file. Run one `pass` by hand while the stop file is still there: it ends with 1, and `state` shows exactly your reason again. Then load the LaunchAgent as above, and wait until `passed` in `state` is younger than that: now the LaunchAgent has made a pass, too. Check that the stop file still has your reason, and remove it. The next pass is `fine`, and the all-clear comes when all passes were good for `patienceSeconds.fine`; until then `state` still ends with 1.

**Remove:** delete the file of the LaunchAgent. No all-clear comes then. Leave the stop file until another way of publishing takes over.

## What it does not see

- If the job itself does not start, or if its private file is damaged, nobody gets a message. The command `state` then says `late` or fails, so the daily report must call it.
- If the disk is full, the job cannot remember what it has told. It then ends with an error and sends nothing; `state` says `late`. Only a log that cannot be written holds nothing back.
- Some lines of a good pass are only in `state` and in the log: that the journal will soon be full, that half a line at its end was cut off, that the kept states could not be tidied up, and that nobody knows the content of an older release. A full journal is an alarm.
- A message counts as sent when the program that sends it ends with 0. Nobody checks that it was read.
- The digest protects against a change by mistake, not against somebody who may write as this user. A copy that is exchanged while a pass begins or runs is noticed by the next pass.
- After the time limit the publisher is ended, but not the programs that it has started itself (Quarto, npm, Git). They run without the token and end by themselves.
- A stop file and a private file that are not plain files count as `broken`. A file system that does not answer blocks the pass; `state` then says `late`.
