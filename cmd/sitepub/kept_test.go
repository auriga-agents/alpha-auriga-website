package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"maps"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"testing"
	"time"
)

// The kept states of good releases: section 3 of the design. The tests read and write them without the code under test.

func (w *world) records() (all []record) {
	data, err := os.ReadFile(w.state(settings.State.Journal))
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	check(err)
	for _, line := range strings.Split(strings.TrimSpace(string(data)), "\n") {
		var r record
		check(json.Unmarshal([]byte(line), &r))
		all = append(all, r)
	}
	return all
}

func (w *world) names(dir string) (names []string) {
	entries, err := os.ReadDir(w.state(dir))
	if err != nil {
		return nil
	}
	for _, e := range entries {
		names = append(names, longState.ReplaceAllString(e.Name(), "$1.")) // the short name, see state
	}
	return names
}

// sound checks what every finished run leaves behind: a right state of the live deploy, which the journal names, states of
// releases without a result and no others, no unfinished file, and each package that a state names.
func (w *world) sound(context string) {
	w.t.Helper()
	records, named := w.records(), map[string]record{}
	for _, r := range records {
		if r.Good != "" && (r.State == live || r.State == accepted) {
			named[r.Deploy+".json"] = r
		}
	}
	pending := map[string]bool{}
	for _, r := range operations(records) {
		if r.Action == actionPublish && r.inDoubt() {
			pending[r.Print+".pending"] = true
		}
	}
	packages := map[string]bool{}
	for _, name := range w.names("good") {
		r, there := named[name]
		if !there && !pending[name] {
			w.t.Errorf("%s: %s is left", context, name)
			continue
		}
		var one kept
		data := must(os.ReadFile(w.state("good/" + name)))
		check(json.Unmarshal(data, &one))
		for _, f := range one.Functions {
			packages[f.Package+".zip"] = true
		}
		if there && (sha(data) != r.Good || one.Deploy != r.Deploy || settingsDigest(one.Functions) != r.Settings) {
			w.t.Errorf("%s: %s is not the state that the journal names", context, name)
		}
	}
	now := w.netlify.live
	if !slices.Contains(w.names("good"), now+".json") {
		w.t.Errorf("%s: no state of the live deploy %s: %v", context, now, w.names("good"))
	} else if !maps.Equal(w.good(now).Files, w.liveFiles()) {
		w.t.Errorf("%s: the state of %s has other files", context, now)
	}
	have := w.names("packages")
	for name := range packages {
		if !slices.Contains(have, name) {
			w.t.Errorf("%s: package %s is missing", context, name)
		}
	}
	for _, name := range have {
		if sha(must(os.ReadFile(w.state("packages/"+name))))+".zip" != name {
			w.t.Errorf("%s: package %s has other bytes", context, name)
		}
	}
}

// whole checks, right after an end of the program, that no file has its right name before it is complete, and that the
// journal never names a state that is not there yet.
func (w *world) whole() {
	w.t.Helper()
	if records := w.records(); len(records) > 0 {
		if last := records[len(records)-1]; last.Good != "" && (last.State == live || last.State == accepted) {
			if data, err := os.ReadFile(w.state("good/" + last.Deploy + ".json")); err != nil || sha(data) != last.Good {
				w.t.Errorf("the journal names the state of %s before it is there: %v", last.Deploy, err)
			}
		}
	}
	for _, name := range w.names("good") {
		if !strings.HasSuffix(name, ".new") && !json.Valid(must(os.ReadFile(w.state("good/"+name)))) {
			w.t.Errorf("%s is not complete", name)
		}
	}
	for _, name := range w.names("packages") {
		if !strings.HasSuffix(name, ".new") && sha(must(os.ReadFile(w.state("packages/"+name))))+".zip" != name {
			w.t.Errorf("package %s is not complete", name)
		}
	}
}

// confirmed plans a function release and returns the command that sends it.
func (w *rulesWorld) confirmed(args ...string) []string {
	w.t.Helper()
	out := w.expect(0, "Fingerprint", append(slices.Clone(general), args...)...)
	return append([]string{"publish", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1]}, args...)
}

// What a release writes, in which order, and with which rights.
func TestKeptState(t *testing.T) {
	w := newRulesWorld(t)
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.keep(first, w.entries)
	w.approves("cleaner", w.entries["cleaner"])
	check(os.RemoveAll(w.state("packages")))
	creates, seen := 0, false
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if isCreate(r) {
			if creates++; creates == 1 && slices.ContainsFunc(w.names("good"), func(name string) bool { return strings.HasSuffix(name, ".pending") }) {
				t.Error("a draft has a pending state")
			}
		}
		if creates == 2 && isCreate(r) { // everything is on the disk before the first request for production
			seen = true
			last := w.records()[len(w.records())-1]
			data := must(os.ReadFile(w.state("good/" + last.Print + ".pending")))
			var one kept
			check(json.Unmarshal(data, &one))
			if last.State != started || last.Good != sha(data) || last.Settings != settingsDigest(one.Functions) || one.Deploy != "" || one.Previous != first || len(w.names("packages")) != len(w.entries) {
				t.Errorf("before the request: %+v, %+v, packages %v", last, one, w.names("packages"))
			}
		}
		return false
	}
	args := w.page()
	w.release(args...)
	w.sound("page release")
	id := w.netlify.live
	data := must(os.ReadFile(w.state("good/" + id + ".json")))
	var fields map[string]any
	check(json.Unmarshal(data, &fields))
	if got := slices.Sorted(maps.Keys(fields)); !seen || !slices.Equal(got, []string{"commit", "deploy", "files", "format", "functions", "previous", "time", "tool"}) {
		t.Errorf("fields %v", got)
	}
	// The entries have the form of the configuration, with everything that Netlify does not know.
	if got := must(json.Marshal(fields["functions"].(map[string]any)["cleaner"])); string(got) != string(must(json.Marshal(jsonOf(configEntry(w.entries["cleaner"]))))) {
		t.Errorf("the entry of the cleaner: %s", got)
	}
	one := w.good(id)
	if one.Format != 1 || one.Commit != args[1] || one.Previous != first || one.Tool != pageTool || time.Since(one.Time) > time.Hour {
		t.Errorf("state %+v", one)
	}
	last := w.lastState()
	if last.State != live || last.Good != sha(data) || last.Settings != settingsDigest(one.Functions) || last.Manifest != digestOf([]any{one.Files, w.netlify.deploys[id].Functions}) {
		t.Errorf("journal %+v", last)
	}
	check(filepath.WalkDir(w.state(""), func(name string, entry fs.DirEntry, err error) error {
		if mode := must(entry.Info()).Mode().Perm(); entry.IsDir() && mode != 0o700 || !entry.IsDir() && mode != 0o600 {
			t.Errorf("%s has the mode %o", name, mode)
		}
		return err
	}))
	// A function release has no commit.
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }), w.entries["taker"])
	w.expect(0, "Live: ", w.confirmed()...)
	w.sound("function release")
	if one := w.good(w.netlify.live); one.Commit != "" || one.Functions["taker"].Priority != 11 || !one.Functions["cleaner"].KeepUntil.Equal(future.Time) {
		t.Errorf("state %+v", one)
	}
	w.expect(0, "Live again: "+id, "rollback")
	w.sound("rollback")
	if last := w.lastState(); last.State != rolledBack || last.Good != "" {
		t.Errorf("a rollback has no state of its own: %+v", last)
	}
}

func jsonOf(value any) (plain any) {
	check(json.Unmarshal(must(json.Marshal(value)), &plain))
	return plain
}

// A state that is missing or wrong is refused by everything that builds on it, and only a person gets out.
func TestWrongStates(t *testing.T) {
	file := func(w *rulesWorld) string { return w.state("good/" + w.netlify.live + ".json") }
	content := func(change func(*kept)) func(*rulesWorld) { // the journal names exactly these bytes
		return func(w *rulesWorld) {
			one := w.good(w.netlify.live)
			change(&one)
			data := must(json.Marshal(one))
			w.own("good/"+w.netlify.live+".json", data)
			_, set := w.journalRecord()
			set(func(r *record) { r.Good = sha(data) })
			c := must(loadWorld(w.world))
			if got, err := c.stateOf(w.lastState()); err == nil || got.Deploy != "" || len(got.Functions)+len(got.Files) > 0 {
				t.Errorf("a state that cannot be trusted is given to the caller: %+v, %v", got, err)
			}
		}
	}
	for name, damage := range map[string]func(*rulesWorld){
		"missing":          func(w *rulesWorld) { once(file(w)) },
		"other bytes":      func(w *rulesWorld) { check(os.WriteFile(file(w), append(must(os.ReadFile(file(w))), '\n'), 0o600)) },
		"half":             func(w *rulesWorld) { check(os.Truncate(file(w), 100)) },
		"readable for all": func(w *rulesWorld) { check(os.Chmod(file(w), 0o644)) },
		"an unusual mode":  func(w *rulesWorld) { check(os.Chmod(file(w), 0o400)) },
		"a link":           func(w *rulesWorld) { check(os.Rename(file(w), w.state("x"))); check(os.Symlink("../x", file(w))) },
		"a linked directory": func(w *rulesWorld) {
			check(os.Rename(w.state("good"), w.state("x")))
			check(os.Symlink("x", w.state("good")))
		},
		"an open directory": func(w *rulesWorld) { check(os.Chmod(w.state("good"), 0o755)) },
		"another deploy":    content(func(k *kept) { k.Deploy = first }),
		"another format":    content(func(k *kept) { k.Format = 2 }),
		"other files":       content(func(k *kept) { k.Files["/x.html"] = fileDigest(nil) }),
		"other settings": content(func(k *kept) {
			f := k.Functions["taker"]
			f.Priority = 11
			k.Functions["taker"] = f
		}),
		"a package": func(w *rulesWorld) {
			for _, dir := range []string{"packages", "state/packages"} {
				check(os.Remove(filepath.Join(w.dir, dir, w.entries["taker"].Package+".zip")))
			}
		},
		"other bytes of a package": func(w *rulesWorld) {
			check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
			w.own("packages/"+w.entries["taker"].Package+".zip", []byte("x"))
		},
		"another package under its name": func(w *rulesWorld) { // it has the right form, so only the digest can tell
			another := must(os.ReadFile(filepath.Join(w.dir, "packages", w.again("taker", "another")+".zip")))
			check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
			w.own("packages/"+w.entries["taker"].Package+".zip", another)
		},
	} {
		t.Run(name, func(t *testing.T) {
			w := newRulesWorld(t)
			w.t = t
			w.commit(example(""))
			w.expect(0, "Live: ", watchArgs...)
			own := w.netlify.live
			page := w.page()
			overlay := &stateWorld{world: w.world, name: name, wait: "0s"}
			good := overlay.publishOverlay()
			damage(w)
			for _, args := range [][]string{good, {"plan", "--source", "live"}, {"rollback", "--expect", own, "--to", first}} { // the other program refuses the same
				before := len(w.writes())
				if code, out := overlay.start(overlayTool, args, false); code != 1 || len(w.writes()) != before || !strings.Contains(out, "Refused: ") || strings.Contains(out, "Plan changed") || strings.Contains(out, "check build") {
					t.Errorf("tools/deploy.py %v: %d %s", args[0], code, out)
				}
			}
			count := len(w.writes())
			w.expect(1, "Refused", append([]string{"plan"}, page...)...)
			w.expect(1, "Refused", general...)
			w.expect(1, "Refused", "check")
			w.expect(3, "ALARM", "watch", "--scope", "mip")
			if w.stopFile() != "" {
				t.Error("a dry run wrote the stop file")
			}
			w.expect(3, "ALARM", watchArgs...)
			if w.stopFile() == "" || len(w.writes()) != count {
				t.Errorf("stop %q, sent %v", w.stopFile(), w.writes()[count:])
			}
			w.lift()
			if strings.Contains(name, "package") { // a person gives it back
				w.expect(1, "nothing is open or in doubt", "resolve", "--live", own)
				put(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip"), string(packed("taker")))
				w.expect(0, "Nothing new", watchArgs...)
				return
			}
			if strings.Contains(name, "directory") { // nothing in it can be trusted or repaired by the program
				w.expect(1, "Refused", "resolve", "--live", own)
				w.expect(1, "Refused", "rollback")
				return
			}
			w.expect(1, "use sitepub resolve --live "+own, "adopt", "--live", own)
			w.expect(0, "Accepted: "+own, "resolve", "--live", own)
			w.sound("after resolve")
			w.expect(0, "are correct", "check")
			w.expect(0, "Nothing new", watchArgs...)
			w.expect(0, "Live again: "+first, "rollback")
		})
	}
}

// An older state that is there but wrong can hide a time, so rule 4 cannot be decided. resolve takes it away.
func TestWrongOlderState(t *testing.T) {
	w := newRulesWorld(t)
	w.keep(other, w.entries)
	w.release(w.page()...)
	own := w.netlify.live
	check(os.Truncate(w.state("good/"+other+".json"), 50))
	for _, args := range [][]string{general, {"check"}, {"rollback"}} {
		w.expect(1, "the kept state of deploy "+other, args...)
	}
	w.expect(0, "Accepted: "+own, "resolve", "--live", own)
	w.sound("after resolve")
	w.expect(0, "Fingerprint", general...)
	w.expect(1, "nothing is open or in doubt", "resolve", "--live", own)
}

// F1: a deploy that nobody knows is live. It has the same files, and one function is gone.
func TestUnknownLiveDeploy(t *testing.T) {
	swap := func(w *rulesWorld) string {
		id := strings.Repeat("c", 24)
		d := *w.netlify.deploys[w.netlify.live]
		d.Functions, d.config = maps.Clone(d.Functions), maps.Clone(d.config)
		delete(d.Functions, "cleaner")
		delete(d.config, "cleaner")
		d.schedules = []any{}
		w.netlify.deploys[id], w.netlify.live = &d, id
		return id
	}
	for _, published := range []bool{true, false} {
		w := newRulesWorld(t)
		w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.approves("cleaner", w.entries["cleaner"])
		w.keep(first, w.entries)
		if published {
			w.commit(example(""))
			w.expect(0, "Live: ", watchArgs...)
		}
		id := swap(w)
		reason := "no kept state of deploy " + id + "; look at the site, then use sitepub adopt --live " + id
		w.expect(1, reason, "check")
		w.expect(3, reason, "watch", "--scope", "mip")
		w.expect(3, reason, watchArgs...)
		if w.stopFile() == "" {
			t.Error("no stop file")
		}
		w.expect(1, reason, general...)
		// A person cannot say yes either, as long as the cleaning is protected.
		w.expect(1, "function cleaner may not disappear before", "adopt", "--live", id)
	}
}

// F2: a rule about the functions refuses the release of a new report.
func TestWatchTellsAboutRules(t *testing.T) {
	for name, one := range map[string]struct {
		set    func(*rulesWorld)
		reason string
	}{
		"rule 7": {func(w *rulesWorld) {
			w.set("functions", "limits", map[string]any{"rules": 0, "window": 180, "aggregateBy": []any{"ip", "domain"}})
		}, "1 routes have a limit"},
		"rule 5": {func(w *rulesWorld) {
			w.netlify.deploys[first].Files["/api/survey/v1/answers.html"] = fileDigest([]byte("x"))
			w.keep(first, w.entries)
		}, "hides the file"},
		"clock": {func(w *rulesWorld) {
			w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionDraft, State: started})
		}, "the clock is before"},
		"rule 4": {func(w *rulesWorld) {
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			w.keep(other, w.entries)
		}, "keepUntil of function cleaner"},
		"package": {func(w *rulesWorld) {
			put(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip"), "x")
			check(os.RemoveAll(w.state("packages"))) // otherwise the own copy counts
		}, "not the published one"},
	} {
		w := newRulesWorld(t)
		w.commit(example(""))
		one.set(w)
		w.expect(3, one.reason, "watch", "--scope", "mip")
		if w.stopFile() != "" {
			t.Errorf("%s: a dry run wrote the stop file", name)
		}
		w.expect(3, one.reason, watchArgs...)
		if w.stopFile() == "" || w.creates() != 0 {
			t.Errorf("%s: stop %q, sent %v", name, w.stopFile(), w.writes())
		}
	}
	// Other refusals are still no alarm.
	w := newRulesWorld(t)
	w.commit(map[string]*string{mipSource + "_metadata.yml": str("filters: [x]")})
	w.expect(1, "Refused", watchArgs...)
}

// The first state is written with the word of a person.
func TestAdopt(t *testing.T) {
	begin := func() *rulesWorld { // as on the day when this program arrives: an old journal, and no states
		w := newRulesWorld(t)
		w.release(w.page()...)
		lines := []byte{}
		for _, r := range w.records() {
			if r.Good, r.Settings = "", ""; r.Action != actionResolve {
				lines = append(append(lines, must(r.line())...), '\n')
			}
		}
		w.own(settings.State.Journal, lines)
		check(os.RemoveAll(w.state("good")))
		check(os.RemoveAll(w.state("packages")))
		return w
	}
	w := begin()
	own := w.netlify.live
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = future }))
	for _, args := range [][]string{{"check"}, general} {
		w.expect(1, "then use sitepub adopt --live "+own, args...)
	}
	w.expect(3, "then use sitepub adopt --live "+own, "watch", "--scope", "mip")
	w.expect(1, "nothing is open or in doubt", "resolve", "--live", own)
	w.expect(1, own+" is live, not "+first, "adopt", "--live", first)
	w.expect(2, "Usage", "adopt")
	count, lines := len(w.writes()), len(w.records())
	out := w.expect(0, "Accepted: "+own, "adopt", "--live", own)
	if !strings.Contains(out, "cleaner") || !strings.Contains(out, future.Format(time.RFC3339)) {
		t.Errorf("adopt does not show what it accepts: %s", out)
	}
	w.sound("adopt")
	one, last := w.good(own), w.lastState()
	if len(w.writes()) != count || len(w.records()) != lines+1 || last.Action != actionResolve || last.State != accepted || last.Deploy != own || last.Manifest == "" || last.Settings == "" {
		t.Errorf("sent %v, journal %+v", w.writes()[count:], last)
	}
	if one.Previous != first || !one.Functions["cleaner"].KeepUntil.Equal(future.Time) || !maps.Equal(one.Files, w.liveFiles()) {
		t.Errorf("state %+v", one)
	}
	w.expect(1, "has a kept state", "adopt", "--live", own)
	w.expect(0, "are correct", "check")
	w.expect(1, "no kept state of deploy "+first, "rollback") // there was never one of the deploy before
	w.commit(example(""))
	w.byAPerson()
	w.expect(0, "Live again: "+own, "rollback")

	for name, one := range map[string]struct {
		set    func(*rulesWorld)
		reason string
	}{
		"not approved": {func(w *rulesWorld) { w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 })) }, "not the approved ones"},
		"no package": {func(w *rulesWorld) {
			check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
		}, "no approved package"},
		"rule 4": {func(w *rulesWorld) {
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			w.keep(other, w.entries)
		}, "keepUntil of function cleaner may not end before"},
		"clock": {func(w *rulesWorld) {
			w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionDraft, State: started})
		}, "the clock is before"},
		"open": {func(w *rulesWorld) {
			w.line(record{Tool: pageTool, Action: actionPublish, State: started, Previous: w.netlify.live})
		}, "has no result yet"},
		"doubt": {func(w *rulesWorld) {
			w.line(record{Tool: overlayTool, Action: actionPublish, State: unclear, Deploy: other})
		}, "is in doubt"},
		"another list": {func(w *rulesWorld) {
			w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x"))
		}, "is not the one that was released"},
	} {
		w := begin()
		one.set(w)
		good := w.names("good")
		w.expect(1, one.reason, "adopt", "--live", w.netlify.live)
		if !slices.Equal(w.names("good"), good) {
			t.Errorf("%s: %v", name, w.names("good"))
		}
	}
}

// resolve with states: what it takes from the pending state, what it compares, and that nothing damaged blocks it.
func TestResolveWithStates(t *testing.T) {
	begin := func() (*rulesWorld, func(func(*record))) { // the release is open and live
		w := newRulesWorld(t)
		w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.approves("cleaner", w.entries["cleaner"])
		w.keep(first, w.entries)
		w.release(w.page()...)
		_, set := w.journalRecord()
		set(func(r *record) { r.State = unclear })
		return w, set
	}
	w, _ := begin()
	own := w.netlify.live
	// keepUntil comes from the pending state, and not from a configuration that somebody has changed since then.
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later }))
	w.expect(0, "Accepted: "+own, "resolve", "--live", own)
	w.sound("resolve")
	if one := w.good(own); !one.Functions["cleaner"].KeepUntil.Equal(future.Time) || one.Previous != first {
		t.Errorf("state %+v", one)
	}
	w.expect(0, "are correct", "check")
	// Without it, only approved entries count, and rule 4 holds.
	for name, damage := range map[string]func(string){"missing": once, "damaged": func(file string) { check(os.Truncate(file, 80)) }} {
		w, _ := begin()
		for _, file := range w.names("good") {
			if strings.HasSuffix(file, ".pending") {
				damage(w.state("good/" + file))
			}
		}
		w.expect(1, "pending state", "rollback")
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = past }))
		w.expect(1, "keepUntil of function cleaner may not end before", "resolve", "--live", w.netlify.live)
		w.approves("cleaner", w.entries["cleaner"])
		w.expect(0, "Accepted: ", "resolve", "--live", w.netlify.live)
		w.sound(name)
		w.expect(0, "Live again: "+first, "rollback")
	}
	// The live deploy is not what was released.
	w, _ = begin()
	w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x"))
	w.expect(1, "is not the one that was released", "resolve", "--live", w.netlify.live)
	w, _ = begin()
	w.approves("taker", w.entries["taker"], w.changed("taker", func(e *function) { e.Priority = 11 }))
	w.netlify.deploys[w.netlify.live].config["taker"]["priority"] = 11
	w.expect(1, "is not the one that was released", "resolve", "--live", w.netlify.live)
	// The deploy before is live again and has its own state: nothing is written anew, and the release is closed.
	w, _ = begin()
	w.netlify.live = first
	before := must(os.ReadFile(w.state("good/" + first + ".json")))
	w.expect(0, "Accepted: "+first, "resolve", "--live", first)
	if w.sound("resolve of the old one"); string(must(os.ReadFile(w.state("good/"+first+".json")))) != string(before) {
		t.Error("the state was written again")
	}
	w.expect(0, "Fingerprint", general...)
}

// A later run writes the state from the pending one. Without it nobody knows what was planned, so a person has to look.
func TestSettleWithStates(t *testing.T) {
	begin := func() *rulesWorld {
		w := newRulesWorld(t)
		w.approves("taker", w.changed("taker", func(e *function) { e.Priority, e.KeepUntil = 11, future }), w.entries["taker"])
		w.expect(0, "Live: ", w.confirmed("--back-despite", "taker")...)
		_, set := w.journalRecord()
		set(func(r *record) { r.State = created })
		return w
	}
	w := begin()
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }), w.entries["taker"])
	w.expect(0, "The earlier release is live", watchArgs...)
	w.sound("settle")
	if last := w.lastState(); last.State != live || !w.good(w.netlify.live).Functions["taker"].KeepUntil.Equal(future.Time) {
		t.Errorf("journal %+v", last)
	}
	pending := func(w *rulesWorld) string { return w.state("good/" + w.lastState().Print + ".pending") }
	unknown := "nobody knows what was planned"
	for name, damage := range map[string]func(*rulesWorld){
		"missing, " + unknown: func(w *rulesWorld) { once(pending(w)) }, "half, " + unknown: func(w *rulesWorld) { check(os.Truncate(pending(w), 80)) },
		"one more byte, " + unknown: func(w *rulesWorld) { // everything in it is still right
			w.own("good/"+filepath.Base(pending(w)), append(must(os.ReadFile(pending(w))), '\n'))
			c := must(loadWorld(w.world))
			if one, err := c.stateOf(w.lastState()); err == nil || len(one.Functions)+len(one.Files) > 0 {
				t.Errorf("a state that cannot be trusted is given to the caller: %+v, %v", one, err)
			}
		},
		"from before, " + unknown: func(w *rulesWorld) {
			_, set := w.journalRecord()
			once(pending(w))
			set(func(r *record) { r.Good, r.Settings = "", "" })
		},
		"another entry": func(w *rulesWorld) { w.netlify.deploys[w.netlify.live].config["taker"]["priority"] = 10 },
		"another probe": func(w *rulesWorld) { w.netlify.replies = map[string]reply{"cleaner": {200, nil, "open"}} },
		"another list":  func(w *rulesWorld) { w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x")) },
	} {
		w := begin()
		damage(w)
		if out := w.expect(3, "ALARM", watchArgs...); strings.Contains(out, unknown) != strings.Contains(name, unknown) {
			t.Errorf("%s: %s", name, out)
		}
		if last := w.lastState(); last.State != unclear || w.stopFile() == "" || slices.Contains(w.names("good"), w.netlify.live+".json") {
			t.Errorf("%s: journal %+v, stop %q, %v", name, last, w.stopFile(), w.names("good"))
		}
	}
}

// The answer with the ID is lost. The same run finds its deploy by files, packages and settings.
func TestLostIDWithStates(t *testing.T) {
	for _, same := range []bool{true, false} {
		w := newRulesWorld(t)
		w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }), w.entries["taker"]) // the same package
		args := w.confirmed()
		creates := 0
		w.netlify.complete = true
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
			if isCreate(r) {
				if creates++; creates == 2 {
					done()
					rw.WriteHeader(http.StatusBadGateway)
					if !same {
						w.netlify.deploys[w.netlify.live].config["taker"]["priority"] = 10
					}
					return true
				}
			}
			return false
		}
		if same {
			w.expect(0, "Live: ", args...)
			w.sound("lost ID")
			continue
		}
		w.expect(3, "no clear result of the release", args...)
		w.lift()
		// Nobody knows who made a deploy that is not exactly the planned one, so the release does not get it.
		w.expect(3, w.netlify.live+" is live: the journal does not name the program that made it", watchArgs...)
		if last := w.lastState(); last.State != unclear || last.Deploy != "" {
			t.Errorf("journal %+v", last)
		}
	}
}

// Decision 2: the first release of the cleaning fails its check, and the way back fails, too.
func TestFailedFirstCleaning(t *testing.T) {
	begin := func(until deadline) *rulesWorld {
		w := newRulesWorld(t)
		cleaner := w.changed("cleaner", func(e *function) { e.KeepUntil = until })
		delete(w.entries, "cleaner")
		d := w.netlify.deploys[first]
		d.Functions = maps.Clone(d.Functions)
		delete(d.Functions, "cleaner")
		delete(d.config, "cleaner")
		d.schedules = []any{}
		w.keep(first, w.entries)
		w.approves("cleaner", cleaner)
		args := w.confirmed("--back-despite", "cleaner")
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if w.netlify.live != first {
				w.netlify.replies = map[string]reply{"cleaner": {200, nil, "open"}}
			}
			if strings.HasSuffix(r.URL.Path, "/restore") {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			if strings.HasSuffix(r.URL.Path, "/deploys/"+first) && w.netlify.live != first { // the way back does not even start
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
		w.expect(3, "was not rolled back", args...)
		w.netlify.hook = nil
		w.lift()
		return w
	}
	w := begin(future)
	own := w.netlify.live
	if last := w.lastState(); last.State != unclear || last.Despite != "cleaner" || own == first {
		t.Fatalf("journal %+v", last)
	}
	w.expect(1, "function cleaner may not disappear before", "rollback")
	w.expect(1, "function cleaner may not disappear before", "rollback", "--back-despite", "taker")
	out := w.expect(0, "Live again: "+first, "rollback", "--back-despite", "cleaner")
	if !strings.Contains(out, "Function cleaner does not run any more") {
		t.Error(out)
	}
	w.lift()
	w.sound("back")
	w.expect(0, "Fingerprint", append([]string{"plan"}, w.page()...)...)

	// Another kept state still counts, and so does another function of the pending one.
	w = begin(future)
	kept := maps.Clone(w.entries)
	kept["cleaner"] = cleaning(future)
	w.keepAsOther(other, kept)
	w.expect(1, "function cleaner may not disappear before", "rollback", "--back-despite", "cleaner")
	// The release was not made with this permission.
	w = begin(future)
	_, set := w.journalRecord()
	set(func(r *record) { r.Despite = "" })
	w.expect(1, "function cleaner may not disappear before", "rollback", "--back-despite", "cleaner")
	set(func(r *record) { r.Despite = "taker" })
	w.expect(1, "function cleaner may not disappear before", "rollback", "--back-despite", "cleaner")
	// After the word of a person it counts in full.
	w = begin(future)
	w.netlify.replies = nil
	own = w.netlify.live
	w.expect(0, "Accepted: "+own, "resolve", "--live", own)
	w.sound("accepted")
	w.expect(1, "function cleaner may not disappear before", "rollback", "--back-despite", "cleaner")
	w.expect(0, "Fingerprint", general...)
	// An open entry, as after an end of the program.
	w = begin(future)
	_, set = w.journalRecord()
	set(func(r *record) { r.State = created })
	w.expect(1, "function cleaner may not disappear before", "rollback")
	w.expect(0, "Live again: "+first, "rollback", "--back-despite", "cleaner")
}

func cleaning(until deadline) function {
	e := nodeFunctions()["cleaner"]
	e.KeepUntil = until
	return e
}

// keepAsOther is keep without a word about own entries in doubt: the line is one of the other program.
func (w *rulesWorld) keepAsOther(deploy string, entries map[string]function) {
	w.keep(deploy, entries)
	records := w.records()
	records[len(records)-1].Tool = overlayTool
	data := []byte{}
	for _, r := range records {
		data = append(append(data, must(r.line())...), '\n')
	}
	w.own(settings.State.Journal, data)
}

// The person allowed it for the cleaning, and not for another function that the same release protects.
func TestExcuseIsForOneFunction(t *testing.T) {
	w := newRulesWorld(t)
	w.release(w.page()...)
	own := w.netlify.live
	one := w.good(own)
	for _, name := range []string{"cleaner", "taker"} {
		f := one.Functions[name]
		f.KeepUntil = future
		one.Functions[name] = f
	}
	one.Deploy = ""
	data := must(json.Marshal(one))
	_, set := w.journalRecord()
	set(func(r *record) { r.State, r.Despite = unclear, "cleaner" })
	w.own("good/"+w.lastState().Print+".pending", data)
	_, set = w.journalRecord()
	set(func(r *record) { r.Good = sha(data) })
	w.expect(1, "keepUntil of function taker may not end before", "rollback", "--back-despite", "cleaner")
	if w.netlify.live != own {
		t.Error("it went back")
	}
}

// A release without a result is given up when a person accepts another deploy. Its pending state protects nothing then.
func TestResolveForgetsARelease(t *testing.T) {
	w := newRulesWorld(t)
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = future }))
	w.expect(0, "Live: ", w.confirmed("--back-despite", "cleaner")...)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = unclear })
	d := *w.netlify.deploys[first]
	w.netlify.deploys[other], w.netlify.live = &d, other
	w.approves("cleaner", w.entries["cleaner"])
	w.expect(1, "nobody can compare it", "resolve", "--live", other)
	w.expect(0, "Accepted: "+other, "resolve", "--live", other, "--as-served")
	w.sound("another deploy")
	w.expect(0, "Fingerprint", general...)
}

// A live deploy with other files than its state is not the one that was kept.
func TestKeptFiles(t *testing.T) {
	w := newRulesWorld(t)
	w.release(w.page()...)
	w.netlify.deploys[first].Files["/x.html"] = fileDigest([]byte("x"))
	w.expect(1, "has other files than its kept state", "rollback")
	w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x"))
	w.expect(1, "has other files than its kept state", "check")
	w.expect(1, "has other files than its kept state", general...)
	w.expect(3, "has other files than its kept state", watchArgs...)
}

func TestWayBackNeedsItsPackages(t *testing.T) {
	w := newRulesWorld(t)
	w.approves("taker", w.changed("taker", func(e *function) { e.Package = w.again("taker", "new") }), w.entries["taker"])
	w.expect(0, "Live: ", w.confirmed()...)
	for _, dir := range []string{"packages", "state/packages"} {
		check(os.Remove(filepath.Join(w.dir, dir, w.entries["taker"].Package+".zip")))
	}
	w.expect(1, "no approved package for function taker", "rollback")
}

// A rollback names the deploy that it takes back, but its line does not say what this deploy should be.
func TestRollbackDescribesNothing(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		d := *w.netlify.deploys[first]
		w.netlify.deploys[other], w.netlify.live = &d, other
		w.line(record{Time: time.Now(), Tool: tool, Action: actionRollback, State: unclear, Deploy: other, Previous: first})
		o := w.asOverlay("only a rollback names it")
		o.expects(1, "there is no reliable record of what deploy "+other, tool, "resolve", "--live", other)
		o.expects(0, "ccepted", tool, "resolve", "--live", other, "--as-served")
		w.sound("only a rollback names it")
	})
}

// Only the last operation of a deploy says what it should serve, and only with both digests. If it says less, nobody falls back to what an
// earlier one planned: the result can have been another one.
func TestLastOperationDecides(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for name, change := range map[string]struct {
			reason string
			lines  func(lines []record, deploy string) []record
		}{
			"as it was": {"is not the one that was released", func(lines []record, deploy string) []record { return lines }},
			"a rollback behind it": {"is not the one that was released", func(lines []record, deploy string) []record { // it says nothing about what the deploy should be
				return append(lines, record{Time: time.Now().UTC(), Tool: overlayTool, Action: actionRollback, State: unclear, Deploy: deploy, Previous: first})
			}},
			"twice":     {"nobody can compare it", func(lines []record, deploy string) []record { return asRepeated(lines, deploy, true) }},
			"no result": {"nobody can compare it", func(lines []record, deploy string) []record { return asRepeated(lines, deploy, false) }},
			"no settings": {"nobody can compare it", func(lines []record, deploy string) []record { // a line of the first program
				for i := range lines {
					if lines[i].Deploy == deploy {
						lines[i].Good, lines[i].Settings = "", ""
					}
				}
				return lines
			}},
		} {
			w := newRulesWorld(t)
			o := w.asOverlay(name)
			deploy := w.releasedBy(o, overlayTool)
			w.releasedBy(o, overlayTool)
			w.netlify.live = deploy
			check(os.Remove(w.state("good/" + deploy + ".json")))
			if name != "no settings" { // there the files can be compared, and the functions cannot
				w.netlify.deploys[deploy].Files["/another.html"] = fileDigest([]byte("Not planned"))
			}
			w.lines(func(lines []record) []record { return change.lines(lines, deploy) })
			w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: deploy})
			before := string(must(os.ReadFile(w.state(settings.State.Journal))))
			o.expects(1, change.reason, tool, "resolve", "--live", deploy)
			if after := string(must(os.ReadFile(w.state(settings.State.Journal)))); after != before {
				t.Errorf("%s: a refusal wrote something", name)
			}
			o.expects(0, "ccepted", tool, "resolve", "--live", deploy, "--as-served")
			w.sound(name)
		}
	})
}

func TestAdoptWithAWrongState(t *testing.T) {
	w := newRulesWorld(t)
	d := *w.netlify.deploys[first]
	w.netlify.deploys[other], w.netlify.live = &d, other
	check(os.Truncate(w.state("good/"+first+".json"), 50))
	before := tree(w.state(""))
	for _, args := range [][]string{{"adopt"}, {"resolve"}} { // nobody can compare it, and both say so instead of accepting it
		w.expect(1, "there is no reliable record of what deploy "+other+" should serve", append(args, "--live", other)...)
		w.expect(1, "If the site is good as it is: sitepub resolve --live "+other+" --as-served", append(args, "--live", other)...)
	}
	o := w.asOverlay("damaged") // the other program says the same at once
	o.expects(1, "is damaged; there is no reliable record of what deploy "+other, overlayTool, "plan", "--source", "live")
	after := tree(w.state(""))
	delete(after, settings.State.Lock) // the first command makes it
	if !maps.Equal(before, after) {
		t.Errorf("a refusal wrote something: %q instead of %q", slices.Sorted(maps.Keys(after)), slices.Sorted(maps.Keys(before)))
	}
	w.expect(0, "Accepted: "+other, "resolve", "--live", other, "--as-served")
	w.sound("resolve")
}

func TestAdoptTakesTheLock(t *testing.T) {
	w := newRulesWorld(t)
	a := &app{config: must(loadWorld(w.world))}
	release := must(a.lock())
	w.expect(exitBusy, "Busy", "adopt", "--live", first)
	release()
	w.expect(1, "has a kept state", "adopt", "--live", first)
}

// As long as a state cannot be read, nobody knows which packages it needs, so everything stays.
func TestTidyWithAWrongState(t *testing.T) {
	w := newRulesWorld(t)
	w.keep(other, w.entries)
	check(os.Truncate(w.state("good/"+other+".json"), 50))
	w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago"))
	var out strings.Builder
	(&app{config: must(loadWorld(w.world)), out: &out}).tidy(first)
	if len(w.names("good")) != 3 || !strings.Contains(out.String(), "Cannot tidy up") {
		t.Errorf("%v %s", w.names("good"), &out)
	}
}

// So many states stay, and with them their packages. Nothing else in the directories is touched.
func TestTidy(t *testing.T) {
	w := newRulesWorld(t)
	w.set("state", "goodStates", 2)
	w.own("good/notes.txt", []byte("x"))
	w.own("packages/notes.txt", []byte("x"))
	w.own("good/"+other+".json.new", []byte("half"))
	w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago"))
	ids := []string{first}
	takers := []string{w.entries["taker"].Package}
	for i := range 4 {
		next := w.changed("taker", func(e *function) { e.Package = w.again("taker", fmt.Sprint(i)) })
		old := w.entries["taker"]
		w.approves("taker", next, old)
		w.expect(0, "Live: ", w.confirmed()...)
		w.entries["taker"] = next
		ids, takers = append(ids, w.netlify.live), append(takers, next.Package)
	}
	states := func(want ...string) {
		t.Helper()
		all := []string{"notes.txt"}
		for _, id := range want {
			all = append(all, id+".json")
		}
		slices.Sort(all)
		if got := w.names("good"); !slices.Equal(got, all) {
			t.Errorf("states %v, want %v", got, all)
		}
	}
	w.soundWithNotes("four releases")
	states(ids[3], ids[4])
	for i, id := range takers {
		if there := slices.Contains(w.names("packages"), id+".zip"); there != (i >= 3) {
			t.Errorf("package %d: %v", i, there)
		}
	}
	if !slices.Contains(w.names("packages"), "notes.txt") {
		t.Error("a file of somebody else is gone")
	}
	// The approved directory belongs to a person.
	for _, id := range takers {
		must(os.Stat(filepath.Join(w.dir, "packages", id+".zip")))
	}
	w.expect(0, "Live again: "+ids[3], "rollback")
	w.lift()
	states(ids[3], ids[4])
	// The live one and the one before stay, whatever the number is.
	w = newRulesWorld(t)
	w.set("state", "goodStates", 1)
	w.release(w.page()...)
	own := w.netlify.live
	if got := w.names("good"); len(got) != 2 {
		t.Errorf("states %v", got)
	}
	w.keep(other, w.entries)
	w.expect(0, "Live again: "+first, "rollback")
	if got := w.names("good"); !slices.Equal(got, []string{first + ".json", other + ".json"}) {
		t.Errorf("states %v without %s", got, own)
	}
	// A package that is only approved stays; one in a state that cannot be read keeps everything.
	w = newRulesWorld(t)
	waiting := w.again("taker", "waiting")
	w.own("packages/"+waiting+".zip", []byte("x"))
	w.approves("taker", w.entries["taker"], w.changed("taker", func(e *function) { e.Package = waiting }))
	w.release(w.page()...)
	if !slices.Contains(w.names("packages"), waiting+".zip") {
		t.Error("an approved package is gone")
	}
	// A package that only a kept state names stays, too: without it there is no way back.
	w = newRulesWorld(t)
	old, next := w.entries["taker"], w.changed("taker", func(e *function) { e.Package = w.again("taker", "next") })
	w.approves("taker", next, old)
	w.expect(0, "Live: ", w.confirmed()...)
	w.approves("taker", next)
	w.release(w.page()...)
	w.sound("a package that is not approved any more")
	if !slices.Contains(w.names("packages"), old.Package+".zip") {
		t.Error("a package of a kept state is gone")
	}
	// The pending state of a release in doubt stays until a person has looked.
	w = newRulesWorld(t)
	w.release(w.page()...)
	_, set := w.journalRecord()
	set(func(r *record) { r.State, r.Tool = unclear, overlayTool })
	(&app{config: must(loadWorld(w.world)), out: io.Discard}).tidy(w.netlify.live)
	if got := w.names("good"); !slices.ContainsFunc(got, func(name string) bool { return strings.HasSuffix(name, ".pending") }) {
		t.Errorf("states %v", got)
	}
}

// soundWithNotes is sound without the files of somebody else.
func (w *rulesWorld) soundWithNotes(context string) {
	w.t.Helper()
	for _, dir := range []string{"good", "packages"} {
		check(os.Rename(w.state(dir+"/notes.txt"), w.state(dir+".txt")))
	}
	w.sound(context)
	for _, dir := range []string{"good", "packages"} {
		check(os.Rename(w.state(dir+".txt"), w.state(dir+"/notes.txt")))
	}
}

// The packages are looked for in the approved directory first, and then in the one of the program.
func TestPackagesOfTheProgram(t *testing.T) {
	w := newRulesWorld(t)
	approved := filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")
	page := w.page()
	check(os.Remove(approved))
	w.release(page...)
	put(approved, "x") // wrong bytes there are not passed over in silence, see TestBrokenApprovedPackage
	w.expect(0, "cannot be used: it is not the published one", append([]string{"plan"}, w.page()...)...)
	check(os.Remove(approved))
	check(os.Chmod(w.state("packages/"+filepath.Base(approved)), 0o644))
	w.expect(1, "no approved package for function taker", general...)
	// The two directories are never the same one: tidying up would take away what belongs to a person.
	for _, dir := range []string{"state/packages", "state/packages/approved", "state"} {
		w.host["packages"] = filepath.Join(w.dir, dir)
		if _, err := loadWorld(w.world); err == nil || !strings.Contains(err.Error(), "the approved packages need a directory of their own") {
			t.Errorf("%s: %v", dir, err)
		}
	}
}

// An accepted line brings the state to the entry of its deploy, or makes one. Old lines change nothing.
func TestAcceptedLines(t *testing.T) {
	line := func(tool, action, state, deploy, good string) record {
		return record{Tool: tool, Action: action, State: state, Deploy: deploy, Good: good, Manifest: good, Settings: good}
	}
	show := func(all []record) (text []string) {
		for _, r := range operations(all) {
			text = append(text, strings.Join([]string{r.Tool, r.Action, r.State, r.Deploy, r.Good, r.Manifest, r.Settings}, "|"))
		}
		return text
	}
	yes := line(pageTool, actionResolve, accepted, "a", "new")
	for name, one := range map[string]struct {
		journal []record
		want    []string
	}{
		"nothing known":       {[]record{yes}, []string{"sitepub|resolve|live|a|new|new|new"}},
		"without a state":     {[]record{line(pageTool, actionResolve, accepted, "a", "")}, nil},
		"live already":        {[]record{line(pageTool, actionPublish, live, "a", "old"), yes}, []string{"sitepub|publish|live|a|new|new|new"}},
		"in doubt":            {[]record{line(pageTool, actionPublish, unclear, "a", "old"), yes}, []string{"sitepub|publish|live|a|new|new|new"}},
		"of the other tool":   {[]record{line(overlayTool, actionPublish, live, "a", ""), yes}, []string{"tools/deploy.py|publish|live|a|new|new|new"}},
		"the release is gone": {[]record{line(pageTool, actionPublish, unclear, "b", "old"), yes}, []string{"sitepub|resolve|live|a|new|new|new"}},
		"had no effect then":  {[]record{line(pageTool, actionPublish, abandoned, "a", "old"), yes}, []string{"sitepub|resolve|live|a|new|new|new"}},
		"twice":               {[]record{line(pageTool, actionResolve, accepted, "a", "old"), yes}, []string{"sitepub|resolve|live|a|new|new|new"}},
		"in doubt elsewhere":  {[]record{line(overlayTool, actionPublish, unclear, "a", "old"), yes}, []string{"tools/deploy.py|publish|unclear|a|old|old|old"}},
		"another deploy":      {[]record{line(pageTool, actionPublish, live, "b", "old"), yes}, []string{"sitepub|publish|live|b|old|old|old", "sitepub|resolve|live|a|new|new|new"}},
	} {
		if got := show(one.journal); !slices.Equal(got, one.want) {
			t.Errorf("%s: %q, want %q", name, got, one.want)
		}
	}
	if got := releases([]record{yes}, pageTool); len(got) != 0 { // so that rollback never takes it back
		t.Errorf("a deploy that was only accepted is a release: %v", got)
	}
}

// The lock is free as soon as it is given back, also if a process that starts at this moment still has a copy of it.
func TestUnlock(t *testing.T) {
	a := &app{config: settings}
	a.config.host.State = filepath.Join(t.TempDir(), "state")
	release := must(a.lock())
	want := must(os.Stat(filepath.Join(a.config.host.State, settings.State.Lock)))
	copied := -1
	for fd := range 256 {
		var info syscall.Stat_t
		if syscall.Fstat(fd, &info) == nil && info.Ino == want.Sys().(*syscall.Stat_t).Ino && info.Dev == want.Sys().(*syscall.Stat_t).Dev {
			copied = must(syscall.Dup(fd))
			break
		}
	}
	if copied < 0 {
		t.Fatal("the lock is not open")
	}
	defer syscall.Close(copied)
	if _, err := a.lock(); err != errBusy {
		t.Fatal(err)
	}
	release()
	again, err := a.lock()
	if err != nil {
		t.Fatal(err)
	}
	again()
}

// An ending is a run that ends before one of its changes on the disk.
type ending struct {
	damage  string
	prepare func(w *stateWorld) []string
}

func pageEndings() map[string]ending {
	good := func(w *stateWorld) []string {
		w.commit(finished())
		check(os.RemoveAll(w.state("packages"))) // so that the run has to keep them
		return watchArgs
	}
	return map[string]ending{
		"publish": {"", good},
		"second publish": {"", func(w *stateWorld) []string { // with something to tidy up
			w.set("state", "goodStates", 1)
			w.keep(other, map[string]function{"chat": goFunction("chat")})
			return secondRelease(w)
		}},
		"publish that goes back": {"pages", good},
		"rollback": {"", func(w *stateWorld) []string {
			w.mustRun(pageTool, good(w)...)
			return []string{"rollback"}
		}},
		"later run": {"", func(w *stateWorld) []string {
			w.mustRun(pageTool, good(w)...)
			_, set := w.journalRecord()
			set(func(r *record) { r.State = created })
			return watchArgs
		}},
		"resolve": {"", func(w *stateWorld) []string {
			w.mustRun(pageTool, good(w)...)
			_, set := w.journalRecord()
			set(func(r *record) { r.State = unclear })
			return []string{"resolve", "--live", w.netlify.live}
		}},
		"adopt": {"", func(w *stateWorld) []string {
			good(w)
			check(os.Remove(w.state(settings.State.Journal)))
			check(os.RemoveAll(w.state("good")))
			check(os.RemoveAll(w.state("packages")))
			return []string{"adopt", "--live", first}
		}},
	}
}

// The program ends before every single change on the disk. The next commands of a person or a schedule lead back, and then
// the states are complete.
func TestEndAtEachStep(t *testing.T) {
	for name, one := range pageEndings() {
		t.Run(name, func(t *testing.T) {
			s := scenario{name, pageTool, one.damage, false, one.prepare}
			w, args := newStateWorld(t, s, "steps")
			list := filepath.Join(w.dir, "steps.txt")
			put(list, "")
			w.env = []string{"SITEPUB_STEPS=" + list}
			w.start(pageTool, args, true)
			steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
			if len(steps) < 3 {
				t.Fatalf("steps: %v", steps)
			}
			for i, step := range steps {
				t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
					t.Parallel()
					w, args := newStateWorld(t, s, fmt.Sprintf("before %d %s", i+1, step))
					w.env = []string{"SITEPUB_END=" + fmt.Sprint(i+1)}
					if code, out := w.start(pageTool, args, true); code != -1 {
						t.Fatalf("the program did not end: %d %s", code, out)
					}
					w.whole()
					w.env = nil
					w.neighbour(overlayTool)
					w.calm()
					w.recover()
				})
			}
		})
	}
}

// The same for the release of a function with a time: whatever happens, a cleaning that is called good stays protected.
func TestFunctionReleaseEndsAtEachStep(t *testing.T) {
	begin := func(t *testing.T) (*stateWorld, []string) {
		w := newRulesWorld(t)
		w.t = t
		w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = past })
		w.keep(first, w.entries)
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = future }))
		return &stateWorld{world: w.world, name: "function release", wait: "0s"}, w.confirmed("--back-despite", "cleaner")
	}
	w, args := begin(t)
	list := filepath.Join(w.dir, "steps.txt")
	put(list, "")
	w.env = []string{"SITEPUB_STEPS=" + list}
	w.expects(0, "", pageTool, "plan", "--functions", "--back-despite", "cleaner")
	w.start(pageTool, args, true)
	steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
	if len(steps) < 10 {
		t.Fatalf("steps: %v", steps)
	}
	for i, step := range steps {
		t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
			t.Parallel()
			w, args := begin(t)
			w.env = []string{"SITEPUB_END=" + fmt.Sprint(i+1)}
			if code, out := w.start(pageTool, args, true); code != -1 {
				t.Fatalf("the program did not end: %d %s", code, out)
			}
			w.env = nil
			if w.lastState().Action == actionDraft && slices.ContainsFunc(w.names("good"), func(name string) bool { return strings.HasSuffix(name, ".pending") }) {
				// No line names this state, so nobody knows whether its time counts: a person hears of it, and only once.
				w.expects(3, "function cleaner had to stay until "+future.String(), pageTool, watchArgs...)
				once(w.state(settings.State.Stop))
			}
			w.expects(0, "Nothing new", pageTool, watchArgs...)
			w.sound(step)
			if w.netlify.live != first {
				w.expects(1, "keepUntil of function cleaner may not end before", pageTool, "rollback", "--back-despite", "cleaner")
			}
		})
	}
}

// A program from before the states reads the journal with the new fields, and this one reads an old journal.
func TestOldProgram(t *testing.T) {
	const before = "f5b55a5" // the last commit without kept states and without functions in TypeScript
	w := newWorld(t)
	source := filepath.Join(w.dir, "old")
	check(os.MkdirAll(source, 0o755))
	run := func(dir, name string, args ...string) {
		cmd := exec.Command(name, args...)
		cmd.Dir = dir
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("%s %v: %v %s", name, args, err, out)
		}
	}
	run(filepath.Join(configurationDir, ".."), "git", "archive", "-o", filepath.Join(w.dir, "old.tar"), before, "cmd/sitepub", "configuration", "go.mod", "go.sum")
	run(source, "tar", "xf", filepath.Join(w.dir, "old.tar"))
	run(source, "go", "build", "-o", filepath.Join(w.dir, "old-sitepub"), "./cmd/sitepub")
	var config, state map[string]any
	check(json.Unmarshal(must(os.ReadFile(filepath.Join(source, "configuration/publisher.json"))), &config))
	state = config["state"].(map[string]any)
	functions := config["functions"]
	config = maps.Clone(w.config)
	config["functions"], config["state"] = functions, state
	known := map[string]any{}
	check(json.Unmarshal(must(os.ReadFile(filepath.Join(source, "configuration/publisher.json"))), &known))
	for _, part := range []string{"site", "times", "limits"} { // without the settings that came later
		config[part] = maps.Clone(w.config[part].(map[string]any))
		maps.DeleteFunc(config[part].(map[string]any), func(name string, _ any) bool { return known[part].(map[string]any)[name] == nil })
	}
	for name, data := range tree(filepath.Join(source, "configuration")) {
		put(filepath.Join(source, "test", name), strings.ReplaceAll(data, "(?:https://", "(?:https?://"))
	}
	for name := range settings.Functions.Approved {
		put(filepath.Join(w.dir, "packages", name+".zip"), string(goPackage(name)))
	}
	old := func(code int, part string, args ...string) {
		t.Helper()
		put(filepath.Join(source, "test/publisher.json"), string(must(json.Marshal(config))))
		private(filepath.Join(source, "test/host.json"), string(must(json.Marshal(w.host))))
		cmd := exec.Command(filepath.Join(w.dir, "old-sitepub"), append([]string{args[0], "--config", filepath.Join(source, "test/publisher.json"), "--host", filepath.Join(source, "test/host.json")}, args[1:]...)...)
		out, _ := cmd.CombinedOutput()
		if cmd.ProcessState.ExitCode() != code || !strings.Contains(string(out), part) {
			t.Fatalf("old program, %v: code %d, want %d with %q:\n%s", args, cmd.ProcessState.ExitCode(), code, part, out)
		}
	}
	w.commit(example(""))
	w.expect(0, "Live: ", watchArgs...)
	own := w.netlify.live
	old(0, "are correct", "check")
	old(0, "Nothing new", watchArgs...)
	// Its lines have no check of their bytes, so behind a new line they are damaged ones. The way out is the usual one.
	old(0, "Live again: "+first, "rollback")
	w.lift()
	w.expect(1, "lines 6, 7 of the journal are damaged", general...)
	old(0, "Live: ", watchArgs...) // it does not mind, and nobody has kept a state of this one
	if w.netlify.live == own {
		t.Error("nothing new is live")
	}
	w.expect(1, "of the journal are damaged", general...)
	w.set("times", "unclearWait", "0s")
	w.expect(1, "nobody can compare it", "resolve", "--live", w.netlify.live, "--mend-journal") // its line was a damaged one
	w.expect(0, "Accepted: "+w.netlify.live, "resolve", "--live", w.netlify.live, "--mend-journal", "--as-served")
	w.expect(0, "Fingerprint", general...)
	w.sound("after the old program")
	w.netlify.live = first
	// The other direction: the old program publishes, and nobody has kept a state.
	check(os.Remove(w.state(settings.State.Journal)))
	check(os.RemoveAll(w.state("good")))
	old(0, "Live: ", watchArgs...)
	w.expect(1, "then use sitepub adopt --live "+w.netlify.live, "check")
	w.expect(0, "Accepted: ", "adopt", "--live", w.netlify.live)
	w.sound("adopted")
	w.expect(0, "are correct", "check")
	w.expect(0, "Nothing new", watchArgs...)
	old(0, "are correct", "check")
	w.expect(1, "no kept state of deploy "+first, "rollback") // nobody has kept one of the deploy before
	// An old journal from the first line on.
	w = newWorld(t)
	check(os.Remove(w.state(settings.State.Journal)))
	check(os.RemoveAll(w.state("good")))
	if out := w.expect(0, "Accepted: "+first, "adopt", "--live", first); !strings.Contains(out, fromNowOn) {
		t.Errorf("nobody says what follows: %s", out)
	}
	w.commit(example(""))
	w.byAPerson()
	w.sound("after an old journal")
}
