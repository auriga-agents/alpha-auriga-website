package main

import (
	"fmt"
	"io"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// What comes back with a rollback, and what a person may accept although a rule of the functions speaks against it.

// releasedBy makes a release with one of the programs and returns its deploy.
func (w *rulesWorld) releasedBy(o *stateWorld, tool string) string {
	w.t.Helper()
	if tool == overlayTool {
		o.mustRun(tool, o.publishOverlay()...)
	} else {
		text := fmt.Sprintf("---\ntitle: \"about\"\n---\n\nNew %d.\n", len(w.records()))
		w.release("--commit", w.commit(map[string]*string{"en/about.qmd": &text}), "--page", "en/about.qmd")
	}
	return w.netlify.live
}

func (w *rulesWorld) backBy(tool, target string, more ...string) []string {
	if tool == overlayTool {
		return append([]string{"rollback", "--expect", w.netlify.live, "--to", target}, more...)
	}
	return append([]string{"rollback"}, more...)
}

// without takes a function out of a deploy, and gives this deploy a kept state without it.
func (w *rulesWorld) without(deploy, name string) {
	d := *w.netlify.deploys[deploy]
	d.Functions, d.config = maps.Clone(d.Functions), maps.Clone(d.config)
	delete(d.Functions, name)
	delete(d.config, name)
	if name == "cleaner" {
		d.schedules = []any{}
	}
	w.netlify.deploys[deploy] = &d
	less := maps.Clone(w.entries)
	delete(less, name)
	w.keepAsOther(deploy, less)
}

var refusedWith = map[string]int{pageTool: exitAlarm, overlayTool: exitRefused}

// Netlify could restore a deploy without its schedules or with other files. So every program looks once more after each
// restore, and never calls a site good that is not what was kept.
func TestRestoreIsCompared(t *testing.T) {
	damages := map[string]func(w *rulesWorld){
		"a setting": func(w *rulesWorld) { w.netlify.deploys[first].schedules = []any{} },
		"a file":    func(w *rulesWorld) { w.netlify.deploys[first].Files["/x.html"] = fileDigest([]byte("x")) },
		"an answer": func(w *rulesWorld) { w.netlify.replies = map[string]reply{"cleaner": {200, nil, "open"}} },
	}
	good := func(w *rulesWorld) func() {
		schedules := w.netlify.deploys[first].schedules
		return func() {
			w.netlify.hook, w.netlify.replies = nil, nil
			w.netlify.deploys[first].schedules = schedules
			delete(w.netlify.deploys[first].Files, "/x.html")
		}
	}
	onRestore := func(w *rulesWorld, damage func(*rulesWorld)) {
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
			if !strings.HasSuffix(r.URL.Path, "/restore") {
				return false
			}
			done()
			damage(w)
			io.WriteString(rw, "{}")
			return true
		}
	}
	const reason = "is live again, but it is not as it was kept"
	inDoubt := func(w *rulesWorld, o *stateWorld, tool, context string) {
		t.Helper()
		if last := w.lastState(); last.Action != actionRollback || last.State != unclear || last.Tool != tool || w.netlify.live != first {
			t.Errorf("%s: live %s, journal %+v", context, w.netlify.live, last)
		}
		o.wait = "1h" // the release had its effect, so nobody has to wait
		o.expects(1, "in doubt since a rollback of "+tool, pageTool, "check")
	}
	both(t, func(t *testing.T, tool string) {
		for name, damage := range damages {
			for _, state := range []string{live, created} {
				w := newRulesWorld(t)
				w.set("state", "goodStates", 1)
				o := w.asOverlay(name)
				heal := good(w)
				w.releasedBy(o, tool)
				if state == created { // the release has no result yet
					_, set := w.journalRecord()
					set(func(r *record) { r.State = created })
				}
				w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago")) // something to tidy up
				onRestore(w, damage)
				if code, out := o.start(tool, w.backBy(tool, first), false); code != refusedWith[tool] || !strings.Contains(out, reason) || w.stopFile() == "" {
					t.Fatalf("%s, %s: %d %s", name, state, code, out)
				}
				if !slices.Contains(w.names("good"), strings.Repeat("0", 64)+".pending") {
					t.Errorf("%s: tidied up after a rollback in doubt: %v", name, w.names("good"))
				}
				w.lift()
				inDoubt(w, o, tool, name+", "+state)
				if name == "a file" {
					o.expects(1, "--as-served", tool, "resolve", "--live", first)
				}
				heal()
				o.expects(0, "ccepted", tool, "resolve", "--live", first)
				w.sound(name)
				w.expect(0, "Fingerprint", general...)
			}
		}
		// The program ended right after the request: the next run looks, too. An answer that does not come says nothing.
		w := newRulesWorld(t)
		o, heal := w.asOverlay("later"), good(w)
		w.releasedBy(o, tool)
		back := w.backBy(tool, first)
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if strings.HasSuffix(r.URL.Path, "/deploys/"+first) && w.netlify.live == first {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
		if code, out := o.start(tool, back, false); code == 0 || w.lastState().State != started || w.lastState().Action != actionRollback {
			t.Errorf("no answer: %d %s %+v", code, out, w.lastState())
		}
		w.lift()
		w.netlify.hook = nil
		damages["a file"](w)
		if code, out := o.start(tool, back, false); code != refusedWith[tool] || !strings.Contains(out, reason) || w.stopFile() == "" {
			t.Errorf("a later run: %d %s", code, out)
		}
		w.lift()
		inDoubt(w, o, tool, "later")
		heal()
		w = newRulesWorld(t)
		o = w.asOverlay("later and good")
		w.releasedBy(o, tool)
		back = w.backBy(tool, first)
		last := w.lastState()
		w.netlify.live = first
		w.line(record{Time: time.Now(), Tool: tool, Action: actionRollback, State: started, Deploy: last.Deploy, Previous: first})
		o.expects(0, "earlier rollback worked", tool, back...)
		// A person allowed a function that is not approved any more, and the program ended after the request.
		w = newRulesWorld(t)
		o = w.asOverlay("later and allowed")
		w.releasedBy(o, tool)
		back = w.backBy(tool, first)
		last = w.lastState()
		w.netlify.live = first
		w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
		w.line(record{Time: time.Now(), Tool: tool, Action: actionRollback, State: started, Deploy: last.Deploy, Previous: first, Despite: "taker"})
		o.expects(0, "earlier rollback worked", tool, back...)
	})
	// The automatic way back.
	for name, damage := range damages {
		w := newRulesWorld(t)
		o, heal := w.asOverlay("automatic"), good(w)
		w.commit(example(""))
		w.netlify.public = func(file string, data []byte) []byte {
			if w.netlify.live != first && file == reportPage {
				return append(slices.Clone(data), '!')
			}
			return data
		}
		onRestore(w, damage)
		w.expect(3, reason, watchArgs...)
		w.lift()
		inDoubt(w, o, pageTool, "automatic, "+name)
		heal()
		o.expects(0, "Accepted", pageTool, "resolve", "--live", first)
		w.sound("automatic, " + name)
	}
}

// Before the request, a rollback says what it changes: also if the request then fails.
func TestRollbackSaysWhatChanges(t *testing.T) {
	refuse := func(w *rulesWorld) {
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if strings.HasSuffix(r.URL.Path, "/restore") {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
	}
	says := func(w *rulesWorld, tool string, args []string, texts ...string) {
		t.Helper()
		code, out := w.asOverlay("says").start(tool, args, false)
		if code == 0 {
			t.Errorf("%v worked: %s", args, out)
		}
		stop := strings.Index(out, "watch is stopped now")
		for _, text := range texts {
			if at := strings.Index(out, text); at < 0 || tool == pageTool && at > stop {
				t.Errorf("%v does not say %q before the request:\n%s", args, text, out)
			}
		}
	}
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("files")
		w.releasedBy(o, tool)
		refuse(w)
		files := "1 other files, 0 come back, 0 go"
		if tool == pageTool { // the page has brought its shared files
			files = fmt.Sprintf("1 other files, 0 come back, %d go", len(w.liveFiles())-len(w.netlify.deploys[first].Files))
		}
		says(w, tool, w.backBy(tool, first), "This rollback changes: "+files, "No function changes")
		// Other settings, and one that is there or not. The states are those of invented releases.
		w = newRulesWorld(t)
		o = w.asOverlay("functions")
		own := w.releasedBy(o, tool)
		now := maps.Clone(w.entries)
		now["taker"] = w.changed("taker", func(e *function) { e.Priority = 11 })
		now["added"] = w.changed("taker", func(e *function) { e.Package, e.Routes, e.Limit = w.again("added", "x"), []string{}, nil })
		delete(now, "chat")
		d := *newNetlify(nil, now).deploys[first]
		d.Files = w.netlify.deploys[own].Files
		w.netlify.deploys[own] = &d
		w.netlify.packages[now["added"].Package] = map[string]any{"r": "nodejs24.x", "im": "stream"}
		w.approves("added", now["added"])
		w.approves("taker", now["taker"], w.entries["taker"])
		w.keepAsOther(own, now)
		refuse(w)
		says(w, tool, w.backBy(tool, first), "Function added goes", "Function chat comes back with package "+w.entries["chat"].Package, "Function taker gets other settings, an older entry")
	})
	w := newRulesWorld(t)
	w.approves("taker", w.changed("taker", func(e *function) { e.Package = w.again("taker", "new") }), w.entries["taker"])
	w.expect(0, "Live: ", w.confirmed()...)
	refuse(w)
	says(w, pageTool, []string{"rollback"}, "This rollback changes: 0 other files, 0 come back, 0 go", "Function taker gets package "+w.entries["taker"].Package+", an older entry")
	// What is live cannot be read, and its state is lost.
	w = newRulesWorld(t)
	own := w.releasedBy(w.asOverlay("unknown"), pageTool)
	check(os.Remove(w.state("good/" + own + ".json")))
	w.netlify.deploys[own].Functions = maps.Clone(w.netlify.deploys[own].Functions)
	w.netlify.deploys[own].Functions["foreign"] = sha([]byte("x"))
	refuse(w)
	says(w, pageTool, []string{"rollback"}, "Nobody knows what the live deploy has. Afterwards these functions run: chat, cleaner, submit_post, submit_survey, taker, version")
}

// A function that was taken away does not come back unnoticed.
func TestRemovedFunctionComesBack(t *testing.T) {
	const reason = "function taker stands in removed and does not run now"
	begin := func() (*rulesWorld, []string) {
		w := newRulesWorld(t)
		w.approves("taker")
		w.removes("taker", w.entries["taker"].Package)
		out := w.expect(0, "If this release fails its check, function taker comes back, although it stands in removed", general...)
		return w, []string{"publish", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1]}
	}
	w, args := begin()
	w.expect(0, "Live: ", args...)
	own, count := w.netlify.live, len(w.writes())
	w.expect(1, reason+"; --back-despite taker", "rollback")
	w.expect(1, reason, "rollback", "--back-despite", "chat")
	if w.netlify.live != own || len(w.writes()) != count || w.stopFile() != "" {
		t.Errorf("live %s, stop %q", w.netlify.live, w.stopFile())
	}
	out := w.expect(0, "Live again: "+first, "rollback", "--back-despite", "taker")
	if !strings.Contains(out, "Function taker comes back with package "+w.entries["taker"].Package+", which stands in removed") || w.lastState().Despite != "taker" {
		t.Errorf("%s %+v", out, w.lastState())
	}
	w.lift()
	const named = "Function taker runs and stands in removed; plan --functions takes it away"
	for range 2 {
		w.expect(0, named, "watch", "--scope", "mip")
	}
	w.commit(example(""))
	w.expect(3, named, watchArgs...) // after the rollback a person publishes first
	w.lift()
	w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
	w.expect(0, named, watchArgs...)
	// The release that took it away fails its check: the deploy before was live a moment ago, so it comes back by itself.
	w, args = begin()
	w.netlify.hook = func(http.ResponseWriter, *http.Request, func()) bool {
		if w.netlify.live != first {
			w.netlify.replies = map[string]reply{"cleaner": {200, nil, "open"}}
		} else {
			w.netlify.replies = nil
		}
		return false
	}
	w.expect(3, first+" is live again", args...)
	if !strings.Contains(w.out.String(), "Function taker comes back") || w.lastState().State != rolledBack {
		t.Errorf("%s %+v", w.out.String(), w.lastState())
	}
	// tools/deploy.py takes no function away, so this deploy is an invented one.
	w = newRulesWorld(t)
	o := w.asOverlay("removed")
	own = w.releasedBy(o, overlayTool)
	w.without(own, "taker")
	w.approves("taker")
	w.removes("taker", w.entries["taker"].Package)
	o.expects(1, reason+"; --back-despite taker", overlayTool, w.backBy(overlayTool, first)...)
	if w.netlify.live != own {
		t.Error("it went back")
	}
	o.expects(0, "Function taker comes back with package "+w.entries["taker"].Package+", which stands in removed", overlayTool, w.backBy(overlayTool, first, "--back-despite", "taker")...)
}

// A plan says what its way back would do to the function that a person has named.
func TestPlanNamesTheExcuse(t *testing.T) {
	w := newRulesWorld(t)
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = future }))
	w.expect(0, "If this release fails its check, function cleaner stops: --back-despite", append(general, "--back-despite", "cleaner")...)
	w = newRulesWorld(t)
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
	w.expect(0, "If this release fails its check, function taker comes back with a package or settings that are not approved any more: --back-despite", append(general, "--back-despite", "taker")...)
}

// The last door of the way out: a function that is live and not approved any more, or one that is missing before its time.
func TestResolveDespite(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		doubt := func(w *rulesWorld) {
			_, set := w.journalRecord()
			set(func(r *record) { r.State = unclear })
		}
		despite := func(names ...string) (args []string) {
			args = []string{"resolve", "--live", ""}
			for _, name := range names {
				args = append(args, "--back-despite", name)
			}
			return args
		}
		on := func(w *rulesWorld, args []string) []string { args[2] = w.netlify.live; return args }

		// Two functions are not approved any more, one after the other.
		w := newRulesWorld(t)
		o := w.asOverlay("not approved")
		own := w.releasedBy(o, tool)
		doubt(w)
		higher := func(e *function) { e.Priority = 11 }
		w.approves("taker", w.changed("taker", higher))
		o.expects(1, "function taker may stay although it is not approved any more: resolve --live "+own+" --back-despite taker", tool, on(w, despite())...)
		o.expects(1, "--back-despite taker", tool, on(w, despite("chat"))...)
		w.approves("chat", w.changed("chat", higher))
		o.expects(1, "--back-despite taker", tool, on(w, despite("chat"))...)
		if last := w.lastState(); last.State != unclear {
			t.Errorf("journal %+v", last)
		}
		o.expects(0, "ccepted", tool, on(w, despite("chat", "taker"))...)
		w.sound("not approved")
		if last := w.lastState(); last.Despite != "chat,taker" || !strings.Contains(last.Note, "chat, taker") || !w.good(own).Functions["taker"].same(w.entries["taker"]) {
			t.Errorf("journal %+v", last)
		}
		w.approves("chat", w.entries["chat"])
		w.expect(1, "function \"taker\": its settings are not the approved ones", general...)
		o.expects(1, "function taker: its settings are not the approved ones", overlayTool, "plan", "--source", "live")
		w.expect(0, "~ taker", append(general, "--back-despite", "taker")...)

		// The live deploy has no cleaning, and a kept state says that it has to go on.
		w = newRulesWorld(t)
		w.set("state", "goodStates", 1)
		cleaner := w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.without(first, "cleaner")
		delete(w.entries, "cleaner")
		w.approves("cleaner", cleaner)
		w.expect(0, "Live: ", w.confirmed("--back-despite", "cleaner")...)
		guard := w.netlify.live
		w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: other, Previous: guard, Manifest: "x"})
		o = w.asOverlay("missing")
		w.netlify.live = first
		o.expects(1, "function cleaner may not disappear before "+future.String()+"; if the site is good all the same: resolve --live "+first+" --back-despite cleaner", tool, on(w, despite())...)
		o.expects(1, "function cleaner may not disappear before", tool, on(w, despite("chat"))...)
		o.expects(0, "ccepted", tool, on(w, despite("cleaner"))...)
		w.sound("missing")
		if !slices.Contains(w.names("good"), guard+".json") {
			t.Errorf("the state with the time is gone: %v", w.names("good"))
		}
		for range 2 { // everything names it until it is back
			w.expect(1, "function cleaner may not disappear before", append([]string{"plan"}, w.page()...)...)
			w.commit(example(""))
			w.expect(3, "function cleaner may not disappear before", watchArgs...)
			w.lift()
			o.expects(1, "function cleaner may not disappear before", overlayTool, "plan", "--source", "live")
		}
		w.expect(1, "--back-despite cleaner", general...)
		w.expect(0, "Live: ", w.confirmed("--back-despite", "cleaner")...)
		w.sound("the cleaning is back")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")

		// A name that lifts nothing is no reason to refuse the way out. But it is said.
		w = newRulesWorld(t)
		o = w.asOverlay("not needed")
		w.releasedBy(o, tool)
		doubt(w)
		o.expects(0, "--back-despite chat was not needed", tool, on(w, despite("chat"))...)
		if last := w.lastState(); last.Despite != "" {
			t.Errorf("journal %+v", last)
		}
	})
	// A state that is damaged at the same time.
	w := newRulesWorld(t)
	own := w.releasedBy(w.asOverlay("damaged"), pageTool)
	check(os.Truncate(w.state("good/"+own+".json"), 20))
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
	w.expect(0, "Accepted: "+own, "resolve", "--live", own, "--back-despite", "taker")
	w.sound("damaged")
	if moved, _ := filepath.Glob(w.state(settings.State.WrongStates + "/*")); len(moved) != 1 {
		t.Errorf("moved: %v", moved)
	}
}
