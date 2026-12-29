package main

import (
	"encoding/json"
	"errors"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The findings of the security review, each as a test. The numbers are those of the review.

const finishedAddress = "https://alpha-auriga.com/labs/market-intelligence-pulse/reports/2026/12/29/security-stock-isin-xx0000000000/"

// F-01: a letter that gets longer in lower case must not move the end of a title or style.
func TestReviewRawText(t *testing.T) {
	page := *finished()[finishedFile]
	read := func(p string) error { _, err := mip.rules.readFinished([]byte(p), finishedAddress, true); return err }
	if err := read(strings.Replace(page, "<title>", "<title>Ⱥ ſ K İ ", 1)); err != nil {
		t.Errorf("letters in a title: %v", err)
	}
	for _, element := range []string{"title", "style"} {
		for _, end := range []string{"</" + element + ">", "</" + strings.ToUpper(element) + ">", "</" + element + " >", "</" + element + "\n>", "</" + element + "/>", "</" + element + "\f>"} {
			bad := end + `<script>alert(1)</script><iframe src="https://example.org"></iframe>`
			for _, shift := range []string{"", strings.Repeat("Ⱥ", len(bad)), strings.Repeat("Ⱦ", len(bad)), strings.Repeat("Ⱥ", 50000)} {
				if read(strings.Replace(page, "</"+element+">", shift+bad+"</"+element+">", 1)) == nil {
					t.Errorf("script after %q accepted, shift %d", end, len(shift))
				}
			}
		}
	}
	// The long s and the Kelvin sign are not the ASCII letters: a browser does not end the element there.
	tokens, err := tokenize("<style>a</ſtyle><b></style><i></i>", true)
	if err != nil || len(tokens) != 5 || tokens[1].text != "a</ſtyle><b>" {
		t.Errorf("wrong end of a style: %v %v", tokens, err)
	}
	// A browser reads on after </script> inside such a comment.
	if _, err := tokenize(`<script>a = "<!-- x -->"; b = "<script>"</script>`, true); err != nil {
		t.Error(err)
	}
	if _, err := tokenize("<script><!-- --><!--<script></script>--></script>", true); err == nil {
		t.Error("a comment in a script accepted")
	}
	for _, element := range []string{"noscript", "xmp", "noembed", "noframes", "plaintext", "template"} {
		if read(strings.Replace(page, "</main>", "<"+element+"></"+element+"></main>", 1)) == nil {
			t.Errorf("<%s> accepted", element)
		}
		// Also on a page that has no list of allowed elements.
		if tokens, err := tokenize("<"+element+"></"+element+">", true); err != nil {
			t.Error(err)
		} else if _, err := settings.references(tokens, true); err == nil {
			t.Errorf("<%s> accepted in a rendered page", element)
		}
	}
	if read(strings.Replace(page, "Alpha rose", "Alpha\x00rose", 1)) == nil {
		t.Error("a control character accepted")
	}
}

// F-02: a style of a finished page loads nothing, in no spelling.
func TestReviewStyles(t *testing.T) {
	page := *finished()[finishedFile]
	add := func(css string) error {
		_, err := mip.rules.readFinished([]byte(strings.Replace(page, "</style>", css+"</style>", 1)), finishedAddress, true)
		return err
	}
	for _, css := range []string{"@media(min-width:1px){p:not(.x){color:var(--a);width:calc(1px + 2px)}}", "p{grid:repeat(2,minmax(1px,2px))}", "p{color:rgba(1,2,3,.5)}"} {
		if err := add(css); err != nil {
			t.Errorf("%s: %v", css, err)
		}
	}
	for _, css := range []string{
		`@import "https://example.org/x.css";`, `@import/*x*/"https://example.org/x.css";`, `@IMPORT "x";`, `p{background:url(/*x*/"https://example.org/x.png")}`,
		`p{background:url("https://example.org/x.png"/*x*/)}`, `p{background:url(https://example.org/x.png /*x*/)}`, `p{background:URL(x)}`, `p{background:url(assets/x.svg)}`,
		`p{background:image-set("https://example.org/x.png" 1x)}`, `p{background:-webkit-image-set("x" 1x)}`, `p{background:image("x")}`, `@font-face{src:src("x")}`,
		`@font-face{font-family:x}`, `@namespace "x";`, `@supports(color:red){}`, `@layer x;`, `/* x */`, `p{color:\72 ed}`, `p{x:element(#a)}`, `p{x:cross-fade(a,b)}`, `p{x:paint(a)}`,
		`p{background:urſl(x)}`, `p{x:é(x)}`, `@é x;`,
	} {
		if add(css) == nil {
			t.Errorf("accepted: %s", css)
		}
	}
}

// F-03: the metadata of an ordinary page has only the keys and values of the configuration, in one block.
func TestReviewMetadata(t *testing.T) {
	page := func(metadata string) string { return "---\ntitle: \"x\"\n" + metadata + "---\n\nText\n" }
	for name, bad := range map[string]string{
		"include a file": page("format:\n  html:\n    include-in-header: [{file: /etc/hosts}]\n"), "include, block": page("include-in-header:\n  - file: /etc/hosts\n"),
		"include as text": page("include-in-header: /etc/hosts\n"), "unknown script": page("include-in-header:\n  - text: |\n      <script src=\"x.js\"></script>\n"),
		"bibliography": page("bibliography: /etc/hosts\n"), "csl": page("csl: ../x.csl\n"), "css": page("css: /etc/hosts\n"), "theme": page("theme: x.scss\n"), "brand": page("brand: x\n"),
		"embed": page("embed-resources: true\n"), "path": page("resource-path: [/]\n"), "filter": page("filters: [x.lua]\n"), "filter, block": page("filters:\n  - x.lua\n"),
		"reader": page("from: x.lua\n"), "writer": page("to: x.lua\n"), "escaped key": page("\"\\U00000066ilters\": [x.lua]\n"), "quoted key": page("\"filters\": [x.lua]\n"),
		"anchor": page("a: &x [y]\nfilters: *x\n"), "merge": page("<<: {filters: [x.lua]}\n"), "tag": page("lang: !!python/object x\n"), "long key": page("? filters\n: [x.lua]\n"),
		"flow": "---\n{title: x, filters: [x.lua]}\n---\n\nText\n", "repeated": page("title: \"y\"\n"), "tab": page("lang:\ten\n"), "comment": page("lang: en # x\n"),
		"value goes on": page("lang: en\n  de\n"), "value from a quote": page("description: \"a\n  filters: [x]\"\n"), "document": page("lang: en\n...\n"),
		"second block": page("") + "\n---\nfilters: [x.lua]\n---\n", "second block, dots": page("") + "\n---\nfilters: [x.lua]\n...\n", "second block, spaces": page("") + "\n---  \nfilters: [x.lua]\n---\n",
		"second block, first line": "---\ntitle: \"x\"\n---\n---\nfilters: [x.lua]\n---\n", "second block, indented": page("") + "\n ---\n filters: [x.lua]\n ---\n",
		"block in a quote": page("") + "\n> ---\n> filters: [x.lua]\n> ---\n", "block in a list": page("") + "\n- a\n\n  ---\n  filters: [x.lua]\n  ---\n",
		"block in a definition": page("") + "\nx\n: ---\n  filters: [x.lua]\n  ---\n", "block in a div": page("") + "\n::: {.a}\n---\nfilters: [x.lua]\n---\n:::\n",
		"carriage return": page("") + "\r\n---\r\nfilters: [x.lua]\r\n---\r\n", "single return": page("") + "\n\r---\rfilters: [x.lua]\r---\r", "separator": page("") + "\n\u2028---\n",
		"title block": "% x\n\n" + page(""), "engine by a cell": page("") + "\n```{lua}\nx\n```\n", "code class": page("") + "\n```{.python filename=\"x\"}\nx\n```\n",
	} {
		if settings.checkPlainPage([]byte(bad)) == nil {
			t.Errorf("accepted: %s", name)
		}
	}
	for name, good := range map[string]string{
		"plain": page(""), "all kinds": page("lang: en\ndate: 2025-06-26\ndate-modified: last-modified\nkeywords:\n  - \"a\"\n  - \"b c\"\n"),
		"known script": page("include-after-body:\n  - text: |\n      <script type=\"module\" src=\"survey.js\"></script>\n"), "slides": page("") + "\n---\n\n## Next\n\n---\n\nText\n",
	} {
		if err := settings.checkPlainPage([]byte(good)); err != nil {
			t.Errorf("%s: %v", name, err)
		}
	}
	// Every present page keeps its way: only these need their finished file.
	refused := map[string]bool{"_discussion-open": true, "_survey-2027": true, "survey": true, "survey-concept": true, "events": true, "meet": true, "bibliography": true}
	for _, file := range append(must(filepath.Glob("../../en/*.qmd")), must(filepath.Glob("../../de/*.qmd"))...) {
		err := settings.checkPlainPage(must(os.ReadFile(file)))
		if name := strings.TrimSuffix(filepath.Base(file), ".qmd"); (err != nil) != refused[name] {
			t.Errorf("%s: %v", file, err)
		}
	}
}

// F-03: files of the same run neither replace a file of the shell nor reach the render as a program.
func TestReviewSelectedFiles(t *testing.T) {
	w := newWorld(t)
	put(filepath.Join(w.dir, "bin/marks"), "")
	commit := w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n\nText\n"), "releases/r1/styles.css": str("EVIL"), "releases/r1/x.lua": str("EVIL"),
		"releases/r1/_quarto.yml": str("EVIL"), "releases/r1/images/new.webp": str("PICTURE")})
	p := &planner{config: must(loadWorld(w)), files: map[string][]byte{"/styles.css": []byte("EVIL"), "/x.lua": []byte("EVIL"), "/images/new.webp": []byte("PICTURE"), "/images/logo.webp": []byte("EVIL"), "/x.js": []byte("EVIL"), "/x.html": []byte("EVIL")},
		live: inventory{Files: map[string]string{}}, commit: commit, sources: map[string]string{}}
	p.repo = (&app{config: p.config}).repository()
	seen := map[string]string{}
	s := must(newSite(p.config, time.Unix(1, 0)))
	defer s.close()
	check(s.prepare(p.repo, p.config.Repository.ShellCommit))
	one := &page{source: "en/about.qmd", output: "/about.html", data: []byte("---\ntitle: \"New\"\n---\n\nText\n")}
	check(s.render([]*page{one}, p.pictures(s)))
	defer one.copy.close()
	if _, err := s.root.Stat("en/images/new.webp"); err == nil {
		t.Error("a selected picture reached the clean render")
	}
	for name, data := range tree(one.copy.dir) {
		if strings.Contains(data, "EVIL") {
			t.Errorf("%s reached the render", name)
		}
		seen[name] = data
	}
	if seen["en/images/new.webp"] != "PICTURE" {
		t.Error("a selected picture is missing in the render")
	}
	for name := range seen {
		if strings.HasSuffix(name, ".lua") {
			t.Errorf("a filter in the render: %s", name)
		}
	}
}

func loadWorld(w *world) (config, error) {
	w.write()
	return loadConfig(w.file("publisher.json"), w.file("host.json"))
}

// journalRecord returns the last record and a function that writes a changed one in the place of its whole release.
func (w *world) journalRecord() (record, func(func(*record))) {
	file := filepath.Join(w.dir, "state", settings.State.Journal)
	lines := strings.Split(strings.TrimSpace(string(must(os.ReadFile(file)))), "\n")
	var last record
	check(json.Unmarshal([]byte(lines[len(lines)-1]), &last))
	from := len(lines) - 1
	for i := range lines {
		var r record // both programs write the fields in their own order
		if check(json.Unmarshal([]byte(lines[i]), &r)); r.Action == last.Action && r.State == started && r.Tool == last.Tool {
			from = i
		}
	}
	before, _ := os.ReadFile(w.state("good/" + last.Deploy + ".json"))
	return last, func(change func(*record)) {
		r := last
		change(&r)
		r.Time = r.Time.UTC() // as the programs do
		if r.Action == actionPublish && r.inDoubt() && len(before) > 0 {
			var one kept
			check(json.Unmarshal(before, &one))
			one.Deploy = ""
			data := must(json.Marshal(one))
			w.own("good/"+r.Print+".pending", data)
			r.Good = sha(data)
			once(w.state("good/" + last.Deploy + ".json"))
		}
		check(os.WriteFile(file, append([]byte(strings.Join(lines[:from], "\n")+"\n"), append(must(json.Marshal(r)), '\n')...), 0o600))
	}
}

// once takes a file away that may be gone already.
func once(name string) {
	if err := os.Remove(name); err != nil && !errors.Is(err, os.ErrNotExist) {
		panic(err)
	}
}

func (w *world) stopFile() string {
	data, err := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Stop))
	if err == nil && len(data) == 0 {
		return "empty" // the process ended before the text; the file still counts
	}
	return string(data)
}

func (w *world) lift() { check(os.Remove(filepath.Join(w.dir, "state", settings.State.Stop))) }

// F-04: an open release is live only with its whole list of files and functions.
func TestReviewSettle(t *testing.T) {
	for name, damage := range map[string]func(*fakeDeploy){
		"another file": func(d *fakeDeploy) { d.Files["/index.html"] = fileDigest([]byte("x")) }, "a missing file": func(d *fakeDeploy) { delete(d.Files, "/search.json") },
		"a function": func(d *fakeDeploy) { d.Functions = maps.Clone(d.Functions); d.Functions["chat"] = sha([]byte("x")) },
		"a setting of a function": func(d *fakeDeploy) {
			d.config = maps.Clone(d.config)
			d.config["chat"] = map[string]any{"priority": 10}
		},
	} {
		w := newWorld(t)
		w.release("--commit", w.commit(example("")), "--scope", "mip")
		w.netlify.bytes[fileDigest([]byte("x"))] = []byte("x")
		damage(w.netlify.deploys[w.netlify.live])
		_, set := w.journalRecord()
		set(func(r *record) { r.State = created })
		w.expect(3, "ALARM", "watch", "--scope", "mip", "--publish")
		if last, _ := w.journalRecord(); last.State == live || w.stopFile() == "" {
			t.Errorf("%s: state %s, stop %q", name, last.State, w.stopFile())
		}
	}
}

// An open release that is live with other functions than the approved ones needs a person, whatever the difference is. An
// answer that cannot be read says nothing about the functions: the run is refused, and a later one looks again.
func TestReviewSettleFunctions(t *testing.T) {
	functions := func(change func([]any) []any) func(map[string]any) {
		return func(d map[string]any) { d["available_functions"] = change(d["available_functions"].([]any)) }
	}
	field := func(key string, value any) func(map[string]any) {
		return functions(func(all []any) []any { all[0].(map[string]any)[key] = value; return all })
	}
	crons := func(names ...string) func(map[string]any) {
		return func(d map[string]any) {
			list := []any{}
			for _, name := range names {
				list = append(list, map[string]any{"name": name, "cron": "@hourly"})
			}
			d["function_schedules"] = list
		}
	}
	top := func(key string, value any) func(map[string]any) { return func(d map[string]any) { d[key] = value } }
	for name, one := range map[string]struct {
		alter  func(map[string]any)
		person bool
		reason string
	}{
		"unexpected":                  {field("n", "x"), true, "unexpected function"},
		"twice":                       {functions(func(all []any) []any { return append(all, all[0]) }), true, "unexpected function"},
		"missing":                     {functions(func(all []any) []any { return all[1:] }), true, "differs from the plan"},
		"schedule twice":              {crons("chat", "chat"), true, "has two schedules"},
		"schedule without a function": {crons("x"), true, "a schedule without a function"},
		"own memory":                  {field("m", 2048), true, "its own region or memory"},
		"own region":                  {field("rg", "eu-central-1"), true, "its own region or memory"},
		"edge functions":              {top("edge_functions_present", true), true, "unsupported settings"},
		"other region":                {top("functions_region", "x"), true, "unsupported settings"},
		"regions of functions":        {top("functions_region_overrides", map[string]any{"chat": "x"}), true, "unsupported settings"},
		"settings of functions":       {top("functions_config", map[string]any{"chat": map[string]any{}}), true, "unsupported settings"},
		"not ready":                   {top("state", "processing"), false, "is not ready"},
		"another deploy":              {top("id", "x"), false, "shows another one"},
		"unreadable list":             {top("available_functions", "x"), false, ""},
		"unreadable name":             {field("n", 1), false, "unreadable answer"},
		"unreadable memory":           {field("m", "x"), false, "unreadable answer"},
		"unreadable region":           {field("rg", 1), false, "unreadable answer"},
	} {
		t.Run(name, func(t *testing.T) {
			w := newWorld(t)
			w.release("--commit", w.commit(example("")), "--scope", "mip")
			_, set := w.journalRecord()
			set(func(r *record) { r.State = created })
			w.netlify.alter = one.alter
			code, want := exitRefused, created
			if one.person {
				code, want = exitAlarm, unclear
			}
			w.expect(code, one.reason, "watch", "--scope", "mip", "--publish")
			if last, _ := w.journalRecord(); last.State != want || (w.stopFile() != "") != one.person {
				t.Errorf("state %s, stop %q", last.State, w.stopFile())
			}
		})
	}
}

// F-05: a rollback without a clear answer leaves STOP and an open entry, and a later run resolves it.
func TestReviewRollback(t *testing.T) {
	for _, done := range []bool{true, false} {
		w := newWorld(t)
		w.release("--commit", w.commit(example("")), "--scope", "mip")
		own := w.netlify.live
		w.set("times", "unclearWait", "0s")
		stopped := ""
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, answer func()) bool {
			if strings.HasSuffix(r.URL.Path, "/restore") {
				stopped = w.stopFile() // must be there before the request
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
		w.expect(3, "ALARM", "rollback")
		last, _ := w.journalRecord()
		if stopped == "" || w.stopFile() == "" || last.Action != "rollback" || last.State != started {
			t.Errorf("stop before the request %q, after it %q, entry %s %s", stopped, w.stopFile(), last.Action, last.State)
		}
		if done { // the hosting service finishes it later
			w.netlify.live = first
		}
		w.netlify.hook = nil
		w.lift()
		w.run("watch", "--scope", "mip", "--publish")
		last, _ = w.journalRecord()
		if done && w.liveFiles()[reportPage] == "" && w.stopFile() == "" {
			t.Error("the reports are gone and nobody is told")
		}
		if !done && w.netlify.live != own {
			t.Error("the own release is not live any more")
		}
		if last.State == started {
			t.Error("the rollback stays open")
		}
	}
}

// F-06: rollback takes back an own release that never got a clear result.
func TestReviewRollbackOfUnclear(t *testing.T) {
	for _, state := range []string{started, created} {
		w := newWorld(t)
		w.release("--commit", w.commit(example("")), "--scope", "mip")
		before := w.netlify.live
		w.release("--commit", w.commit(second()), "--scope", "mip")
		_, set := w.journalRecord()
		set(func(r *record) {
			if r.State = state; state == started {
				r.Deploy = ""
			}
		})
		w.expect(0, "Live again: "+before, "rollback")
		if w.netlify.live != before {
			t.Error("the earlier deploy is not back")
		}
	}
}

// F-07: a lost commit is found for every release that touched the scope, also a correction by hand.
func TestReviewLostCommit(t *testing.T) {
	w := newWorld(t)
	files := example("")
	base := w.commit(files)
	w.release("--commit", base, "--scope", "mip")
	fixed := edit(files, reportQMD, "This report is synthetic", "This corrected report is synthetic")
	w.release("--commit", w.commit(fixed), "--page", reportQMD)
	w.git("reset", "-q", "--hard", base)
	next := second()
	next[reportQMD] = fixed[reportQMD]
	for name, data := range next {
		put(filepath.Join(w.work, name), *data)
	}
	w.git("add", "-A", "-f")
	w.git("commit", "-q", "-m", "Rewritten")
	w.git("push", "-q", "--force", "origin", "HEAD:main")
	count := len(w.writes())
	w.expect(1, "no longer has the published commit", "watch", "--scope", "mip", "--publish")
	if len(w.writes()) != count {
		t.Error("the run wrote something")
	}
	// The same when nothing else is new.
	w = newWorld(t)
	base = w.commit(nil)
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	w.git("commit", "-q", "--amend", "-m", "Rewritten")
	w.git("push", "-q", "--force", "origin", "HEAD:main")
	w.expect(1, "no longer has the published commit", "watch", "--scope", "mip", "--publish")
}

// F-08: "Nothing new" is wrong when the published reports are not live any more.
func TestReviewLostReports(t *testing.T) {
	w := newWorld(t)
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	own := w.netlify.live
	w.netlify.live = first
	w.expect(3, "ALARM", "watch", "--scope", "mip")
	if w.stopFile() != "" {
		t.Error("a dry run wrote the stop file")
	}
	w.expect(3, "ALARM", "watch", "--scope", "mip", "--publish")
	if w.stopFile() == "" {
		t.Error("no stop file")
	}
	w.lift()
	w.netlify.live = own
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")
	// An open entry of the other program stops this one.
	journal := filepath.Join(w.dir, "state", settings.State.Journal)
	check(os.WriteFile(journal, append(must(os.ReadFile(journal)), []byte(`{"tool":"tools/deploy.py","action":"publish","state":"started","previous":"`+own+`"}`+"\n")...), 0o600))
	w.expect(1, "tools/deploy.py", "watch", "--scope", "mip", "--publish")
	w.expect(1, "tools/deploy.py", "rollback")
}

// F-09: a figure has only the attributes and values of the configuration.
func TestReviewFigures(t *testing.T) {
	svg := func(attrs string) []byte {
		return []byte(`<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"><rect ` + attrs + `/></svg>`)
	}
	for _, good := range []string{`x="1.5" y="-2" width="100%" height="3" fill="#ffffff" stroke="none"`, `transform="rotate(-90 18 180)"`, `data-series="a &amp; b" data-values="1,2"`} {
		if err := mip.rules.checkFigure(svg(good)); err != nil {
			t.Errorf("%s: %v", good, err)
		}
	}
	for _, bad := range []string{
		`filter='\75rl("https:\2f\2fexample.org/a.svg#f")'`, `cursor='\75rl("x"), auto'`, `fill='image-set("x" 1x)'`, `fill="url(#a)"`, `fill="var(--x)"`, `mask="x"`, `clip-path="x"`,
		`marker-end="x"`, `requiredExtensions="x"`, `fill="red;x:y"`, `width="1e9"`, `onclick="x"`, `style="x"`, `class="x"`, `href="#a"`, `transform="matrix(1 2 3)"`, `font-family="x;y"`, `begin="0s"`,
	} {
		if mip.rules.checkFigure(svg(bad)) == nil {
			t.Errorf("accepted: %s", bad)
		}
	}
}

// F-10: private files are regular files that only their owner can read, and never in the repository.
func TestReviewPrivateFiles(t *testing.T) {
	w := newWorld(t)
	inside := filepath.Join(w.work, "leaked")
	check(os.MkdirAll(inside, 0o700))
	check(os.WriteFile(filepath.Join(inside, "secrets.json"), must(os.ReadFile(filepath.Join(w.dir, "secrets.json"))), 0o600))
	link := filepath.Join(w.dir, "link")
	check(os.Symlink(inside, link))
	secret := w.host["secret"].(map[string]any)
	for name, change := range map[string]func() func(){
		"state": func() func() {
			old := w.host["state"]
			w.host["state"] = filepath.Join(link, "state")
			return func() { w.host["state"] = old }
		},
		"packages": func() func() {
			old := w.host["packages"]
			w.host["packages"] = link
			return func() { w.host["packages"] = old }
		},
		"secret": func() func() {
			old := secret["file"]
			secret["file"] = filepath.Join(link, "secrets.json")
			return func() { secret["file"] = old }
		},
	} {
		back := change()
		if _, err := loadWorld(w); err == nil || !strings.Contains(err.Error(), "outside the repository") {
			t.Errorf("%s behind a link: %v", name, err)
		}
		back()
	}
	c := must(loadWorld(w))
	for file, load := range map[string]func() error{
		w.file("host.json"):                  func() error { _, err := loadConfig(w.file("publisher.json"), w.file("host.json")); return err },
		filepath.Join(w.dir, "secrets.json"): func() error { _, err := connect(c, false); return err },
	} {
		check(load())
		check(os.Chmod(file, 0o640))
		if load() == nil {
			t.Errorf("%s readable for the group accepted", filepath.Base(file))
		}
		check(os.Chmod(file, 0o600))
		check(os.Rename(file, file+".real"))
		check(os.Symlink(file+".real", file))
		if load() == nil {
			t.Errorf("%s as a link accepted", filepath.Base(file))
		}
		check(os.Remove(file))
		check(os.Rename(file+".real", file))
	}
	victim := filepath.Join(w.dir, "victim")
	put(victim, "keep")
	check(os.MkdirAll(filepath.Join(w.dir, "state"), 0o700))
	check(os.Symlink(victim, filepath.Join(w.dir, "state", settings.State.Stop)))
	a := &app{config: c, out: io.Discard}
	a.stop("x")
	if string(must(os.ReadFile(victim))) != "keep" {
		t.Error("the stop file followed a link")
	}
	if _, stopped := a.stopped(); !stopped {
		t.Error("an unreadable stop file does not stop")
	}
}

// F-11: the committed schema allows only HTTPS and a real site ID.
func TestReviewAddresses(t *testing.T) {
	w := newWorld(t)
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/publisher.json")), &w.config))
	w.write()
	check(os.WriteFile(w.file("publisher.schema.json"), must(os.ReadFile(configurationDir+"/publisher.schema.json")), 0o600))
	for _, c := range [][3]string{{"service", "api", "http://127.0.0.1:9999/api/v1"}, {"service", "publicAddress", "http://127.0.0.1:1"}, {"site", "id", "../other"}, {"site", "id", "x?y"},
		{"service", "api", "https://user@example.org/"}} {
		part := w.config[c[0]].(map[string]any)
		old := part[c[1]]
		part[c[1]] = c[2]
		put(w.file("publisher.json"), string(must(json.Marshal(w.config))))
		if _, err := loadConfig(w.file("publisher.json"), w.file("host.json")); err == nil || !strings.Contains(err.Error(), c[1]) {
			t.Errorf("%s accepted: %v", c[2], err)
		}
		part[c[1]] = old
	}
}

// F-12: another spelling of the own host is still the own host.
func TestReviewOwnHost(t *testing.T) {
	for address, own := range map[string]bool{
		"https://ALPHA-AURIGA.COM/x.html": true, "https://alpha-auriga.com:443/x.html": true, "http://alpha-auriga.com:80/x.html": true, "https://alpha-auriga.com./x.html": true,
		"https://alpha-auriga.com:8443/x.html": false, "https://alpha-auriga.com.example.org/x.html": false, "https://xalpha-auriga.com/x.html": false,
	} {
		got, err := resolve(address, "/", "alpha-auriga.com")
		if err != nil || got.foreign == own || own && got.path != "/x.html" {
			t.Errorf("%s: %v %v", address, got, err)
		}
	}
}

// F-13: a file that is too large for the read-back is refused before anything is sent.
func TestReviewLargeFile(t *testing.T) {
	w := newWorld(t)
	files := example("")
	files[mipSource+"reports/2026/12/28/data.json"] = str(strings.Repeat("1", settings.Limits.File+1))
	w.expect(1, "limit", "plan", "--commit", w.commit(files), "--scope", "mip")
	limit := 0
	for _, part := range []string{"attachmentLimit"} {
		value, ok := w.config["rules"].(map[string]any)["report"].(map[string]any)[part].(float64)
		if limit = int(value); !ok || limit >= settings.Limits.File {
			t.Fatal("no limit for the files next to a report")
		}
	}
	*files[mipSource+"reports/2026/12/28/data.json"] = strings.Repeat("1", limit+1)
	w.expect(1, "limit", "plan", "--commit", w.commit(files), "--scope", "mip")
	// Outside the scopes the limit of the read-back counts.
	large := map[string]*string{"releases/r1/large.json": str(strings.Repeat("1", settings.Limits.File+1))}
	w.expect(1, "limit", "plan", "--commit", w.commit(large), "--page", "releases/r1/large.json")
}

// F-14: two omitted links in one entry, and a link without an end.
func TestReviewOmittedLinks(t *testing.T) {
	c := must(loadWorld(newWorld(t)))
	s := *c.Scopes["mip"]
	check(json.Unmarshal([]byte(`["^reports/2026/12/0[12]/index$"]`), &s.Omit))
	p := &planner{config: c}
	entry := func(day string) string { return `<a href="reports/2026/12/` + day + `/">x</a>` }
	page := "<ul><li>" + entry("01") + entry("02") + "</li><li>" + entry("03") + "</li><li>" + entry("01") + "</li></ul><p>End of the page</p>"
	got, err := p.withoutOmitted(&s, finishedHome, []byte(page))
	if want := "<ul><li>" + entry("03") + "</li></ul><p>End of the page</p>"; err != nil || string(got) != want {
		t.Errorf("%v\n%s\n%s", err, got, want)
	}
	if got, err := p.withoutOmitted(&s, mipSource+"reports/2026/12/04/index.html", []byte(`<p><a href="../01/">x</p>`)); err == nil {
		t.Errorf("a link without an end: %s", got)
	}
}

// No redirect is followed, neither with the token nor for a public page.
func TestReviewRedirects(t *testing.T) {
	followed := 0
	target := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { followed++; io.WriteString(w, "{}") }))
	defer target.Close()
	for _, code := range []int{301, 302, 303, 307, 308} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { http.Redirect(w, r, target.URL, code) }))
		c := settings
		c.Service.API = server.URL
		n := &netlify{config: c, token: "x", client: webClient(time.Minute), write: true}
		if n.get("/x", nil) == nil || n.request(http.MethodPost, "/x", nil, "", nil) == nil {
			t.Errorf("HTTP %d counts as an answer", code)
		}
		if _, err := (&app{config: c, web: webClient(time.Minute)}).fetch(server.URL, "/x"); err == nil {
			t.Errorf("HTTP %d counts as a page", code)
		}
		server.Close()
	}
	if followed != 0 {
		t.Errorf("%d redirects followed", followed)
	}
}

// A finished deploy that differs from the plan never counts, neither as a draft nor in production.
func TestReviewOtherDeploy(t *testing.T) {
	for deploy, reason := range map[string]string{"1": "the live site is unchanged", "2": first + " is live again"} {
		w := newWorld(t)
		id := strings.Repeat("0", 23) + deploy
		w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
			if d := w.netlify.deploys[id]; d != nil && strings.HasSuffix(r.URL.Path, id+"/files") {
				d.Files["/about.html"] = fileDigest([]byte("Other"))
				w.netlify.bytes[fileDigest([]byte("Other"))] = []byte("Other")
			}
			return false
		}
		w.commit(example(""))
		out := w.expect(3, "differs from the plan", "watch", "--scope", "mip", "--publish")
		if !strings.Contains(out, reason) || w.netlify.live != first {
			t.Errorf("deploy %s: live %s\n%s", deploy, w.netlify.live, out)
		}
	}
}

// F-03, the second wall: a child process reads and writes only what it needs, whatever it runs.
func TestSandbox(t *testing.T) {
	w := newWorld(t)
	bait := filepath.Join(w.dir, "bait.txt")
	put(bait, "BAITTEXT")
	c := must(loadWorld(w))
	hits := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { hits++ }))
	defer server.Close()
	// The shell opens the connection itself, so nothing but the network rule can stop it. Outside the sandbox it works.
	request := "exec 3<>/dev/tcp/" + strings.Replace(strings.TrimPrefix(server.URL, "http://"), ":", "/", 1) + ` && printf 'GET / HTTP/1.0\r\n\r\n' >&3 && cat <&3`
	if out, err := exec.Command("/bin/bash", "-c", request).CombinedOutput(); err != nil || hits != 1 {
		t.Fatalf("the request does not work at all: %v %s", err, out)
	}
	hits = 0
	s := must(newSite(c, time.Unix(1, 0)))
	defer s.close()
	shell := func(line string) error { return s.command("", "", "/bin/sh", "-c", line) }
	if err := shell("echo ok > here && cat here"); err != nil {
		t.Fatal(err)
	}
	home := must(os.UserHomeDir())
	for name, line := range map[string]string{
		"a file": "cat " + bait, "the token": "cat " + c.host.Secret.File, "the state": "ls " + w.dir, "the packages": "cat " + c.host.Packages + "/" + goFunction("chat").Package + ".zip", "the home directory": "ls " + home,
		"the clone": "cat " + w.work + "/package.json", "a write": "echo x > " + w.dir + "/written", "a write to the clone": "echo x > " + w.work + "/x", "a system file": "cat /etc/hosts /private/etc/passwd",
		"the network": "/bin/bash -c \"" + strings.ReplaceAll(request, `\`, `\\`) + "\"", "a link": "ln -s " + bait + " link && cat link", "the keychain": "/usr/bin/security dump-keychain", "a process": "kill -0 1 || ps ax",
	} {
		if err := shell(line); err == nil || strings.Contains(err.Error(), "BAITTEXT") {
			t.Errorf("the sandbox allows %s: %v", name, err)
		}
	}
	if hits != 0 {
		t.Error("a request left the sandbox")
	}
	// The link stays behind. This program runs outside and does not follow it.
	if data, err := s.load("link"); err == nil {
		t.Errorf("followed a link out of the render: %s", data)
	}
	if err := s.write("link", []byte("x")); err == nil || string(must(os.ReadFile(bait))) != "BAITTEXT" {
		t.Error("wrote through a link")
	}
	// The sandbox is never given a directory with private files below it.
	for _, dir := range []string{"/", w.dir, home, w.work, filepath.Join(w.dir, "state")} {
		read := w.host["sandbox"].(map[string]any)["read"].([]any)
		w.host["sandbox"].(map[string]any)["read"] = append(read[:len(read):len(read)], dir)
		if _, err := loadWorld(w); err == nil || dir != "/" && !strings.Contains(err.Error(), "private files") {
			t.Errorf("%s in the sandbox: %v", dir, err)
		}
		w.host["sandbox"].(map[string]any)["read"] = read
	}
}

// F-16: the words and numbers of the report format are settings, so a German scope needs no change of code.
func TestReviewOtherWords(t *testing.T) {
	w := newWorld(t)
	rules := w.config["rules"].(map[string]any)["report"].(map[string]any)
	figures := rules["figure"].(map[string]any)
	figures["label"], figures["number"], figures["size"], rules["claimAnchor"] = "Abbildung {number}: ", `[1-9]\d{0,2}`, `\d{3}`, "aussage-"
	files := example("")
	*files[reportQMD] = strings.NewReplacer("![Figure 1: ", "![Abbildung 1: ", "claim-analysis", "aussage-analysis").Replace(*files[reportQMD])
	w.release("--commit", w.commit(files), "--scope", "mip")
	if page := w.liveFile(reportPage); !strings.Contains(page, "<figcaption>Abbildung 1: ") || !strings.Contains(page, `id="aussage-analysis-1:clm.alpha"`) {
		t.Error("the page does not have the configured words")
	}
	w.expect(1, "Refused", "plan", "--commit", w.commit(second()), "--scope", "mip") // the English words do not fit now
}
