package main

import (
	"bytes"
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"time"
)

type app struct {
	config  config
	netlify *netlify
	web     *http.Client // reads public pages, without the token
	out     io.Writer
	auto    bool     // started by watch: the stop file counts until the last moment
	despite []string // --back-despite: what a person allows for these functions in this run. Only resolve takes several

	// Only for resolve, with the word of a person, see mend.go.
	held         *draft
	clockIsRight bool

	told  map[string]bool // lines that this run has written already, see tell
	moved []string        // the states that this run has moved because no line names them, see moveFormer

	// What this computer knows, see know.
	states []kept            // good and pending ones
	wrong  []wrongState      // files that cannot be trusted
	lines  map[string]record // the line of the journal that names the state of a deploy
}

func (a *app) may(name string) bool { return slices.Contains(a.despite, name) }

// excused is the form of --back-despite in the journal.
func (a *app) excused() string { return strings.Join(a.despite, ",") }

// stateFile is a file that tools/deploy.py shares.
func (a *app) stateFile(name string) string { return filepath.Join(a.config.host.State, name) }

func (a *app) repository() repository {
	t := a.config.Times
	return repository{a.config.host.Repository, runner{limit: t.Git.Duration, exit: t.ChildExit.Duration}}
}

// lock takes the site lock. The system releases it when the process ends.
func (a *app) lock() (release func(), err error) {
	if err := os.MkdirAll(a.config.host.State, 0o700); err != nil {
		return nil, err
	}
	file, err := a.config.openState(a.config.State.Lock, os.O_CREATE|os.O_RDWR)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(file.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		file.Close()
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return nil, errBusy
		}
		return nil, err
	}
	return func() {
		// Close alone frees the lock only when nobody has a copy of the file: a child process has one until its program runs.
		syscall.Flock(int(file.Fd()), syscall.LOCK_UN)
		file.Close()
	}, nil
}

// readState reads a file of the state directory without following a link.
func (a *app) readState(name string) ([]byte, error) {
	file, err := a.config.openState(name, os.O_RDONLY)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return a.config.limited(file, name)
}

// journalBytes reads the whole journal. Its size is checked only once, at the start, see measure: a run that has begun may
// always write how it ends.
func (a *app) journalBytes() (data []byte, written time.Time, err error) {
	file, err := a.config.openState(a.config.State.Journal, os.O_RDONLY)
	if err != nil {
		return nil, written, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, written, err
	}
	data, err = io.ReadAll(file)
	return data, info.ModTime(), err
}

// appendLine adds a line to the journal, as a whole or not at all. The beginning of a last line was never written: every step
// comes only after its line is on the disk. A whole one that has lost its end since this run has read it gets its end back: nothing
// takes it away, and the run can still write how it ends. The caller holds the site lock.
func (a *app) appendLine(line []byte) error {
	step("write " + a.config.State.Journal)
	file, err := a.config.openState(a.config.State.Journal, os.O_CREATE|os.O_RDWR|os.O_APPEND)
	if err != nil {
		return err
	}
	defer file.Close()
	data, err := io.ReadAll(file)
	if err != nil {
		return err
	}
	size := int64(len(data))
	line = append(line, '\n')
	if whole := int64(len(wholeLines(data))); wholeRule.Match(data[whole:]) {
		fmt.Fprintln(a.out, "The last line of the journal had lost its end, and gets it back")
		line = append([]byte("\n"), line...)
	} else if whole < size {
		if err := file.Truncate(whole); err != nil {
			return err
		}
		fmt.Fprintf(a.out, "The journal ended in the middle of a line; these %d bytes were never valid and are gone now\n", size-whole)
		size = whole
	}
	_, err = file.Write(line)
	if err = cmp.Or(err, file.Sync()); err != nil {
		return errors.Join(err, file.Truncate(size), file.Sync())
	}
	return nil
}

// wholeLines leaves out a last line that has no end.
func wholeLines(data []byte) []byte { return data[:bytes.LastIndexByte(data, '\n')+1] }

func (a *app) journal() ([]record, error) {
	if a.held != nil {
		return slices.Clone(a.held.records), nil
	}
	data, _, err := a.journalBytes()
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	records, _, lost := a.config.readJournal(data)
	if len(lost) > 0 {
		return nil, damaged(a.config.damageIn(data, lost))
	}
	return records, nil
}

func (a *app) note(r record) error {
	r.Time, r.Tool = time.Now().UTC(), a.config.State.PageTool
	line, err := r.line()
	if err != nil {
		return err
	}
	if a.held != nil { // it goes to the disk at the end
		a.held.lines, a.held.records, a.held.added = append(a.held.lines, line), append(a.held.records, r), a.held.added+1
		return nil
	}
	return a.appendLine(line)
}

// stop halts watch until a person has removed the file.
func (a *app) stop(reason string) error {
	text := time.Now().UTC().Format(time.RFC3339) + " " + reason + "\n"
	if err := a.replaceFile(a.config.State.Stop, []byte(text)); err != nil {
		fmt.Fprintf(a.out, "Cannot write the stop file: %v\n", err)
		return err
	}
	fmt.Fprintf(a.out, "watch is stopped now. To lift this, look into the cause and then remove %s\n", a.stateFile(a.config.State.Stop))
	return nil
}

func (a *app) stopped() (string, bool) {
	data, err := a.readState(a.config.State.Stop)
	if errors.Is(err, os.ErrNotExist) {
		return "", false
	}
	if err != nil { // it stops all the same
		return err.Error(), true
	}
	return strings.TrimSpace(string(data)), true
}

// alarm stops watch and reports.
func (a *app) alarm(format string, args ...any) error {
	err := alarmed(format, args...)
	a.stop(shorten(err, a.config.Limits.Message).Error())
	return err
}

// others refuses while the other program has a release without a result.
func (a *app) others(journal []record) error {
	open := openEntry(journal, a.config.State.OverlayTool)
	if open == nil {
		return nil
	}
	way := "look at the site, then use its rollback or resolve"
	if open.Action == actionRollback {
		way = "look at the site; start the same rollback again, or use its resolve only if the site is good"
	}
	return refuse("the last %s of %s has no result yet; %s", open.Action, open.Tool, way)
}

// clear refuses while the state of the site is not certain: an entry without a result, or one that a person still has to
// look at. Nothing may call such a site good or build on it.
func (a *app) clear(journal []record, current string) error {
	if err := a.others(journal); err != nil {
		return err
	}
	if open := openEntry(journal, a.config.State.PageTool); open != nil {
		return refuse("the last %s has no result yet; a run that may publish reads it", open.Action)
	}
	if r := doubtful(journal, ""); r != nil {
		way := "resolve" // a rollback closes the entry only if its own deploy is live
		if r.Deploy == current {
			way = "rollback or resolve"
		}
		return refuse("the site is in doubt since a %s of %s (%s); %s is live; look at the site, then use %s of %s", r.Action, r.Tool, r.Note, current, way, r.Tool)
	}
	return nil
}

// settle closes the releases and rollbacks that an earlier run left open. It only reads what is live; it sends nothing.
func (a *app) settle() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.others(journal); err != nil {
		return err
	}
	var problems error
	for {
		open := openEntry(journal, a.config.State.PageTool)
		if open == nil {
			return problems
		}
		current, err := a.netlify.published()
		if err != nil {
			return errors.Join(problems, err)
		}
		if err := a.claim(journal, open, current); err != nil {
			return errors.Join(problems, err)
		}
		closed, err := a.close(open, current)
		if problems = errors.Join(problems, err); !closed {
			return problems
		}
		if journal, err = a.journal(); err != nil {
			return errors.Join(problems, err)
		}
	}
}

// claim gives an open release without an ID the live deploy, if that is not the one from before, the journal does not name
// who made it, and it has exactly the files and functions of this release. Otherwise somebody else could have made it.
func (a *app) claim(journal []record, open *record, current string) error {
	if open.Action != actionPublish || open.Deploy != "" || current == open.Previous || maker(journal, current) != "" {
		return nil
	}
	now, err := a.netlify.inventory(current)
	var other unapproved
	if errors.As(err, &other) || err == nil && (now.digest() != open.Manifest || settingsDigest(now.Entries) != open.Settings) {
		return nil
	}
	if err != nil {
		return err
	}
	open.Deploy, open.State, open.Note = current, created, "found live; the answer with the ID was lost"
	return a.note(*open)
}

// before returns the deploy that is live as long as a release or rollback had no effect.
func (r record) before() string {
	if r.Action == actionRollback {
		return r.Deploy
	}
	return r.Previous
}

// tooEarly refuses while a request without an effect can still have one. The clock was compared before: an entry with a time
// in the future is from another clock, and nobody waits for it.
func (a *app) tooEarly(open *record, current string) error {
	if wholeSeconds(open.Time).After(time.Now()) {
		return nil
	}
	if rest := a.config.Times.UnclearWait.Duration - time.Since(open.Time); current == open.before() && rest > 0 {
		return refuse("the last %s has no clear result yet; try again in %s", open.Action, rest)
	}
	return nil
}

// close gives an open release or rollback the state that the live deploy shows. A release counts as live only with its
// complete list of files and functions, as its pending state has them, and after a good read-back. Without this state nobody
// knows what was planned.
func (a *app) close(open *record, current string) (closed bool, err error) {
	journal, err := a.journal()
	if err != nil {
		return false, err
	}
	if err := a.checkClock(journal, time.Now()); err != nil {
		return false, err
	}
	if err := a.tooEarly(open, current); err != nil {
		return false, err
	}
	end := func(state, note string) (bool, error) {
		open.State, open.Note = state, note
		var err error
		if state == unclear { // whatever is there could still be needed
			err = a.note(*open)
		} else {
			err = a.finish(*open, current)
		}
		return err == nil, err
	}
	if current == open.before() {
		if open.Action == actionRollback {
			a.tell(fromNowOn)
		}
		return end(abandoned, "had no effect when a later run looked")
	}
	if open.Action == actionRollback && current == open.Previous {
		if err := a.lookBack(*open); err != nil {
			var other notAsKept
			if !errors.As(err, &other) {
				return false, err
			}
			open.State = unclear
			return true, a.doubtBack(*open, err)
		}
		fmt.Fprintf(a.out, "The earlier rollback worked: %s is live.\n", current)
		a.tell(fromNowOn)
		return end(rolledBack, "found live by a later run")
	}
	reason := fmt.Errorf("%s is live: %s", current, a.owner(journal, current))
	if open.Action == actionPublish && current == open.Deploy {
		now, err := a.netlify.inventory(current)
		want, lost := a.config.stateOf(*open)
		var other unapproved
		if errors.As(err, &other) {
			reason = fmt.Errorf("%s is live and differs from the plan: %w", current, err)
		} else if err != nil {
			return false, err
		} else if lost != nil {
			reason = fmt.Errorf("%s is live, and nobody knows what was planned: %w", current, lost)
		} else if now.digest() != want.inventory().digest() || settingsDigest(now.Entries) != settingsDigest(want.Functions) {
			reason = fmt.Errorf("%s is live and differs from the plan", current)
		} else if reason = a.verify(a.config.Service.PublicAddress, open.Files, want.inventory()); reason == nil {
			if err := a.stillLive(current); err != nil {
				return false, err
			}
			fmt.Fprintf(a.out, "The earlier release is live as %s.\n", current)
			open.Note = "found live by a later run"
			if err := a.keepLive(*open); err != nil {
				return false, concern{err}
			}
			open.State = live
			return true, nil
		}
	}
	alarm := a.alarm("the last %s has no good result: %v", open.Action, reason)
	closed, err = end(unclear, reason.Error())
	return closed, errors.Join(alarm, err)
}

// publish sends a confirmed plan: draft, read-back, production, read-back. The caller holds the site lock.
func (a *app) publish(p *plan) error {
	entry, err := a.draft(p)
	requested := false
	if err == nil {
		requested, err = a.send(p, entry)
	}
	// From the first request for production on, every failure needs a person. watch also stops itself after a failed draft:
	// it must not start the same release again and again.
	var sent alarm
	if err != nil && (requested || a.auto && errors.As(err, &sent)) {
		return a.alarm("%v", err)
	}
	return err
}

// draft makes a draft of a confirmed plan and checks it. It changes nothing that is live and never stops watch. A failure
// after the first request is an alarm.
func (a *app) draft(p *plan) (entry record, err error) {
	if len(p.Changes) == 0 && len(p.Functions) == 0 {
		return entry, refuse("nothing to publish")
	}
	if err := a.unmoved(p); err != nil {
		return entry, err
	}
	files := map[string]string{}
	for _, c := range p.Changes {
		files[c.Path] = c.New
	}
	entry = record{Action: actionDraft, State: started, Previous: p.Previous, Commit: p.Commit, Print: p.Print, Manifest: p.Want.digest(), Settings: settingsDigest(p.Want.Entries),
		Scope: p.Scope, Tree: p.Tree, Sources: p.Sources, Files: files, Despite: p.Despite}
	if err := a.note(entry); err != nil {
		return entry, err
	}
	draft, err := a.deploy(p, true)
	if err != nil {
		return entry, alarmed("draft: %v; the live site is unchanged", err)
	}
	fmt.Fprintf(a.out, "Draft: %s\n", draft)
	if err := a.verify(strings.ReplaceAll(a.config.Service.DraftAddress, "{deploy}", draft), entry.Files, p.Want); err != nil {
		return entry, alarmed("read-back of the draft: %v; the live site is unchanged", err)
	}
	if err := a.unmoved(p); err != nil {
		return entry, alarmed("%v", err)
	}
	return entry, nil
}

// stillLive looks once more after a read-back: the pages could be those of a deploy that came in between.
func (a *app) stillLive(deploy string) error {
	current, err := a.netlify.published()
	if err == nil && current != deploy {
		return refuse("%s was live, and during the read-back %s came; look at the site again", deploy, current)
	}
	return err
}

func (a *app) unmoved(p *plan) error {
	current, err := a.netlify.published()
	if err == nil && current != p.Previous {
		return refuse("production moved from %s to %s; make a new plan", p.Previous, current)
	}
	return err
}

// send makes the production deploy of a plan that was good as a draft. requested says that a request for it went out.
func (a *app) send(p *plan, entry record) (requested bool, err error) {
	if reason, ok := a.stopped(); ok && a.auto {
		return false, alarmed("stopped before the release: %s", reason)
	}
	// A draft has other variables for the functions, so production gets its own deploy of the same files.
	entry.Action = actionPublish
	if entry.Good, err = a.prepare(p); err != nil {
		return false, alarmed("%v; the live site is unchanged", err)
	}
	if err := a.note(entry); err != nil {
		return false, alarmed("%v; the live site is unchanged", err)
	}
	return true, a.release(p, entry)
}

func (a *app) release(p *plan, entry record) error {
	times := a.config.Times
	made, err := a.netlify.create(p.Want, false, p.Previous)
	if err == nil { // an ID from an answer that was refused proves nothing
		entry.Deploy, entry.State = made.ID, created
		if err := a.note(entry); err != nil {
			return alarmed("%s was created and could not be written into the journal: %v", made.ID, err)
		}
		err = a.netlify.upload(made, p.Want, p.files, p.packages)
	}
	// Whatever the answer was: only the live deploy tells what happened. Nothing is sent a second time.
	current, found := a.await(entry, p.Previous)
	if !found {
		return alarmed("no clear result of the release (%v); live now: %s; the next run reads it again", err, current)
	}
	if entry.Deploy == "" { // the answer with the ID was lost; without the ID a rollback would not close this entry
		entry.Deploy, entry.State = current, created
		if err := a.note(entry); err != nil {
			return alarmed("%s is live and could not be written into the journal: %v", current, err)
		}
	}
	fmt.Fprintf(a.out, "Live: %s, before: %s\n", current, p.Previous)
	if err := a.netlify.finished(current, p.Want, times.DeployWait.Duration, times.DeployPause.Duration); err != nil {
		return a.undo(entry, err)
	}
	if err := a.verify(a.config.Service.PublicAddress, entry.Files, p.Want); err != nil {
		return a.undo(entry, err)
	}
	if err := a.stillLive(current); err != nil {
		return err // the entry stays open, and the next run reads what is live
	}
	return a.keepLive(entry)
}

// deploy creates a draft, uploads and compares it with the plan.
func (a *app) deploy(p *plan, draft bool) (string, error) {
	made, err := a.netlify.create(p.Want, draft, p.Previous)
	if err != nil {
		return "", err
	}
	if err := a.netlify.upload(made, p.Want, p.files, p.packages); err != nil {
		return "", err
	}
	if err := a.netlify.finished(made.ID, p.Want, a.config.Times.DeployWait.Duration, a.config.Times.DeployPause.Duration); err != nil {
		return "", err
	}
	return made.ID, a.unmoved(p)
}

// await reads the live deploy until it is the one of this release. Without an ID the complete inventory decides.
func (a *app) await(entry record, previous string) (current string, found bool) {
	for end := time.Now().Add(a.config.Times.DeployWait.Duration); ; time.Sleep(a.config.Times.DeployPause.Duration) {
		if id, err := a.netlify.published(); err == nil {
			current = id
			if id == entry.Deploy {
				return id, true
			}
			if id != previous {
				if entry.Deploy == "" {
					now, err := a.netlify.inventory(id)
					return id, err == nil && now.digest() == entry.Manifest && settingsDigest(now.Entries) == entry.Settings
				}
				return id, false // another release
			}
		}
		if time.Now().After(end) {
			if current == "" {
				current = "unknown"
			}
			return current, false
		}
	}
}

// undo restores the replaced deploy after a failed check, and always reports an alarm.
func (a *app) undo(entry record, reason error) error {
	if err := a.restore(entry, reason.Error(), a.running(entry)); err != nil {
		var back wentBack
		if errors.As(err, &back) {
			return alarmed("the release failed its check (%v); %v", reason, err)
		}
		if journal, unread := a.journal(); unread == nil {
			if open := openEntry(journal, a.config.State.PageTool); open != nil && open.Action != actionRollback {
				entry.State, entry.Note = unclear, reason.Error() // the rollback did not even start
				err = errors.Join(err, a.note(entry))
			}
		}
		return alarmed("the release failed its check (%v) and was not rolled back: %v", reason, err)
	}
	return alarmed("the release failed its check (%v); %s is live again", reason, entry.Previous)
}

// restore puts the replaced deploy back, only if the own one is live. now is what that one has, see running.
func (a *app) restore(entry record, why string, now *inventory) error {
	if !deployRule.MatchString(entry.Deploy) || !deployRule.MatchString(entry.Previous) || entry.Deploy == entry.Previous {
		return refuse("no release to roll back")
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if current != entry.Deploy {
		journal, err := a.journal()
		return errors.Join(refuse("%s is live, not the own release %s: %s", current, entry.Deploy, a.owner(journal, current)), err)
	}
	var info deploy
	if err := a.netlify.get("/deploys/"+entry.Previous, &info); err != nil {
		return err
	}
	if info.ID != entry.Previous || info.Site != a.config.Site.ID || info.State != "ready" || info.Context != "production" {
		return refuse("%s is not a finished production deploy", entry.Previous)
	}
	if err := a.config.recent(info); err != nil {
		return err
	}
	for _, line := range a.changesBack(now, a.netlify.kept[entry.Previous]) {
		fmt.Fprintln(a.out, line)
	}
	// Both must be on the disk before the request: a lost answer or a crash must not hide the rollback.
	if err := a.stop("rollback of " + entry.Deploy); err != nil {
		return refuse("no rollback without a stop file: %v", err)
	}
	entry.Action, entry.State, entry.Note, entry.Good = actionRollback, started, why, "" // the state is not of this entry
	if err := a.note(entry); err != nil {
		return err
	}
	sent := a.netlify.restore(entry.Previous)
	if now, ok := a.await(record{Deploy: entry.Previous}, entry.Deploy); !ok {
		return alarmed("rollback without a clear result (%v); live now: %s", sent, now)
	}
	if err := a.lookBack(entry); err != nil {
		var other notAsKept
		if errors.As(err, &other) {
			return a.doubtBack(entry, err)
		}
		return wentBack{alarmed("%s is live again, but it could not be compared with its kept state: %v; the next run looks again", entry.Previous, err)}
	}
	entry.State = rolledBack
	if err := a.finish(entry, entry.Previous); err != nil {
		return err
	}
	a.tell(fromNowOn)
	return nil
}

// fromNowOn is what every decision of a person and every rollback says, see waits. tools/deploy.py has the same text.
const fromNowOn = "From now on watch publishes nothing new of a scope by itself, until a person has used publish --scope for it"

// A wentBack error is an alarm after a rollback: the deploy that should come back is live.
type wentBack struct{ error }

func (w wentBack) Unwrap() error { return w.error }

// A notAsKept error says that a deploy is not what its kept state says, or that a function does not answer as it should.
type notAsKept struct{ error }

func (n notAsKept) Unwrap() error { return n.error }

// lookBack compares the deploy that a rollback has put live with its kept state, and asks its functions: nobody knows
// whether Netlify brings everything back. Another error than notAsKept says nothing about the deploy.
func (a *app) lookBack(back record) error {
	if despite := a.despite; back.Despite != "" { // the person of that run allowed it
		a.despite = strings.Split(back.Despite, ",")
		defer func() { a.despite = despite }()
	}
	if err := a.know(); err != nil {
		return err
	}
	now, err := a.netlify.inventory(back.Previous)
	var other unapproved
	if errors.As(err, &other) {
		return notAsKept{err}
	}
	if err != nil {
		return err
	}
	if err := a.verify(a.config.Service.PublicAddress, nil, now); err != nil {
		return notAsKept{err}
	}
	return a.stillLive(back.Previous)
}

// doubtBack closes a rollback whose deploy is live and not as it was kept: a person has to look. The release that it took
// away was live, so nothing of it is still to come.
func (a *app) doubtBack(back record, reason error) error {
	journal, err := a.journal()
	for _, r := range operations(journal) {
		if r.Tool == a.config.State.PageTool && r.Action == actionPublish && r.Deploy == back.Deploy && r.open() {
			r.State, r.Note = unclear, "it was live, and a rollback took it away"
			err = errors.Join(err, a.note(r))
		}
	}
	back.State, back.Note = unclear, "not as it was kept: "+reason.Error()
	err = errors.Join(err, a.note(back))
	return errors.Join(wentBack{a.alarm("%s is live again, but it is not as it was kept: %v", back.Previous, reason)}, err)
}

// running returns what the deploy of a release has: as the service shows it, or else as it was planned. nil: nobody knows.
func (a *app) running(r record) *inventory {
	if now, err := a.netlify.inventory(r.Deploy); err == nil {
		return &now
	}
	if one, err := a.config.stateOf(r); err == nil {
		now := one.inventory()
		return &now
	}
	return nil
}

// changesBack says in words what the site gets when a kept deploy takes the place of the live one.
func (a *app) changesBack(now *inventory, back kept) (lines []string) {
	names := slices.Sorted(maps.Keys(back.Functions))
	if now == nil {
		return []string{"Nobody knows what the live deploy has. Afterwards these functions run: " + strings.Join(names, ", ")}
	}
	other, come, gone := 0, 0, 0
	for name, digest := range back.Files {
		if old, there := now.Files[name]; !there {
			come++
		} else if old != digest {
			other++
		}
	}
	for name := range now.Files {
		if _, there := back.Files[name]; !there {
			gone++
		}
	}
	lines = append(lines, fmt.Sprintf("This rollback changes: %d other files, %d come back, %d go", other, come, gone))
	for name := range now.Entries {
		if _, there := back.Functions[name]; !there {
			names = append(names, name)
		}
	}
	for _, name := range slices.Sorted(slices.Values(names)) {
		old, runs := now.Entries[name]
		f, returns := back.Functions[name]
		what := "comes back with package " + f.Package
		switch {
		case !returns:
			lines = append(lines, "Function "+name+" goes")
			continue
		case runs && old.same(f):
			continue
		case runs && old.Package == f.Package:
			what = "gets other settings"
		case runs:
			what = "gets package " + f.Package
		}
		switch at := slices.IndexFunc(a.config.Functions.Approved[name], f.same); {
		case at > 0:
			what += ", an older entry"
		case at < 0 && a.config.isRemoved(name, f):
			what += ", which stands in removed"
		case at < 0:
			what += ", which is not approved any more"
		}
		lines = append(lines, "Function "+name+" "+what)
	}
	if len(lines) == 1 {
		lines = append(lines, "No function changes")
	}
	return lines
}

// owner says which program made a deploy, so that a person uses the right rollback.
func (a *app) owner(journal []record, deploy string) string {
	if tool := maker(journal, deploy); tool != "" {
		return "it belongs to " + tool + "; use the rollback of " + tool
	}
	return "the journal does not name the program that made it"
}

// mayReturn checks a way back before a person takes it. For a release that fails its check, the plan has decided it. stops
// says that the function of --back-despite does not run any more afterwards: a person allowed that already when this release
// was made, and it is live without a result. So its own pending state does not protect this one function. running is what is
// live now, or nil.
func (a *app) mayReturn(journal []record, release record, current string) (running *inventory, stops bool, err error) {
	if err := a.know(); err != nil {
		return nil, false, err
	}
	if err := a.sound(current); err != nil {
		return nil, false, err
	}
	now := time.Now()
	if err := a.checkClock(journal, now); err != nil {
		return nil, false, err
	}
	live := map[string]function{}
	if running = a.running(release); running != nil {
		live = running.Entries
	}
	// What this release promised does not protect it from going back, as long as the deploy before keeps the same function
	// for a time that is still to come. The plan has allowed that already.
	if back := a.netlify.kept[release.Previous].Functions; release.inDoubt() && release.Deploy == current {
		for i, s := range a.states {
			if s.print != release.Print || s.print == "" {
				continue
			}
			a.states[i].Functions = maps.Clone(s.Functions)
			maps.DeleteFunc(a.states[i].Functions, func(name string, f function) bool {
				old, there := back[name]
				return there && old.KeepUntil.After(now) && old.Schedule == f.Schedule
			})
		}
	}
	name, lifted := a.excused(), false
	if name != "" && release.Despite == name && release.inDoubt() && release.Deploy == current {
		for i, s := range a.states {
			if s.print == release.Print && guarded([]kept{s}, name, now) {
				a.states[i].Functions, lifted = maps.Clone(s.Functions), true
				delete(a.states[i].Functions, name)
			}
		}
	}
	if err := a.wayBack(release.Previous, nil, live, lifted); err != nil {
		return nil, false, err
	}
	back := a.netlify.kept[release.Previous].Functions
	if _, err := a.packages(back); err != nil {
		return nil, false, err
	}
	_, there := back[name]
	_, err = a.netlify.inventory(release.Previous) // rule 8
	return running, lifted && !there, err
}

// rollback undoes the last release of this program and stops watch, which would publish it again. It also takes a
// release that never got a clear result, if exactly that one is live. If another one is live, it refuses.
func (a *app) rollback() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.others(journal); err != nil {
		return err
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if r := doubtful(journal, a.config.State.OverlayTool); r != nil {
		return refuse("the site is in doubt since a %s of %s (%s); look at the site, put a good deploy live if this one is wrong, then use %s", r.Action, r.Tool, r.Note, a.command(actionResolve, current))
	}
	// Never send a request before the result of the last one is clear. Below a closed rollback, its release can be open.
	for open := openEntry(journal, a.config.State.PageTool); open != nil; open = openEntry(journal, a.config.State.PageTool) {
		if err := a.claim(journal, open, current); err != nil {
			return err
		}
		if open.Action == actionPublish && open.Deploy == current {
			break // this one goes back now
		}
		if closed, err := a.close(open, current); err != nil || !closed || open.State == rolledBack {
			return err
		}
		if open.Action == actionPublish {
			return refuse("the last release never became live, so nothing was taken back; another rollback takes back the one before it")
		}
		if journal, err = a.journal(); err != nil {
			return err
		}
	}
	if journal, err = a.journal(); err != nil {
		return err
	}
	// Never go on to an older release by itself: a person first says what the live deploy is.
	for _, r := range operations(journal) {
		if r.Tool == a.config.State.PageTool && r.State == unclear && r.Deploy != current {
			return refuse("the %s of %s is in doubt (%s), and %s is live, so nothing was taken back; look at the site, then use %s",
				r.Action, cmp.Or(r.Deploy, "a deploy without an ID"), r.Note, current, a.command(actionResolve, current))
		}
	}
	for _, r := range slices.Backward(operations(journal)) {
		if r.Tool != a.config.State.PageTool || r.Action != actionPublish || r.State == rolledBack {
			continue
		}
		running, stops, err := a.mayReturn(journal, r, current)
		if err != nil {
			return err
		}
		r.Despite = a.excused()
		if err := a.restore(r, "rollback command", running); err != nil {
			return err
		}
		fmt.Fprintf(a.out, "Live again: %s\n", r.Previous)
		if stops {
			fmt.Fprintf(a.out, "Function %s does not run any more.\n", a.excused())
		}
		return nil
	}
	return refuse("the journal has no release of this program; %s is live: %s", current, a.owner(journal, current))
}

// A word has the options of resolve.
type word struct{ asServed, mends, anew, clock bool }

// resolve closes what is open or in doubt with the word of a person, who names the live deploy after looking at the
// site. It is the way out that always works, so it refuses only what is wrong with the live deploy itself. It sends nothing
// to the hosting service. The live deploy has a kept state afterwards, and files that cannot be trusted are moved away.
func (a *app) resolve(named string, options word) error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if current != named {
		return refuse("%s is live, not %s", current, named)
	}
	confirmed := false
	if options.clock {
		if confirmed, err = a.confirmClock(journal); err != nil {
			return err
		}
	}
	if err := a.checkClock(journal, time.Now()); err != nil {
		return err
	}
	if err := a.tooEarlyToMend(); err != nil {
		return err
	}
	line, described := a.lines[current]
	_, found := a.netlify.kept[current]
	unfinished := func(tool string) *record {
		if open := openEntry(journal, tool); open != nil {
			return open
		}
		return doubtful(journal, tool)
	}
	own, theirs := unfinished(a.config.State.PageTool), unfinished(a.config.State.OverlayTool)
	// Without a kept state only the program that made the release knows what the live deploy should be. But a damaged line could
	// have been the result of a release of either program, so mending closes everything.
	closes := theirs != nil && found || a.mends()
	if own == nil && !closes {
		if theirs != nil {
			return refuse("the site is in doubt since a %s of %s; resolve it there", theirs.Action, theirs.Tool)
		}
		if len(a.wrong) == 0 && found == described && options == (word{}) && len(a.despite) == 0 {
			return refuse("nothing is open or in doubt")
		}
	}
	if own != nil && own.open() {
		if err := a.tooEarly(own, current); err != nil {
			return err
		}
		if err := a.claim(journal, own, current); err != nil {
			return err
		}
		if journal, err = a.journal(); err != nil {
			return err
		}
	}
	if closes && theirs != nil && theirs.open() {
		if err := a.tooEarly(theirs, current); err != nil {
			return err
		}
	}
	one, difference, err := a.accept(journal, current, options.asServed, options.asServed)
	if err != nil {
		return err
	}
	needed := a.breaks(one.Functions)
	for _, name := range a.despite {
		if !slices.Contains(needed, name) {
			fmt.Fprintf(a.out, "--back-despite %s was not needed\n", name)
		}
	}
	word := acceptedAs(one)
	if len(needed) > 0 {
		word.Despite = strings.Join(needed, ",")
		word.Note += " despite the rules for " + strings.Join(needed, ", ")
	}
	if closes {
		word.Also = a.config.State.OverlayTool
	}
	if closes && theirs != nil {
		word.Note += "; it also closes the " + theirs.Action + " of " + theirs.Tool
	}
	if confirmed {
		word.ClockIsRight = true
		word.Note += "; the clock is right, and the times before this line do not count"
	}
	if difference != "" {
		fmt.Fprintf(a.out, "Accepted as it is served: %s\n", difference)
		word.Note += " as it is served: " + difference
	}
	if r := lastOperation(journal, current); r.Action == actionPublish && (difference != "" || r.inferred) { // from now on the files of the release are the served ones
		word.Files = map[string]string{}
		for name := range r.Files {
			if digest, there := one.Files[name]; there {
				word.Files[name] = digest
			}
		}
	}
	var put aside
	if a.mends() || a.held.anew {
		if put, err = a.planAside(); err != nil {
			return err
		}
		word.Note += put.note
	}
	touched := func(w wrongState) bool { return w.tool != a.config.State.OverlayTool || closes }
	for _, w := range a.wrong {
		if touched(w) {
			word.Note += a.config.lookAt(a.config.State.Good, w.file).note()
		}
	}
	word.Good = line.Good
	if !found || difference != "" {
		if word.Good, err = one.goodDigest(); err != nil {
			return err
		}
	}
	if err := a.note(word); err != nil { // only in the memory
		return err
	}
	if err := a.fits(); err != nil {
		return err
	}
	// Until here nothing on the disk has changed. Somebody could have put another deploy live in the meantime.
	if err := a.stillLive(current); err != nil {
		return err
	}
	// The deploy is live, with or without the package. But the next release needs it.
	for _, name := range slices.Sorted(maps.Keys(one.Functions)) {
		packages, missing := a.packages(map[string]function{name: one.Functions[name]})
		if missing != nil {
			fmt.Fprintf(a.out, "Before the next release: %v\n", missing)
		} else if err := a.config.savePackages(packages); err != nil {
			return err
		}
	}
	if a.mends() || a.held.anew {
		if err := a.putAside(put); err != nil {
			return err
		}
	}
	for _, w := range a.wrong {
		if !touched(w) {
			fmt.Fprintf(a.out, "Not touched, because %s still has to close its release: %v\n", w.tool, w.err)
			continue
		}
		// First the words, and then the change: after it, the times in this state protect nothing.
		fmt.Fprintf(a.out, "Not used any more: %v\n", w.err)
		a.config.lookAt(a.config.State.Good, w.file).say(a.out)
		place, err := a.config.setAside(w.file)
		if err != nil {
			return err
		}
		if place != "" {
			fmt.Fprintf(a.out, "The file is now %s\n", a.stateFile(place))
		}
	}
	if !found || difference != "" {
		if _, err := a.config.saveGood(one); err != nil {
			return err
		}
	}
	if err := a.endDraft(current, closes); err != nil {
		return err
	}
	a.tidy(current)
	fmt.Fprintf(a.out, "Accepted: %s\n", current)
	a.tell(fromNowOn)
	if journal, err := a.journal(); err == nil {
		a.nameUnknown(journal, current)
	}
	if theirs != nil && !closes {
		fmt.Fprintf(a.out, "The last %s of %s is still open or in doubt; use resolve once more\n", theirs.Action, theirs.Tool)
	}
	return nil
}

// readBack opens the files over HTTPS and compares status, bytes, markers and local links. all has every file that the
// site should serve. A new file can need a moment, so failed ones are read again until the time is over.
func (a *app) readBack(base string, files map[string]string, all inventory) error {
	open := make([]string, 0, len(files))
	for name := range files {
		open = append(open, name)
	}
	slices.Sort(open)
	pages := map[string]string{}
	for end := time.Now().Add(a.config.Times.ReadBackWait.Duration); ; time.Sleep(a.config.Times.ReadBackPause.Duration) {
		var last error
		open = slices.DeleteFunc(open, func(name string) bool {
			data, err := a.fetch(base, name)
			if err == nil && fileDigest(data) != files[name] {
				err = refuse("other bytes than planned")
			}
			if err != nil {
				last = fmt.Errorf("%s: %w", name, err)
				return false
			}
			if path.Ext(name) == "."+formatHTML {
				pages[name] = string(data)
			}
			return true
		})
		if last == nil {
			break
		}
		if time.Now().After(end) {
			return last
		}
	}
	return a.readPages(base, pages, all)
}

// readPages checks the content of served pages.
func (a *app) readPages(base string, pages map[string]string, all inventory) error {
	links := map[string]bool{}
	for _, name := range slices.Sorted(maps.Keys(pages)) { // always in the same order
		html, s := pages[name], a.config.scopeOf(name)
		if err := a.config.checkLinks(html, name, all, s != nil); err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		tokens, err := tokenize(html, s != nil)
		if err != nil {
			return err
		}
		found, err := a.config.references(tokens, s != nil)
		if err != nil {
			return err
		}
		for _, r := range found {
			if t, err := resolve(r.url, name, a.config.Site.Domain); err == nil && t.path != "" && !all.hasRoute(t.path) { // a function may take no GET
				links[a.config.served(t.path)] = true
			}
		}
		if s == nil {
			continue
		}
		digest := s.rules.digest.FindStringSubmatch(html)
		if digest == nil {
			continue
		}
		err = s.rules.checkMarkers(html, func(src string) ([]byte, error) { return a.fetch(base, path.Join(path.Dir(name), src)) })
		if err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		if landing := pages[s.landingPage]; landing != "" {
			link := strings.TrimSuffix(strings.TrimPrefix(name, s.Prefix), a.config.Site.IndexFile)
			if err := s.rules.checkLanding(landing, link, digest[1]); err != nil {
				return err
			}
		}
	}
	for _, link := range slices.Sorted(maps.Keys(links)) {
		if _, done := pages[link]; done {
			continue
		}
		if _, err := a.fetch(base, link); err != nil {
			return fmt.Errorf("a linked file: %s: %w", link, err)
		}
	}
	return nil
}

// fetch reads one public file, without the token.
func (a *app) fetch(base, name string) ([]byte, error) {
	address := strings.TrimSuffix(base, "/") + (&url.URL{Path: strings.TrimSuffix(name, a.config.Site.IndexFile)}).EscapedPath()
	res, err := a.web.Get(address)
	if err != nil {
		return nil, refuse("no answer")
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return nil, refuse("HTTP %d", res.StatusCode)
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, int64(a.config.Limits.File)+1))
	if err != nil || len(data) > a.config.Limits.File {
		return nil, refuse("incomplete answer")
	}
	return data, nil
}

// tell writes a line once in this run.
func (a *app) tell(text string) {
	if a.told == nil {
		a.told = map[string]bool{}
	}
	if !a.told[text] {
		fmt.Fprintln(a.out, text)
	}
	a.told[text] = true
}

// nameUnknown names each release whose content nobody knows, see operations.
func (a *app) nameUnknown(journal []record, current string) {
	for _, r := range operations(journal) {
		if r.inferred {
			a.tell("The content of release " + r.Deploy + " is not known, because the line with its result is lost; what is live comes from the kept state of " + current)
		}
	}
}

// checkPublic opens the files of the last release, or of all releases of this program.
func (a *app) checkPublic(everything bool) error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if err := a.clear(journal, current); err != nil {
		return err
	}
	now, err := a.known(current)
	if err != nil {
		return err
	}
	all := releases(journal, a.config.State.PageTool)
	if len(all) == 0 {
		return refuse("the journal has no release of this program")
	}
	if !everything {
		all = all[len(all)-1:]
	}
	a.nameUnknown(journal, current)
	files := map[string]string{}
	for _, r := range all {
		for name, digest := range r.Files {
			if files[name] = cmp.Or(digest, now.Files[name]); files[name] == "" { // unknown, and a later release took it away
				delete(files, name)
			}
		}
	}
	if err := a.verify(a.config.Service.PublicAddress, files, now); err != nil {
		return err
	}
	fmt.Fprintf(a.out, "%d files are correct on %s.\n", len(files), a.config.Service.PublicAddress)
	return nil
}

// watch is one pass of the automatic path. Nobody reads what it writes on a good day, so a state that it had to move is an
// alarm: the times in it protect nothing any more.
func (a *app) watch(name string, send bool) error {
	err := a.pass(name, send)
	if len(a.moved) == 0 {
		return err
	}
	text := "no line of the journal named a kept state, so its times protect nothing any more: " + strings.Join(a.moved, "; ") + "; look at the functions of the site"
	if err != nil {
		text = err.Error() + "; " + text
	}
	return a.alarm("%s", text)
}

// pass publishes the new pages of a scope if its branch has any.
func (a *app) pass(name string, send bool) error {
	if reason, ok := a.stopped(); ok {
		fmt.Fprintf(a.out, "Stopped: %s\nTo lift this, look into the cause and then remove %s\n", reason, a.stateFile(a.config.State.Stop))
		return nil
	}
	var err error
	if a.netlify, err = connect(a.config, send); err != nil {
		return err
	}
	a.auto = true
	report := alarmed
	if send {
		report = a.alarm
	}
	// Functions that are not the approved ones, a state that is missing, a damaged or full journal, and a rule that refuses need
	// a person: otherwise the reports would stop in silence.
	told := func(err error) error {
		functions, other := unapproved{}, concern{}
		if errors.As(err, &functions) || errors.As(err, &other) {
			return report("%v", err)
		}
		return err
	}
	if _, err := a.measure(false, false); err != nil {
		return told(err)
	}
	if err := a.know(); err != nil {
		return told(err)
	}
	scope := a.config.Scopes[name]
	if scope == nil {
		return refuse("the configuration has no scope %q", name)
	}
	repo := a.repository()
	head, err := repo.pushed(a.config.Repository.Remote, scope.Branch)
	if err != nil {
		return err
	}
	if send {
		if err := a.settle(); err != nil {
			return told(err)
		}
		if err := a.know(); err != nil {
			return err
		}
	}
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.others(journal); err != nil {
		return err
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if err := a.clear(journal, current); err != nil {
		return report("%v", err)
	}
	now, err := a.known(current)
	if err != nil {
		return told(err)
	}
	a.nameUnknown(journal, current)
	for _, name := range slices.Sorted(maps.Keys(now.Entries)) { // for example after a rollback
		if a.config.isRemoved(name, now.Entries[name]) {
			fmt.Fprintf(a.out, "Function %s runs and stands in removed; plan --functions takes it away\n", name)
		}
	}
	if send { // an earlier run may have ended before it did this
		if a.tidy(current); len(a.moved) > 0 {
			return nil
		}
	}
	tree, err := repo.tree(head, strings.TrimSuffix(scope.Source, "/"))
	if err != nil {
		return err
	}
	// Every release that touched the scope counts, also a correction by hand: its commit must still be in the branch. And what must
	// be live has to be there.
	last := ""
	for _, r := range releases(journal, a.config.State.PageTool) {
		if !r.touches(name, scope.Prefix) {
			continue
		}
		if ok, err := repo.contains(head, r.Commit); err != nil || !ok {
			return errors.Join(refuse("the branch %s no longer has the published commit %s", scope.Branch, r.Commit), err)
		}
		last = "" // a release of single pages: the directory of the scope before it says nothing about what is live now
		if r.Scope == name {
			last = r.Tree
		}
	}
	deploy, since := baseline(journal)
	decided, found := a.netlify.kept[deploy]
	if deploy != "" && !found {
		return report("the kept state of deploy %s is missing, and only it says what must be live since the last decision of a person, so nothing is published by itself; look at the site, then use resolve --live %s --as-served: only this ends it", deploy, current)
	}
	published := demanded(decided.Files, since, a.config.State.PageTool, scope.Prefix)
	for _, file := range slices.Sorted(maps.Keys(published)) {
		if now.Files[file] != published[file] {
			return report("the published file %s is not live any more; %s is live: %s", file, current, a.owner(journal, current))
		}
	}
	held := waits(journal, a.config.State.PageTool, name)
	why := "a person has decided what is live, or the journal has lost it, and no release of scope " + name + " has followed"
	// A branch without the directory of the scope is only empty as long as nothing of the scope is live. Behind that, the plan below
	// names what is missing, also if no release of the whole scope has put it there.
	empty := tree == ""
	for file := range now.Files {
		empty = empty && !strings.HasPrefix(file, scope.Prefix)
	}
	if empty || tree != "" && last == tree && !held {
		fmt.Fprintln(a.out, "Nothing new.")
		return nil
	}
	p, err := a.plan(selection{commit: head, scope: name})
	if other := (contradiction{}); held && errors.As(err, &other) { // a scope never changes a published report
		return report("%v; %s: look at the site, then change the branch, or publish the file with --page", err, why)
	}
	if err != nil {
		return told(err)
	}
	if held && len(p.Changes) == 0 {
		fmt.Fprintln(a.out, "Nothing new.")
		return nil
	}
	a.show(p)
	if held {
		var names []string
		for _, c := range p.Changes {
			names = append(names, c.Path)
		}
		return report("%s, so nothing is published by itself; look at the site, then use plan --scope %s: only publish --scope %s by a person ends this. If the files shall stay away, take them out of the branch. Not live as in the branch: %s",
			why, name, name, strings.Join(names, ", "))
	}
	if len(p.Changes) == 0 || !send {
		return nil
	}
	return a.publish(p)
}

func (a *app) show(p *plan) {
	added, replaced, unchanged := p.counts()
	if p.Commit == "" {
		fmt.Fprintf(a.out, "Functions, live %s\n", p.Previous)
	} else {
		fmt.Fprintf(a.out, "Commit %s, shell %s, live %s\nNew %d, replaced %d, unchanged %d\n", p.Commit, p.Shell, p.Previous, added, replaced, unchanged)
	}
	for _, f := range p.Functions {
		mark := "~"
		if f.Old == nil {
			mark = "+"
		} else if f.New == nil {
			mark = "-"
		}
		fmt.Fprintf(a.out, "%s %s\n", mark, f.Name)
		for _, one := range []struct {
			when  string
			entry *function
		}{{"old", f.Old}, {"new", f.New}} {
			if one.entry != nil {
				data, _ := json.Marshal(one.entry)
				fmt.Fprintf(a.out, "  %s %s\n", one.when, data)
			}
		}
	}
	for _, name := range slices.Sorted(maps.Keys(a.config.Functions.Approved)) {
		if f, there := p.Want.Entries[name]; !there || !f.same(a.config.Functions.Approved[name][0]) {
			fmt.Fprintf(a.out, "Not released: function %s; plan --functions shows its approved entry\n", name)
		}
	}
	back := a.netlify.kept[p.Previous].Functions
	if f, there := back[p.Despite]; there && !a.config.allows(a.states, p.Despite, f, time.Now()) {
		fmt.Fprintf(a.out, "If this release fails its check, function %s comes back with a package or settings that are not approved any more: --back-despite\n", p.Despite)
	} else if p.Despite != "" {
		fmt.Fprintf(a.out, "If this release fails its check, function %s stops: --back-despite\n", p.Despite)
	}
	for _, name := range slices.Sorted(maps.Keys(back)) {
		if _, there := p.Want.Entries[name]; !there && a.config.isRemoved(name, back[name]) {
			fmt.Fprintf(a.out, "If this release fails its check, function %s comes back, although it stands in removed\n", name)
		}
	}
	for _, c := range p.Changes {
		mark := "+"
		if c.Old != "" {
			mark = "~"
		}
		fmt.Fprintf(a.out, "%s %s\n", mark, c.Path)
	}
	for _, name := range p.brought {
		fmt.Fprintf(a.out, "Not part of the released website: %s\n", name)
	}
	for _, name := range p.unproven {
		fmt.Fprintf(a.out, "Live, and nobody knows whether from its source: %s; a release of this plan puts the source on record\n", name)
	}
	fmt.Fprintf(a.out, "Fingerprint %s\n", p.Print)
}
