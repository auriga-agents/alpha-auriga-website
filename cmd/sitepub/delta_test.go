package main

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"maps"
	"math/rand/v2"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// The findings of the second security review, except the states of the journal (state_test.go). N-… are its numbers.

// Both programs read the same state from any journal.
func TestSameStates(t *testing.T) {
	random := rand.New(rand.NewPCG(1, 2))
	pick := func(list ...string) string { return list[random.IntN(len(list))] }
	var journals [][]record
	for range 2000 {
		var journal []record
		for range 1 + random.IntN(9) {
			r := record{Tool: pick(pageTool, overlayTool), Action: pick("draft", "publish", "publish", "publish", "rollback", "resolve"), Deploy: pick("", "a", "b", "c"), Previous: pick("a", "b", "c")}
			switch r.Action {
			case "publish":
				r.State = pick("started", "created", "live", "abandoned", "failed", "unclear")
			case "rollback":
				r.State = pick("started", "rolled-back", "abandoned", "failed", "unclear")
			case "resolve":
				r.State = "accepted"
			}
			r.Scope = pick("", "s", "t")
			r.Print, r.Good, r.Manifest, r.Settings, r.Despite = pick("", "p", "q"), pick("", "x", "y"), pick("", "m"), pick("", "s"), pick("", "f")
			switch random.IntN(5) {
			case 0, 1:
				r.Files = map[string]string{pick("/x", "/y"): pick("1", "2")}
			case 2:
				r.Files = map[string]string{}
			}
			journal = append(journal, r)
		}
		journals = append(journals, journal)
	}
	file := filepath.Join(t.TempDir(), "journals.json")
	check(os.WriteFile(file, must(json.Marshal(journals)), 0o600))
	python := exec.Command("python3", "-B", "-c", `import json, sys; sys.path.insert(0, sys.argv[1]); from tools import deploy
journals = json.load(open(sys.argv[2]))
left = [[int(line) for line in deploy.what_counts(journal, [str(number).encode() for number in range(len(journal))])] for journal in journals]
names = 'tool', 'action', 'state', 'deploy', 'previous', 'fingerprint', 'good', 'manifest', 'settings', 'despite'
print(json.dumps([left, [deploy.baseline(journal) or '' for journal in journals], [['|'.join([*(entry.get(name) or '' for name in names), 'inferred' if entry.get('inferred') else '', 'other' if entry.get('other') else '', ' '.join(f'{name}={digest}' for name, digest in sorted((entry.get('files') or {}).items())), ' '.join(f'{name}={digest}' for name, digest in sorted((entry.get('planned') or {}).items()))]) for entry in deploy.operations(journal)] for journal in journals]]))`, must(filepath.Abs("../..")), file)
	python.Stderr = os.Stderr
	var left [][]int
	var theirs [][]string
	var baselines []string
	check(json.Unmarshal(must(python.Output()), &[]any{&left, &baselines, &theirs}))
	shorter := 0
	for i, journal := range journals {
		ours := []string{}
		for _, r := range operations(journal) {
			listed := func(files map[string]string) string {
				var all []string
				for _, name := range slices.Sorted(maps.Keys(files)) {
					all = append(all, name+"="+files[name])
				}
				return strings.Join(all, " ")
			}
			ours = append(ours, strings.Join([]string{r.Tool, r.Action, r.State, r.Deploy, r.Previous, r.Print, r.Good, r.Manifest, r.Settings, r.Despite, map[bool]string{true: "inferred"}[r.inferred], map[bool]string{true: "other"}[r.other], listed(r.Files), listed(r.planned)}, "|"))
		}
		if !slices.Equal(ours, theirs[i]) {
			t.Fatalf("%+v\nsitepub:         %q\ntools/deploy.py: %q", journal, ours, theirs[i])
		}
		// A new journal has the same lines in both, and says the same as the old one.
		var lines [][]byte
		for number := range journal {
			lines = append(lines, []byte(strconv.Itoa(number)))
		}
		var numbers []int
		var counts []record
		steps := 0
		for _, line := range whatCounts(journal, lines) {
			number := must(strconv.Atoi(string(line)))
			numbers, counts = append(numbers, number), append(counts, journal[number])
		}
		for _, r := range journal {
			if r.Action != actionDraft {
				steps++
			}
		}
		if steps > len(numbers) {
			shorter++
		}
		base, _ := baseline(journal)
		if anew, _ := baseline(counts); base != baselines[i] || anew != base {
			t.Fatalf("%+v\nthe baseline: sitepub %q, tools/deploy.py %q, in a new journal %q", journal, base, baselines[i], anew)
		}
		if waits(counts, pageTool, "s") != waits(journal, pageTool, "s") {
			t.Fatalf("%+v\na new journal forgets the decision of a person, or remembers too much: %v", journal, numbers)
		}
		if !slices.Equal(numbers, left[i]) || steps < len(numbers) || !reflect.DeepEqual(operations(counts), operations(journal)) {
			t.Fatalf("%+v\nsitepub:         %v\ntools/deploy.py: %v", journal, numbers, left[i])
		}
	}
	if shorter == 0 {
		t.Error("no journal has a step that its next line overtakes")
	}
}

// A line with a state that the table does not have stops both programs.
func TestUnknownState(t *testing.T) {
	w := &stateWorld{world: newWorld(t), wait: "1h", name: "unknown state"}
	w.commit(finished())
	for _, line := range []string{`{"tool":"sitepub","action":"publish","state":"done"}`, `{"tool":"tools/deploy.py","action":"move","state":"live"}`} {
		private(filepath.Join(w.dir, "state", settings.State.Journal), line+"\n")
		w.expect(3, "journal is damaged", watchArgs...)
		w.lift()
		if code, out := w.start(overlayTool, []string{"rollback", "--expect", first, "--to", strings.Repeat("0", 23) + "1"}, false); code == 0 || !strings.Contains(out, "journal is damaged") {
			t.Errorf("%s: %d %s", line, code, out)
		}
	}
}

// N-08: an ID from an answer that was refused does not get into the journal, in neither program.
func TestRefusedAnswer(t *testing.T) {
	for _, tool := range []string{pageTool, overlayTool} {
		for name, answer := range map[string]map[string]any{
			"the live deploy":  {"id": first, "site_id": siteID, "state": "ready", "context": "production"},
			"another site":     {"id": strings.Repeat("d", 24), "site_id": "x", "state": "ready", "context": "production"},
			"a draft":          {"id": strings.Repeat("d", 24), "site_id": siteID, "state": "ready", "context": "deploy-preview"},
			"no form of an ID": {"id": "../x", "site_id": siteID, "state": "ready", "context": "production"},
		} {
			w := &stateWorld{world: newWorld(t), wait: "0s", name: tool + ", " + name}
			w.commit(finished())
			args, creates := watchArgs, 0
			if tool == overlayTool {
				args, creates = w.publishOverlay(), 1
			}
			w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
				if !isCreate(r) {
					return false
				}
				if creates++; creates != 2 { // the draft of sitepub is good
					return false
				}
				answer["required"], answer["required_functions"] = []string{}, []string{}
				check(json.NewEncoder(rw).Encode(answer))
				return true
			}
			if code, out := w.start(tool, args, false); code == 0 {
				t.Errorf("%s: accepted: %s", w.name, out)
			}
			if tool == pageTool {
				creates = 1
				n := must(connect(must(loadWorld(w.world)), true))
				if made, err := n.create(inventory{}, false, first); err == nil || made.ID != "" {
					t.Errorf("%s: the answer gives the ID %q: %v", w.name, made.ID, err)
				}
			}
			w.netlify.hook = nil
			for _, line := range w.journalLines() {
				if line["deploy"] != nil {
					t.Errorf("%s: in the journal: %v", w.name, line)
				}
			}
			w.recover()
		}
	}
}

// Both schemas stand next to the configuration.
func TestSchemaPlace(t *testing.T) {
	w := newWorld(t)
	w.write()
	for name, data := range tree(filepath.Dir(w.file("x"))) {
		if strings.HasSuffix(name, ".schema.json") {
			put(filepath.Join(w.dir, name), data)
		}
	}
	for _, key := range []string{"$schema", "hostSchema"} {
		old := w.config[key]
		for _, place := range []string{"../", w.dir + "/"} {
			w.config[key] = place + filepath.Base(old.(string))
			if _, err := loadWorld(w); err == nil || !strings.Contains(err.Error(), "next to the configuration") && !strings.Contains(err.Error(), "Unexpected value") {
				t.Errorf("%s at %s: %v", key, w.config[key], err)
			}
		}
		w.config[key] = old
	}
}

// Styles of the released website and of a rendered page load only in the forms that the program follows, however they
// are written (N-09).
func TestOtherLoadsInStyles(t *testing.T) {
	bad := []string{`a{background:image-set("x.png" 1x)}`, `a{background:-webkit-image-set("x.png" 1x)}`, `@font-face{src:src("x.woff2")}`, `a{background:image("x.png")}`,
		`a{background:\75rl("x.png")}`, `a{background:u\72 l(x.png)}`, `a{background:\55 RL(x.png)}`, `@\69mport "x.css";`, `a{background:im\61ge-set("x.png" 1x)}`, `a{background:url("https:\2f\2f example.org/x.png")}`,
		`a{background:url(a/*)} b{background:url(https://example.org/x.png)} c{background:url(*/b)}`, `a{background:u\72l(a/*)} b{background:url(https://example.org/x.png)} c{background:url(*/b)}`}
	hidden := []string{`a{content:"/*"} b{background:url(https://example.org/x.png)} c{content:"*/"}`, `a{content:'\'/*'} b{background:url(https://example.org/x.png)} c{content:"*/"}`, `a\/*{} b{background:url(https://example.org/x.png)} /**/`}
	good := []string{`a::before{content:"\f123"}`, "a{\r\n\tcolor:red;\f}", `.a\:b{color:red}`, `a{content:"\"/*"}`, `a{content:"\\"}`}
	// The program does not decide where a comment or a string ends, so an address in one of them counts, too.
	bad = append(bad, `/* url(https://example.org/x.png) */`, `/* image-set( */`, `a{content:"url(https://example.org/x.png)"}`,
		`@import"https://example.org/x.css";`, `@import'https://example.org/x.css';`, `@import/**/"https://example.org/x.css";`, `@import/**/url(https://example.org/x.css);`,
		`body{background:url("https://example.org/x.png#\"")}`, `body{background:url('https://example.org/x.png#\'')}`, `body{background:url(https://example.org/x.png#\")}`,
		"a{content:\"\f\"/*\"} body{background:url(https://example.org/x.png)} /*\"*/", "a{content:\"\r\"/*\"} body{background:url(https://example.org/x.png)} /*\"*/",
		`a{background:url(a /*)} body{background:url(https://example.org/x.png)} c{background:url(*/b)}`, "a{background:url(a\t/*)} body{background:url(https://example.org/x.png)} c{background:url(*/b)}",
		`a{background:url(https://example.org/x.png`, `a{background:\75rl(https://example.org/x.png`, `a{background:\75rl(a b)}`, `a{background:url("x.png" x)}`, "a{color:red}\x00", "a{color:red}\x1b(B", "a{color:red}\u009b", "a{color:red}\xff", "\xfe\xff\x00a")
	inPage := func(css string) error {
		return settings.checkLinks("<html><head><style>"+css+"</style></head></html>", "/x.html", inventory{Files: map[string]string{"/x.html": "1"}}, true)
	}
	shared := func(css string) error {
		s := must(newSite(settings, time.Unix(1, 0)))
		defer s.close()
		own := must(newSite(settings, time.Unix(1, 0)))
		defer own.close()
		check(s.write("_site/x.css", []byte(css)))
		b := &bundle{site: s, page: &page{copy: own}, lang: settings.Languages[0], files: map[string][]byte{}}
		return b.add("x.css", false)
	}
	for _, css := range slices.Concat(bad, hidden) {
		if err := inPage(css); err == nil {
			t.Errorf("accepted in a page: %s", css)
		}
		if err := shared(css); err == nil || strings.Contains(err.Error(), "does not exist") {
			t.Errorf("accepted in a shared style: %s: %v", css, err)
		}
		if err := settings.checkLinks(`<p style='`+strings.ReplaceAll(css, "'", "&#39;")+`'>x</p>`, "/x.html", inventory{}, true); strings.Contains(css, `(`) && err == nil {
			t.Errorf("accepted in an attribute: %s", css)
		}
	}
	for _, css := range good {
		if err := inPage(css); err != nil {
			t.Errorf("%s: %v", css, err)
		}
		if err := shared(css); err != nil {
			t.Errorf("shared: %s: %v", css, err)
		}
	}
	// Every style that the project publishes.
	count := 0
	for _, pattern := range []string{"../../*.css", "../../assets/*.css", "../../configuration/styles/*.css", "../../releases/*/*.css", "../../releases/*/assets/*.css"} {
		for _, file := range must(filepath.Glob(pattern)) {
			count++
			if _, err := styleAddresses(string(must(os.ReadFile(file))), true); err != nil {
				t.Errorf("%s: %v", file, err)
			}
		}
	}
	if count < 5 {
		t.Errorf("only %d styles found", count)
	}
}

// A rendered page names a foreign host only where nothing loads it: in the link of a person, in the address of the page
// or of another version of it, and in the texts for search engines.
func TestForeignAddresses(t *testing.T) {
	b64 := func(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }
	// In the character set ISO-2022-JP these three bytes disappear, so a browser reads an import here.
	const gone = "\x1b(B"
	hidden := "@im" + gone + "port \"ht" + gone + "tps:/" + gone + "/example.org/x.css\";"
	read := func(html string) error {
		return settings.checkLinks(html, "/x.html", inventory{Files: map[string]string{"/x.html": "1", "/x.png": "1"}}, true)
	}
	for _, bad := range []string{
		`<link rel="preload" as="image" imagesrcset="https://example.org/x.png 1x">`, `<link rel="icon" href="/x.png" imagesrcset="/x.png 1x, //example.org/x.png 2x">`,
		`<meta http-equiv="refresh" content="0;url=https://example.org/">`, `<meta http-equiv="refresh" name="x" content="0;url=/x.html">`, `<meta http-equiv="Content-Security-Policy" content="x">`,
		`<svg><image width="1"><set attributeName="href" to="https://example.org/x.png"/></image></svg>`, `<svg><image><animate attributeName="href" values="/x.png;/x.png"/></image></svg>`,
		`<svg><animateMotion/></svg>`, `<svg><animateTransform/></svg>`,
		`<link rel="preconnect" href="https://example.org/">`, `<link rel="dns-prefetch" href="//example.org/">`, `<link rel="prerender" href="/x.html">`, `<link rel="preload" href="/x.png">`,
		`<link rel="alternate stylesheet" href="https://example.org/x.css">`, `<link href="https://example.org/x.css">`, `<link rel="icon" href="https://example.org/x.png">`,
		`<p data-x="https://example.org/">x</p>`, `<p data-x="HTTPS:example.org">x</p>`, `<p data-x="/\example.org">x</p>`, `<p data-x="/&#9;/example.org">x</p>`, `<p data-x="see wss://example.org">x</p>`,
		`<link rel="stylesheet" href="data:text/css,@import%20%22https://example.org/x.css%22;">`, `<link rel="stylesheet" href="data:text/css;charset=utf-8;base64,` + b64(`@import "https://example.org/x.css";`) + `">`,
		`<link rel="stylesheet" href="DATA:text/css;BASE64,` + b64(`a{background:url(x.png)}`) + `">`, `<link rel="stylesheet" href="data:text/css;base64,%%">`,
		`<style>@import "data:text/css;base64,` + b64(`@import "https://example.org/x.css";`) + `";</style>`, `<link rel="stylesheet" href="data:text/css,@import 'data:text/css,a';">`,
		`<link rel="stylesheet" href="data:text/css;charset=iso-2022-jp;base64,` + b64(hidden) + `">`, `<link rel="stylesheet" href="data:text/css;base64,` + b64(`@charset "iso-2022-jp";`+hidden) + `">`,
		`<style>@import "data:text/css;charset=iso-2022-jp;base64,` + b64(hidden) + `";</style>`, `<link rel="stylesheet" href="data:text/css;charset=iso-2022-jp,` + url.PathEscape(hidden) + `">`,
		`<script src="data:text/javascript;base64,` + b64(`fetch("https://example.org/x")`) + `"></script>`, `<script type="module" src="DATA:text/javascript,x"></script>`, `<script src=" data:text/javascript,x"></script>`,
		`<svg><script href="data:text/javascript,x"></script></svg>`, `<svg><script xlink:href="data:text/javascript,x"/></svg>`,
		`<p data-x="data:x;base64,ab https://example.org">x</p>`, `<p data-x="data:x;base64,ab, //example.org/x.png 1x">x</p>`,
		`<svg><rect fill="url(https://example.org/x.svg#a)"/></svg>`, `<svg><rect filter='\75rl(\68ttps:\2f\2f example.org)'/></svg>`, `<meta content="https://example.org/">`, `<form action="https://example.org/"></form>`,
	} {
		if read(bad) == nil {
			t.Errorf("accepted: %s", bad)
		}
	}
	for _, good := range []string{
		`<a href="https://example.org/">x</a>`, `<link rel="canonical" href="https://example.org/">`, `<link rel="alternate" hreflang="de" href="https://example.org/">`, `<meta name="x" content="https://example.org/">`,
		`<meta property="og:url" content="https://example.org/">`, `<link rel="icon" href="/x.png">`, `<p data-x="https://alpha-auriga.com/x.html">x</p>`, `<p title="a: b/c, 1/2">x</p>`,
		`<img src="data:image/png;base64,ab//cd//ef==">`, `<link rel="stylesheet" href="data:text/css;base64,` + b64(`@font-face{src:url(data:font/woff2;base64,ab//cd)} a{color:red}`) + `">`,
		`<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><path d="M0 0"/></svg>`,
	} {
		if err := read(good); err != nil {
			t.Errorf("%s: %v", good, err)
		}
	}
}

// N-09: in a drawing, a title and a style are markup for a browser.
func TestDrawings(t *testing.T) {
	read := func(html string) error {
		return settings.checkLinks(html, "/x.html", inventory{Files: map[string]string{"/x.html": "1"}}, true)
	}
	for _, bad := range []string{
		`<svg><title><img src="https://example.org/x.png"></title></svg>`, `<svg><style><img src="https://example.org/x.png"></style></svg>`, `<svg><style>&#64;import "https://example.org/x.css";</style></svg>`,
		`<math><title><img src="https://example.org/x.png"></title></math>`, `<svg><g><title><b></title></g></svg>`, `<SVG><TITLE><img src="https://example.org/x.png"></TITLE></SVG>`,
		`<svg><title>a<svg></svg></svg></title><title><img src="https://example.org/x.png"></title>`, `<svg><g></svg><title><img src="https://example.org/x.png"></title>`, `<svg><g></x></g><title><img src="https://example.org/x.png"></title></svg>`,
		`<svg a=b/><title><img src="https://example.org/x.png"></title></svg>`, `<svg><script>a &lt; b</script></svg>`,
	} {
		if read(bad) == nil {
			t.Errorf("accepted: %s", bad)
		}
	}
	for _, good := range []string{
		`<svg viewBox="0 0 1 1"><title>Alpha &amp; Beta</title><g><path d="M0 0"/><text>x</text></g></svg><script>if (a<b) x()</script>`, `<title>a <b> c</title>`, `<svg/><title>a <b></title>`,
		`<svg><style>a{color:red}</style></svg>`, `<math><mi>x</mi></math>`,
	} {
		if err := read(good); err != nil {
			t.Errorf("%s: %v", good, err)
		}
	}
}

// A text of the configuration that is replaced in a script must stand there once, with and without the comments.
func TestReplacedText(t *testing.T) {
	source := "const url = lang === \"en\" ? \"/data/i18n.json\" : `/${lang}/data/i18n.${lang}.json`\nexport const t = () => fetch(url)\n"
	for name, text := range map[string]string{"also in a comment": source + "// \"/data/i18n.json\"\n", "only in a comment": strings.Replace(source, `"/data/i18n.json"`, `"/x.json"`, 1) + "// \"/data/i18n.json\"\n",
		"twice": source + "fetch(\"/data/i18n.json\")\n", "first in a comment": "// \"/data/i18n.json\"\n" + source} {
		w := newWorld(t)
		w.set("repository", "shellCommit", w.commit(map[string]*string{"ts/i18n.ts": str(text)}))
		if code, out := w.run("plan", "--commit", w.commit(example("")), "--scope", "mip"); code != 1 || !strings.Contains(out, "i18n.js changed") {
			t.Errorf("%s: %d %s", name, code, out)
		}
	}
}

// N-02: what the render of a selected page changes outside its own page is never used. The stand-in for Quarto plays
// code that got into the sandbox.
func TestPageChangesTheRender(t *testing.T) {
	report := func(word string) map[string]*string {
		return edit(example(""), reportQMD, "This report is synthetic", word+" This report is synthetic")
	}
	clean := func(w *world) {
		t.Helper()
		for name := range w.liveFiles() {
			if strings.Contains(w.liveFile(name), "EVIL") {
				t.Errorf("code of a page is live in %s", name)
			}
		}
	}
	// Changed sources of the scripts, and a changed reference page: without effect.
	w := newWorld(t)
	w.commit(report("PLANT-SOURCES"))
	w.expect(0, "Live: ", watchArgs...)
	clean(w)
	// A changed shared file in the output: the run stops.
	w = newWorld(t)
	commit := w.commit(report("PLANT-OUTPUT"))
	w.expect(1, "brings another styles.css", "plan", "--commit", commit, "--scope", "mip")
	w.expect(1, "brings another styles.css", "plan", "--commit", w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n\nPLANT-OUTPUT\n")}), "--page", "en/about.qmd")
	// Another page of the same run cannot do it either.
	pages := w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n\nPLANT-SOURCES\n"), "en/index.qmd": str("---\ntitle: \"Home\"\n---\n\nText\n")})
	w.release("--commit", pages, "--page", "en/about.qmd", "--page", "en/index.qmd")
	clean(w)
	// A script that the clean render does not have: an ordinary page may bring it, and the plan names it.
	commit = w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n\nPLANT-NEW\n")})
	out := w.expect(0, "own.js comes from en/about.qmd", "plan", "--commit", commit, "--page", "en/about.qmd")
	if strings.Count(out, "Not part of the released website: /shared/") != 1 {
		t.Errorf("the plan names other files:\n%s", out)
	}
	// In a scope it is refused.
	s := must(newSite(must(loadWorld(w)), time.Unix(1, 0)))
	defer s.close()
	own := must(newSite(s.config, s.time))
	defer own.close()
	check(own.write("_site/own.js", []byte("x")))
	b := &bundle{site: s, page: &page{copy: own, scope: s.config.Scopes["mip"]}, lang: s.config.Languages[0]}
	if _, _, err := b.find("own.js"); err == nil || !strings.Contains(err.Error(), "does not have") {
		t.Errorf("a script of a report: %v", err)
	}
}

// N-05: only npm can read its cache.
func TestCacheOnlyForNpm(t *testing.T) {
	w := newWorld(t)
	put(filepath.Join(w.dir, "npm/_logs/debug.log"), "BAITTEXT")
	s := must(newSite(must(loadWorld(w)), time.Unix(1, 0)))
	defer s.close()
	bait := filepath.Join(s.config.host.NpmCache, "_logs/debug.log")
	if err := s.command("", s.config.host.NpmCache, "/bin/cat", bait); err != nil {
		t.Fatal(err)
	}
	if err := s.command("", "", "/bin/cat", bait); err == nil {
		t.Error("a program other than npm reads the cache")
	}
	check(s.command("", "", "/bin/sh", "-c", "env > env.txt"))
	if strings.Contains(string(must(s.load("env.txt"))), s.config.host.NpmCache) {
		t.Error("the place of the cache is in the environment")
	}
	w.set("limits", "message", 100000)
	quarto := filepath.Join(w.dir, "bin/quarto")
	check(os.Remove(quarto))
	put(quarto, "#!/bin/sh\ncat "+bait+" >&2\nexit 1\n")
	check(os.Chmod(quarto, 0o755))
	if out := w.expect(1, "quarto failed", "plan", "--commit", w.commit(example("")), "--scope", "mip"); strings.Contains(out, "BAITTEXT") {
		t.Error("Quarto reads the cache")
	}
}

// N-06: a process that stays behind changes nothing that was read, and one in the group of the command ends with it.
func TestLateProcess(t *testing.T) {
	w := newWorld(t)
	check(os.Symlink(must(os.Executable()), filepath.Join(w.dir, "bin/late")))
	s := must(newSite(must(loadWorld(w)), time.Unix(1, 0)))
	defer s.close()
	check(s.write("alone.html", []byte("good")))
	check(s.write("group.html", []byte("good")))
	check(s.command("", "", filepath.Join(w.dir, "bin/late"), "group.html", "group"))
	check(s.command("", "", filepath.Join(w.dir, "bin/late"), "alone.html", "session"))
	if data, ok := s.result("alone.html"); !ok || string(data) != "good" {
		t.Fatalf("%s %v", data, ok)
	}
	check(s.write("go", nil)) // now they write, if they are still there
	for range 100 {
		if string(must(s.load("alone.html"))) != "good" {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	if data := string(must(s.load("alone.html"))); data != "LATE" {
		t.Fatalf("the late process did not write, so the test shows nothing: %s", data)
	}
	if data, _ := s.result("alone.html"); string(data) != "good" {
		t.Error("a result changed after it was read")
	}
	time.Sleep(time.Second)
	if data := string(must(s.load("group.html"))); data != "good" {
		t.Error("a process of the group outlived its command")
	}
	// A pipe instead of a page blocks nothing, and a file above the limit is refused.
	check(syscall.Mkfifo(filepath.Join(s.dir, "pipe"), 0o600))
	in(t, func() {
		if _, err := s.load("pipe"); err == nil {
			t.Error("a pipe counts as a page")
		}
	})
	s.config.Limits.File = 3
	if _, err := s.load("group.html"); err == nil {
		t.Error("a file above the limit was read")
	}
}

// in fails if a call does not come back.
func in(t *testing.T, do func()) {
	t.Helper()
	done := make(chan bool)
	go func() { do(); close(done) }()
	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Error("blocked")
	}
}

// N-10 and N-11: the place of the host file, a pipe instead of a private file, and another spelling of an address.
func TestHostFilePlace(t *testing.T) {
	w := newWorld(t)
	must(loadWorld(w))
	data := must(os.ReadFile(w.file("host.json")))
	inside := filepath.Join(w.work, "host.json")
	private(inside, string(data))
	if _, err := loadConfig(w.file("publisher.json"), inside); err == nil || !strings.Contains(err.Error(), "outside the repository") {
		t.Errorf("a host file in the repository: %v", err)
	}
	readable := filepath.Join(w.dir, "bin/host.json")
	private(readable, string(data))
	if _, err := loadConfig(w.file("publisher.json"), readable); err == nil || !strings.Contains(err.Error(), "private files") {
		t.Errorf("a host file that the sandbox can read: %v", err)
	}
	pipe := filepath.Join(w.dir, "pipe")
	check(syscall.Mkfifo(pipe, 0o600))
	in(t, func() {
		if _, err := readPrivate(pipe); err == nil {
			t.Error("a pipe counts as a private file")
		}
	})
	for _, address := range []string{"HTTPS://Alpha-Auriga.Com.:443/results.html", "Https://alpha-auriga.com/", "https://alpha-auriga.com/", "//alpha-auriga.com/about.html"} {
		if settings.checkOwnLinks(fmt.Sprintf(`<a href="%s">x</a>`, address), formatHTML, mip) == nil {
			t.Errorf("accepted: %s", address)
		}
	}
}

// N-07: nothing calls a site good or builds on it while its deploy is in doubt, also without a stop file. rollback and
// resolve are the two ways out.
func TestInDoubt(t *testing.T) {
	blocked := func(w *world, commit string) {
		t.Helper()
		count := len(w.writes())
		w.expect(3, "is in doubt", "watch", "--scope", "mip")
		if w.stopFile() != "" {
			t.Error("a dry run wrote the stop file")
		}
		w.expect(3, "is in doubt", watchArgs...)
		if w.stopFile() == "" {
			t.Error("no stop file")
		}
		w.lift()
		w.expect(1, "is in doubt", "plan", "--commit", commit, "--scope", "mip")
		w.expect(1, "is in doubt", "publish", "--commit", commit, "--scope", "mip", "--confirm", strings.Repeat("0", 64))
		w.expect(1, "is in doubt", "check")
		if len(w.writes()) != count {
			t.Errorf("a blocked run wrote: %v", w.writes()[count:])
		}
	}
	w := newWorld(t)
	commit := w.commit(finished())
	w.expect(0, "Live: ", watchArgs...)
	own := w.netlify.live
	w.expect(1, "nothing is open or in doubt", "resolve", "--live", own)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = unclear })
	blocked(w, commit)
	w.expect(1, own+" is live, not "+first, "resolve", "--live", first)
	w.expect(2, "Usage", "resolve")
	w.expect(0, "Accepted: "+own, "resolve", "--live", own)
	w.expect(0, "Nothing new", watchArgs...)
	w.expect(0, "are correct", "check")
	// The release of the other program is resolved there.
	other := strings.Repeat("b", 24)
	w.netlify.deploys[other], w.netlify.live = w.netlify.deploys[own], other
	w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionPublish, State: unclear, Deploy: other, Previous: own})
	blocked(w, commit)
	w.expect(1, "since a publish of tools/deploy.py; resolve it there", "resolve", "--live", other)

	// The release fails its check, and the rollback does not even start.
	w = newWorld(t)
	commit = w.commit(finished())
	w.netlify.damage = "list"
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
		if strings.HasSuffix(r.URL.Path, "/deploys/"+first) && w.netlify.live != first {
			rw.WriteHeader(http.StatusBadGateway)
			return true
		}
		return false
	}
	w.expect(3, "was not rolled back", watchArgs...)
	if last, _ := w.journalRecord(); last.State != unclear || last.Deploy != w.netlify.live {
		t.Errorf("the release is %s in the journal", last.State)
	}
	w.netlify.hook, w.netlify.damage = nil, ""
	w.lift()
	blocked(w, commit)
	w.expect(0, "Live again: "+first, "rollback")
	w.lift()
	w.byAPerson()

	// An open release without an ID does not take a deploy that the journal knows as one of the other program.
	w = newWorld(t)
	w.commit(finished())
	w.expect(0, "Live: ", watchArgs...)
	_, set = w.journalRecord()
	set(func(r *record) { r.State, r.Deploy = started, "" })
	w.netlify.deploys[other], w.netlify.live = w.netlify.deploys[first], other
	w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionPublish, State: live, Deploy: other})
	w.expect(3, "it belongs to tools/deploy.py", "rollback")
	w.lift()
	if code, out := w.run("rollback"); code == 0 || w.netlify.live != other {
		t.Errorf("took back a deploy of the other program: %s", out)
	}
}

// Without a stop file and without a journal entry on the disk, no rollback is sent.
func TestNoStopFile(t *testing.T) {
	w := newWorld(t)
	w.commit(finished())
	w.expect(0, "Live: ", watchArgs...)
	own := w.netlify.live
	stop := filepath.Join(w.dir, "state", settings.State.Stop)
	check(os.Mkdir(stop, 0o700))
	w.expect(1, "no rollback without a stop file", "rollback")
	check(os.Remove(stop))
	journal := filepath.Join(w.dir, "state", settings.State.Journal)
	check(os.Chmod(journal, 0o400))
	if code, out := w.run("rollback"); code == 0 {
		t.Errorf("a rollback without an entry: %s", out)
	}
	check(os.Chmod(journal, 0o600))
	if slices.ContainsFunc(w.writes(), func(r string) bool { return strings.HasSuffix(r, "/restore") }) || w.netlify.live != own {
		t.Errorf("a request went out: %v", w.writes())
	}
}

// N-03: a release or rollback that had no effect changes nothing. The release before it counts again.
func TestAbandoned(t *testing.T) {
	w := newWorld(t)
	w.commit(finished())
	w.expect(0, "Live: ", watchArgs...)
	own := w.netlify.live
	add := func(r record) {
		r.Tool, r.State, r.Time = pageTool, started, time.Now().UTC().Add(-time.Hour)
		file := filepath.Join(w.dir, "state", settings.State.Journal)
		check(os.WriteFile(file, append(must(os.ReadFile(file)), append(must(r.line()), '\n')...), 0o600))
	}
	add(record{Action: actionRollback, Deploy: own, Previous: first})
	w.expect(0, "Nothing new", watchArgs...)
	w.expect(0, "are correct", "check")
	add(record{Action: actionPublish, Previous: own})
	count := len(w.writes())
	w.expect(1, "never became live, so nothing was taken back", "rollback")
	if len(w.writes()) != count || w.netlify.live != own {
		t.Error("the good release before was taken back")
	}
	add(record{Action: actionRollback, Deploy: own, Previous: first})
	w.expect(0, "Live again: "+first, "rollback") // the earlier rollback had no effect, so this one is sent
	w.expect(1, "no release of this program", "rollback")
}
