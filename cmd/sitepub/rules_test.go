package main

import (
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// Function releases and rules 1 to 9 of the functions. The state of the first deploy is made here, see keep.

var (
	future  = deadline{time.Now().Add(48 * time.Hour).UTC().Truncate(time.Second)}
	later   = deadline{future.Add(24 * time.Hour)}
	past    = deadline{time.Now().Add(-48 * time.Hour).UTC().Truncate(time.Second)}
	other   = strings.Repeat("b", 24)
	general = []string{"plan", "--functions"}
)

// A rulesWorld has two functions in TypeScript and the ones in Go, live and approved, and the state of this release.
type rulesWorld struct {
	*world
	entries map[string]function // live
}

func newRulesWorld(t *testing.T) *rulesWorld {
	w := &rulesWorld{newFunctionWorld(t), nodeFunctions()}
	for name := range settings.Functions.Approved {
		w.entries[name] = goFunction(name)
	}
	w.keep(first, w.entries)
	return w
}

// approves sets the approved entries of a function; none takes it out of the list.
func (w *rulesWorld) approves(name string, entries ...function) {
	list := w.config["functions"].(map[string]any)["approved"].(map[string]any)
	if delete(list, name); len(entries) > 0 {
		all := []any{}
		for _, e := range entries {
			all = append(all, configEntry(e))
		}
		list[name] = all
	}
}

func (w *rulesWorld) removes(name string, digests ...string) {
	w.set("functions", "removed", map[string]any{name: digests})
}

// changed returns the live entry of a function with a change, and has its package on the disk.
func (w *rulesWorld) changed(name string, change func(*function)) function {
	e := w.entries[name]
	e.Limit, e.Routes, e.Probe = slices.Clone(e.Limit), slices.Clone(e.Routes), slices.Clone(e.Probe)
	change(&e)
	return e
}

// again returns another package for a function.
func (w *rulesWorld) again(name, text string) string {
	files := map[string][]byte{}
	for _, file := range settings.Functions.Kinds["nodejs24.x"].Files {
		files[strings.ReplaceAll(file, "{name}", name)] = []byte(text)
	}
	data := archive(files)
	put(filepath.Join(w.dir, "packages", sha(data)+".zip"), string(data))
	return sha(data)
}

func (w *rulesWorld) page() []string {
	return []string{"--commit", w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"about\"\n---\n\nNew.\n")}), "--page", "en/about.qmd"}
}

// live again as it was, with nothing sent.
func (w *rulesWorld) untouched() {
	w.t.Helper()
	if w.netlify.live != first || len(w.writes()) != 0 {
		w.t.Errorf("live %s, sent %v", w.netlify.live, w.writes())
	}
}

func (w *world) lastState() record { last, _ := w.journalRecord(); return last }

// Two functions change and one is new: the release sends all of them, no file changes, and the others stay.
func TestFunctionRelease(t *testing.T) {
	w := newRulesWorld(t)
	taker := w.changed("taker", func(e *function) {
		e.Package, e.Limit[0].WindowLimit = w.again("taker", "new"), 30
		e.Probe = []probe{{"/api/survey/v1/answers", 405, map[string]string{"content-type": "text/plain"}, []string{"POST only"}}}
	})
	added := w.changed("taker", func(e *function) { e.Package, e.Routes, e.Limit = w.again("status", "x"), []string{}, nil })
	w.approves("taker", taker, w.entries["taker"])
	w.approves("status", added)
	w.netlify.replies = map[string]reply{"taker": {405, map[string]string{"content-type": "text/plain"}, "POST only"}}
	w.expect(0, "Not released: function status", append([]string{"plan"}, w.page()...)...)
	out := w.expect(0, "Fingerprint", general...)
	for _, part := range []string{"~ taker", "+ status", w.entries["taker"].Package, taker.Package, `"windowLimit":60`, `"windowLimit":30`} {
		if !strings.Contains(out, part) {
			t.Errorf("the plan does not show %q:\n%s", part, out)
		}
	}
	if strings.Contains(out, "chat") {
		t.Errorf("the plan shows a function that stays:\n%s", out)
	}
	w.untouched()
	confirm := []string{"--functions", "--confirm", printRule.FindStringSubmatch(out)[1]}
	before := w.liveFiles()

	w.expect(0, "Draft: ", append([]string{"draft"}, confirm...)...)
	if last := w.lastState(); w.netlify.live != first || w.creates() != 1 || w.stopFile() != "" || last.Action != actionDraft {
		t.Errorf("draft: live %s, %d creates, stop %q, journal %v", w.netlify.live, w.creates(), w.stopFile(), last)
	}
	w.expect(0, "Live: ", append([]string{"publish"}, confirm...)...)
	now := w.netlify.deploys[w.netlify.live]
	if w.netlify.live == first || !maps.Equal(w.liveFiles(), before) || now.Functions["taker"] != taker.Package || now.Functions["status"] != added.Package || now.Functions["chat"] != w.entries["chat"].Package ||
		digestOf(now.config["taker"]) != digestOf(taker.sent()) || len(now.schedules) != 1 {
		t.Errorf("live %s: %v %v %v", w.netlify.live, now.Functions, now.config, now.schedules)
	}
	if last := w.lastState(); last.State != live || last.Deploy != w.netlify.live || last.Previous != first || len(last.Files) != 0 {
		t.Errorf("journal: %+v", last)
	}
	// Every probe is asked once for each deploy, and only with GET.
	want := []string{"draft GET /.netlify/functions/cleaner", "draft GET /api/survey/v1/answers", "live GET /.netlify/functions/cleaner", "live GET /api/survey/v1/answers"}
	if got := slices.Compact(slices.Sorted(slices.Values(w.netlify.asked))); !slices.Equal(got, want) || len(w.netlify.asked) != 6 {
		t.Errorf("asked: %v", w.netlify.asked)
	}
	// Afterwards nothing is left to do.
	all := maps.Clone(w.entries)
	all["taker"], all["status"] = taker, added
	out = w.expect(0, "Fingerprint", general...)
	w.expect(1, "nothing to publish", "publish", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1])
	w.expect(1, "nothing to publish", "draft", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1])
	if out := w.expect(0, "are correct", "check"); w.creates() != 3 {
		t.Error(out, w.writes())
	}
}

// A function release has no pages, and watch cannot make one.
func TestFunctionsApart(t *testing.T) {
	w := newRulesWorld(t)
	commit, none := w.commit(nil), strings.Repeat("0", 64)
	for _, args := range [][]string{
		{"plan", "--functions", "--page", "en/about.qmd"}, {"plan", "--functions", "--scope", "mip"}, {"plan", "--functions", "--commit", commit},
		{"publish", "--functions", "--confirm", none, "--page", "en/about.qmd"}, {"draft", "--functions", "--confirm", none, "--scope", "mip"}, {"publish", "--functions"}, {"draft", "--functions"},
		{"watch", "--scope", "mip", "--functions"}, {"watch", "--scope", "mip", "--back-despite", "cleaner"}, {"check", "--back-despite", "cleaner"}, {"rollback", "--back-despite", "cleaner", "--back-despite", "chat"},
	} {
		if code, out := w.run(args...); code != exitUsage {
			t.Errorf("%v: code %d %s", args, code, out)
		}
	}
	w.expect(1, "not the confirmed one", "publish", "--functions", "--confirm", none)
	w.expect(1, "not the confirmed one", "draft", "--functions", "--confirm", none)
	w.untouched()
}

// The fingerprint covers the package, every setting, keepUntil, probe, and the lifted way back.
func TestFingerprintOfFunctions(t *testing.T) {
	w := newRulesWorld(t)
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.keep(first, w.entries)
	w.approves("cleaner", w.entries["cleaner"])
	seen := map[string]string{}
	for what, change := range map[string]func(*function){
		"nothing": func(*function) {}, "package": func(e *function) { e.Package = w.again("taker", "new") }, "priority": func(e *function) { e.Priority = 11 }, "limit": func(e *function) { e.Limit[0].WindowLimit = 61 },
		"route": func(e *function) { e.Routes = []string{"/api/x"} }, "version": func(e *function) { e.BootstrapVersion = "2.33.1" }, "keepUntil": func(e *function) { e.KeepUntil = past },
		"probe": func(e *function) { e.Probe = []probe{{"/x", 200, map[string]string{}, []string{""}}} }, "probe, body": func(e *function) { e.Probe = []probe{{"/x", 200, map[string]string{}, []string{"x"}}} },
		"probe, header": func(e *function) { e.Probe = []probe{{"/x", 200, map[string]string{"a": "b"}, []string{""}}} },
	} {
		w.approves("taker", w.changed("taker", change), w.entries["taker"])
		if what == "keepUntil" || strings.HasPrefix(what, "probe") || what == "nothing" { // two entries with the same settings are refused
			w.approves("taker", w.changed("taker", change))
		}
		out := w.expect(0, "Fingerprint", general...)
		print := printRule.FindStringSubmatch(out)[1]
		if twin := seen[print]; twin != "" {
			t.Errorf("%s and %s have the same fingerprint", what, twin)
		}
		if seen[print] = what; (what == "nothing") == strings.Contains(out, "~ taker") {
			t.Errorf("%s: %s", what, out)
		}
	}
	// The same release with and without its way back.
	lifted := &plan{Want: inventory{}, Despite: "cleaner"}
	if lifted.fingerprint() == (&plan{Want: inventory{}}).fingerprint() {
		t.Error("the fingerprint does not cover --back-despite")
	}
	w.untouched()
}

// Rule 1: only what is approved is sent, with these bytes.
func TestRule1(t *testing.T) {
	w := newRulesWorld(t)
	args := append([]string{"plan"}, w.page()...)
	// The live settings are those of the last release and not approved any more.
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
	w.expect(1, "not the approved ones: p;", args...)
	w.expect(1, "not the approved ones: p;", general...)
	// --back-despite is about the way back. It never lets a page release send such a function.
	w.expect(1, "function taker: package and settings are not approved", append(args, "--back-despite", "taker")...)
	good := w.again("taker", "new")
	w.approves("taker", w.changed("taker", func(e *function) { e.Package = good }), w.entries["taker"])
	w.expect(0, "Fingerprint", general...)
	put(filepath.Join(w.dir, "packages", good+".zip"), "x")
	w.expect(1, "not the published one", general...)
	bad := goPackage("taker")
	put(filepath.Join(w.dir, "packages", sha(bad)+".zip"), string(bad))
	w.approves("taker", w.changed("taker", func(e *function) { e.Package = sha(bad) }), w.entries["taker"])
	w.expect(1, "other files than expected", general...)
	w.untouched()
}

// Rule 2: a live function must be approved, or its package stands in `removed` and its keepUntil is over.
func TestRule2(t *testing.T) {
	w := newRulesWorld(t)
	page := w.page()
	plan := append([]string{"plan"}, page...)
	w.approves("taker")
	w.expect(1, "unexpected function", plan...)
	w.expect(1, "unexpected function", general...)
	w.removes("taker", strings.Repeat("0", 64))
	w.expect(1, "unexpected function", plan...)
	// Its removal is prepared: pages go on, and it is sent again with the settings of the state.
	w.removes("taker", w.entries["taker"].Package)
	before := w.netlify.deploys[first]
	w.release(page...)
	after := w.netlify.deploys[w.netlify.live]
	if w.netlify.live == first || !maps.Equal(before.Functions, after.Functions) || digestOf(before.config) != digestOf(after.config) {
		t.Errorf("the functions changed: %v %v", after.Functions, after.config)
	}
	// Not before its time, whatever a state says: the newest one or an older one.
	for _, id := range []string{first, other} {
		w := newRulesWorld(t)
		plan := append([]string{"plan"}, w.page()...)
		w.approves("cleaner")
		w.removes("cleaner", w.entries["cleaner"].Package)
		w.expect(0, "Fingerprint", plan...)
		kept := maps.Clone(w.entries)
		kept["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.keep(id, kept)
		w.expect(1, "stands in removed, but its keepUntil is not over", plan...)
		w.expect(1, "stands in removed, but its keepUntil is not over", general...)
		w.untouched()
	}
}

// Rule 3: a function goes only with a function release and with its live package in `removed`.
func TestRule3(t *testing.T) {
	w := newRulesWorld(t)
	w.approves("taker")
	w.expect(1, "function taker would disappear, and its live package is not in removed", append(general, "--back-despite", "taker")...)
	w.removes("taker", w.entries["taker"].Package)
	out := w.expect(0, "- taker", general...)
	w.expect(0, "Live: ", "publish", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1])
	now := w.netlify.deploys[w.netlify.live]
	if now.Functions["taker"] != "" || now.config["taker"] != nil || len(now.Functions) != len(w.entries)-1 {
		t.Errorf("live: %v", now.Functions)
	}
	// The entry in `removed` may stay.
	rest := maps.Clone(w.entries)
	delete(rest, "taker")
	w.expect(0, "Fingerprint", general...)
	w.expect(0, "Fingerprint", append([]string{"plan"}, w.page()...)...)
}

// Rule 4: as long as keepUntil in any state is in the future, the function and its schedule stay.
func TestRule4(t *testing.T) {
	for _, id := range []string{first, other} { // only the state of the live deploy has the time, or only an older one
		w := newRulesWorld(t)
		kept := maps.Clone(w.entries)
		kept["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		w.keep(id, kept)
		w.entries = kept
		for reason, change := range map[string]func(*function){
			"the schedule of function cleaner may not change before":                          func(e *function) { e.Schedule, e.Probe = "", nil },
			"keepUntil of function cleaner may not end before":                                func(e *function) { e.KeepUntil = deadline{} },
			"keepUntil of function cleaner may not end before " + future.Format(time.RFC3339): func(e *function) { e.KeepUntil = deadline{future.Add(-time.Hour)} },
			"cleaner may not end before":                                                      func(e *function) { e.KeepUntil = past },
		} {
			w.approves("cleaner", w.changed("cleaner", func(e *function) { change(e); e.Package = w.again("cleaner", "new") }), w.entries["cleaner"])
			w.expect(1, reason, general...)
			w.expect(1, reason, append(general, "--back-despite", "cleaner")...)
		}
		if id != first {
			continue
		}
		// Another package with the same schedule may come, and pages go on.
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.Package = w.again("cleaner", "new") }), w.entries["cleaner"])
		w.expect(0, "~ cleaner", general...)
		w.expect(0, "Fingerprint", append([]string{"plan"}, w.page()...)...)
		w.untouched()
	}
	// It may not disappear, also not with every other permission.
	w := newRulesWorld(t)
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.keep(first, w.entries)
	w.approves("cleaner")
	w.removes("cleaner", w.entries["cleaner"].Package)
	w.expect(1, "function cleaner may not disappear before", append(general, "--back-despite", "cleaner")...)
	// When the time is over, all of it is free.
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = past })
	w.keep(first, w.entries)
	w.expect(0, "- cleaner", general...)
	w.untouched()
}

// Rule 4 needs a clock that goes on.
func TestRule4Clock(t *testing.T) {
	w := newRulesWorld(t)
	page := append([]string{"plan"}, w.page()...)
	d := *w.netlify.deploys[first]
	w.netlify.deploys[other] = &d
	w.keep(other, w.entries)
	before := must(os.ReadFile(w.state(settings.State.Journal)))
	line := func(at time.Time) {
		w.own(settings.State.Journal, before)
		w.line(record{Time: at, Tool: pageTool, Action: actionPublish, State: live, Deploy: first, Previous: other})
	}
	line(time.Now().Add(time.Hour))
	for _, args := range [][]string{general, page, {"rollback"}} {
		w.expect(1, "the clock is before the last line of the journal", args...)
	}
	line(time.Now().Add(-time.Hour))
	w.expect(0, "Fingerprint", general...)
	w.expect(0, "Fingerprint", page...)
	w.untouched()
}

// Rule 5: a route belongs to one function and hides no file, in a release of functions and in one of pages.
func TestRule5(t *testing.T) {
	w := newRulesWorld(t)
	files := w.netlify.deploys[first].Files
	page := append([]string{"plan"}, w.page()...)
	for _, name := range []string{"/api/survey/v1/answers", "/api/survey/v1/answers.html", "/api/survey/v1/answers.htm", "/api/survey/v1/answers/index.html", "/api/survey/v1/answers/index.htm", "/API/Survey/v1/Answers.HTML"} {
		files[name] = fileDigest([]byte("x"))
		w.keep(first, w.entries)
		w.expect(1, "the route /api/survey/v1/answers of function taker hides the file "+name, general...)
		w.expect(1, "hides the file "+name, page...)
		delete(files, name)
	}
	for _, name := range []string{"/api/survey/v1/answers/openapi.json", "/api/survey/v1/answersheet.html", "/api/survey/v1.html"} {
		files[name] = fileDigest([]byte("x"))
		w.keep(first, w.entries)
		w.expect(0, "Fingerprint", general...)
		w.expect(0, "Fingerprint", page...)
		delete(files, name)
	}
	w.keep(first, w.entries)
	// A page that a release brings.
	commit := w.commit(map[string]*string{"releases/r1/api/survey/v1/answers.html": str("<p>x</p>")})
	w.expect(1, "hides the file /api/survey/v1/answers.html", "plan", "--commit", commit, "--page", "releases/r1/api/survey/v1/answers.html")
	taker := w.entries["taker"]
	w.approves("taker", w.changed("taker", func(e *function) { e.Routes = []string{"/api/survey/index"} }), taker)
	for _, name := range []string{"/api/survey.html", "/api/survey/index.html"} {
		files[name] = fileDigest([]byte("x"))
		w.keep(first, w.entries)
		w.expect(1, "hides the file "+name, general...)
		delete(files, name)
	}
	w.keep(first, w.entries)
	w.approves("taker", w.changed("taker", func(e *function) { e.Routes = []string{"/api/x", "/api/x"} }), taker)
	w.expect(1, "functions taker and taker have the same route /api/x", general...)
	w.approves("taker", taker)
	w.approves("status", w.changed("taker", func(e *function) { e.Package, e.Limit = w.again("status", "x"), nil }))
	w.expect(1, "functions status and taker have the same route /api/survey/v1/answers", general...)
	w.approves("status")
	for _, route := range []string{"/x", "/api", "/api/", "/api/X", "/api/x/", "/api/x.html", "/api/*", "/api/:id", "/api/x--y", "/api//x"} {
		w.approves("taker", w.changed("taker", func(e *function) { e.Routes = []string{route} }))
		w.expect(1, "Unexpected value", general...)
	}
	w.untouched()
}

// Rules 6, 7 and 9: what the configuration may not have.
func TestRulesOfTheConfiguration(t *testing.T) {
	w := newRulesWorld(t)
	taker, cleaner := w.entries["taker"], w.entries["cleaner"]
	limit := func(change func(*function)) func() { return func() { w.approves("taker", w.changed("taker", change)) } }
	clean := func(change func(*function)) func() {
		return func() { w.approves("cleaner", w.changed("cleaner", change)) }
	}
	for name, one := range map[string]struct {
		set    func()
		reason string
	}{
		"6: a route":          {clean(func(e *function) { e.Routes = []string{"/api/clean"} }), "function cleaner has a schedule together with a route or a limit"},
		"6: a limit":          {clean(func(e *function) { e.Limit = taker.Limit }), "function cleaner has a schedule together with a route or a limit"},
		"6: no probe":         {clean(func(e *function) { e.Probe = nil }), "function cleaner has a schedule and needs exactly one probe"},
		"6: two probes":       {clean(func(e *function) { e.Probe = append(e.Probe, e.Probe[0]) }), "needs exactly one probe"},
		"6: another address":  {clean(func(e *function) { e.Probe[0].Address = "/.netlify/functions/taker" }), "needs exactly one probe"},
		"6: another status":   {clean(func(e *function) { e.Probe[0].Status = 200 }), "needs exactly one probe"},
		"6: another schedule": {clean(func(e *function) { e.Schedule = "* * * * *" }), "Unexpected value"},
		"6: only a limit":     {limit(func(e *function) { e.Routes = []string{} }), "function taker has a limit without a route"},
		"7: two limits":       {limit(func(e *function) { e.Limit = append(e.Limit, e.Limit[0]) }), "function taker has more than one limit"},
		"7: long window":      {limit(func(e *function) { e.Limit[0].WindowSize = 181 }), "function taker has a limit that would be dropped"},
		"7: no window":        {limit(func(e *function) { e.Limit[0].WindowSize = 0 }), "Too small"},
		"7: no request":       {limit(func(e *function) { e.Limit[0].WindowLimit = 0 }), "Too small"},
		"7: another key":      {limit(func(e *function) { e.Limit[0].AggregateBy = []string{"header"} }), "Unexpected value"},
		"7: the same twice":   {limit(func(e *function) { e.Limit[0].AggregateBy = []string{"ip", "ip"} }), "a limit that would be dropped"},
		"9: a capital":        {func() { w.approves("Status", taker) }, `unexpected name of a function: "Status"`},
		"9: background":       {func() { w.approves("taker-background", taker) }, "unexpected name of a function"},
		"9: a removed name":   {func() { w.removes("x-y", strings.Repeat("0", 64)) }, `unexpected name of a function: "x-y"`},
		"9: almost the same": {func() {
			w.approves("tak_er", w.changed("taker", func(e *function) { e.Package = strings.Repeat("0", 64) }))
		}, "functions tak_er and taker have almost the same name"},
		"9: almost, removed": {func() { w.removes("clean_er", strings.Repeat("0", 64)) }, "functions clean_er and cleaner have almost the same name"},
		"9: the same package": {func() {
			w.approves("status", w.changed("cleaner", func(e *function) { e.Schedule, e.Probe = "", nil }))
		}, "functions cleaner and status have the same package"},
		"approved and removed": {func() { w.removes("taker", taker.Package) }, "a package of function taker is approved and removed"},
		"the same twice":       {func() { w.approves("taker", taker, w.changed("taker", func(e *function) { e.KeepUntil = future })) }, "function taker has the same entry twice"},
		"no time":              {clean(func(e *function) {}), ""},
	} {
		one.set()
		if name == "no time" {
			w.config["functions"].(map[string]any)["approved"].(map[string]any)["cleaner"].([]any)[0].(map[string]any)["keepUntil"] = "2027-02-30T00:00:00Z"
			one.reason = "invalid configuration"
		}
		if _, err := loadWorld(w.world); err == nil || !strings.Contains(err.Error(), one.reason) {
			t.Errorf("%s: %v, want %q", name, err, one.reason)
		}
		for _, name := range []string{"Status", "taker-background", "tak_er", "status"} {
			w.approves(name)
		}
		w.approves("taker", taker)
		w.approves("cleaner", cleaner)
		w.set("functions", "removed", map[string]any{})
	}
	must(loadWorld(w.world))
	// The configuration can allow less than the schema.
	limits := w.config["functions"].(map[string]any)["limits"].(map[string]any)
	limits["aggregateBy"] = []any{"ip"}
	if _, err := loadWorld(w.world); err == nil || !strings.Contains(err.Error(), "a limit that would be dropped") {
		t.Error(err)
	}
}

// Rule 7: all functions together have a number of routes with a limit.
func TestRule7Number(t *testing.T) {
	w := newRulesWorld(t)
	routes := func(names ...string) function {
		return w.changed("taker", func(e *function) { e.Package, e.Routes = w.again("taker", "new"), names })
	}
	status := w.changed("taker", func(e *function) { e.Package, e.Routes = w.again("status", "x"), []string{"/api/status"} })
	w.approves("status", status)
	w.approves("taker", routes("/api/a"), w.entries["taker"])
	w.expect(0, "Fingerprint", general...)
	w.approves("taker", routes("/api/a", "/api/b"), w.entries["taker"])
	w.expect(1, "3 routes have a limit, and 2 are possible", general...)
	status.Limit = nil
	w.approves("status", status)
	w.expect(0, "Fingerprint", general...)
	w.untouched()
}

// Rule 8: the live deploy has exactly what was sent last, also if something else is approved.
func TestRule8(t *testing.T) {
	w := newRulesWorld(t)
	page := append([]string{"plan"}, w.page()...)
	kept := maps.Clone(w.entries)
	kept["taker"] = w.changed("taker", func(e *function) { e.Priority = 11 })
	w.keep(first, kept)
	w.approves("taker", w.entries["taker"], kept["taker"])
	for _, args := range [][]string{general, page} {
		w.expect(1, `function "taker" is not the one that was sent last`, args...)
	}
	less := maps.Clone(w.entries)
	delete(less, "taker")
	w.keep(first, less)
	w.expect(1, `function "taker" is not the one that was sent last`, page...)
	w.keep(first, w.entries)
	w.netlify.deploys[first].Functions = maps.Clone(w.netlify.deploys[first].Functions)
	delete(w.netlify.deploys[first].Functions, "taker")
	for _, args := range [][]string{general, page} {
		w.expect(1, "a function is missing", args...)
	}
	w.untouched()
}

// The functions of an approved release must answer as the configuration says, in the draft and in production.
func TestProbe(t *testing.T) {
	good := reply{405, map[string]string{"content-type": "application/json", "cache-control": "no-store"}, `{"error":"POST only"}`}
	expected := probe{"/api/survey/v1/answers", good.status, map[string]string{"content-type": "application/json"}, []string{good.body}}
	begin := func() (*rulesWorld, []string) {
		w := newRulesWorld(t)
		w.approves("taker", w.changed("taker", func(e *function) { e.Probe = []probe{expected} }))
		w.netlify.replies = map[string]reply{"taker": good}
		return w, []string{"--functions", "--confirm", printRule.FindStringSubmatch(w.expect(0, "~ taker", general...))[1]}
	}
	for what, bad := range map[string]reply{
		"status": {200, good.headers, good.body}, "header": {405, map[string]string{"content-type": "text/html"}, good.body}, "body": {405, good.headers, good.body + " "}, "redirect": {302, map[string]string{"location": "/index.html"}, ""},
	} {
		w, args := begin()
		w.netlify.replies["taker"] = bad
		for _, command := range []string{"draft", "publish"} {
			out := w.expect(3, "function taker", append([]string{command}, args...)...)
			if !strings.Contains(out, expected.Address) || !strings.Contains(out, "the live site is unchanged") || w.netlify.live != first || w.stopFile() != "" {
				t.Errorf("%s, %s: live %s, stop %q\n%s", what, command, w.netlify.live, w.stopFile(), out)
			}
		}
		// Only production is wrong: the release goes back and stops watch.
		w, args = begin()
		w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
			if w.netlify.live != first {
				w.netlify.replies["taker"] = bad
			}
			return false
		}
		w.expect(3, first+" is live again", append([]string{"publish"}, args...)...)
		if w.netlify.live != first || w.stopFile() == "" {
			t.Errorf("%s: live %s, stop %q", what, w.netlify.live, w.stopFile())
		}
	}
	// A function that needs a moment is asked again.
	w, args := begin()
	w.set("times", "readBackWait", "5s")
	w.netlify.replies["taker"] = reply{status: 502}
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if len(w.netlify.asked) > 3 {
			w.netlify.replies["taker"] = good
		}
		return false
	}
	w.expect(0, "Live: ", append([]string{"publish"}, args...)...)
	// The address of a function with a schedule is open: a page release sees it, too.
	w = newRulesWorld(t)
	w.netlify.replies = map[string]reply{"cleaner": {200, nil, "cleaned"}}
	args = w.page()
	out := w.expect(0, "Fingerprint", append([]string{"plan"}, args...)...)
	w.expect(3, "function cleaner", append([]string{"publish", "--confirm", printRule.FindStringSubmatch(out)[1]}, args...)...)
	if w.netlify.live != first {
		t.Error("it went live")
	}
}

// An open function release that is live counts as good only after its probes.
func TestSettleAsksTheFunctions(t *testing.T) {
	for _, closed := range []bool{true, false} {
		w := newRulesWorld(t)
		w.release(w.page()...)
		_, set := w.journalRecord()
		set(func(r *record) { r.State = created })
		w.commit(example(""))
		if closed {
			w.expect(0, "The earlier release is live", watchArgs...)
			continue
		}
		w.netlify.replies = map[string]reply{"cleaner": {200, nil, "cleaned"}}
		w.expect(3, "function cleaner", watchArgs...)
		if last := w.lastState(); last.State != unclear || w.stopFile() == "" {
			t.Errorf("state %s, stop %q", last.State, w.stopFile())
		}
	}
}

// check asks the live functions, too.
func TestCheckAsksTheFunctions(t *testing.T) {
	w := newRulesWorld(t)
	w.release(w.page()...)
	w.expect(0, "are correct", "check")
	w.netlify.replies = map[string]reply{"cleaner": {200, nil, "cleaned"}}
	w.expect(1, "function cleaner: /.netlify/functions/cleaner: HTTP 200", "check")
}

// A kept state can have a runtime that the configuration does not name any more.
func TestUnknownRuntime(t *testing.T) {
	w := newRulesWorld(t)
	c, taker := must(loadWorld(w.world)), w.entries["taker"]
	if _, _, err := c.packages(map[string]function{"taker": taker}); err != nil {
		t.Fatal(err)
	}
	taker.Runtime = "nodejs22.x"
	if _, _, err := c.packages(map[string]function{"taker": taker}); err == nil || !strings.Contains(err.Error(), "unknown runtime") {
		t.Error(err)
	}
}

// A draft changes nothing that is live, and neither it nor a release by hand that fails in its draft stops watch.
func TestDraftOfPages(t *testing.T) {
	w := newRulesWorld(t)
	args := w.page()
	confirm := append([]string{"--confirm", printRule.FindStringSubmatch(w.expect(0, "", append([]string{"plan"}, args...)...))[1]}, args...)
	w.expect(0, "Draft: ", append([]string{"draft"}, confirm...)...)
	if w.netlify.live != first || w.creates() != 1 || w.stopFile() != "" || w.lastState().Action != actionDraft {
		t.Errorf("live %s, stop %q, journal %v", w.netlify.live, w.stopFile(), w.lastState())
	}
	creates := 0
	fail := func(at int) {
		creates = 0
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if isCreate(r) {
				creates++
			}
			if isCreate(r) && creates == at {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
	}
	for _, command := range []string{"draft", "publish"} {
		fail(1)
		w.expect(3, "the live site is unchanged", append([]string{command}, confirm...)...)
		if w.stopFile() != "" || w.netlify.live != first {
			t.Errorf("%s: stop %q", command, w.stopFile())
		}
	}
	// watch would do the same again and again, so it stops itself. From the first request for production on, every
	// failure stops it.
	fail(2)
	w.expect(3, "no clear result of the release", append([]string{"publish"}, confirm...)...)
	if w.stopFile() == "" {
		t.Error("no stop file after a request for production")
	}
	w = newRulesWorld(t)
	w.commit(example(""))
	fail(1)
	w.expect(3, "the live site is unchanged", watchArgs...)
	if w.stopFile() == "" {
		t.Error("watch goes on after a failed draft")
	}
	// An open release of an earlier run is not the business of a draft.
	w = newRulesWorld(t)
	w.line(record{Tool: pageTool, Action: actionPublish, State: started, Previous: first})
	w.expect(1, "has no result yet", append([]string{"draft", "--confirm", strings.Repeat("0", 64)}, w.page()...)...)
	if w.lastState().State != started || w.stopFile() != "" {
		t.Error("a draft closed a release")
	}
}

// watch tells a person when the live functions are not the approved ones. Otherwise the reports would stop in silence.
func TestWatchTellsAboutFunctions(t *testing.T) {
	for _, published := range []bool{false, true} {
		w := newRulesWorld(t)
		w.commit(example(""))
		if published {
			w.expect(0, "Live: ", watchArgs...)
		}
		own := w.netlify.live
		w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
		w.expect(3, "ALARM", "watch", "--scope", "mip")
		if w.stopFile() != "" {
			t.Error("a dry run wrote the stop file")
		}
		w.expect(3, "not the approved ones: p;", watchArgs...)
		if w.stopFile() == "" || w.netlify.live != own {
			t.Errorf("published %v: stop %q, live %s", published, w.stopFile(), w.netlify.live)
		}
	}
}

// A page may link to the route of a live function. The read-back does not ask it, and nothing is loaded from there.
func TestLinksToRoutes(t *testing.T) {
	w := newRulesWorld(t)
	release := func(html string) []string {
		return []string{"--commit", w.commit(map[string]*string{"releases/r1/about.html": str(html)}), "--page", "releases/r1/about.html"}
	}
	w.release(release(`<p><a href="/api/survey/v1/answers">x</a> <a href="/index.html">y</a></p>`)...)
	if slices.ContainsFunc(w.netlify.asked, func(r string) bool { return !strings.HasSuffix(r, "/cleaner") }) {
		t.Errorf("the read-back asked %v", w.netlify.asked)
	}
	for _, html := range []string{`<p><a href="/api/survey/v1/other">x</a></p>`, `<p><a href="/api/survey/v1/answers/">x</a></p>`, `<p><a href="/.netlify/functions/taker">x</a></p>`, `<p><img src="/api/survey/v1/answers"></p>`} {
		w.expect(1, "neither live nor selected", append([]string{"plan"}, release(html)...)...)
	}
}

// The way back is decided before a release. The first release of the cleaning has none, and a person has to say so.
func TestWayBack(t *testing.T) {
	begin := func() *rulesWorld { // the site without the cleaning, which is approved with a time in the future
		w := newRulesWorld(t)
		cleaner := w.changed("cleaner", func(e *function) { e.KeepUntil = future })
		delete(w.entries, "cleaner")
		d := w.netlify.deploys[first]
		d.Functions = maps.Clone(d.Functions)
		delete(d.Functions, "cleaner")
		delete(d.config, "cleaner")
		d.schedules = []any{}
		w.keep(first, w.entries)
		w.approves("cleaner", cleaner)
		return w
	}
	w := begin()
	w.expect(1, "no way back to "+first+": it would stop function cleaner before "+future.Format(time.RFC3339)+"; --back-despite cleaner", general...)
	w.expect(1, "no way back", append(general, "--back-despite", "taker")...)
	args := append(general, "--back-despite", "cleaner")
	print := printRule.FindStringSubmatch(w.expect(0, "+ cleaner", args...))[1]
	w.expect(1, "no way back", "publish", "--functions", "--confirm", print)
	w.untouched()
	w.expect(0, "Live: ", append([]string{"publish", "--confirm", print}, args[1:]...)...)
	own := w.netlify.live
	if last := w.lastState(); last.Despite != "cleaner" || last.State != live {
		t.Errorf("journal: %+v", last)
	}
	// Now its state exists, and nobody can take the cleaning back by hand.
	for _, args := range [][]string{{"rollback"}, {"rollback", "--back-despite", "cleaner"}} {
		w.expect(1, "function cleaner may not disappear before", args...)
	}
	if w.netlify.live != own || w.stopFile() != "" {
		t.Errorf("live %s, stop %q", w.netlify.live, w.stopFile())
	}
	// The permission counted for one run.
	w.release(w.page()...)
	if last := w.lastState(); last.Despite != "" {
		t.Errorf("journal: %+v", last)
	}
	w.expect(1, "--back-despite cleaner lifts nothing", append([]string{"plan", "--back-despite", "cleaner"}, w.page()...)...)
	w.expect(1, "--back-despite cleaner lifts nothing", "rollback", "--back-despite", "cleaner")
	w.expect(0, "Live again: "+own, "rollback")

	// The first release fails its check: the decision counts, and it goes back.
	w = begin()
	print = printRule.FindStringSubmatch(w.expect(0, "+ cleaner", args...))[1]
	w.netlify.hook = func(http.ResponseWriter, *http.Request, func()) bool {
		if w.netlify.live != first {
			w.netlify.replies = map[string]reply{"cleaner": {200, nil, "open"}}
		}
		return false
	}
	w.expect(3, first+" is live again", append([]string{"publish", "--confirm", print}, args[1:]...)...)
	if last := w.lastState(); w.netlify.live != first || last.State != rolledBack || last.Despite != "cleaner" {
		t.Errorf("live %s, journal %+v", w.netlify.live, last)
	}

	// The survey ends later: the old release has the same schedule and is protected itself, so it is a way back.
	w = newRulesWorld(t)
	w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = future })
	w.keep(first, w.entries)
	w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later }))
	w.expect(0, "~ cleaner", general...)
	// Its time is over, or it had no schedule: then it is none.
	for _, change := range []func(*function){func(e *function) { e.KeepUntil = past }, func(e *function) { e.KeepUntil = deadline{} }} {
		w.entries["cleaner"] = w.changed("cleaner", change)
		w.keep(first, w.entries)
		w.expect(1, "it would stop function cleaner before", general...)
		w.expect(0, "~ cleaner", append(general, "--back-despite", "cleaner")...)
	}
	w.untouched()
}

// The same rules for the deploy that a release would replace or that a rollback would bring back.
func TestWayBackRules(t *testing.T) {
	// No state, no way back.
	w := newRulesWorld(t)
	page := w.page()
	w.keep(other, w.entries)
	once(w.state("good/" + first + ".json"))
	w.expect(1, "no kept state of deploy "+first, general...)
	w.expect(1, "no kept state of deploy "+first, append([]string{"plan"}, page...)...)
	w.expect(1, "no kept state of deploy "+first, append([]string{"plan", "--back-despite", "taker"}, page...)...)

	// After a page release, by hand: each rule on the state of the target.
	begin := func() *rulesWorld {
		w := newRulesWorld(t)
		w.release(w.page()...)
		return w
	}
	refused := func(w *rulesWorld, reason string, args ...string) {
		t.Helper()
		own, count := w.netlify.live, len(w.writes())
		w.expect(1, reason, append([]string{"rollback"}, args...)...)
		if w.netlify.live != own || len(w.writes()) != count || w.stopFile() != "" {
			t.Errorf("%s: live %s, stop %q", reason, w.netlify.live, w.stopFile())
		}
	}
	w = begin()
	once(w.state("good/" + first + ".json"))
	refused(w, "no kept state of deploy "+first)

	// 1 and 2: its package was withdrawn since then.
	taker := func(w *rulesWorld) function {
		return w.changed("taker", func(e *function) { e.Package = w.again("taker", "new") })
	}
	replace := func(w *rulesWorld) { // another taker is live, and the first one is not approved any more
		w.approves("taker", taker(w), w.entries["taker"])
		out := w.expect(0, "~ taker", general...)
		w.expect(0, "Live: ", "publish", "--functions", "--confirm", printRule.FindStringSubmatch(out)[1])
		w.approves("taker", taker(w))
	}
	w = newRulesWorld(t)
	replace(w)
	refused(w, "function taker")
	refused(w, "function taker", "--back-despite", "chat")
	w.expect(0, "Live again: "+first, "rollback", "--back-despite", "taker")
	if last := w.lastState(); last.Despite != "taker" {
		t.Errorf("journal: %+v", last)
	}
	w = newRulesWorld(t)
	replace(w)
	w.removes("taker", w.entries["taker"].Package)
	w.expect(0, "Live again: "+first, "rollback")

	// A withdrawn package is live: only a corrected release with the word of a person goes on.
	w = newRulesWorld(t)
	w.approves("taker", taker(w))
	w.expect(1, "its package is not approved", general...)
	w.expect(0, "~ taker", append(general, "--back-despite", "taker")...)

	// 7: the plan of the hosting service allows less now. Nobody can lift this.
	w = begin()
	w.set("functions", "limits", map[string]any{"rules": 0, "window": 180, "aggregateBy": []any{"ip", "domain"}})
	refused(w, "1 routes have a limit, and 0 are possible")
	refused(w, "1 routes have a limit, and 0 are possible", "--back-despite", "taker")
	w = newRulesWorld(t)
	w.approves("taker", w.changed("taker", func(e *function) { e.Package, e.Limit = w.again("taker", "new"), nil }), w.entries["taker"])
	w.set("functions", "limits", map[string]any{"rules": 0, "window": 180, "aggregateBy": []any{"ip", "domain"}})
	w.expect(1, "no way back to "+first+": 1 routes have a limit", general...)
	w.expect(1, "no way back to "+first+": 1 routes have a limit", append(general, "--back-despite", "taker")...)

	// 8: the target is not what was sent. Nobody can lift this either.
	w = begin()
	d := *w.netlify.deploys[first]
	d.config = maps.Clone(d.config)
	d.config["taker"] = maps.Clone(d.config["taker"])
	d.config["taker"]["priority"] = 11
	w.netlify.deploys[first] = &d
	w.approves("taker", w.entries["taker"], w.changed("taker", func(e *function) { e.Priority = 11 }))
	refused(w, `function "taker" is not the one that was sent last`)
	w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
	refused(w, `function "taker" is not the one that was sent last`, "--back-despite", "taker")
	w.approves("taker", w.entries["taker"])
	d.config["taker"]["priority"] = 10
	w.expect(0, "Live again: "+first, "rollback")
}

// The committed list: version is asked for exactly what its source answers.
func TestCommittedProbe(t *testing.T) {
	var functions struct {
		Version struct {
			Headers map[string]string
			Answer  struct {
				Status int
				Body   any
			}
		}
	}
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/functions.json")), &functions))
	asked, want := settings.Functions.Approved["version"][0].Probe, functions.Version
	if len(asked) != 1 || asked[0].Status != want.Answer.Status || !slices.Equal(asked[0].Bodies, []string{string(must(json.Marshal(want.Answer.Body)))}) {
		t.Fatalf("probe %v, source %v", asked, want)
	}
	for name, value := range asked[0].Headers {
		if want.Headers[name] != value {
			t.Errorf("%s: %s", name, fmt.Sprint(want.Headers))
		}
	}
	if closed := settings.Functions.Closed; closed.Status != http.StatusForbidden || !strings.Contains(closed.Address, "{name}") {
		t.Error(closed)
	}
}

// A probe with several right answers: each of them is good, for example "open" and "closed" of a survey. A third one is not.
func TestProbeWithSeveralAnswers(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for answer, good := range map[string]bool{`{"open":true}`: true, `{"open":false}`: true, `{"error":"try again"}`: false, `{"open":true}{"open":false}`: false, "": false} {
			w := newRulesWorld(t)
			w.entries["taker"] = w.changed("taker", func(e *function) {
				e.Probe = []probe{{"/api/survey/v1/answers", 200, map[string]string{}, []string{`{"open":true}`, `{"open":false}`}}}
			})
			w.approves("taker", w.entries["taker"])
			w.keep(first, w.entries)
			w.netlify.replies = map[string]reply{"taker": {200, nil, answer}}
			o := w.asOverlay("answers")
			args := o.publishOverlay()
			if tool == pageTool {
				page := w.page()
				args = append([]string{"publish", "--confirm", printRule.FindStringSubmatch(w.expect(0, "", append([]string{"plan"}, page...)...))[1]}, page...)
			}
			code, out := o.start(tool, args, false)
			if (code == 0) != good || good != (w.netlify.live != first) && tool == pageTool || !good && !strings.Contains(out, "another body") {
				t.Errorf("%s: %d %s", answer, code, out)
			}
			if good {
				w.sound(answer)
				if one := w.good(w.netlify.live); len(one.Functions["taker"].Probe[0].Bodies) != 2 {
					t.Errorf("%s: the state has %v", answer, one.Functions["taker"].Probe)
				}
			}
		}
	})
	w := newRulesWorld(t)
	w.approves("taker", w.changed("taker", func(e *function) { e.Probe = []probe{{"/x", 200, map[string]string{}, []string{}}} }))
	w.expect(1, "Too few entries: configuration.functions.approved.taker[0].probe[0].bodies", general...)
}
