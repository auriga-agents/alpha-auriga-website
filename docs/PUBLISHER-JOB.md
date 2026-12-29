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
| `stopped` | exit code 3, or a stop file | at once, and again for each new stop file |
| `broken` | every other end, the time limit, a changed or missing file | at once |

"If it stays" and "for a while" are `patienceSeconds`. Until the all-clear, each kind of result is told once, so a fault that comes and goes sends no message each minute. A message that could not be sent is tried again after `retrySeconds`.

## Settings

`configuration/publisher-job.example.json` shows the private file, and `configuration/publisher-job.schema.json` explains each field. There are no default values. The private file names a person's address, so it stays outside the repository. `limitSeconds` must be longer than the longest release: a pass that is ended in the middle leaves a release in doubt, and the publisher then asks for a person.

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

Never end the LaunchAgent while a pass may publish. First stop the publisher, then the job:

1. Write a reason with the time into the stop file of the publisher (`STOP` in its state directory). The next pass sends one message with this reason, so this also shows that the messages arrive.
2. Wait until `state` shows **this** reason, and `told` is not empty. `"kind": "stopped"` alone is not enough: it can be an older stop, while a pass that began before your file still publishes. When your reason is there, that pass is over and no later one publishes.
3. `launchctl bootout "gui/$(id -u)/LABEL"`.
4. Exchange the copy, write its new digest into the private file, and start the job again as above. To remove the job, delete the file of the LaunchAgent instead.
5. Remove the stop file. The all-clear comes when the passes were good for `patienceSeconds.fine`.

## What it does not see

- If the job itself does not start, or if its private file is damaged, nobody gets a message. The command `state` then says `late` or fails, so the daily report must call it.
- If the disk is full, the job cannot remember what it has told. It then ends with an error and sends nothing; `state` says `late`. Only a log that cannot be written holds nothing back.
- A message counts as sent when the program that sends it ends with 0. Nobody checks that it was read.
- The digest protects against a change by mistake, not against somebody who may write as this user. A copy that is exchanged while a pass begins or runs is noticed by the next pass.
- After the time limit the publisher is ended, but not the programs that it has started itself (Quarto, npm, Git). They run without the token and end by themselves.
- A stop file and a private file that are not plain files count as `broken`. A file system that does not answer blocks the pass; `state` then says `late`.
