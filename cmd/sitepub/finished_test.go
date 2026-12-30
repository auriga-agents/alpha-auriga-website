package main

import (
	"encoding/json"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

var (
	finishedPage = mipPrefix + "reports/2026/12/29/security-stock-isin-xx0000000000/index.html"
	finishedFile = "en" + finishedPage
	finishedHome = mipSource + "index.html"
)

// entry adds a report to the finished landing page in the way of IDAO.
func entry(landing *string, link, digest string) {
	*landing = strings.Replace(*landing, "</ul>\n</main>", "\n<li class=\"report-card\" data-assembly-digest=\""+digest+"\"><a class=\"date\" href=\""+link+"\">x</a></li></ul>\n</main>", 1)
}

// Both formats in one scope: finished HTML byte for byte, and a QMD report next to it on the same landing page.
func TestBothFormats(t *testing.T) {
	w := newWorld(t)
	before := w.liveFiles()
	files := finished()
	w.commit(files)
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	for name, data := range files {
		if got := w.liveFile("/" + strings.TrimPrefix(name, "en/")); got != *data {
			t.Errorf("%s is not published byte for byte", name)
		}
	}
	if names := changed(before, w.liveFiles()); len(names) != len(files) {
		t.Errorf("a finished report brings other files: %v", names)
	}
	w.expect(0, "are correct", "check")
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")

	before = w.liveFiles()
	qmd := example("")
	delete(qmd, landingFile)
	landing := *files[finishedHome]
	entry(&landing, "reports/2026/12/28/", regexpFind(*qmd[reportQMD], `(sha256:[0-9a-f]{64})`))
	qmd[finishedHome] = &landing
	w.commit(qmd)
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	if w.liveFile(landingPage) != landing || w.liveFiles()[finishedPage] != before[finishedPage] || !strings.Contains(w.liveFile(reportPage), "Example report") {
		t.Error("the QMD report changed something else, or is missing")
	}

	// A published finished report stays as it is.
	count := len(w.writes())
	asset := ""
	for name := range files {
		if strings.HasSuffix(name, ".svg") {
			asset = name
		}
	}
	page := *files[finishedFile]
	for reason, change := range map[string]map[string]*string{
		"another source than the live one": {finishedFile: str(strings.Replace(page, "Alpha rose", "Alpha fell", 1))},
		"figure-1-":                        {asset: nil},
		"is gone":                          {finishedFile: nil, asset: nil},
		"would get a new file":             {filepath.Dir(finishedFile) + "/notes.md": str("x")},
		"two sources for one page":         {filepath.Dir(finishedFile) + "/index.qmd": qmd[reportQMD]},
		"does not name the assembly":       {finishedHome: str(strings.Replace(landing, `data-assembly-digest="sha256:`, `data-x="sha256:`, 1))},
		"no link to":                       {finishedHome: files[finishedHome]},
	} {
		w.commit(change)
		out := w.expect(1, "Refused", "watch", "--scope", "mip", "--publish")
		if !strings.Contains(out, reason) && reason != "does not name the assembly" {
			t.Errorf("%s: %s", reason, out)
		}
		w.git("revert", "--no-edit", "HEAD")
		w.push()
	}
	if len(w.writes()) != count {
		t.Error("a refused run wrote something")
	}
	// The configuration says which formats a scope takes.
	scope := w.config["scopes"].(map[string]any)["mip"].(map[string]any)
	head := w.git("rev-parse", "HEAD")
	scope["formats"] = []string{"qmd"}
	w.expect(1, "does not take the format html", "plan", "--commit", head, "--scope", "mip")
	scope["formats"] = []string{"html"}
	w.expect(1, "does not take the format qmd", "plan", "--commit", head, "--scope", "mip")
	// A correction by hand names the page.
	scope["formats"] = []string{"html", "qmd"}
	commit := w.commit(map[string]*string{finishedFile: str(strings.Replace(page, "Alpha rose", "Alpha fell", 1))})
	before = w.liveFiles()
	w.release("--commit", commit, "--page", finishedFile)
	if names := changed(before, w.liveFiles()); !slices.Equal(names, []string{finishedPage}) {
		t.Errorf("changed: %v", names)
	}
}

func TestHostileFinishedReports(t *testing.T) {
	page := *finished()[finishedFile]
	address := settings.Site.Address + strings.TrimSuffix(finishedPage, "index.html")
	if r, err := mip.rules.readFinished([]byte(page), address, true); err != nil || len(r.figures) != 1 || r.assembly == "" {
		t.Fatal(r, err)
	}
	for _, add := range []string{
		`<script>alert(1)</script>`, `<script src="x.js"></script>`, `<p onclick="x">y</p>`, `<img src="x.png" alt="">`, `<img src="https://example.org/x.png" alt="">`,
		`<form action="/x"></form>`, `<input name="x">`, `<iframe src="/"></iframe>`, `<object data="x"></object>`, `<embed src="x">`, `<base href="https://example.org/">`,
		`<meta http-equiv="refresh" content="0;url=https://example.org/">`, `<meta name="referrer" content="x">`, `<link rel="stylesheet" href="https://example.org/x.css">`,
		`<link rel="preload" href="x">`, `<a href="javascript:x">y</a>`, `<a href="#missing">y</a>`, `<svg><use href="x"/></svg>`, `<!-- x -->`, `<p`, `a < b`,
		`<div style="background:url(x)">y</div>`, `<p id="figures">y</p>`, `<article class="claim-card"></article>`, `<style>a{background:\75rl(x)}</style>`, `<video src="x"></video>`,
	} {
		if _, err := mip.rules.readFinished([]byte(strings.Replace(page, "</main>", add+"</main>", 1)), address, true); err == nil {
			t.Errorf("accepted: %s", add)
		}
	}
	for old, wrong := range map[string]string{
		`idao-claim-ledger-count" content="2"`: `idao-claim-ledger-count" content="3"`, `rel="canonical" href="https://alpha-auriga.com/`: `rel="canonical" href="https://example.org/`,
		`name="idao-assembly-digest"`: `name="description"`, `id="figure-1" data-asset-digest="sha256:f`: `id="figure-1" data-asset-digest="sha256:0`, `src="assets/figure-1-`: `src="assets/figure-2-`,
	} {
		if !strings.Contains(page, old) {
			t.Fatal(old)
		}
		if _, err := mip.rules.readFinished([]byte(strings.Replace(page, old, wrong, 1)), address, true); err == nil {
			t.Errorf("accepted: %s", wrong)
		}
	}
	// A load in a style is found by the check of all addresses.
	bad := strings.Replace(page, "body{", "@import url(https://example.org/x.css);body{", 1)
	files := map[string]string{landingPage: "x", finishedPage: "x"}
	for name := range finished() {
		files["/"+strings.TrimPrefix(name, "en/")] = "x"
	}
	if err := settings.checkLinks(page, finishedPage, inventory{Files: files}, true); err != nil {
		t.Fatal(err)
	}
	if err := settings.checkLinks(bad, finishedPage, inventory{Files: files}, true); err == nil || !strings.Contains(err.Error(), "foreign host") {
		t.Errorf("load in a style: %v", err)
	}
	// A new page links to the own site by relative addresses, unless the configuration allows the full one.
	full := strings.Replace(page, `href="../../../../../"`, `href="https://alpha-auriga.com/labs/market-intelligence-pulse/"`, 1)
	if err := settings.checkOwnLinks(page, formatHTML, mip); err != nil || full == page {
		t.Fatal(err)
	}
	if err := settings.checkOwnLinks(full, formatHTML, mip); err == nil || !strings.Contains(err.Error(), "relative address") {
		t.Errorf("full own link: %v", err)
	}
	free := *mip
	free.FullOwnLinks = []string{formatHTML}
	if err := settings.checkOwnLinks(full, formatHTML, &free); err != nil {
		t.Errorf("full own link that the configuration allows: %v", err)
	}
}

// There is no page that the program cannot publish. Every HTML address of the recorded live site, with the
// published bytes where this repository has them, and one that is not live yet. SITEPUB_LIVE names a copy of the
// live site for the rest.
func TestEveryPage(t *testing.T) {
	w := newWorld(t)
	content := map[string]string{}
	for _, release := range []string{"2026-12-24-interim", "2026-12-24-reading", "2026-12-24-navigation", "2026-12-24-portraits", "2026-12-25-history-library", "2026-12-25-results"} {
		for rel, data := range tree("../../releases/" + release) {
			content["/"+rel] = data
		}
	}
	if dir := os.Getenv("SITEPUB_LIVE"); dir != "" {
		for rel, data := range tree(dir) {
			if content["/"+rel] == "" {
				content["/"+rel] = data
			}
		}
	}
	files, args := map[string]*string{}, []string{}
	add := func(name, data string) {
		files["releases/all"+name] = &data
		args = append(args, "--page", "releases/all"+name)
	}
	live, real := w.netlify.deploys[first].Files, 0
	for _, name := range strings.Fields(string(must(os.ReadFile("testdata/live-paths.txt")))) {
		data := content[name]
		if data != "" && strings.HasSuffix(name, ".html") {
			real++
		} else if data == "" {
			data = "<p>" + name + "</p>"
		}
		live[name] = fileDigest([]byte(data))
		w.netlify.bytes[live[name]] = []byte(data)
		if strings.HasSuffix(name, ".html") {
			add(name, data+"\n")
		}
	}
	add("/new/page.html", `<p><a href="/index.html">x</a></p>`)
	t.Logf("%d pages, %d with their published bytes", len(files), real)
	if len(files) < 25 || real < 23 {
		t.Error("pages are missing")
	}
	before := w.liveFiles()
	w.keep(first, goFunctions())
	w.release(append([]string{"--commit", w.commit(files)}, args...)...)
	for name, data := range files {
		if w.liveFile(strings.TrimPrefix(name, "releases/all")) != *data {
			t.Errorf("%s is not published", name)
		}
	}
	if n := len(changed(before, w.liveFiles())); n != len(files) {
		t.Errorf("%d changed files for %d pages", n, len(files))
	}
}

// Another scope with its own address, format and names needs only configuration.
func TestAnotherScope(t *testing.T) {
	w := newWorld(t)
	var copied map[string]any
	check(json.Unmarshal(must(json.Marshal(w.config["scopes"].(map[string]any)["mip"])), &copied))
	maps.Copy(copied, map[string]any{"source": "de/notizen/", "prefix": "/de/notizen/", "landing": "start", "formats": []string{"html"},
		"pages": `^n/\d{4}/index$`, "new": []string{"^n/"}, "change": []string{`^start\.html$`}, "withoutMarkers": []string{"start", "n/2026/index"}})
	w.config["scopes"].(map[string]any)["notes"] = copied
	w.commit(map[string]*string{"de/notizen/start.html": str(`<p><a href="n/2026/">x</a></p>`), "de/notizen/n/2026/index.html": str(`<p><a href="../../start.html">x</a></p>`)})
	before := w.liveFiles()
	w.expect(0, "Live: ", "watch", "--scope", "notes", "--publish")
	if names := changed(before, w.liveFiles()); !slices.Equal(names, []string{"/de/notizen/n/2026/index.html", "/de/notizen/start.html"}) {
		t.Errorf("changed: %v", names)
	}
}

// The chat is a setting; rendered pages have the public address; npm loads nothing.
func TestShellSettings(t *testing.T) {
	w := newWorld(t)
	former := settings.Site.FormerAddresses[0]
	w.set("repository", "shellCommit", w.commit(map[string]*string{"en/_scripts.html": str(`<div id="chat"></div>` + former), "en/_chatbot-widget.html": str("CHAT")}))
	commit := w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"About\"\n---\n\nSee " + former + "/x\n")})
	w.release("--commit", commit, "--page", "en/about.qmd")
	if page := w.liveFile("/about.html"); strings.Contains(page, former) || strings.Count(page, settings.Site.Address) != 2 {
		t.Errorf("former address:\n%s", page)
	}
	widget := func() string {
		s := must(newSite(must(loadConfig(w.file("publisher.json"), w.file("host.json"))), time.Unix(1, 0)))
		defer s.close()
		check(s.prepare((&app{config: s.config}).repository(), s.config.Repository.ShellCommit))
		return string(must(os.ReadFile(filepath.Join(s.dir, "en/_chatbot-widget.html"))))
	}
	if widget() != "" {
		t.Error("the closed chat is on the page")
	}
	w.set("chat", "state", "open")
	w.write()
	if widget() != "CHAT" {
		t.Error("the published chat is missing")
	}
	count := len(w.writes())
	w.config["shell"].(map[string]any)["install"] = []string{"ci"} // the stand-in for npm refuses this
	w.expect(1, "npm failed", "plan", "--commit", w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n")}), "--page", "en/about.qmd")
	if len(w.writes()) != count || !slices.Contains(settings.Shell.Install, "--offline") {
		t.Error("npm may load packages, or a run without them wrote something")
	}
}

// New QMD pages link to the own site by relative addresses.
func TestRelativeOwnLinks(t *testing.T) {
	w := newWorld(t)
	files := edit(example(""), reportQMD, "](../../../../)", "](https://alpha-auriga.com/labs/market-intelligence-pulse/)")
	w.expect(1, "use a relative address", "plan", "--commit", w.commit(files), "--scope", "mip")
}

// inventedReport returns a finished report for a directory such as reports/2026/12/01/, made from the synthetic one.
func inventedReport(dir string) map[string]*string {
	files, from := map[string]*string{}, "reports/2026/12/29/security-stock-isin-xx0000000000/"
	for name, data := range finished() {
		if name != finishedHome {
			data := strings.ReplaceAll(strings.ReplaceAll(*data, from, dir), `href="../../../../../"`, `href="`+strings.Repeat("../", strings.Count(dir, "/"))+`"`)
			files[strings.Replace(name, from, dir, 1)] = &data
		}
	}
	return files
}

// The configuration can leave out finished pages: their entries and files are gone, a page below stays, and a link to
// one of them becomes text.
func TestOmit(t *testing.T) {
	const day, below, linking = "reports/2026/12/01/", "reports/2026/12/01/security-stock-isin-yy/", "reports/2026/12/02/"
	tests := []string{"reports/2026/12/01/test-t1--security-a/", "reports/2026/12/02/test-t1--security-b/"}
	w := newWorld(t)
	files := finished()
	digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
	for _, dir := range append([]string{day, below, linking}, tests...) {
		maps.Copy(files, inventedReport(dir))
		entry(files[finishedHome], dir, digest)
	}
	files[mipSource+day+"data/claims.jsonl"], files[mipSource+below+"notes.md"] = str("{}"), str("Notes")
	link := files[mipSource+linking+"index.html"]
	*link = strings.Replace(*link, "</main>", `<p>See <a href="../01/">the day</a>.</p></main>`, 1)
	commit := w.commit(files)
	scope := w.config["scopes"].(map[string]any)["mip"].(map[string]any)
	scope["omit"] = []string{"^reports/2026/12/99/index$"}
	w.expect(1, "which does not exist", "plan", "--commit", commit, "--scope", "mip")
	scope["omit"] = []string{"^reports/2026/12/01/index$", "^reports/.*/test-t1--.*/index$"}
	out := w.expect(0, "Fingerprint", "plan", "--commit", commit, "--scope", "mip")
	// The plan names each file next to a report.
	if !strings.Contains(out, "+ "+mipPrefix+below+"notes.md\n") || strings.Contains(out, "claims.jsonl") {
		t.Errorf("the plan does not list the files next to a report:\n%s", out)
	}
	before := w.liveFiles()
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	left := 0
	for name, data := range files {
		rel := strings.TrimPrefix(name, mipSource)
		gone := strings.HasPrefix(rel, day) && !strings.HasPrefix(rel, below) || strings.Contains(rel, "/test-t1--")
		page := w.liveFile("/" + strings.TrimPrefix(name, "en/"))
		if gone != (page == "") {
			t.Errorf("%s: left out %v", name, gone)
		}
		if gone {
			left++
		} else if rel != "index.html" && rel != linking+"index.html" && page != *data {
			t.Errorf("%s is not byte for byte", name)
		}
	}
	if n := len(changed(before, w.liveFiles())); left != 7 || n != len(files)-left {
		t.Errorf("%d files published, %d of %d left out", n, left, len(files))
	}
	want := *files[finishedHome]
	for _, dir := range append([]string{day}, tests...) {
		want = strings.Replace(want, "\n<li class=\"report-card\" data-assembly-digest=\""+digest+"\"><a class=\"date\" href=\""+dir+"\">x</a></li>", "", 1)
	}
	if got := w.liveFile(landingPage); got != want || strings.Count(got, "<li ") != 3 {
		t.Errorf("wrong entries on the landing page:\n%s", got)
	}
	if !strings.Contains(w.liveFile(mipPrefix+linking+"index.html"), "<p>See the day.</p>") {
		t.Error("the link to a page that is left out")
	}
	w.expect(0, "are correct", "check")
	w.expect(0, "New 0, replaced 0", "plan", "--commit", commit, "--scope", "mip")
	w.expect(1, "leaves this page out", "plan", "--commit", commit, "--page", mipSource+day+"index.html")
	scope["omit"] = append(scope["omit"].([]string), "^reports/2026/12/02/index$")
	w.expect(1, "already published", "plan", "--commit", commit, "--scope", "mip")
}
