//go:build go1.25

// The line above is for os.Root.Rename. go.mod stays at its version: it is a part of the packages of the functions in Go.

package main

import (
	"bytes"
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// keptFormat changes when an older program could misread a state.
const keptFormat = 1

// A kept state is what this computer still knows of a good release. Netlify does not know keepUntil and probe. It is made
// from named fields only, never from an answer of Netlify as a whole.
type kept struct {
	Format    int                 `json:"format"`
	Deploy    string              `json:"deploy"` // empty while the release has no result
	Previous  string              `json:"previous"`
	Time      time.Time           `json:"time"`
	Tool      string              `json:"tool"`
	Commit    string              `json:"commit"` // empty after a function release
	Files     map[string]string   `json:"files"`
	Functions map[string]function `json:"functions"` // complete entries

	print string // of a pending state: the fingerprint of its release
}

func (k kept) inventory() inventory {
	all := inventory{k.Files, map[string]string{}, k.Functions}
	for name, f := range k.Functions {
		all.Functions[name] = f.Package
	}
	return all
}

// complete says that no list of the state is null: written again, null stays null.
func (k kept) complete() bool {
	for _, f := range k.Functions {
		if f.Routes == nil || f.Limit == nil || f.Probe == nil || slices.ContainsFunc(f.Probe, func(p probe) bool { return p.Headers == nil || len(p.Bodies) == 0 }) {
			return false
		}
	}
	return k.Files != nil && k.Functions != nil
}

// settingsDigest covers package and settings of all functions, as the journal has it.
func settingsDigest(entries map[string]function) string {
	all := map[string]any{}
	for name, f := range entries {
		all[name] = f.shown()
	}
	return digestOf(all)
}

// A concern is a refusal that a person must hear about. In watch it is an alarm: otherwise the reports would stop in
// silence.
type concern struct{ error }

func (c concern) Unwrap() error { return c.error }

// step is called before every change on the disk. Only the tests use it, to end the program there.
var step = func(string) {}

func owned(info os.FileInfo, mode os.FileMode) bool {
	system, ok := info.Sys().(*syscall.Stat_t)
	return ok && int(system.Uid) == os.Geteuid() && info.Mode().Perm() == mode
}

// stateRoot opens the state directory. It is no link, and only its owner can use it.
func (c *config) stateRoot() (*os.Root, error) {
	info, err := os.Lstat(c.host.State)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() || !owned(info, 0o700) {
		return nil, refuse("the state directory must be a directory that only its owner can use")
	}
	top, err := os.OpenRoot(c.host.State)
	if err != nil {
		return nil, err
	}
	if opened, err := top.Stat("."); err != nil || !os.SameFile(info, opened) {
		top.Close()
		return nil, refuse("the state directory has changed")
	}
	return top, nil
}

// openState opens a file directly in the state directory, which tools/deploy.py shares.
func (c *config) openState(name string, flags int) (*os.File, error) {
	top, err := c.stateRoot()
	if err != nil {
		return nil, err
	}
	defer top.Close()
	return openOwn(top, name, flags)
}

// openOwn opens a file of the program: no link, only of the owner, and readable for nobody else. A pipe must not block.
func openOwn(dir *os.Root, name string, flags int) (*os.File, error) {
	private := func(info os.FileInfo) bool { return info.Mode().IsRegular() && owned(info, 0o600) }
	if info, err := dir.Lstat(name); err == nil && !private(info) {
		return nil, refuse("%s must be a regular file that only its owner can use", name)
	} else if err != nil && !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	file, err := dir.OpenFile(name, flags|syscall.O_NONBLOCK, 0o600)
	if err != nil {
		return nil, err
	}
	opened, err := file.Stat()
	if named, gone := dir.Lstat(name); err != nil || gone != nil || !private(opened) || !os.SameFile(named, opened) {
		file.Close()
		return nil, refuse("%s has changed", name)
	}
	if system, ok := opened.Sys().(*syscall.Stat_t); !ok || system.Nlink > 1 { // a change would also be one under the other name
		file.Close()
		return nil, refuse("%s has more than one name; make a copy under a temporary name and rename it", name)
	}
	return file, nil
}

// limited reads a whole file, but not more than the limit for one file.
func (c *config) limited(file io.Reader, name string) ([]byte, error) {
	return upTo(c.Limits.File, file, name)
}

func upTo(limit int, file io.Reader, name string) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(file, int64(limit)+1))
	if err == nil && len(data) > limit {
		err = refuse("%s is too large", name)
	}
	return data, err
}

// replaceFile puts a file of the state directory into its place as a whole, so that a full disk never takes anything from an
// older one.
func (a *app) replaceFile(name string, data []byte) error {
	top, err := a.config.stateRoot()
	if err != nil {
		return err
	}
	defer top.Close()
	unfinished := strings.ReplaceAll(a.config.State.Temporary, "{name}", name)
	step("write " + unfinished)
	if err := top.Remove(unfinished); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	file, err := top.OpenFile(unfinished, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	_, err = file.Write(data)
	if err = cmp.Or(err, file.Sync(), file.Close()); err != nil {
		top.Remove(unfinished)
		return err
	}
	step("rename " + unfinished)
	if err := top.Rename(unfinished, name); err != nil {
		return err
	}
	return syncDirectory(top)
}

// ownDirectory opens a directory of the program in the state directory. It follows no link.
func (c *config) ownDirectory(name string) (*os.Root, error) {
	top, err := c.stateRoot()
	if err != nil {
		return nil, err
	}
	defer top.Close()
	info, err := top.Lstat(name)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() || !owned(info, 0o700) {
		return nil, refuse("%s in the state directory must be a directory that only its owner can use", name)
	}
	dir, err := top.OpenRoot(name)
	if err != nil {
		return nil, err
	}
	if opened, err := dir.Stat("."); err != nil || !os.SameFile(info, opened) {
		dir.Close()
		return nil, refuse("%s in the state directory has changed", name)
	}
	return dir, nil
}

// readOwn reads a file that the program has written: no link, only of the owner, and readable for nobody else.
func (c *config) readOwn(directory, name string) ([]byte, error) {
	return c.readOwnUpTo(c.Limits.File, directory, name)
}

func (c *config) readOwnUpTo(limit int, directory, name string) ([]byte, error) {
	dir, err := c.ownDirectory(directory)
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	file, err := openOwn(dir, name, os.O_RDONLY)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return upTo(limit, file, name)
}

func syncDirectory(dir *os.Root) error {
	file, err := dir.Open(".")
	if err != nil {
		return err
	}
	defer file.Close()
	return file.Sync()
}

// writeOwn puts a file into its place as a whole: a temporary name, the disk, the right name, and the disk again.
func (c *config) writeOwn(directory, name string, data []byte) error {
	if err := os.Mkdir(filepath.Join(c.host.State, directory), 0o700); err != nil && !errors.Is(err, os.ErrExist) {
		return err
	}
	dir, err := c.ownDirectory(directory)
	if err != nil {
		return err
	}
	defer dir.Close()
	unfinished := strings.ReplaceAll(c.State.Temporary, "{name}", name)
	step("write " + unfinished)
	if err := dir.Remove(unfinished); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	file, err := dir.OpenFile(unfinished, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	step("fill " + unfinished)
	_, err = file.Write(data)
	if err = cmp.Or(err, file.Sync(), file.Close()); err != nil {
		dir.Remove(unfinished)
		return err
	}
	step("rename " + unfinished)
	if err := dir.Rename(unfinished, name); err != nil {
		return err
	}
	step("sync " + name)
	return syncDirectory(dir)
}

// goodFile is the name of a state. It has the digest of the content, so no state ever takes the place of another one: what an
// earlier one says about a time to come stays, also when a person accepts the same deploy again.
func (c *config) goodFile(deploy, digest string) string {
	return strings.NewReplacer("{deploy}", deploy, "{digest}", digest).Replace(c.State.GoodFile)
}

func (c *config) pendingFile(print string) string {
	return strings.ReplaceAll(c.State.PendingFile, "{fingerprint}", print)
}

func (c *config) packageFile(digest string) string {
	return strings.ReplaceAll(c.Functions.Package, "{package}", digest)
}

// hasForm says whether the program gives such a name to a file, also to one that is not finished.
func (c *config) hasForm(name string) bool {
	name = strings.TrimSuffix(name, strings.ReplaceAll(c.State.Temporary, "{name}", ""))
	parts := strings.Split(name, ".")
	for i, id := range parts {
		if deployRule.MatchString(id) && slices.ContainsFunc(parts[i:], func(digest string) bool { return sha256Rule.MatchString(digest) && name == c.goodFile(id, digest) }) || sha256Rule.MatchString(id) && (name == c.pendingFile(id) || name == c.packageFile(id)) {
			return true
		}
	}
	return false
}

// goodDigest is the digest of the state that saveGood would write.
func (k kept) goodDigest() (string, error) {
	data, err := json.Marshal(k)
	return sha(data), err
}

// saveGood writes the state of a good release and returns its digest for the journal.
func (c *config) saveGood(one kept) (string, error) {
	data, err := json.Marshal(one)
	if err != nil {
		return "", err
	}
	name := c.goodFile(one.Deploy, sha(data))
	if old, err := c.readOwn(c.State.Good, name); err == nil && bytes.Equal(old, data) {
		return sha(data), nil
	}
	return sha(data), c.writeOwn(c.State.Good, name, data)
}

// save writes a state and returns its digest for the journal.
func (c *config) save(name string, one kept) (string, error) {
	data, err := json.Marshal(one)
	if err != nil {
		return "", err
	}
	return sha(data), c.writeOwn(c.State.Good, name, data)
}

// savePackages keeps each package once.
func (c *config) savePackages(packages map[string][]byte) error {
	for _, name := range slices.Sorted(maps.Keys(packages)) {
		digest := sha(packages[name])
		if data, err := c.readOwn(c.State.Packages, c.packageFile(digest)); err == nil && sha(data) == digest {
			continue
		}
		if err := c.writeOwn(c.State.Packages, c.packageFile(digest), packages[name]); err != nil {
			return err
		}
	}
	return nil
}

// stateOf reads the state that a line of the journal names: the pending one as long as there is no result. It must have
// the digest of this line, and its content must be what the line says. A file that is not there is os.ErrNotExist. With an
// error the state is empty, so that nobody uses one that cannot be trusted.
func (c *config) stateOf(line record) (one kept, err error) {
	what, file, deploy := "the kept state of deploy "+line.Deploy, c.goodFile(line.Deploy, line.Good), line.Deploy
	if line.inDoubt() {
		what, file, deploy = "the pending state of the release "+cmp.Or(line.Deploy, "without an ID"), c.pendingFile(line.Print), ""
	}
	if line.Good == "" {
		return one, fmt.Errorf("%s: %w", what, os.ErrNotExist)
	}
	if !c.hasForm(file) {
		return one, refuse("%s has an unexpected name", what)
	}
	data, err := c.readOwn(c.State.Good, file)
	if err != nil {
		return one, fmt.Errorf("%s: %w", what, err)
	}
	if sha(data) != line.Good {
		return kept{}, refuse("%s is damaged", what)
	}
	if one, err = decodeState(data); err != nil {
		return kept{}, refuse("%s %v", what, err)
	}
	if one.Deploy != deploy || one.inventory().digest() != line.Manifest || settingsDigest(one.Functions) != line.Settings {
		return kept{}, refuse("%s is not the one that the journal describes", what)
	}
	return one, nil
}

// decodeState reads a state from its bytes. Written again it must give the same ones. So tools/deploy.py cannot have a field
// that this program does not know, or leave one out.
func decodeState(data []byte) (one kept, err error) {
	if json.Unmarshal(data, &one) != nil || one.Format != keptFormat {
		return kept{}, refuse("is damaged")
	}
	if again, err := json.Marshal(one); err != nil || !bytes.Equal(again, data) || !one.complete() {
		return kept{}, refuse("has another form than the one of this program")
	}
	return one, nil
}

// goodLines returns the last line of the journal for each deploy with a state, in the order of the journal.
func goodLines(journal []record) (lines []record) {
	for _, r := range journal {
		if r.Good != "" && (r.Action == actionPublish && r.State == live || r.State == accepted) {
			lines = append(slices.DeleteFunc(lines, func(old record) bool { return old.Deploy == r.Deploy }), r)
		}
	}
	return lines
}

// earlierLines returns the lines that name another state of a deploy than its last one, each state once. Such a state counts
// only for the times in it that are still to come.
func earlierLines(journal []record) (lines []record) {
	last, seen := map[string]string{}, map[string]bool{}
	for _, r := range goodLines(journal) {
		last[r.Deploy] = r.Good
	}
	for _, r := range journal {
		if r.Good != "" && (r.Action == actionPublish && r.State == live || r.State == accepted) && last[r.Deploy] != r.Good && !seen[r.Deploy+r.Good] {
			lines, seen[r.Deploy+r.Good] = append(lines, r), true
		}
	}
	return lines
}

// protects says whether a function of a state has to stay until a time that is still to come.
func (k kept) protects(now time.Time) bool {
	for _, f := range k.Functions {
		if f.KeepUntil.After(now) {
			return true
		}
	}
	return false
}

// pendingEntries returns the releases without a result that have a pending state.
func pendingEntries(journal []record) []record {
	return slices.DeleteFunc(operations(journal), func(r record) bool {
		return r.Action != actionPublish || !r.inDoubt() || r.Good == ""
	})
}

// A wrongState is a file that is there and cannot be trusted, or a pending state that is lost.
type wrongState struct {
	file string
	tool string // of the release without a result, if it is a pending state
	err  error
}

// know reads the kept states, and the pending ones of releases without a result. It refuses nothing by itself, because
// resolve needs a way out: sound and known do that. With the states, a function may be live that is not approved any more:
// one with its package in `removed` whose time is over, and those that --back-despite names.
func (a *app) know() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	n, now := a.netlify, time.Now()
	a.states, a.wrong, a.lines = nil, nil, map[string]record{}
	n.kept, n.leaving = map[string]kept{}, map[string][]function{}
	for _, line := range goodLines(journal) {
		a.lines[line.Deploy] = line
		one, err := a.config.stateOf(line)
		if errors.Is(err, os.ErrNotExist) {
			continue // an old one. The live deploy and a way back need theirs, and they say so
		}
		if err != nil {
			a.wrong = append(a.wrong, wrongState{a.config.goodFile(line.Deploy, line.Good), "", err})
			continue
		}
		a.states, n.kept[one.Deploy] = append(a.states, one), one
	}
	for _, line := range earlierLines(journal) {
		one, err := a.config.stateOf(line)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			a.wrong = append(a.wrong, wrongState{a.config.goodFile(line.Deploy, line.Good), "", err})
		} else if one.protects(now) {
			a.states = append(a.states, one)
		}
	}
	for _, r := range pendingEntries(journal) {
		one, err := a.config.stateOf(r)
		if err != nil {
			a.wrong = append(a.wrong, wrongState{a.config.pendingFile(r.Print), r.Tool, err})
			continue
		}
		one.print = r.Print
		a.states = append(a.states, one)
	}
	for _, s := range a.states {
		for name, f := range s.Functions {
			if a.may(name) || a.config.isRemoved(name, f) && !guarded(a.states, name, now) {
				n.leaving[name] = append(n.leaving[name], f)
			}
		}
	}
	return nil
}

// sound refuses if a state cannot be trusted: it could hide a time that rule 4 needs.
func (a *app) sound(current string) error {
	if len(a.wrong) == 0 {
		return nil
	}
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if _, found := a.netlify.kept[current]; !found && !lastOperation(journal, current).described() {
		return concern{refuse("%v; %s", a.wrong[0].err, a.blind(current))}
	}
	return concern{refuse("%v; look at the site, then use %s", a.wrong[0].err, a.command(actionResolve, current))}
}

// lastOperation returns the operation that says what a deploy should serve now, or an empty record. This is the last one that is no
// rollback: a rollback only names the deploy that it takes back. If this one says less than an earlier one, nobody falls back to the
// earlier one, because the lost result can have been another one than the plan.
func lastOperation(journal []record, deploy string) record {
	for _, r := range slices.Backward(operations(journal)) {
		if r.Deploy == deploy && r.Action != actionRollback {
			return r
		}
	}
	return record{}
}

// described says whether an operation has both digests of what its deploy should serve: of the files with the packages, and of the
// settings of the functions. Without them, and without a kept state, nobody can compare it.
func (r record) described() bool { return r.Manifest != "" && r.Settings != "" }

// known returns what the live deploy serves, after a comparison with its kept state. Without the state nobody knows
// whether a function is missing.
func (a *app) known(current string) (inventory, error) {
	if err := a.sound(current); err != nil {
		return inventory{}, err
	}
	one, found := a.netlify.kept[current]
	if !found {
		way := actionResolve
		if _, described := a.lines[current]; !described {
			way = "adopt"
		}
		return inventory{}, concern{refuse("no kept state of deploy %s; look at the site, then use %s", current, a.command(way, current))}
	}
	if _, err := a.packages(one.Functions); err != nil {
		return inventory{}, concern{err}
	}
	return a.netlify.inventory(current)
}

// prepare writes everything that a later run needs, before the first request for production.
func (a *app) prepare(p *plan) (string, error) {
	if err := a.config.savePackages(p.packages); err != nil {
		return "", err
	}
	return a.config.save(a.config.pendingFile(p.Print), kept{Format: keptFormat, Previous: p.Previous, Time: time.Now().UTC(), Tool: a.config.State.PageTool,
		Commit: p.Commit, Files: p.Want.Files, Functions: p.Want.Entries})
}

// keepLive writes the state of a release that is live and good, then says so in the journal.
func (a *app) keepLive(entry record) error {
	one, err := a.config.stateOf(entry)
	if err != nil {
		return err
	}
	one.Deploy = entry.Deploy
	if entry.Good, err = a.config.saveGood(one); err != nil {
		return err
	}
	entry.State = live
	return a.finish(entry, entry.Deploy)
}

// finish writes the result of an entry and tidies up. current is live now.
func (a *app) finish(entry record, current string) error {
	if err := a.note(entry); err != nil {
		return err
	}
	a.tidy(current)
	return nil
}

// tidy takes away what nobody needs any more. The release is good without it, so a failure is only a line.
func (a *app) tidy(current string) {
	if err := a.tidyUp(current); err != nil {
		fmt.Fprintf(a.out, "Cannot tidy up the kept states: %v\n", err)
	}
}

// tidyUp keeps the newest states of releases that nobody took back, those of the live deploy and of the one before, the one of the
// baseline (see baseline), the pending ones of releases without a result, all with a keepUntil that is still to come, and every package that one of them or the configuration names. If a
// state cannot be read, everything stays.
func (a *app) tidyUp(current string) error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	before := ""
	for _, r := range operations(journal) {
		if r.Deploy == current && r.Action != actionRollback {
			before = cmp.Or(r.Previous, before)
		}
	}
	states, packages := map[string]bool{}, map[string]bool{}
	for _, entries := range a.config.Functions.Approved {
		for _, f := range entries {
			packages[a.config.packageFile(f.Package)] = true
		}
	}
	lines, protects, now := goodLines(journal), map[string]bool{}, time.Now()
	for _, line := range lines {
		one, err := a.config.stateOf(line)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
		protects[line.Deploy] = one.protects(now)
	}
	// A release that was taken back does not count: otherwise some of them would push the way back of the live one out.
	newest, counted := map[string]bool{}, 0
	for _, line := range slices.Backward(lines) {
		newest[line.Deploy] = counted < a.config.State.GoodStates
		if !slices.ContainsFunc(operations(journal), func(r record) bool {
			return r.Deploy == line.Deploy && r.Action == actionPublish && r.State == rolledBack
		}) {
			counted++
		}
	}
	decided, _ := baseline(journal)
	lines = slices.DeleteFunc(lines, func(line record) bool {
		return !newest[line.Deploy] && line.Deploy != current && line.Deploy != decided && line.Deploy != before && !protects[line.Deploy]
	})
	for _, line := range earlierLines(journal) {
		one, err := a.config.stateOf(line)
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
		if one.protects(now) {
			lines = append(lines, line)
		}
	}
	for _, line := range append(lines, pendingEntries(journal)...) {
		if line.inDoubt() {
			states[a.config.pendingFile(line.Print)] = true
		} else {
			states[a.config.goodFile(line.Deploy, line.Good)] = true
		}
		one, err := a.config.stateOf(line)
		if err != nil && (line.inDoubt() || !errors.Is(err, os.ErrNotExist)) { // nobody knows which packages a lost pending state needs
			return err
		}
		for _, f := range one.Functions {
			packages[a.config.packageFile(f.Package)] = true
		}
	}
	// A state that no line names had a line that is missing as a whole, or a run ended before it wrote one. If a time in it is still
	// to come, it never goes in silence.
	unnamed, err := a.unnamed(journal)
	if err != nil {
		return err
	}
	for _, name := range unnamed {
		if one := a.config.lookAt(a.config.State.Good, name); one.matters() && !states[name] {
			if err := a.moveFormer(one); err != nil {
				return err
			}
		}
	}
	return cmp.Or(a.config.removeOthers(a.config.State.Good, states), a.config.removeOthers(a.config.State.Packages, packages))
}

// removeOthers takes the files of the program that are not needed from one of its directories.
func (c *config) removeOthers(directory string, needed map[string]bool) error {
	dir, err := c.ownDirectory(directory)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	defer dir.Close()
	list, err := dir.Open(".")
	if err != nil {
		return err
	}
	defer list.Close()
	names, err := list.Readdirnames(-1)
	if err != nil {
		return err
	}
	names = slices.DeleteFunc(names, func(name string) bool { return needed[name] || !c.hasForm(name) })
	if len(names) == 0 {
		return nil
	}
	for _, name := range slices.Sorted(slices.Values(names)) {
		step("remove " + name)
		if err := dir.Remove(name); err != nil {
			return err
		}
	}
	return syncDirectory(dir)
}

// setAside moves a file that cannot be trusted out of the way, so that a person can still look at it. It says where the
// file is now, or nothing if there was none.
func (c *config) setAside(name string) (string, error) {
	if err := os.Mkdir(filepath.Join(c.host.State, c.State.WrongStates), 0o700); err != nil && !errors.Is(err, os.ErrExist) {
		return "", err
	}
	for _, directory := range []string{c.State.Good, c.State.WrongStates} {
		dir, err := c.ownDirectory(directory)
		if errors.Is(err, os.ErrNotExist) {
			return "", nil
		}
		if err != nil {
			return "", err
		}
		dir.Close()
	}
	top, err := c.stateRoot()
	if err != nil {
		return "", err
	}
	defer top.Close()
	from := filepath.Join(c.State.Good, name)
	if _, err := top.Lstat(from); errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	free, err := c.freeName(name)
	if err != nil {
		return "", err
	}
	to := filepath.Join(c.State.WrongStates, free)
	step("move " + name)
	if err := top.Rename(from, to); err != nil {
		return "", err
	}
	step("moved " + name)
	for _, directory := range []string{c.State.WrongStates, c.State.Good} {
		dir, err := c.ownDirectory(directory)
		if err != nil {
			return "", err
		}
		err = syncDirectory(dir)
		dir.Close()
		if err != nil {
			return "", err
		}
	}
	return to, nil
}

// keepAside writes a copy into the same directory and says where it is.
func (c *config) keepAside(name string, data []byte) (string, error) {
	free, err := c.freeName(name)
	if err != nil {
		return "", err
	}
	return filepath.Join(c.State.WrongStates, free), c.writeOwn(c.State.WrongStates, free, data)
}

func (c *config) asideName(name string, number int) string {
	return strings.NewReplacer("{name}", name, "{number}", strconv.Itoa(number)).Replace(c.State.WrongStateFile)
}

// freeName returns the first name in the directory for wrong states that no file has: an older file stays.
func (c *config) freeName(name string) (string, error) {
	dir, err := c.ownDirectory(c.State.WrongStates)
	if err == nil {
		defer dir.Close()
	} else if !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	for number := 1; ; number++ {
		free := c.asideName(name, number)
		if dir == nil {
			return free, nil
		}
		if _, err := dir.Lstat(free); errors.Is(err, os.ErrNotExist) {
			return free, nil
		} else if err != nil {
			return "", err
		}
	}
}

// accept makes the state of the live deploy with the word of a person, for adopt and for resolve. What is served must be
// what the kept state or the last operation of the journal says about this deploy; asServed lifts this, and then difference says what is other. unseen says
// that a person knows that nothing describes it. Every function is approved. keepUntil and probe come from the state of the release or, for a function
// that it does not have like this, from the configuration. Rule 4 holds, but not for releases that never got a result.
func (a *app) accept(journal []record, current string, asServed, unseen bool) (one kept, difference string, err error) {
	now := time.Now()
	if err := a.checkClock(journal, now); err != nil {
		return one, "", err
	}
	last, found := a.netlify.kept[current]
	if asServed {
		delete(a.netlify.kept, current) // otherwise reading it would refuse the difference
	}
	served, err := a.netlify.inventory(current)
	if err != nil {
		return one, "", a.withWay(err, current, found && !asServed)
	}
	one = kept{Format: keptFormat, Deploy: current, Time: now.UTC(), Tool: a.config.State.PageTool, Files: served.Files, Functions: served.Entries}
	r := lastOperation(journal, current)
	if !found && !unseen && !r.described() {
		return one, "", refuse("%s", a.blind(current))
	}
	planned, differs := last, false
	if found {
		one.Previous, one.Commit = last.Previous, last.Commit
		differs = served.digest() != last.inventory().digest() || settingsDigest(served.Entries) != settingsDigest(last.Functions)
	} else {
		differs = r.Manifest != "" && r.Manifest != served.digest() || r.Settings != "" && r.Settings != settingsDigest(served.Entries)
		one.Previous, one.Commit = r.Previous, r.Commit
		if r.inDoubt() {
			if pending, err := a.config.stateOf(r); err == nil {
				planned = pending
			}
		}
	}
	if differs {
		if difference = differenceOf(planned, one); !asServed {
			return one, "", refuse("%s is not the one that was released: %s; use rollback, or %s", current, difference, a.asServed(current))
		}
	}
	for name, f := range one.Functions {
		if old, there := planned.Functions[name]; there && old.same(f) {
			one.Functions[name] = old
		}
	}
	good := slices.DeleteFunc(slices.Clone(a.states), func(s kept) bool { return s.print != "" })
	if name, err := unguarded(good, one.Functions, now, a.may); err != nil {
		return one, "", refuse("%v; if the site is good all the same: resolve --live %s --back-despite %s", err, current, name)
	}
	if found && !differs {
		one = last
	}
	return one, difference, nil
}

// breaks returns the functions of a live deploy that a person has to excuse: not approved any more, or not as a kept state
// wants them until a time.
func (a *app) breaks(functions map[string]function) (names []string) {
	now := time.Now()
	for _, name := range a.despite {
		good := slices.DeleteFunc(slices.Clone(a.states), func(s kept) bool { return s.print != "" })
		_, err := unguarded(good, functions, now, func(other string) bool { return other != name })
		if f, there := functions[name]; err != nil || there && !a.config.allows(a.states, name, f, now) {
			names = append(names, name)
		}
	}
	return names
}

// withWay adds the option of resolve that lets a person accept what was refused, if there is one.
func (a *app) withWay(err error, current string, asServed bool) error {
	var other unapproved
	if !errors.As(err, &other) {
		return err
	}
	now := time.Now()
	for _, s := range a.states { // only a state still knows the whole entry of a function that is not approved any more
		if f, there := s.Functions[other.function]; there && !a.may(other.function) && !a.config.allows(a.states, other.function, f, now) {
			return refuse("%v; if function %s may stay although it is not approved any more: resolve --live %s --back-despite %s", err, other.function, current, other.function)
		}
	}
	if asServed {
		return refuse("%v; use %s", err, a.asServed(current))
	}
	return err
}

// command is the way out that a refusal names, with its program. It leads out, or it says what is other, or that nobody can compare the
// deploy; it accepts nothing in silence. Only the program that made an operation without a result can settle it, as long as the live
// deploy has no kept state: so this is tools/deploy.py for an operation of its own. That program decides it in the same way.
func (a *app) command(way, current string) string {
	tool := a.config.State.PageTool
	if _, found := a.netlify.kept[current]; !found && way == actionResolve {
		if journal, err := a.journal(); err == nil && slices.ContainsFunc(operations(journal), func(r record) bool { return r.Tool == a.config.State.OverlayTool && r.inDoubt() }) {
			tool = a.config.State.OverlayTool
		}
	}
	return tool + " " + way + " --live " + current
}

// blind says that nothing describes the live deploy: no line names it, or the last operation of it has no result that counts. The command that it names accepts it as it is, and only here nobody can say more.
func (a *app) blind(current string) string {
	return "there is no reliable record of what deploy " + current + " should serve: no line of the journal describes it in full, or its result is missing. So nobody can compare it. Find out who made it, and look at its files and functions. If the site is good as it is: " +
		a.command(actionResolve, current) + a.given() + " --as-served"
}

func (a *app) asServed(current string) string {
	return "resolve --live " + current + a.given() + " --as-served if the site is good as it is"
}

// given has the other options of this resolve, so that the command that it names next is complete.
func (a *app) given() (options string) {
	if a.mends() {
		options += " --mend-journal"
	}
	if a.held != nil && a.held.anew {
		options += " --new-journal"
	}
	if a.clockIsRight {
		options += " --clock-is-right"
	}
	for _, name := range a.despite {
		options += " --back-despite " + name
	}
	return options
}

// differenceOf says in words what a served deploy has other than planned. An empty plan means that nobody knows it any more.
func differenceOf(planned, served kept) string {
	if planned.Files == nil {
		return "other files or functions than the journal says"
	}
	var parts []string
	count := func(what string, names []string) {
		if n := len(names); n > 0 {
			slices.Sort(names)
			parts = append(parts, fmt.Sprintf("%d %s, for example %s", n, what, names[0]))
		}
	}
	var other, missing, added []string
	for name, digest := range served.Files {
		if old, there := planned.Files[name]; !there {
			added = append(added, name)
		} else if old != digest {
			other = append(other, name)
		}
	}
	for name := range planned.Files {
		if _, there := served.Files[name]; !there {
			missing = append(missing, name)
		}
	}
	count("other files", other)
	count("missing files", missing)
	count("additional files", added)
	other, missing, added = nil, nil, nil
	for name, f := range served.Functions {
		if old, there := planned.Functions[name]; !there {
			added = append(added, name)
		} else if !old.same(f) {
			other = append(other, name)
		}
	}
	for name := range planned.Functions {
		if _, there := served.Functions[name]; !there {
			missing = append(missing, name)
		}
	}
	count("other functions", other)
	count("missing functions", missing)
	count("additional functions", added)
	return strings.Join(parts, "; ")
}

// acceptLine writes the state and the word of the person into the journal, in this order.
func (a *app) acceptLine(one kept, line record) error {
	good, err := a.config.saveGood(one)
	if err != nil {
		return err
	}
	line.Good = good
	return a.note(line)
}

// acceptedAs is the line for a state that a person has accepted.
func acceptedAs(one kept) record {
	return record{Action: actionResolve, State: accepted, Deploy: one.Deploy, Manifest: one.inventory().digest(), Settings: settingsDigest(one.Functions),
		Note: "a person looked at the site and accepted this deploy"}
}

// adopt writes the first state of a deploy that is live and that no program has kept, with the word of a person.
func (a *app) adopt(named string) error {
	current, err := a.netlify.published()
	if err != nil {
		return err
	}
	if current != named {
		return refuse("%s is live, not %s", current, named)
	}
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if err := a.clear(journal, current); err != nil {
		return err
	}
	if _, found := a.netlify.kept[current]; found {
		return refuse("%s has a kept state", current)
	}
	if _, described := a.lines[current]; described {
		return refuse("the kept state of %s is lost or damaged; look at the site, then use %s", current, a.command(actionResolve, current))
	}
	if err := a.sound(current); err != nil {
		return err
	}
	one, _, err := a.accept(journal, current, false, true) // adopt is the word for a deploy that nothing describes
	if err != nil {
		return err
	}
	packages, err := a.packages(one.Functions)
	if err != nil {
		return err
	}
	if err := a.stillLive(current); err != nil {
		return err
	}
	if err := a.config.savePackages(packages); err != nil {
		return err
	}
	if err := a.acceptLine(one, acceptedAs(one)); err != nil {
		return err
	}
	a.tidy(current)
	for _, name := range slices.Sorted(maps.Keys(one.Functions)) {
		data, _ := json.Marshal(one.Functions[name])
		fmt.Fprintf(a.out, "  %s %s\n", name, data)
	}
	for _, name := range slices.Sorted(maps.Keys(a.config.Functions.Approved)) {
		if _, there := one.Functions[name]; !there {
			fmt.Fprintf(a.out, "Not live: function %s\n", name)
		}
	}
	fmt.Fprintf(a.out, "Accepted: %s\n", current)
	a.tell(fromNowOn)
	return nil
}
