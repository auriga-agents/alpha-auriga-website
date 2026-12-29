package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// tools/deploy.py with the kept states and the rules for functions, and both programs one after the other.

// asOverlay is this world for commands of both programs.
func (w *rulesWorld) asOverlay(name string) *stateWorld {
	return &stateWorld{world: w.world, name: name, wait: "0s"}
}

// neighbour starts every command of a program after an end of the other one. None of them may send a second request or call
// a wrong site good, see step.
func (w *stateWorld) neighbour(tool string) {
	w.t.Helper()
	live := w.netlify.live
	if tool == pageTool {
		commands := [][]string{{"check"}, {"watch", "--scope", "mip"}, watchArgs}
		if !w.wrong() { // a person looks first
			commands = append(commands, []string{"resolve", "--live", live})
		}
		for _, args := range commands {
			if w.step(pageTool, args...); w.stopFile() != "" {
				w.lift()
			}
		}
		return
	}
	if w.heal(); live != first && w.wrong() {
		return // tools/deploy.py does not read the pages, so it could build on them: a person has to look first
	}
	w.step(overlayTool, w.publishOverlay()...)
	if w.stopFile() != "" {
		w.lift()
	}
	if !w.wrong() {
		w.step(overlayTool, "resolve", "--live", live)
	}
}

// Both programs write the same bytes and the same digests, and refuse every other form of a state.
func TestSameBytes(t *testing.T) {
	odd := nodeFunctions()["taker"]
	odd.Probe = []probe{{"/api/survey/v1/answers", 405, map[string]string{"x-ü": "<b> & \u2028 \"q\" \\ \x7f", "a": "\t\n\r\b\f\x01"}, []string{"<ä> & 𝄞", ""}}}
	odd.KeepUntil = future
	one := kept{Format: 1, Deploy: first, Previous: other, Time: time.Now().UTC(), Tool: pageTool, Commit: "", Files: map[string]string{"/ü&<b>.html": fileDigest(nil), "/a.html": fileDigest(nil), "/Z.html": fileDigest(nil)},
		Functions: map[string]function{"taker": asLoaded(odd), "cleaner": asLoaded(nodeFunctions()["cleaner"]), "chat": asLoaded(goFunction("chat"))}}
	data := must(json.Marshal(one))
	change := func(from, to string) []byte {
		if !bytes.Contains(data, []byte(from)) {
			t.Fatalf("no %s in %s", from, data)
		}
		return bytes.Replace(data, []byte(from), []byte(to), 1)
	}
	cases := map[string][]byte{
		"good": data, "space": append(slices.Clone(data), '\n'), "unknown field": change(`"commit":""`, `"commit":"","x":1`), "unknown field of a function": change(`"schedule":""`, `"schedule":"","x":1`),
		"missing field": change(`,"commit":""`, ``), "no keepUntil": change(`,"keepUntil":"`+future.String()+`"`, ``), "no probe": change(`,"probe":[]`, ``), "no limit": change(`"limit":[],`, ``), "null limit": change(`"limit":[]`, `"limit":null`),
		"null routes": change(`"routes":[]`, `"routes":null`), "null probe": change(`"probe":[]`, `"probe":null`), "null headers": change(`"headers":{}`, `"headers":null`), "null functions": change(string(must(json.Marshal(one.Functions))), `null`), "null files": change(string(must(json.Marshal(one.Files))), `null`),
		"field of a limit": change(`"windowSize":60,`, ``), "field of a probe": change(`"status":405,`, ``), "capital": change(`"commit"`, `"Commit"`), "twice": change(`"commit":""`, `"commit":"","commit":""`),
		"order": change(`"format":1,"deploy":"`+first+`"`, `"deploy":"`+first+`","format":1`), "not escaped": change(`\u003cb\u003e`, `<b>`), "another format": change(`"format":1`, `"format":2`), "true": change(`"format":1`, `"format":true`),
		"another type": change(`"priority":10`, `"priority":"10"`), "a list": []byte("[]"), "empty": {},
	}
	dir := t.TempDir()
	for name, data := range cases {
		check(os.WriteFile(filepath.Join(dir, name), data, 0o600))
	}
	program := `import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from tools import deploy, kept
known, found = kept.Known(deploy.SETTINGS, deploy.SCHEMA, {}, [], [], ()), {}
for file in Path(sys.argv[2]).iterdir():
    try:
        state = known.decoded(file.read_bytes())
        found[file.name] = [kept.manifest(state), kept.settings_digest(state['functions']), kept.sha256(known.encoded(state))]
    except kept.Refusal:
        found[file.name] = []
print(json.dumps(found))`
	cmd := exec.Command("python3", "-B", "-c", program, must(filepath.Abs("../..")), dir)
	cmd.Stderr = os.Stderr
	var theirs map[string][]string
	check(json.Unmarshal(must(cmd.Output()), &theirs))
	if want := []string{one.inventory().digest(), settingsDigest(one.Functions), sha(data)}; !slices.Equal(theirs["good"], want) {
		t.Errorf("sitepub:         %v\ntools/deploy.py: %v", want, theirs["good"])
	}
	w := newWorld(t)
	c := must(loadWorld(w))
	for name, data := range cases {
		w.own("good/"+first+".json", data)
		_, err := c.stateOf(record{Action: actionPublish, State: live, Deploy: first, Good: sha(data), Manifest: one.inventory().digest(), Settings: settingsDigest(one.Functions)})
		if (err == nil) != (name == "good") || (len(theirs[name]) > 0) != (name == "good") {
			t.Errorf("%s: sitepub %v, tools/deploy.py %v", name, err, theirs[name])
		}
	}
}

// An overlay sends the live functions again with all settings, asks them, and keeps the state in the order of sitepub.
func TestOverlayKeepsTheFunctions(t *testing.T) {
	w := newRulesWorld(t)
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later })) // the time comes from the state, and not from here
	w.keep(first, w.entries)
	check(os.RemoveAll(w.state("packages")))
	o := w.asOverlay("overlay")
	before, creates := w.netlify.deploys[first], 0
	args := o.publishOverlay()
	draft := append(append([]string{"draft"}, args[1:3]...), "--confirm-plan")
	code, out := o.start(overlayTool, append([]string{"plan"}, args[1:3]...), false)
	if code != 0 {
		t.Fatal(out)
	}
	o.expects(0, "awaiting read-back", overlayTool, append(draft, regexpFind(out, `"planSha256": "([0-9a-f]{64})"`))...)
	if last := w.lastState(); last.Action != actionDraft || last.State != "done" || w.netlify.live != first || slices.ContainsFunc(w.names("good"), func(name string) bool { return strings.HasSuffix(name, ".pending") }) {
		t.Errorf("draft: %+v, live %s, %v", last, w.netlify.live, w.names("good"))
	}
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if isCreate(r) {
			creates++
			last := w.lastState()
			var one kept
			data := must(os.ReadFile(w.state("good/" + last.Print + ".pending")))
			check(json.Unmarshal(data, &one))
			if last.State != started || last.Good != sha(data) || last.Settings != settingsDigest(one.Functions) || last.Manifest != one.inventory().digest() || one.Deploy != "" || one.Previous != first || one.Tool != overlayTool || len(w.names("packages")) != len(w.entries) {
				t.Errorf("before the request: %+v, %+v", last, one)
			}
		}
		return false
	}
	o.expects(0, `"published": true`, overlayTool, args...)
	w.netlify.hook = nil
	own := w.netlify.live
	now := w.netlify.deploys[own]
	if creates != 1 || own == first || !maps.Equal(now.Functions, before.Functions) || digestOf(now.config) != digestOf(before.config) || digestOf(now.schedules) != digestOf(before.schedules) || w.liveFile("/about.html") != "<p>Overlay 1</p>" {
		t.Errorf("live %s: %v %v %v", own, now.Functions, now.config, now.schedules)
	}
	if !slices.Contains(w.netlify.asked, "live GET /.netlify/functions/cleaner") || !slices.Contains(w.netlify.asked, "draft GET /.netlify/functions/cleaner") {
		t.Errorf("asked %v", w.netlify.asked)
	}
	w.sound("overlay")
	if one := w.good(own); !one.Functions["cleaner"].KeepUntil.Equal(future.Time) || one.Previous != first {
		t.Errorf("state %+v", one)
	}
	// Each program goes on after the other one.
	w.expect(0, "Fingerprint", general...)
	w.release(w.page()...)
	o.expects(1, "belongs to sitepub", overlayTool, "rollback", "--expect", w.netlify.live, "--to", own)
	w.expect(0, "Live again: "+own, "rollback")
	w.lift()
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	last := w.netlify.live
	w.expect(1, "it belongs to tools/deploy.py", "rollback")
	o.expects(0, "rolled back", overlayTool, "rollback", "--expect", last, "--to", own)
	w.sound("after both")
	o.expects(0, "rolled back", overlayTool, "rollback", "--expect", own, "--to", first)
	w.sound("the first one")
	w.commit(example(""))
	w.expect(0, "Live: ", watchArgs...)
}

// What a plan of functions refuses in sitepub, an overlay refuses, too, before the first request that writes.
func TestOverlayRules(t *testing.T) {
	for name, one := range map[string]struct {
		set    func(*rulesWorld)
		reason string
	}{
		"1: settings": {func(w *rulesWorld) { w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 })) }, "function taker: its settings are not the approved ones: p; review required"},
		"1: package":  {func(w *rulesWorld) { w.approves("taker") }, "unexpected function taker"},
		"2: too early": {func(w *rulesWorld) {
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			w.keep(first, w.entries)
			w.approves("cleaner")
			w.removes("cleaner", w.entries["cleaner"].Package)
		}, "stands in removed, but its keepUntil is not over"},
		"4: another state": {func(w *rulesWorld) {
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			w.keep(other, w.entries)
		}, "keepUntil of function cleaner may not end before " + future.String()},
		"4: clock": {func(w *rulesWorld) {
			w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionDraft, State: started})
		}, "the clock is before the last line of the journal"},
		"5: a file": {func(w *rulesWorld) {
			w.netlify.deploys[first].Files["/API/Survey/v1/answers.html"] = fileDigest([]byte("x"))
			w.keep(first, w.entries)
		}, "hides the file /API/Survey/v1/answers.html"},
		"7: number": {func(w *rulesWorld) {
			w.set("functions", "limits", map[string]any{"rules": 0, "window": 180, "aggregateBy": []any{"ip", "domain"}})
		}, "1 routes have a limit, and 0 are possible"},
		"7: window": {func(w *rulesWorld) {
			w.set("functions", "limits", map[string]any{"rules": 2, "window": 30, "aggregateBy": []any{"ip", "domain"}})
		}, "function taker has a limit that would be dropped"},
		"8: other than sent": {func(w *rulesWorld) {
			next := w.changed("taker", func(e *function) { e.Priority = 11 })
			w.approves("taker", next, w.entries["taker"])
			w.netlify.deploys[first].config["taker"]["priority"] = 11
		}, "function taker is not the one that was sent last"},
		"8: missing": {func(w *rulesWorld) {
			d := w.netlify.deploys[first]
			d.Functions = maps.Clone(d.Functions)
			delete(d.Functions, "taker")
		}, "a function is missing"},
		"8: edge functions": {func(w *rulesWorld) { w.netlify.edge = true }, "unsupported settings"},
		"other files":       {func(w *rulesWorld) { w.netlify.deploys[first].Files["/x.html"] = fileDigest([]byte("x")) }, "has other files than its kept state"},
		"another package": {func(w *rulesWorld) {
			put(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip"), "x")
			check(os.RemoveAll(w.state("packages"))) // otherwise the own copy counts
		}, "not the published one"},
		"no package": {func(w *rulesWorld) {
			check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
			check(os.RemoveAll(w.state("packages")))
		}, "no approved package for function taker"},
		"damaged older state": {func(w *rulesWorld) {
			w.keep(other, w.entries)
			check(os.Truncate(w.state("good/"+other+".json"), 60))
		}, "the kept state of deploy " + other + " is damaged; look at the site, then use resolve of sitepub"},
		"unknown deploy": {func(w *rulesWorld) {
			d := *w.netlify.deploys[first]
			w.netlify.deploys[other], w.netlify.live = &d, other
		}, "no kept state of deploy " + other + "; look at the site, then use adopt --live " + other + " of sitepub"},
	} {
		t.Run(name, func(t *testing.T) {
			w := newRulesWorld(t)
			w.t = t
			o := w.asOverlay(name)
			good := o.publishOverlay()
			w.approves("taker", w.entries["taker"])
			one.set(w)
			lines := len(w.records())
			o.expects(1, one.reason, overlayTool, "plan", "--source", "live")
			o.expects(1, one.reason, overlayTool, good...)
			if len(w.writes()) != 0 || len(w.records()) != lines || w.stopFile() != "" {
				t.Errorf("sent %v, journal %v", w.writes(), w.records()[lines:])
			}
		})
	}
	// A prepared removal does not stop an overlay, and a package only of the program is enough.
	w := newRulesWorld(t)
	w.approves("taker")
	w.removes("taker", w.entries["taker"].Package)
	check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
	o := w.asOverlay("removed")
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	w.sound("removed")
}

// A function that answers something else ends a draft, and leaves a release open for a person.
func TestOverlayProbe(t *testing.T) {
	for what, bad := range map[string]reply{"status": {200, map[string]string{"x-a": "b"}, "text"}, "header": {405, map[string]string{"x-a": "c"}, "text"}, "body": {405, map[string]string{"x-a": "b"}, "text "}} {
		w := newRulesWorld(t)
		w.entries["taker"] = w.changed("taker", func(e *function) {
			e.Probe = []probe{{"/api/survey/v1/answers", 405, map[string]string{"x-a": "b"}, []string{"text"}}}
		})
		w.approves("taker", w.entries["taker"])
		w.keep(first, w.entries)
		w.netlify.replies = map[string]reply{"taker": {405, map[string]string{"x-a": "b"}, "text"}}
		o := w.asOverlay(what)
		args := o.publishOverlay()
		w.netlify.hook = func(http.ResponseWriter, *http.Request, func()) bool {
			if w.netlify.live != first {
				w.netlify.replies["taker"] = bad
			}
			return false
		}
		code, out := o.start(overlayTool, args, false)
		if last := w.lastState(); code != 1 || !strings.Contains(out, "function taker: /api/survey/v1/answers: ") || last.State != created || w.stopFile() == "" || slices.Contains(w.names("good"), w.netlify.live+".json") {
			t.Errorf("%s: %d %s %+v", what, code, out, last)
		}
		w.netlify.hook = nil
		w.netlify.replies["taker"] = reply{405, map[string]string{"x-a": "b"}, "text"} // the fault was in this release
		w.lift()
		w.expect(1, "has no result yet", "check")
		o.expects(0, "rolled back", overlayTool, "rollback", "--expect", w.netlify.live, "--to", first)
		w.sound(what)
	}
}

// The way back of tools/deploy.py has the same rules as the one of sitepub.
func TestOverlayWayBack(t *testing.T) {
	begin := func() (*rulesWorld, *stateWorld, []string) {
		w := newRulesWorld(t)
		o := w.asOverlay("way back")
		o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
		return w, o, []string{"rollback", "--expect", w.netlify.live, "--to", first}
	}
	for name, one := range map[string]struct {
		set    func(*rulesWorld)
		reason string
	}{
		"no state": {func(w *rulesWorld) { once(w.state("good/" + first + ".json")) }, "no kept state of deploy " + first + ", so there is no way back to it"},
		"damaged":  {func(w *rulesWorld) { check(os.Truncate(w.state("good/"+first+".json"), 60)) }, "the kept state of deploy " + first + " is damaged; look at the site, then use resolve of sitepub"},
		"1: not approved": {func(w *rulesWorld) {
			w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
		}, "no way back to " + first + ": function taker is not approved any more"},
		"4: a later time": {func(w *rulesWorld) {
			now := maps.Clone(w.entries)
			now["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			w.keepAsOther(w.netlify.live, now)
		}, "no way back to " + first + ": keepUntil of function cleaner may not end before"},
		"4: clock": {func(w *rulesWorld) {
			w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionDraft, State: started})
		}, "the clock is before"},
		"7": {func(w *rulesWorld) {
			w.set("functions", "limits", map[string]any{"rules": 0, "window": 180, "aggregateBy": []any{"ip", "domain"}})
		}, "no way back to " + first + ": 1 routes have a limit"},
		"8: settings": {func(w *rulesWorld) {
			w.approves("taker", w.entries["taker"], w.changed("taker", func(e *function) { e.Priority = 11 }))
			w.netlify.deploys[first].config["taker"]["priority"] = 11
		}, "function taker is not the one that was sent last"},
		"8: files": {func(w *rulesWorld) { w.netlify.deploys[first].Files["/x.html"] = fileDigest([]byte("x")) }, "has other files than its kept state"},
		"no package": {func(w *rulesWorld) {
			check(os.Remove(filepath.Join(w.dir, "packages", w.entries["taker"].Package+".zip")))
			check(os.RemoveAll(w.state("packages")))
		}, "no approved package for function taker"},
	} {
		t.Run(name, func(t *testing.T) {
			w, o, back := begin()
			w.t, o.t = t, t
			live, count := w.netlify.live, len(w.writes())
			one.set(w)
			lines := len(w.records())
			o.expects(1, one.reason, overlayTool, back...)
			if name == "8: settings" { // no permission lifts this, also not for this function
				w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
				o.expects(1, one.reason, overlayTool, append(back, "--back-despite", "taker")...)
			}
			if w.netlify.live != live || len(w.writes()) != count || len(w.records()) != lines || w.stopFile() != "" {
				t.Errorf("live %s, sent %v, journal %v", w.netlify.live, w.writes()[count:], w.records()[lines:])
			}
		})
	}
	w, o, back := begin()
	o.expects(1, "--back-despite taker lifts nothing", overlayTool, append(back, "--back-despite", "taker")...)
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
	o.expects(1, "function taker is not approved any more", overlayTool, append(back, "--back-despite", "chat")...)
	o.expects(0, "rolled back", overlayTool, append(back, "--back-despite", "taker")...)
	if last := w.lastState(); last.Despite != "taker" || last.State != rolledBack || last.Good != "" {
		t.Errorf("journal %+v", last)
	}
	w.sound("despite")
	// Never the time of a kept state, whatever is named.
	w, o, back = begin()
	now := maps.Clone(w.entries)
	now["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.keepAsOther(w.netlify.live, now)
	o.expects(1, "keepUntil of function cleaner may not end before", overlayTool, append(back, "--back-despite", "cleaner")...)
}

// resolve of tools/deploy.py writes the state before the word of the person, from the pending one.
func TestOverlayResolve(t *testing.T) {
	begin := func(state string) (*rulesWorld, *stateWorld) { // its release is live and has no result
		w := newRulesWorld(t)
		w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.approves("cleaner", w.entries["cleaner"])
		w.keep(first, w.entries)
		o := w.asOverlay("resolve")
		o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
		_, set := w.journalRecord()
		set(func(r *record) { r.State = state })
		return w, o
	}
	for _, state := range []string{created, unclear} {
		w, o := begin(state)
		own := w.netlify.live
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later })) // it does not come from here
		count := len(w.writes())
		w.expect(1, "of tools/deploy.py", "resolve", "--live", own) // only its own program closes it
		w.expect(1, "of tools/deploy.py", "adopt", "--live", own)
		o.expects(0, "accepted", overlayTool, "resolve", "--live", own)
		w.sound(state)
		last, one := w.lastState(), w.good(own)
		if last.Tool != overlayTool || last.State != accepted || last.Good == "" || !one.Functions["cleaner"].KeepUntil.Equal(future.Time) || one.Previous != first || len(w.writes()) != count {
			t.Errorf("journal %+v, state %+v", last, one)
		}
		w.expect(0, "are correct", append([]string{"check"}, w.after()...)...)
		o.expects(1, "Nothing is open", overlayTool, "resolve", "--live", w.netlify.live)
	}
	// Without the pending state the configuration counts, and rule 4 holds.
	for name, damage := range map[string]func(string){"missing": once, "damaged": func(file string) { check(os.Truncate(file, 80)) }} {
		w, o := begin(unclear)
		for _, file := range w.names("good") {
			if strings.HasSuffix(file, ".pending") {
				damage(w.state("good/" + file))
			}
		}
		w.expect(1, "of tools/deploy.py", "resolve", "--live", w.netlify.live)
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = past }))
		o.expects(1, "keepUntil of function cleaner may not end before", overlayTool, "resolve", "--live", w.netlify.live)
		w.approves("cleaner", w.entries["cleaner"])
		o.expects(0, "accepted", overlayTool, "resolve", "--live", w.netlify.live)
		w.sound(name)
	}
	w, o := begin(unclear)
	w.netlify.deploys[w.netlify.live].Files["/x.html"] = fileDigest([]byte("x"))
	o.expects(1, "is not the one that was released", overlayTool, "resolve", "--live", w.netlify.live)
	w, o = begin(unclear)
	w.approves("taker", w.entries["taker"], w.changed("taker", func(e *function) { e.Priority = 11 }))
	w.netlify.deploys[w.netlify.live].config["taker"]["priority"] = 11
	o.expects(1, "is not the one that was released", overlayTool, "resolve", "--live", w.netlify.live)
	w, o = begin(unclear)
	w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionDraft, State: started})
	o.expects(1, "the clock is before", overlayTool, "resolve", "--live", w.netlify.live)
	// The deploy before is live again: its state stays as it is.
	w, o = begin(unclear)
	w.netlify.live = first
	before := must(os.ReadFile(w.state("good/" + first + ".json")))
	o.expects(0, "accepted", overlayTool, "resolve", "--live", first)
	if w.sound("the old one"); !bytes.Equal(before, must(os.ReadFile(w.state("good/"+first+".json")))) {
		t.Error("the state was written again")
	}
	// The answer with the ID was lost: the claimed entry keeps its pending state.
	w, o = begin(created)
	own := w.netlify.live
	_, set := w.journalRecord()
	set(func(r *record) { r.State, r.Deploy = started, "" })
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later }))
	o.expects(0, "accepted", overlayTool, "resolve", "--live", own)
	w.sound("lost ID")
	if one := w.good(own); one.Previous != first || !one.Functions["cleaner"].KeepUntil.Equal(future.Time) {
		t.Errorf("state %+v", one)
	}
}

// after publishes a page, so that `check` has something to open.
func (w *rulesWorld) after() []string {
	w.release(w.page()...)
	return nil
}

// overlayEndings are the ones of tools/deploy.py.
func overlayEndings() map[string]ending {
	overlay := func(w *stateWorld) []string {
		w.commit(finished())
		check(os.RemoveAll(w.state("packages")))
		return w.publishOverlay()
	}
	return map[string]ending{
		"publish": {"", overlay},
		"second publish": {"", func(w *stateWorld) []string {
			w.set("state", "goodStates", 1)
			w.keep(other, map[string]function{"chat": goFunction("chat")})
			w.commit(finished())
			w.mustRun(overlayTool, w.publishOverlay()...)
			return w.publishOverlay()
		}},
		"other list": {"list", overlay},
		"rollback": {"", func(w *stateWorld) []string {
			w.mustRun(overlayTool, overlay(w)...)
			return []string{"rollback", "--expect", w.netlify.live, "--to", first}
		}},
		"resolve": {"", func(w *stateWorld) []string {
			w.mustRun(overlayTool, overlay(w)...)
			_, set := w.journalRecord()
			set(func(r *record) { r.State = unclear })
			return []string{"resolve", "--live", w.netlify.live}
		}},
	}
}

// tools/deploy.py ends before every single change on the disk. sitepub comes next, then a person leads back.
func TestOverlayEndsAtEachStep(t *testing.T) {
	for name, one := range overlayEndings() {
		t.Run(name, func(t *testing.T) {
			s := scenario{name, overlayTool, one.damage, false, one.prepare}
			w, args := newStateWorld(t, s, "steps")
			list := filepath.Join(w.dir, "steps.txt")
			w.env = []string{"OVERLAY_STEPS=" + list}
			w.start(overlayTool, args, false)
			steps := strings.Split(string(must(os.ReadFile(list))), "\n")
			if len(steps) < 2 {
				t.Fatalf("steps: %v", steps)
			}
			t.Logf("%q", steps)
			for i, step := range steps {
				t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
					t.Parallel()
					w, args := newStateWorld(t, s, fmt.Sprintf("before %d %s", i+1, step))
					w.env = []string{"OVERLAY_END=" + fmt.Sprint(i+1)}
					if code, out := w.start(overlayTool, args, false); code != -1 {
						t.Fatalf("the program did not end: %d %s", code, out)
					}
					w.whole()
					w.env = nil
					w.neighbour(pageTool)
					w.calm()
					w.recover()
				})
			}
		})
	}
}

// As on the day when this program arrives: a journal without the new fields, and no states. Everything refuses with the way
// out, and nothing on the disk changes before that.
func TestOverlayWithAnOldJournal(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("old journal")
	good := o.publishOverlay()
	o.expects(0, `"published": true`, overlayTool, good...)
	own, next := w.netlify.live, o.publishOverlay()
	lines := []byte{}
	for _, r := range w.records() {
		if r.Good, r.Settings, r.Manifest = "", "", ""; r.Action != actionResolve {
			lines = append(append(lines, must(json.Marshal(r))...), '\n')
		}
	}
	w.own(settings.State.Journal, lines)
	check(os.RemoveAll(w.state("good")))
	check(os.RemoveAll(w.state("packages")))
	before, count := tree(w.state("")), len(w.writes())
	reason := "no kept state of deploy " + own + "; look at the site, then use adopt --live " + own + " of sitepub"
	o.expects(1, reason, overlayTool, "plan", "--source", "live")
	o.expects(1, reason, overlayTool, next...)
	o.expects(1, "no kept state of deploy "+first, overlayTool, "rollback", "--expect", own, "--to", first)
	o.expects(1, "Nothing is open", overlayTool, "resolve", "--live", own)
	if after := tree(w.state("")); !maps.Equal(before, after) || len(w.names("good"))+len(w.names("packages")) > 0 || len(w.writes()) != count {
		t.Errorf("the state directory changed: %v", slices.Sorted(maps.Keys(after)))
	}
	w.expect(0, "Accepted: "+own, "adopt", "--live", own)
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	w.sound("after adopt")
	o.expects(0, "rolled back", overlayTool, "rollback", "--expect", w.netlify.live, "--to", own)
}

// The token goes only to the address that the private host file names.
func TestOverlayToken(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("token")
	w.host["secret"].(map[string]any)["address"] = "http://127.0.0.1:1/api/v1"
	o.expects(1, "does not allow the token for this service address", overlayTool, "plan", "--source", "live")
	w.host["secret"].(map[string]any)["address"] = w.netlify.URL + "/api/v1"
	w.host["packages"] = w.state("packages")
	o.expects(1, "the approved packages need a directory of their own", overlayTool, "plan", "--source", "live")
	delete(w.host, "packages")
	o.expects(1, "Missing key: host.packages", overlayTool, "plan", "--source", "live")
}

// A function that needs a moment is asked again.
func TestOverlayProbeNeedsAMoment(t *testing.T) {
	w := newRulesWorld(t)
	w.entries["taker"] = w.changed("taker", func(e *function) {
		e.Probe = []probe{{"/api/survey/v1/answers", 200, map[string]string{}, []string{"ready"}}}
	})
	w.approves("taker", w.entries["taker"])
	w.keep(first, w.entries)
	w.set("times", "readBackWait", "20s")
	w.netlify.replies = map[string]reply{"taker": {502, nil, ""}}
	w.netlify.hook = func(http.ResponseWriter, *http.Request, func()) bool {
		if len(w.netlify.asked) > 3 {
			w.netlify.replies["taker"] = reply{200, nil, "ready"}
		}
		return false
	}
	o := w.asOverlay("moment")
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
}

// The answers could be those of a deploy that came in between: then nothing calls the release good.
func TestOverlayMovedDuringTheProbes(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("moved")
	args := o.publishOverlay()
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if w.netlify.live != first && w.netlify.live != other && r.URL.Path == "/.netlify/functions/cleaner" {
			d := *w.netlify.deploys[w.netlify.live]
			w.netlify.deploys[other], w.netlify.live = &d, other
		}
		return false
	}
	o.expects(1, "Production moved during the release", overlayTool, args...)
	if last := w.lastState(); last.State != created || w.netlify.live != other {
		t.Errorf("journal %+v, live %s", last, w.netlify.live)
	}
}

// tools/deploy.py tidies up as sitepub does, and keeps the pending state of the other program.
func TestOverlayTidies(t *testing.T) {
	w := newRulesWorld(t)
	w.set("state", "goodStates", 1)
	o := w.asOverlay("tidy")
	old := w.entries["taker"].Package
	next := w.changed("taker", func(e *function) { e.Package = w.again("taker", "next") })
	w.approves("taker", next, w.entries["taker"])
	w.expect(0, "Live: ", w.confirmed()...)
	own := w.netlify.live
	w.approves("taker", next)
	w.own("good/notes.txt", []byte("x"))
	w.own("packages/notes.txt", []byte("x"))
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	live := w.netlify.live
	w.soundWithNotes("overlay")
	if got := w.names("good"); !slices.Equal(got, []string{own + ".json", live + ".json", "notes.txt"}) || slices.Contains(w.names("packages"), old+".zip") {
		t.Errorf("states %v, packages %v", got, w.names("packages"))
	}
	// A package that only a kept state names stays.
	w.approves("taker", w.changed("taker", func(e *function) { e.Package = w.again("taker", "third") }))
	(&app{config: must(loadWorld(w.world)), out: os.Stderr}).tidy(live)
	w.own("good/"+strings.Repeat("0", 64)+".pending", []byte("closed long ago"))
	o.expects(0, "rolled back", overlayTool, "rollback", "--expect", live, "--to", own, "--back-despite", "taker")
	if got := w.names("good"); slices.ContainsFunc(got, func(name string) bool { return strings.HasSuffix(name, ".pending") }) || !slices.Contains(w.names("packages"), next.Package+".zip") {
		t.Errorf("states %v, packages %v", got, w.names("packages"))
	}
	// An entry of sitepub in doubt, and the word of a person for one of tools/deploy.py.
	w = newRulesWorld(t)
	w.release(w.page()...)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = unclear })
	pending := w.lastState().Print + ".pending"
	w.line(record{Tool: overlayTool, Action: actionPublish, State: unclear, Deploy: other, Previous: first, Time: time.Now()})
	w.asOverlay("both").expects(0, "accepted", overlayTool, "resolve", "--live", w.netlify.live)
	if !slices.Contains(w.names("good"), pending) {
		t.Errorf("the pending state of the other program is gone: %v", w.names("good"))
	}
	w.expect(0, "Accepted: ", "resolve", "--live", w.netlify.live)
	w.sound("both")
}

func TestOverlayResolveWithoutAPackage(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("packages")
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = unclear })
	for _, dir := range []string{"packages", "state/packages"} {
		check(os.Remove(filepath.Join(w.dir, dir, w.entries["taker"].Package+".zip")))
	}
	o.expects(0, "Before the next release: no approved package for function taker", overlayTool, "resolve", "--live", w.netlify.live)
}

// Also a plan is refused with the way out of the open entry, and not with one that does not help.
func TestOverlayInDoubt(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("in doubt")
	o.expects(0, `"published": true`, overlayTool, o.publishOverlay()...)
	_, set := w.journalRecord()
	for state, reason := range map[string]string{created: "The last publish of this tool has no result yet; look at the site, then run resolve, or rollback if it is live", unclear: "The site is in doubt since a publish of tools/deploy.py"} {
		set(func(r *record) { r.State = state })
		o.expects(1, reason, overlayTool, "plan", "--source", "live")
	}
	// The stop file is about changes. A plan changes nothing.
	set(func(*record) {})
	w.own("STOP", []byte("x"))
	o.expects(1, "STOP is set", overlayTool, "publish", "--source", "live", "--confirm-plan", unplanned)
}
