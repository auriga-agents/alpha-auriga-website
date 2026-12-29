package main

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// taker has every setting: a route and a limit. cleaner has a schedule.
func nodeFunctions() map[string]function {
	base := function{Runtime: "nodejs24.x", InvocationMode: "stream", BootstrapVersion: "2.33.0", APIVersion: 2, Priority: 10, Routes: []string{}}
	taker, cleaner := base, base
	taker.Package, cleaner.Package = sha(packed("taker")), sha(packed("cleaner"))
	taker.Routes = []string{"/api/survey/v1/answers"}
	check(json.Unmarshal([]byte(`[{"WindowLimit":60,"WindowSize":60,"AggregateBy":["ip","domain"]}]`), &taker.Limit))
	cleaner.Schedule, cleaner.Probe = "@hourly", []probe{{"/.netlify/functions/cleaner", 403, map[string]string{}, []string{""}}}
	return map[string]function{"taker": taker, "cleaner": cleaner}
}

// newFunctionWorld is a site with the functions in Go and two in TypeScript.
func newFunctionWorld(t *testing.T) *world {
	w := newWorld(t)
	w.addFunctions()
	return w
}

// addFunctions returns the live functions, with the two in TypeScript.
func (w *world) addFunctions() map[string]function {
	entries := nodeFunctions()
	for name, e := range entries {
		put(filepath.Join(w.dir, "packages", e.Package+".zip"), string(packed(name)))
	}
	for name := range settings.Functions.Approved {
		entries[name] = goFunction(name)
	}
	w.approve(entries)
	d, old := w.netlify.deploys[first], w.netlify
	fresh := newNetlify(nil, entries)
	fresh.Close()
	d.Functions, d.config, d.schedules, old.packages = fresh.deploys[first].Functions, fresh.deploys[first].config, fresh.deploys[first].schedules, fresh.packages
	w.keep(first, entries)
	return entries
}

// A page release sends every function again with all its settings, whether Netlify asks for all packages or only for new ones.
func TestFunctionsStayInAPageRelease(t *testing.T) {
	for _, onlyNew := range []bool{false, true} {
		w := newFunctionWorld(t)
		w.netlify.onlyNew, w.netlify.slow = onlyNew, 2
		before := w.netlify.deploys[first]
		w.release("--commit", w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"about\"\n---\n\nNew.\n")}), "--page", "en/about.qmd")
		after := w.netlify.deploys[w.netlify.live]
		if w.netlify.live == first || !maps.Equal(before.Functions, after.Functions) || digestOf(before.config) != digestOf(after.config) || digestOf(before.schedules) != digestOf(after.schedules) {
			t.Errorf("onlyNew %v: the functions changed: %v %v", onlyNew, after.config, after.schedules)
		}
		uploads := strings.Count(strings.Join(w.writes(), "\n"), "/functions/")
		if want := map[bool]int{false: 2 * len(before.Functions), true: 0}[onlyNew]; uploads != want {
			t.Errorf("onlyNew %v: %d uploads, want %d", onlyNew, uploads, want)
		}
	}
}

// While a function moves, several entries are approved. A page release keeps the live one and not the first of the list.
func TestThePageReleaseKeepsTheLiveEntry(t *testing.T) {
	moved := nodeFunctions()["cleaner"]
	moved.Package, moved.Schedule, moved.Probe = sha(packed("version")), "", nil
	entries := []function{moved, goFunction("version"), {Package: sha(goPackage("before")), Runtime: "provided.al2", Routes: []string{}}}
	for i, one := range entries {
		w := newWorld(t)
		all, list := map[string]function{}, []any{}
		for name := range settings.Functions.Approved {
			all[name] = goFunction(name)
		}
		w.approve(all)
		for _, e := range entries {
			list = append(list, configEntry(e))
		}
		w.config["functions"].(map[string]any)["approved"].(map[string]any)["version"] = list
		put(filepath.Join(w.dir, "packages", moved.Package+".zip"), string(packed("version")))
		put(filepath.Join(w.dir, "packages", entries[2].Package+".zip"), string(goPackage("before")))
		all["version"] = one
		fresh := newNetlify(nil, all)
		fresh.Close()
		d := w.netlify.deploys[first]
		d.Functions, d.config, d.schedules, w.netlify.packages = fresh.deploys[first].Functions, fresh.deploys[first].config, fresh.deploys[first].schedules, fresh.packages
		w.keep(first, all)
		w.release("--commit", w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"about\"\n---\n\nNew.\n")}), "--page", "en/about.qmd")
		if now := w.netlify.deploys[w.netlify.live]; w.netlify.live == first || now.Functions["version"] != one.Package {
			t.Errorf("entry %d: %s is live with %s", i, w.netlify.live, now.Functions["version"])
		}
	}
}

// What is sent has the form that Netlify took on 2026-12-28.
func TestSentAsRecorded(t *testing.T) {
	var all struct {
		Sent struct {
			Config map[string]map[string]any `json:"functions_config"`
		}
		PutFunction struct{ Request string }
	}
	check(json.Unmarshal(must(os.ReadFile("testdata/deploy.json")), &all))
	taker := nodeFunctions()["taker"]
	taker.Routes, taker.Limit[0].WindowLimit = []string{"/api/probe"}, 5
	for name, f := range map[string]function{"probe_route": taker, "probe_schedule": nodeFunctions()["cleaner"], "chat": goFunction("chat")} {
		if digestOf(f.sent()) != digestOf(all.Sent.Config[name]) {
			t.Errorf("%s: %v, want %v", name, f.sent(), all.Sent.Config[name])
		}
	}
	if !strings.HasSuffix(all.PutFunction.Request, "?invocation_mode=stream&runtime=nodejs24.x") && !strings.HasSuffix(all.PutFunction.Request, "?runtime=nodejs24.x&invocation_mode=stream") || taker.query() != "invocation_mode=stream&runtime=nodejs24.x" {
		t.Error(taker.query(), all.PutFunction.Request)
	}
}

// Every value of ours counts, in the live deploy and in a new one. A field that only Netlify knows does not.
func TestEverySettingIsCompared(t *testing.T) {
	change := func(name, key string, value any) func(map[string]any) {
		return func(deploy map[string]any) {
			for _, f := range deploy["available_functions"].([]any) {
				if f := f.(map[string]any); f["n"] == name {
					if f[key] = value; value == "missing" {
						delete(f, key)
					}
				}
			}
		}
	}
	route := func(key string, value any) any {
		one := map[string]any{"p": "/api/survey/v1/answers", "l": "/api/survey/v1/answers", "e": nil, "m": nil, "ps": false}
		one[key] = value
		return []any{one}
	}
	limit := func(number int) any {
		f := nodeFunctions()["taker"]
		f.Limit[0].WindowLimit = number
		return f.trafficRules()
	}
	cases := map[string]struct {
		alter  func(map[string]any)
		reason string
	}{
		"other package": {change("taker", "d", strings.Repeat("0", 64)), "its package is not approved"}, "other runtime": {change("taker", "r", "nodejs22.x"), "approved ones: r;"},
		"other mode": {change("taker", "im", "buffer"), "approved ones: im;"}, "no mode": {change("taker", "im", "missing"), "approved ones: im;"},
		"other priority": {change("taker", "p", 0), "approved ones: p;"}, "no build data": {change("taker", "bd", nil), "approved ones: bd;"}, "other build data": {change("taker", "bd", map[string]any{"bootstrapVersion": "2.33.1", "runtimeAPIVersion": 2}), "approved ones: bd;"},
		"no route": {change("taker", "ro", "missing"), "approved ones: ro;"}, "other route": {change("taker", "ro", route("p", "/*")), "approved ones: ro;"}, "methods": {change("taker", "ro", route("m", []any{"POST"})), "approved ones: ro;"},
		"expression": {change("taker", "ro", route("e", "x")), "approved ones: ro;"}, "static first": {change("taker", "ro", route("ps", true)), "approved ones: ro;"},
		"no limit": {change("taker", "tr", nil), "approved ones: tr;"}, "other limit": {change("taker", "tr", limit(61)), "approved ones: tr;"},
		"route in Go": {change("chat", "ro", route("p", "/x")), "approved ones: ro;"}, "mode in Go": {change("chat", "im", "stream"), "approved ones: im;"}, "priority in Go": {change("chat", "p", 10), "approved ones: p;"}, "generator": {change("chat", "g", "x"), "approved ones: g;"}, "name to show": {change("chat", "dn", "x"), "approved ones: dn;"},
		"no schedule": {func(d map[string]any) { d["function_schedules"] = []any{} }, "approved ones: schedule;"},
		"other schedule": {func(d map[string]any) {
			d["function_schedules"] = []any{map[string]any{"name": "cleaner", "cron": "@daily"}}
		}, "approved ones: schedule;"},
		"one more schedule": {func(d map[string]any) {
			d["function_schedules"] = append(d["function_schedules"].([]any), map[string]any{"name": "chat", "cron": "@hourly"})
		}, "approved ones: schedule;"},
		"schedule of nobody": {func(d map[string]any) {
			d["function_schedules"] = append(d["function_schedules"].([]any), map[string]any{"name": "x", "cron": "@hourly"})
		}, "a schedule without a function"},
		"two schedules": {func(d map[string]any) {
			s := d["function_schedules"].([]any)
			d["function_schedules"] = append(s, s[0])
		}, "has two schedules"},
		"other memory": {change("taker", "m", 2048), "its own region or memory"}, "other region": {change("taker", "rg", "eu-central-1"), "its own region or memory"},
		"function missing": {func(d map[string]any) { d["available_functions"] = d["available_functions"].([]any)[1:] }, "a function is missing"},
		"function twice": {func(d map[string]any) {
			all := d["available_functions"].([]any)
			d["available_functions"] = append(slices.Clone(all), all[0])
		}, "unexpected function"},
		"unexpected function": {change("chat", "n", "x"), "unexpected function"}, "edge functions": {func(d map[string]any) { d["edge_functions_present"] = true }, "unsupported settings"},
		"unknown field": {change("taker", "zz", "new"), "ok"},
	}
	w := newFunctionWorld(t)
	copied := *w.netlify.deploys[first]
	w.netlify.deploys["bbbbbbbbbbbbbbbbbbbbbbbb"] = &copied
	entries := nodeFunctions()
	for name := range settings.Functions.Approved {
		entries[name] = goFunction(name)
	}
	w.keep("bbbbbbbbbbbbbbbbbbbbbbbb", entries)
	w.write()
	c := must(loadConfig(w.file("publisher.json"), w.file("host.json")))
	n := must(connect(c, false))
	n.kept = map[string]kept{"bbbbbbbbbbbbbbbbbbbbbbbb": w.good("bbbbbbbbbbbbbbbbbbbbbbbb")}
	for name, one := range cases {
		w.netlify.alter = one.alter
		_, err := n.inventory("bbbbbbbbbbbbbbbbbbbbbbbb")
		if one.reason == "ok" {
			if err != nil {
				t.Errorf("%s: %v", name, err)
			}
		} else if err == nil || !strings.Contains(err.Error(), one.reason) {
			t.Errorf("%s: %v, want %q", name, err, one.reason)
		}
	}
	w.netlify.alter = nil
	want := must(n.inventory(first))
	other := maps.Clone(want.Entries)
	entry := other["cleaner"]
	entry.Schedule = ""
	other["cleaner"] = entry
	if err := n.finished(first, inventory{want.Files, want.Functions, other}, 0, 0); err == nil || !strings.Contains(err.Error(), "differs from the plan") {
		t.Errorf("a deploy with other settings than the plan: %v", err)
	}
}

// The list of approved entries must fit to the kinds of packages.
func TestApprovedEntries(t *testing.T) {
	w := newWorld(t)
	functions := w.config["functions"].(map[string]any)
	node := functions["kinds"].(map[string]any)["nodejs24.x"].(map[string]any)
	binary := functions["kinds"].(map[string]any)["provided.al2"].(map[string]any)
	approved := functions["approved"].(map[string]any)
	entry := approved["version"].([]any)[0].(map[string]any)
	limit := map[string]any{"windowLimit": 1, "windowSize": 60, "aggregateBy": []any{"ip"}}
	entry["routes"] = []any{"/api/version"}
	for _, one := range []struct {
		in     map[string]any
		key    string
		value  any
		reason string
	}{
		{binary, "files", []any{"a", "b"}, "an unknown form of packages"}, {node, "form", "other", "Unexpected value"}, {entry, "runtime", "nodejs22.x", "an unknown runtime"},
		{approved, "chat", append(slices.Clone(approved["chat"].([]any)), approved["chat"].([]any)[0]), "the same entry twice"}, {entry, "limit", []any{limit, limit}, "more than one limit"},
	} {
		old := one.in[one.key]
		one.in[one.key] = one.value
		w.write()
		if _, err := loadConfig(w.file("publisher.json"), w.file("host.json")); err == nil || !strings.Contains(err.Error(), one.reason) {
			t.Errorf("%s: %v, want %q", one.key, err, one.reason)
		}
		one.in[one.key] = old
	}
}

// A setting that gets lost on the way ends the release at its draft.
func TestALostSettingEndsTheDraft(t *testing.T) {
	w := newFunctionWorld(t)
	w.netlify.alter = func(d map[string]any) { d["function_schedules"] = []any{} }
	commit := w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"about\"\n---\n\nNew.\n")})
	out := w.expect(0, "Fingerprint", "plan", "--commit", commit, "--page", "en/about.qmd")
	w.expect(exitAlarm, "the live site is unchanged", "publish", "--confirm", printRule.FindStringSubmatch(out)[1], "--commit", commit, "--page", "en/about.qmd")
	if w.netlify.live != first {
		t.Error("it went live")
	}
}

// The reader takes the form of tools/pack_functions.py and no other one.
func TestPackedForm(t *testing.T) {
	files := map[string][]byte{"a.mjs": {}, "src/b.mjs": []byte("export default 1\n")}
	names, good := []string{"src/b.mjs", "a.mjs"}, archive(files)
	if err := readPacked(good, names); err != nil {
		t.Fatal(err)
	}
	z := must(zip.NewReader(bytes.NewReader(good), int64(len(good))))
	if len(z.File) != 2 || z.File[0].Mode() != 0o644 || z.File[1].Method != zip.Store {
		t.Error("another reader sees another zip")
	}
	for at := range good {
		for _, bit := range []byte{1, 8, 128, 255} {
			bad := slices.Clone(good)
			bad[at] ^= bit
			if readPacked(bad, names) == nil {
				t.Errorf("byte %d changed by %d is accepted", at, bit)
			}
		}
	}
	for n := range good {
		if readPacked(good[:n], names) == nil || readPacked(good[n+1:], names) == nil {
			t.Errorf("a part of the zip is accepted: %d", n)
		}
	}
	twice := bytes.Clone(good[:bytes.Index(good, []byte("PK\x01\x02"))])
	for what, data := range map[string][]byte{"behind": append(slices.Clone(good), 'x'), "before": append([]byte("x"), good...), "twice": append(twice, good...), "compressed": goPackage("x"), "empty": nil} {
		if readPacked(data, names) == nil {
			t.Error("accepted: " + what)
		}
	}
	if readPacked(good, []string{"a.mjs"}) == nil || readPacked(good, append(names, "c")) == nil {
		t.Error("other names are accepted")
	}
}

func TestBinaryForm(t *testing.T) {
	pack := func(mode os.FileMode, names ...string) []byte {
		var out bytes.Buffer
		z := zip.NewWriter(&out)
		for _, name := range names {
			head := &zip.FileHeader{Name: name, Method: zip.Deflate}
			head.SetMode(mode)
			must(must(z.CreateHeader(head)).Write(bytes.Repeat([]byte("x"), 5000)))
		}
		check(z.Close())
		return out.Bytes()
	}
	good := pack(0o755, "bootstrap")
	if err := readBinary(good, "bootstrap", 5000); err != nil {
		t.Fatal(err)
	}
	broken := slices.Clone(good)
	broken[45] ^= 255
	for what, data := range map[string][]byte{"another name": pack(0o755, "x"), "two files": pack(0o755, "bootstrap", "x"), "no program": pack(0o644, "bootstrap"), "link": pack(0o755|os.ModeSymlink, "bootstrap"),
		"behind": append(slices.Clone(good), 'x'), "before": append([]byte("x"), good...), "damaged": broken, "empty": nil, "comment": append(slices.Clone(good[:len(good)-2]), 1, 0, 'x'), "comment that ends like none": append(slices.Clone(good[:len(good)-2]), 3, 0, 'x', 0, 0)} {
		if readBinary(data, "bootstrap", 5000) == nil {
			t.Error("accepted: " + what)
		}
	}
	if readBinary(good, "bootstrap", 4999) == nil {
		t.Error("a too large program is accepted")
	}
}

// Both programs name the same files, and the reader takes a package that the packer has really written.
func TestThePackerWritesThisForm(t *testing.T) {
	var functions struct {
		Packer struct {
			Files   []string
			Runtime string
		}
	}
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/functions.json")), &functions))
	if kind := settings.Functions.Kinds[functions.Packer.Runtime]; kind.Form != formPacked || !slices.Equal(kind.Files, functions.Packer.Files) {
		t.Error("the files of a package differ between publisher.json and functions.json")
	}
	files := map[string][]byte{"b": []byte("two"), "a/ü.txt": []byte("one")}
	delete(files, "a/ü.txt") // the packer has only plain names
	files["a/x.txt"] = nil
	program := "import sys\nfrom tools.pack_functions import archive\nsys.stdout.buffer.write(archive({'b': b'two', 'a/x.txt': b''}))"
	if out := python(t, program); !bytes.Equal(out, archive(files)) {
		t.Error("tools/pack_functions.py writes another form")
	}
	if dir := os.Getenv("SITEPUB_PACKAGES"); dir != "" { // real packages, by their digest
		read := 0
		for name, entries := range settings.Functions.Approved {
			for _, f := range entries {
				one := settings
				one.host.Packages = dir
				if _, err := os.Stat(filepath.Join(dir, f.Package+".zip")); err != nil {
					continue
				}
				if _, _, err := one.packages(map[string]function{name: f}); err != nil {
					t.Errorf("%s %s: %v", name, f.Runtime, err)
				}
				read++
			}
		}
		t.Log(fmt.Sprint(read, " real packages read"))
	}
}
