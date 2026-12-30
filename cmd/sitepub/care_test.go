package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"testing"
	"time"
)

// Whose release a deploy is, which states stay, and which files and packages a program trusts.

// An open release without an ID gets the live deploy only if that one is exactly what was planned.
func TestClaimOnlyItsOwn(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		begin := func(same bool) (*rulesWorld, *stateWorld) { // the ID was lost, and a deploy that no line names is live
			w := newRulesWorld(t)
			o := w.asOverlay("claim")
			own := w.releasedBy(o, tool)
			_, set := w.journalRecord()
			set(func(r *record) { r.State, r.Deploy = started, "" })
			d := *w.netlify.deploys[own]
			if !same {
				d.Files = maps.Clone(d.Files)
				d.Files["/foreign.html"] = fileDigest([]byte("x"))
			}
			w.netlify.deploys[other], w.netlify.live = &d, other
			return w, o
		}
		claimed := func(w *rulesWorld) bool {
			return slices.ContainsFunc(w.records(), func(r record) bool { return r.Action == actionPublish && r.Deploy == other })
		}
		w, o := begin(false)
		count := len(w.writes())
		if code, out := o.start(tool, w.backBy(tool, first), false); code == 0 || w.netlify.live != other || len(w.writes()) != count {
			t.Errorf("a foreign deploy was taken back: %d %s", code, out)
		}
		w, o = begin(false)
		o.expects(1, "nobody can compare it", tool, "resolve", "--live", other)
		o.expects(0, "ccepted", tool, "resolve", "--live", other, "--as-served")
		if claimed(w) {
			t.Error("the journal says that this program made a foreign deploy")
		}
		w.sound("foreign")
		w, o = begin(true)
		o.expects(0, "ccepted", tool, "resolve", "--live", other)
		if !claimed(w) {
			t.Error("the release did not get its own deploy")
		}
		w, o = begin(true)
		o.expects(0, "", tool, w.backBy(tool, first)...)
		if w.netlify.live != first || !claimed(w) {
			t.Errorf("the own release was not taken back: %s", w.netlify.live)
		}
	})
}

// tools/deploy.py goes back to a deploy that a person has accepted, also if sitepub had a release before.
func TestBackToAnAcceptedDeploy(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("accepted")
	w.releasedBy(o, pageTool)
	d := *w.netlify.deploys[first]
	w.netlify.deploys[other], w.netlify.live = &d, other // by hand
	w.expect(0, "Accepted: "+other, "adopt", "--live", other)
	w.releasedBy(o, overlayTool)
	o.expects(0, "rolled back", overlayTool, w.backBy(overlayTool, other)...)
	// But not across a release of sitepub that came after it.
	w = newRulesWorld(t)
	o = w.asOverlay("across")
	w.keepAsOther(first, w.entries)
	w.releasedBy(o, overlayTool)
	own := w.netlify.live
	_, set := w.journalRecord()
	last := w.lastState()
	w.line(record{Time: time.Now(), Tool: pageTool, Action: actionPublish, State: live, Deploy: other, Previous: first})
	_ = set
	last.Time, last.Previous = time.Now(), first
	w.line(last)
	o.expects(1, "would remove releases of sitepub: "+other, overlayTool, "rollback", "--expect", own, "--to", first)
}

// No program sends a rollback while the other one is in doubt.
func TestNoRollbackWhileTheOtherIsInDoubt(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		theirs := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		for _, action := range []string{actionPublish, actionRollback} {
			w := newRulesWorld(t)
			o := w.asOverlay("other in doubt")
			own := w.releasedBy(o, tool)
			w.line(record{Time: time.Now(), Tool: theirs, Action: action, State: unclear, Deploy: other, Previous: first})
			count := len(w.writes())
			o.expects(1, "he site is in doubt since a "+action+" of "+theirs, tool, w.backBy(tool, first)...)
			if w.netlify.live != own || len(w.writes()) != count {
				t.Errorf("live %s, sent %v", w.netlify.live, w.writes()[count:])
			}
			o.expects(0, "ccepted", tool, "resolve", "--live", own) // the way out closes both
			o.expects(0, "", tool, w.backBy(tool, first)...)
		}
	})
}

// Releases that were taken back do not push the way back of the live deploy out.
func TestTidyKeepsTheWayBack(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		w.set("state", "goodStates", 3) // the live one, the one before, and a release that is tried and taken back
		o := w.asOverlay("cycles")
		own := w.releasedBy(o, tool)
		for range 3 {
			w.releasedBy(o, tool)
			o.expects(0, "", tool, w.backBy(tool, own)...)
		}
		w.sound("cycles")
		o.expects(0, "", tool, w.backBy(tool, first)...)
		if w.netlify.live != first {
			t.Error("no way back")
		}
		// A pending state is lost: nobody knows which packages it needs, so everything stays.
		w = newRulesWorld(t)
		o = w.asOverlay("missing")
		theirs := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w.own("packages/"+strings.Repeat("0", 64)+".zip", []byte("perhaps needed"))
		w.line(record{Time: time.Now(), Tool: theirs, Action: actionPublish, State: created, Deploy: other, Previous: first, Print: strings.Repeat("1", 64), Good: strings.Repeat("2", 64)})
		w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago"))
		if tool == pageTool {
			var out strings.Builder
			(&app{config: must(loadWorld(w.world)), out: &out}).tidy(first)
			if !strings.Contains(out.String(), "Cannot tidy up") {
				t.Error(out.String())
			}
		} else {
			python(t, fmt.Sprintf(`import json, sys; from tools import deploy
from pathlib import Path
deploy.SETTINGS.update(json.loads(Path(%q).read_text()))
deploy.tidy(json.loads(Path(%q).read_text()), %q)`, w.written("publisher.json"), w.written("host.json"), first))
		}
		if !slices.Contains(w.names("packages"), strings.Repeat("0", 64)+".zip") || len(w.names("good")) != 2 {
			t.Errorf("%v %v", w.names("good"), w.names("packages"))
		}
	})
	// A run that ends in doubt tidies nothing up: the release before could still need everything.
	w := newRulesWorld(t)
	w.releasedBy(w.asOverlay("doubt"), pageTool)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = created })
	w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x"))
	w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago"))
	w.commit(example(""))
	w.expect(3, "differs from the plan", watchArgs...)
	if !slices.Contains(w.names("good"), strings.Repeat("0", 64)+".pending") {
		t.Error("tidied up after a release in doubt")
	}
}

func (w *world) written(name string) string { w.write(); return w.file(name) }

// The state directory and its files belong to the program alone. No link, no other rights, no other kind of file.
func TestStateFilesArePrivate(t *testing.T) {
	journal, lock, stop := settings.State.Journal, settings.State.Lock, settings.State.Stop
	for name, one := range map[string]struct {
		damage func(w *rulesWorld)
		reason string
	}{
		"directory for a group": {func(w *rulesWorld) { check(os.Chmod(w.state(""), 0o750)) }, "the state directory must be a directory that only its owner can use"},
		"directory for all":     {func(w *rulesWorld) { check(os.Chmod(w.state(""), 0o777)) }, "the state directory must be"},
		"directory is a link": {func(w *rulesWorld) {
			check(os.Rename(w.state(""), w.dir+"/real"))
			check(os.Symlink(w.dir+"/real", filepath.Join(w.dir, "state")))
		}, "the state directory must be"},
		"journal for others":        {func(w *rulesWorld) { check(os.Chmod(w.state(journal), 0o644)) }, journal + " must be a regular file that only its owner can use"},
		"journal for others, write": {func(w *rulesWorld) { check(os.Chmod(w.state(journal), 0o602)) }, journal + " must be"},
		"journal is a link": {func(w *rulesWorld) {
			check(os.Rename(w.state(journal), w.dir+"/j"))
			check(os.Symlink(w.dir+"/j", w.state(journal)))
		}, journal + " must be"},
		"journal is a pipe": {func(w *rulesWorld) {
			check(os.Remove(w.state(journal)))
			check(syscall.Mkfifo(w.state(journal), 0o600))
		}, journal + " must be"},
		"journal is a directory": {func(w *rulesWorld) { check(os.Remove(w.state(journal))); check(os.Mkdir(w.state(journal), 0o600)) }, journal + " must be"},
		"journal is too large":   {func(w *rulesWorld) { w.fillTo(settings.Limits.Journal/shrunk + 1) }, "resolve --live DEPLOY --new-journal"},
	} {
		t.Run(name, func(t *testing.T) {
			w := newRulesWorld(t)
			w.t = t
			o := w.asOverlay(name)
			page := append([]string{"plan"}, w.page()...)
			w.expect(0, "Fingerprint", general...)
			one.damage(w)
			for tool, commands := range map[string][][]string{pageTool: {general, page, {"check"}, {"rollback"}, {"resolve", "--live", first}}, overlayTool: {{"plan", "--source", "live"}, {"resolve", "--live", first}, {"rollback", "--expect", other, "--to", first}}} {
				for _, args := range commands {
					o.expects(1, one.reason, tool, args...)
				}
			}
		})
	}
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("lock")
		w.own(lock, nil)
		check(os.Chmod(w.state(lock), 0o666))
		o.expects(1, lock+" must be a regular file that only its owner can use", tool, "resolve", "--live", first, "--as-served")
		check(os.Remove(w.state(lock)))
		check(syscall.Mkfifo(w.state(lock), 0o600))
		o.expects(1, lock+" must be", tool, "resolve", "--live", first, "--as-served")
		// Made anew, everything has the right rights.
		check(os.RemoveAll(w.state("")))
		if code, out := o.start(tool, []string{"resolve", "--live", first, "--as-served"}, false); code != 0 {
			t.Fatal(out)
		}
		for name, mode := range map[string]os.FileMode{"": 0o700, lock: 0o600, journal: 0o600, "good": 0o700} {
			if info := must(os.Lstat(w.state(name))); info.Mode().Perm() != mode {
				t.Errorf("%q has %v", name, info.Mode())
			}
		}
	})
	// A file with a second name is refused, and nothing changes under either name.
	both(t, func(t *testing.T, tool string) {
		plan := map[string][]string{pageTool: general, overlayTool: {"plan", "--source", "live"}}[tool]
		for _, name := range []string{journal, lock, "good/" + first + ".json"} {
			w := newRulesWorld(t)
			o := w.asOverlay("two names")
			w.own(lock, nil)
			second := filepath.Join(w.dir, "second name")
			check(os.Link(w.state(name), second))
			before, data := tree(w.state("")), must(os.ReadFile(second))
			args := plan
			if name == lock {
				args = []string{"resolve", "--live", first, "--as-served"}
			}
			o.expects(1, filepath.Base(w.state(name))+" has more than one name; make a copy under a temporary name and rename it", tool, args...)
			if name == journal { // the program that would write a line
				o.expects(1, "has more than one name", tool, "resolve", "--live", first, "--as-served")
			}
			if !maps.Equal(before, tree(w.state(""))) || !bytes.Equal(data, must(os.ReadFile(second))) {
				t.Errorf("%s: something changed", name)
			}
			// As the message says.
			copied := w.state(name) + ".copy"
			check(os.WriteFile(copied, data, 0o600))
			check(os.Rename(copied, w.state(name)))
			o.expects(0, "", tool, args...)
			o.expects(0, "ccepted", tool, "resolve", "--live", first, "--as-served")
			if !bytes.Equal(data, must(os.ReadFile(second))) {
				t.Errorf("%s: the other name has changed", name)
			}
		}
	})
	// A stop file that others could write still stops. But nobody trusts its text.
	w := newRulesWorld(t)
	put(w.state(stop), "text of somebody")
	check(os.Chmod(w.state(stop), 0o666))
	if out := w.expect(0, "Stopped: "+stop+" must be a regular file that only its owner can use", watchArgs...); strings.Contains(out, "text of somebody") {
		t.Error(out)
	}
	check(os.Remove(w.state(stop)))
	check(syscall.Mkfifo(w.state(stop), 0o600))
	w.expect(0, "Stopped: ", watchArgs...)
}

// A broken file in the approved directory does not matter as long as the program has its own copy. But a person hears of it.
func TestBrokenApprovedPackage(t *testing.T) {
	for name, damage := range map[string]func(file string){
		"other bytes": func(file string) { put(file, "x") },
		"a link": func(file string) {
			check(os.Rename(file, file+".old"))
			check(os.Symlink(filepath.Base(file)+".old", file))
		}, // in the same directory; one to another place is refused anyway
		"a pipe":            func(file string) { check(os.Remove(file)); check(syscall.Mkfifo(file, 0o644)) },
		"too large":         func(file string) { check(os.Truncate(file, int64(settings.Limits.File)+1)) },
		"directory for all": func(file string) { check(os.Chmod(filepath.Dir(file), 0o777)) },
		"directory is a link": func(file string) {
			dir := filepath.Dir(file)
			check(os.Rename(dir, dir+".old"))
			check(os.Symlink(dir+".old", dir))
		},
	} {
		w := newRulesWorld(t)
		o := w.asOverlay(name)
		file := filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")
		page := append([]string{"plan"}, w.page()...)
		damage(file)
		for tool, args := range map[string][]string{pageTool: page, overlayTool: {"plan", "--source", "live"}} {
			o.expects(0, "The approved package of function taker cannot be used", tool, args...)
		}
		w.expect(0, "Fingerprint", general...)
		w.releasedBy(o, overlayTool)
		w.sound(name)
		check(os.Remove(w.state("packages/" + filepath.Base(file))))
		for tool, args := range map[string][]string{pageTool: page, overlayTool: {"plan", "--source", "live"}} {
			o.expects(1, "function taker", tool, args...)
		}
	}
}

// What the host file may name, and what a token looks like.
func TestHostAndToken(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("token")
	for _, token := range []string{testToken + "\n", testToken + "\r\nX: y", "a b", " ", "ü", "\x00"} {
		private(filepath.Join(w.dir, "secrets.json"), string(must(json.Marshal(map[string]any{"netlify": map[string]any{"pat": token}}))))
		for tool, args := range map[string][]string{pageTool: general, overlayTool: {"plan", "--source", "live"}} {
			code, out := o.start(tool, args, false)
			if code != 1 || !strings.Contains(strings.ToLower(out), "cannot read the token") || strings.Contains(out, testToken) {
				t.Errorf("%s with %q: %d %s", tool, token, code, out)
			}
		}
	}
	for _, place := range []string{"state", "state/good", "packages", "packages/x", "work/.git", "work"} {
		w := newRulesWorld(t)
		sandbox := w.host["sandbox"].(map[string]any)
		sandbox["read"] = append(slices.Clone(sandbox["read"].([]any)), filepath.Join(w.dir, place))
		check(os.MkdirAll(filepath.Join(w.dir, place), 0o700))
		w.expect(1, "the sandbox may not read", general...)
	}
}

// Names in the configuration are names, and never a path to another place.
func TestNamesAreNoPaths(t *testing.T) {
	for _, one := range []struct{ part, key, value string }{
		{"state", "journal", "../journal.jsonl"}, {"state", "journal", ".."}, {"state", "lock", "a/b"}, {"state", "stop", "/STOP"}, {"state", "stop", ""},
		{"functions", "package", "../{package}.zip"}, {"functions", "package", "x/{package}.zip"}, {"functions", "package", "{package}"},
	} {
		w := newRulesWorld(t)
		w.set(one.part, one.key, one.value)
		w.expect(1, "Unexpected value: configuration."+one.part+"."+one.key, general...)
	}
	for _, address := range []string{"//example.org/x", "x", "/x?y", "/x#y", ""} {
		w := newRulesWorld(t)
		w.approves("taker", w.changed("taker", func(e *function) {
			e.Probe = []probe{{Address: address, Status: 200, Headers: map[string]string{}, Bodies: []string{""}}}
		}))
		w.expect(1, "Unexpected value: ", general...)
	}
	for _, file := range []string{"/_headers", "/x/_Redirects", "/NETLIFY.toml"} {
		if !settings.Site.ForbiddenPaths.MatchString(file) {
			t.Errorf("%s is allowed", file)
		}
	}
}

// The same deploy is accepted twice, the second time without a function that has to stay until a time to come. The first state
// stays, and everything names the function until it is back: also after an end at any step.
func TestAcceptedTwice(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		begin := func(t *testing.T, until deadline) (*rulesWorld, *stateWorld, []string) {
			w := newRulesWorld(t)
			w.t = t
			w.set("state", "goodStates", 1)
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = until })
			w.approves("cleaner", w.entries["cleaner"])
			w.keep(first, w.entries)
			d := *w.netlify.deploys[first]
			d.Functions, d.config = maps.Clone(d.Functions), maps.Clone(d.config)
			delete(d.Functions, "cleaner")
			delete(d.config, "cleaner")
			d.schedules = []any{}
			w.netlify.deploys[first] = &d
			return w, w.asOverlay("twice"), []string{"resolve", "--live", first, "--as-served", "--back-despite", "cleaner"}
		}
		w, o, args := begin(t, future)
		before := w.state("good/" + first + ".json")
		data := must(os.ReadFile(before))
		o.expects(1, "--back-despite cleaner", tool, args[:4]...)
		o.expects(0, "ccepted", tool, args...)
		named := func(w *rulesWorld, o *stateWorld) {
			t.Helper()
			const reason = "function cleaner may not disappear before"
			w.expect(1, reason, append([]string{"plan"}, w.page()...)...)
			w.expect(1, reason, general...)
			o.expects(1, reason, overlayTool, "plan", "--source", "live")
			count := len(w.writes())
			if code, out := o.start(overlayTool, []string{"publish", "--source", "live", "--confirm-plan", unplanned}, false); code != 1 || !strings.Contains(out, reason) || len(w.writes()) != count {
				t.Errorf("%d %s", code, out)
			}
		}
		if w.state("good/"+first+".json") == before || !bytes.Equal(data, must(os.ReadFile(before))) {
			t.Error("the first state was written over")
		}
		named(w, o)
		cleaner := w.entries["cleaner"]
		w.approves("cleaner") // nobody can take the duty away with the configuration
		w.expect(1, "cleaner", general...)
		o.expects(1, "function cleaner may not disappear before", overlayTool, "plan", "--source", "live")
		w.approves("cleaner", cleaner)
		w.expect(0, "Live: ", w.confirmed("--back-despite", "cleaner")...)
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
		must(os.Stat(before)) // it still has a time to come
		// A state whose time is over goes like every other one.
		w, o, args = begin(t, past)
		before = w.state("good/" + first + ".json")
		o.expects(0, "ccepted", tool, args[:4]...)
		if _, err := os.Stat(before); err == nil {
			t.Error("a state that nobody needs stays")
		}
		// An end at any step.
		variable := map[string]string{pageTool: "SITEPUB", overlayTool: "OVERLAY"}[tool]
		w, o, args = begin(t, future)
		list := filepath.Join(w.dir, "steps.txt")
		put(list, "")
		o.env = []string{variable + "_STEPS=" + list}
		if code, out := o.start(tool, args, tool == pageTool); code != 0 {
			t.Fatal(out)
		}
		steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
		if len(steps) < 4 {
			t.Fatalf("steps: %v", steps)
		}
		for i, step := range steps {
			t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
				w, o, args := begin(t, future)
				before := w.state("good/" + first + ".json")
				o.env = []string{variable + "_END=" + fmt.Sprint(i+1)}
				if code, out := o.start(tool, args, tool == pageTool); code != -1 {
					t.Fatalf("the program did not end: %d %s", code, out)
				}
				o.env = nil
				if !bytes.Equal(data[:40], must(os.ReadFile(before))[:40]) {
					t.Error("the first state is gone")
				}
				o.expects(0, "ccepted", tool, args...)
				must(os.Stat(before))
				w.expect(1, "function cleaner may not disappear before", general...)
				o.expects(1, "function cleaner may not disappear before", overlayTool, "plan", "--source", "live")
			})
		}
	})
}

// An earlier state of the live deploy with a time to come: mending leaves it in its place, and a damaged one stops everything
// until a person has looked.
func TestMendingKeepsAnEarlierState(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("earlier")
		guarded := maps.Clone(w.entries)
		guarded["cleaner"] = cleaning(future)
		w.keep(first, guarded)
		earlier := w.state("good/" + first + ".json")
		aside := filepath.Join(w.dir, "earlier.json")
		check(os.Rename(earlier, aside))
		w.keep(first, w.entries) // the last one
		check(os.Rename(aside, earlier))
		const reason = "keepUntil of function cleaner may not end before"
		w.expect(1, reason, general...)
		w.line(record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started})
		w.breakLine(len(w.records()))
		args := []string{"resolve", "--live", first, "--mend-journal", "--back-despite", "cleaner"}
		o.expects(0, "ccepted", tool, args...)
		must(os.Stat(earlier))
		w.expect(1, reason, general...)
		o.expects(1, reason, overlayTool, "plan", "--source", "live")
		check(os.Truncate(earlier, 60))
		w.expect(1, "is damaged; look at the site, then use sitepub resolve --live "+first, general...)
		o.expects(1, "is damaged; look at the site, then use sitepub resolve --live "+first, overlayTool, "plan", "--source", "live")
		o.expects(0, "ccepted", tool, "resolve", "--live", first, "--as-served")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
	})
}
