package main

import (
	"bytes"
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
	auto    bool // started by watch: the stop file counts until the last moment
}

// States of a release in the journal. "started" and "created" are open: the next run first reads what is live.
const (
	started    = "started"
	created    = "created"
	live       = "live" // published and read back
	rolledBack = "rolled-back"
	abandoned  = "abandoned" // never became live
	unclear    = "unclear"   // a person has to look; only rollback still takes it
)

type record struct {
	Time     time.Time         `json:"time"`
	Tool     string            `json:"tool"`
	Action   string            `json:"action"`
	State    string            `json:"state"`
	Deploy   string            `json:"deploy,omitempty"`
	Previous string            `json:"previous,omitempty"`
	Commit   string            `json:"commit,omitempty"`
	Print    string            `json:"fingerprint,omitempty"`
	Manifest string            `json:"manifest,omitempty"` // digest of the complete file and function list
	Scope    string            `json:"scope,omitempty"`
	Tree     string            `json:"tree,omitempty"`
	Sources  map[string]string `json:"sources,omitempty"`
	Files    map[string]string `json:"files,omitempty"` // new and replaced files
	Note     string            `json:"note,omitempty"`
}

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
	file, err := os.OpenFile(a.stateFile(a.config.State.Lock), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0o600)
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
	return func() { file.Close() }, nil
}

// readState reads a file of the state directory without following a link.
func (a *app) readState(name string) ([]byte, error) {
	file, err := os.OpenFile(a.stateFile(name), os.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return io.ReadAll(file)
}

// writeState writes a file of the state directory to the disk. flags says how it opens the file.
func (a *app) writeState(name string, flags int, data []byte) error {
	file, err := os.OpenFile(a.stateFile(name), os.O_CREATE|os.O_WRONLY|syscall.O_NOFOLLOW|flags, 0o600)
	if err != nil {
		return err
	}
	defer file.Close()
	if _, err := file.Write(data); err != nil {
		return err
	}
	return file.Sync()
}

func (a *app) journal() ([]record, error) {
	data, err := a.readState(a.config.State.Journal)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var records []record
	for n, line := range bytes.Split(bytes.TrimSpace(data), []byte("\n")) {
		var r record
		if len(line) == 0 {
			continue
		}
		if err := json.Unmarshal(line, &r); err != nil {
			return nil, refuse("line %d of the journal is damaged", n+1)
		}
		records = append(records, r)
	}
	return records, nil
}

func (a *app) note(r record) error {
	r.Time, r.Tool = time.Now().UTC(), a.config.State.PageTool
	line, err := json.Marshal(r)
	if err != nil {
		return err
	}
	return a.writeState(a.config.State.Journal, os.O_APPEND, append(line, '\n'))
}

// openEntry returns the last release or rollback of a program if it has no result yet.
func openEntry(journal []record, tool string) *record {
	for i, r := range slices.Backward(journal) {
		if r.Tool == tool && r.Action != "draft" {
			if r.State == started || r.State == created {
				return &journal[i]
			}
			return nil
		}
	}
	return nil
}

// releases returns the live releases of a program that were not rolled back, oldest first.
func releases(journal []record, tool string) (result []record) {
	for _, r := range journal {
		if r.Tool != tool {
			continue
		}
		switch r.State {
		case live:
			result = append(result, r)
		case rolledBack:
			result = slices.DeleteFunc(result, func(x record) bool { return x.Deploy == r.Deploy })
		}
	}
	return result
}

// publishedSources returns the source digest of every published page.
func publishedSources(journal []record, tool string) map[string]string {
	sources := map[string]string{}
	for _, r := range releases(journal, tool) {
		for name, digest := range r.Sources {
			sources[name] = digest
		}
	}
	return sources
}

// stop halts watch until a person has removed the file.
func (a *app) stop(reason string) error {
	text := time.Now().UTC().Format(time.RFC3339) + " " + reason + "\n"
	if err := a.writeState(a.config.State.Stop, os.O_TRUNC, []byte(text)); err != nil {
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
	return strings.TrimSpace(string(data)), true // an unreadable stop file also stops
}

// alarm stops watch and reports.
func (a *app) alarm(format string, args ...any) error {
	err := alarmed(format, args...)
	a.stop(shorten(err, a.config.Limits.Message).Error())
	return err
}

// others refuses while the other program has a release without a result.
func (a *app) others(journal []record) error {
	if tool := a.config.State.OverlayTool; openEntry(journal, tool) != nil {
		return refuse("the last release of %s has no result yet; resolve it there first", tool)
	}
	return nil
}

// settle closes a release or rollback that an earlier run left open. It only reads what is live; it sends nothing. A
// release counts as live only with its complete list of files and functions and after a good read-back.
func (a *app) settle() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.others(journal); err != nil {
		return err
	}
	open := openEntry(journal, a.config.State.PageTool)
	if open == nil {
		return nil
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	closed := func(state, note string) error {
		open.State, open.Note = state, note
		return a.note(*open)
	}
	// The deploy that is live as long as nothing has happened.
	before := open.Previous
	if open.Action == "rollback" {
		before = open.Deploy
	}
	if current == before {
		if rest := a.config.Times.UnclearWait.Duration - time.Since(open.Time); rest > 0 {
			return refuse("the last %s has no clear result yet; try again in %s", open.Action, rest)
		}
		return closed(abandoned, "had no effect when a later run looked")
	}
	if open.Action == "rollback" && current == open.Previous {
		fmt.Fprintf(a.out, "The earlier rollback worked: %s is live.\n", current)
		return closed(rolledBack, "found live by a later run")
	}
	reason := fmt.Errorf("%s is live: %s", current, a.owner(current))
	if open.Action != "rollback" && (open.Deploy == "" || open.Deploy == current) {
		now, err := a.netlify.inventory(current)
		if err != nil {
			return err
		}
		if now.digest() != open.Manifest {
			reason = fmt.Errorf("%s is live and differs from the plan", current)
		} else if open.Deploy = current; true {
			if reason = a.readBack(a.config.Service.PublicAddress, open.Files, now.Files); reason == nil {
				fmt.Fprintf(a.out, "The earlier release is live as %s.\n", current)
				return closed(live, "found live by a later run")
			}
		}
	}
	return errors.Join(a.alarm("the last %s has no good result: %v", open.Action, reason), closed(unclear, reason.Error()))
}

// publish sends a confirmed plan: draft, read-back, production, read-back. The caller holds the site lock.
func (a *app) publish(p *plan) error {
	if len(p.Changes) == 0 {
		return refuse("nothing to publish")
	}
	if err := a.unmoved(p); err != nil {
		return err
	}
	files := map[string]string{}
	for _, c := range p.Changes {
		files[c.Path] = c.New
	}
	entry := record{Action: "draft", State: started, Previous: p.Previous, Commit: p.Commit, Print: p.Print, Manifest: p.Want.digest(),
		Scope: p.Scope, Tree: p.Tree, Sources: p.Sources, Files: files}
	if err := a.note(entry); err != nil {
		return err
	}
	// From here on every failure needs a person: watch must not start the same release again and again.
	if err := a.send(p, entry); err != nil {
		return a.alarm("%v", err)
	}
	return nil
}

func (a *app) unmoved(p *plan) error {
	current, err := a.netlify.published()
	if err == nil && current != p.Previous {
		return refuse("production moved from %s to %s; make a new plan", p.Previous, current)
	}
	return err
}

func (a *app) send(p *plan, entry record) error {
	times, service := a.config.Times, a.config.Service
	draft, err := a.deploy(p, true)
	if err != nil {
		return fmt.Errorf("draft: %w; the live site is unchanged", err)
	}
	fmt.Fprintf(a.out, "Draft: %s\n", draft)
	if err := a.readBack(strings.ReplaceAll(service.DraftAddress, "{deploy}", draft), entry.Files, p.Want.Files); err != nil {
		return fmt.Errorf("read-back of the draft: %w; the live site is unchanged", err)
	}
	if err := a.unmoved(p); err != nil {
		return err
	}
	if reason, ok := a.stopped(); ok && a.auto {
		return fmt.Errorf("stopped before the release: %s", reason)
	}
	// A draft has other variables for the functions, so production gets its own deploy of the same files.
	entry.Action = "publish"
	if err := a.note(entry); err != nil {
		return err
	}
	made, err := a.netlify.create(p.Want, false, p.Previous)
	entry.Deploy = made.ID
	if err == nil {
		entry.State = created
		if err = a.note(entry); err == nil {
			err = a.netlify.upload(made, p.Want, p.files, p.packages)
		}
	}
	// Whatever the answer was: only the live deploy tells what happened. Nothing is sent a second time.
	current, found := a.await(entry, p.Previous)
	if !found {
		return alarmed("no clear result of the release (%v); live now: %s; the next run reads it again", err, current)
	}
	entry.Deploy, entry.State = current, live
	fmt.Fprintf(a.out, "Live: %s, before: %s\n", current, p.Previous)
	if err := a.netlify.finished(current, p.Want, times.DeployWait.Duration, times.DeployPause.Duration); err != nil {
		return a.undo(entry, err)
	}
	if err := a.readBack(service.PublicAddress, entry.Files, p.Want.Files); err != nil {
		return a.undo(entry, err)
	}
	return a.note(entry)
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
					return id, err == nil && now.digest() == entry.Manifest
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
	if err := a.restore(entry, reason.Error()); err != nil {
		if journal, failed := a.journal(); failed == nil {
			if open := openEntry(journal, a.config.State.PageTool); open != nil && open.Action != "rollback" {
				entry.State, entry.Note = unclear, reason.Error() // the rollback did not even start
				err = errors.Join(err, a.note(entry))
			}
		}
		return alarmed("the release failed its check (%v) and was not rolled back: %v", reason, err)
	}
	return alarmed("the release failed its check (%v); %s is live again", reason, entry.Previous)
}

// restore puts the replaced deploy back, only if the own one is live.
func (a *app) restore(entry record, why string) error {
	if !deployRule.MatchString(entry.Deploy) || !deployRule.MatchString(entry.Previous) || entry.Deploy == entry.Previous {
		return refuse("no release to roll back")
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if current != entry.Deploy {
		return refuse("%s is live, not the own release %s: %s", current, entry.Deploy, a.owner(current))
	}
	var info deploy
	if err := a.netlify.get("/deploys/"+entry.Previous, &info); err != nil {
		return err
	}
	if info.ID != entry.Previous || info.Site != a.config.Site.ID || info.State != "ready" || info.Context != "production" {
		return refuse("%s is not a finished production deploy", entry.Previous)
	}
	// Both must be on the disk before the request: a lost answer or a crash must not hide the rollback.
	if err := a.stop("rollback of " + entry.Deploy); err != nil {
		return refuse("no rollback without a stop file: %v", err)
	}
	entry.Action, entry.State, entry.Note = "rollback", started, why
	if err := a.note(entry); err != nil {
		return err
	}
	sent := a.netlify.restore(entry.Previous)
	if now, ok := a.await(record{Deploy: entry.Previous}, entry.Deploy); !ok {
		return alarmed("rollback without a clear result (%v); live now: %s", sent, now)
	}
	entry.State = rolledBack
	return a.note(entry)
}

// owner says which program made a deploy, so that a person uses the right rollback.
func (a *app) owner(deploy string) string {
	journal, err := a.journal()
	if err != nil {
		return err.Error()
	}
	for _, r := range slices.Backward(journal) {
		if r.Deploy == deploy {
			return "it belongs to " + r.Tool + "; use the rollback of " + r.Tool
		}
	}
	return "the journal does not name the program that made it"
}

// rollback undoes the last release of this program and stops watch, which would publish it again. It also takes a
// release that never got a clear result, if exactly that one is live.
func (a *app) rollback() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.others(journal); err != nil {
		return err
	}
	if open := openEntry(journal, a.config.State.PageTool); open != nil && open.Action == "rollback" {
		// Never send the same request again before its result is clear.
		if err := a.settle(); err != nil {
			return err
		}
		if journal, err = a.journal(); err != nil || journal[len(journal)-1].State == rolledBack {
			return err
		}
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	all := releases(journal, a.config.State.PageTool)
	for _, r := range slices.Backward(journal) {
		if r.Tool != a.config.State.PageTool || r.Action == "draft" {
			continue
		}
		if r.Action == "publish" && r.State != live && r.State != abandoned {
			if r.Deploy == "" {
				if now, err := a.netlify.inventory(current); err == nil && now.digest() == r.Manifest {
					r.Deploy = current
				}
			}
			if r.Deploy == current {
				all = append(all, r)
			}
		}
		break // only the last one
	}
	if len(all) == 0 {
		return refuse("the journal has no release of this program; %s is live: %s", current, a.owner(current))
	}
	last := all[len(all)-1]
	if err := a.restore(last, "rollback command"); err != nil {
		return err
	}
	fmt.Fprintf(a.out, "Live again: %s\n", last.Previous)
	return nil
}

// readBack opens the files over HTTPS and compares status, bytes, markers and local links. all has every file that the
// site should serve. A new file can need a moment, so failed ones are read again until the time is over.
func (a *app) readBack(base string, files, all map[string]string) error {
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
func (a *app) readPages(base string, pages, all map[string]string) error {
	links := map[string]bool{}
	for name, html := range pages {
		s := a.config.scopeOf(name)
		if err := a.config.checkLinks(html, name, all, s != nil); err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		tokens, err := tokenize(html, s != nil)
		if err != nil {
			return err
		}
		found, err := references(tokens, s != nil)
		if err != nil {
			return err
		}
		for _, r := range found {
			if t, err := resolve(r.url, name, a.config.Site.Domain); err == nil && t.path != "" {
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
	for link := range links {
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

// checkPublic opens the files of the last release, or of all releases of this program.
func (a *app) checkPublic(everything bool) error {
	journal, err := a.journal()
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
	files := map[string]string{}
	for _, r := range all {
		for name, digest := range r.Files {
			files[name] = digest
		}
	}
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	now, err := a.netlify.inventory(current)
	if err != nil {
		return err
	}
	if err := a.readBack(a.config.Service.PublicAddress, files, now.Files); err != nil {
		return err
	}
	fmt.Fprintf(a.out, "%d files are correct on %s.\n", len(files), a.config.Service.PublicAddress)
	return nil
}

// watch is one pass of the automatic path: it publishes the new pages of a scope if the branch has any.
func (a *app) watch(name string, send bool) error {
	if reason, ok := a.stopped(); ok {
		fmt.Fprintf(a.out, "Stopped: %s\nTo lift this, look into the cause and then remove %s\n", reason, a.stateFile(a.config.State.Stop))
		return nil
	}
	var err error
	if a.netlify, err = connect(a.config, send); err != nil {
		return err
	}
	a.auto = true
	scope := a.config.Scopes[name]
	if scope == nil {
		return refuse("the configuration has no scope %q", name)
	}
	repo := a.repository()
	head, err := repo.pushed(a.config.Repository.Remote, a.config.Repository.Branch)
	if err != nil {
		return err
	}
	if send {
		if err := a.settle(); err != nil {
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
	tree, err := repo.tree(head, strings.TrimSuffix(scope.Source, "/"))
	if err != nil {
		return err
	}
	// Every release that touched the scope counts, also a correction by hand: its commit must still be in the branch,
	// and its files must still be live.
	published, last := map[string]string{}, ""
	for _, r := range releases(journal, a.config.State.PageTool) {
		touched := r.Scope == name
		for file, digest := range r.Files {
			if strings.HasPrefix(file, scope.Prefix) {
				touched, published[file] = true, digest
			}
		}
		if !touched {
			continue
		}
		if ok, err := repo.contains(head, r.Commit); err != nil || !ok {
			return errors.Join(refuse("the branch no longer has the published commit %s", r.Commit), err)
		}
		if r.Scope == name {
			last = r.Tree
		}
	}
	if len(published) > 0 {
		current, err := a.netlify.published()
		if err != nil {
			return err
		}
		now, err := a.netlify.inventory(current)
		if err != nil {
			return err
		}
		for _, file := range slices.Sorted(maps.Keys(published)) {
			if now.Files[file] == published[file] {
				continue
			}
			report := alarmed
			if send {
				report = a.alarm
			}
			return report("the published file %s is not live any more; %s is live: %s", file, current, a.owner(current))
		}
	}
	if last != "" && last == tree {
		fmt.Fprintln(a.out, "Nothing new.")
		return nil
	}
	if tree == "" {
		fmt.Fprintln(a.out, "Nothing new.")
		return nil
	}
	p, err := a.plan(selection{commit: head, scope: name})
	if err != nil {
		return err
	}
	a.show(p)
	if len(p.Changes) == 0 || !send {
		return nil
	}
	return a.publish(p)
}

func (a *app) show(p *plan) {
	added, replaced, unchanged := p.counts()
	fmt.Fprintf(a.out, "Commit %s, shell %s, live %s\nNew %d, replaced %d, unchanged %d\n", p.Commit, p.Shell, p.Previous, added, replaced, unchanged)
	for _, c := range p.Changes {
		mark := "+"
		if c.Old != "" {
			mark = "~"
		}
		fmt.Fprintf(a.out, "%s %s\n", mark, c.Path)
	}
	fmt.Fprintf(a.out, "Fingerprint %s\n", p.Print)
}
