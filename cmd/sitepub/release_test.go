package main

import (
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

var (
	landingPage = mipPrefix + "index.html"
	reportPage  = mipPrefix + "reports/2026/12/28/index.html"
	secondPage  = mipPrefix + "reports/2026/12/28/security-stock-isin-x/index.html"
	landingFile = mipSource + "index.qmd"
	reportQMD   = mipSource + "reports/2026/12/28/index.qmd"
)

func edit(files map[string]*string, name, old, new string) map[string]*string {
	files = maps.Clone(files)
	files[name] = str(strings.ReplaceAll(*files[name], old, new))
	return files
}

// second returns another report and the landing page with both.
func second() map[string]*string {
	files := example("security-stock-isin-x")
	entry := strings.TrimSpace((*files[landingFile])[strings.Index(*files[landingFile], "- ["):])
	*files[landingFile] += strings.Replace(entry, "12/28/", "12/28/security-stock-isin-x/", 1) + "\n"
	return files
}

func changed(before, after map[string]string) (names []string) {
	for name := range after {
		if before[name] != after[name] {
			names = append(names, name)
		}
	}
	slices.Sort(names)
	return names
}

// Rules 1, 2, 4 and 9: the first report, its figure, the landing page and the shared files appear; the rest stays.
func TestReleaseOfAReport(t *testing.T) {
	w := newWorld(t)
	before := w.liveFiles()
	functions := maps.Clone(w.netlify.deploys[first].Functions)
	commit := w.commit(example(""))
	out := w.expect(0, "replaced 0, unchanged 10", "plan", "--commit", commit, "--scope", "mip")
	if len(w.writes()) != 0 {
		t.Fatalf("plan wrote: %v", w.writes())
	}
	w.release("--commit", commit, "--scope", "mip")
	after := w.liveFiles()
	for name, digest := range before {
		if after[name] != digest {
			t.Errorf("%s changed", name)
		}
	}
	for _, name := range changed(before, after) {
		if !strings.HasPrefix(name, mipPrefix) && !settings.isShared(name) || !strings.Contains(out, "+ "+name+"\n") {
			t.Errorf("unexpected new file %s", name)
		}
	}
	if !maps.Equal(w.netlify.deploys[w.netlify.live].Functions, functions) {
		t.Error("the functions changed")
	}
	if w.netlify.deploys[strings.Repeat("0", 23)+"1"].draft != true || w.netlify.live != strings.Repeat("0", 23)+"2" {
		t.Error("the draft must stay a draft, and production must be a new deploy")
	}
	page := w.liveFile(reportPage)
	shared := regexpFind(page, `src="(/shared/[^"/]+/)menu\.js"`)
	for name, part := range map[string]string{"styles.css": "color:white", "menu.js": "./i18n.js", "data/i18n.json": "{}", "data/i18n.de.json": "{}",
		"i18n.js": `new URL("./data/i18n.json", import.meta.url)`, "fonts/roboto-v29-latin-regular.woff2": "wOF2", "fonts/roboto-license.txt": "Apache"} {
		if !strings.Contains(w.liveFile(shared+name), part) {
			t.Errorf("shared file %s: %q", name, w.liveFile(shared+name))
		}
	}
	if strings.Contains(page, "chat.js") || !strings.Contains(page, homeMark) || !strings.Contains(page, `href="`+shared+`styles.css"`) {
		t.Errorf("wrong page:\n%s", page)
	}
	w.expect(0, "are correct on", "check")
	// Nothing is new, so the next pass sends nothing.
	count := len(w.writes())
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")
	w.expect(0, "New 0, replaced 0", "plan", "--commit", commit, "--scope", "mip")
	if len(w.writes()) != count {
		t.Error("a second pass wrote something")
	}
	for _, r := range w.writes() {
		if strings.Contains(r, "token") {
			t.Error(r)
		}
	}
}

// Rule 2: a second report leaves the first one alone. A changed or missing source of a published report stops the run.
func TestPublishedReportsStay(t *testing.T) {
	w := newWorld(t)
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	before := w.liveFiles()
	w.release("--commit", w.commit(second()), "--scope", "mip")
	for _, name := range changed(before, w.liveFiles()) {
		if name != landingPage && !strings.HasPrefix(name, strings.TrimSuffix(secondPage, "index.html")) {
			t.Errorf("%s changed", name)
		}
	}
	count := len(w.writes())
	asset := ""
	for name := range example("") {
		if strings.HasSuffix(name, ".svg") {
			asset = name
		}
	}
	good := example("")
	for reason, files := range map[string]map[string]*string{
		"another source":          {reportQMD: str(strings.Replace(*good[reportQMD], "synthetic", "changed", 1))},
		"is gone":                 {reportQMD: nil, asset: nil},
		"has no link to":          edit(second(), landingFile, "](reports/2026/12/28/)", "](reports/2026/12/28/security-stock-isin-x/)"),
		"assembly digest":         edit(second(), landingFile, `data-assembly-digest="sha256:6`, `data-assembly-digest="sha256:7`),
		"_metadata.yml":           {mipSource + "_metadata.yml": str("filters: [x]")},
		"a file without a report": {mipSource + "reports/2026/12/29/assets/figure-1-" + strings.Repeat("a", 64) + ".svg": str("x")},
		"not used by its": {mipSource + "reports/2026/12/28/x/index.qmd": good[reportQMD], mipSource + "reports/2026/12/28/x/assets/" + filepath.Base(asset): good[asset],
			mipSource + "reports/2026/12/28/x/assets/figure-2-" + strings.Repeat("a", 64) + ".svg": str("x")},
		"directory do not":         {mipSource + "reports/2026/12/30/index.qmd": good[reportQMD]},
		"unexpected file in scope": {mipSource + "reports/2026/12/28/x.lua": str("x")},
		"would get a new file":     {mipSource + "reports/2026/12/28/x.md": str("x")},
	} {
		w.expect(1, reason, "plan", "--commit", w.commit(files), "--scope", "mip")
		w.expect(1, reason, "watch", "--scope", "mip", "--publish")
		w.git("revert", "--no-edit", "HEAD")
		w.push()
	}
	if len(w.writes()) != count {
		t.Errorf("a refused run wrote: %v", w.writes()[count:])
	}
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")
}

// The whole source of a scope can go, for example with a wrong merge. As long as files of the scope are live, no pass calls that
// "Nothing new": it says the same as for one missing report. Before the first release, an empty branch is only empty.
func TestTheLostSourceOfAWholeScopeIsNamed(t *testing.T) {
	for way, selection := range map[string][]string{"scope": {"--scope", "mip"}, "pages": {"--page", reportQMD, "--page", landingFile}} {
		t.Run(way, func(t *testing.T) {
			w := newWorld(t)
			w.expect(0, "Nothing new", watchArgs...)
			w.release(append([]string{"--commit", w.commit(example(""))}, selection...)...)
			live, count := w.netlify.live, len(w.writes())
			const gone = "the source of the published file"
			check(os.RemoveAll(filepath.Join(w.work, mipSource)))
			w.push()
			w.expect(1, gone, watchArgs...)
			w.expect(1, gone, "watch", "--scope", "mip")
			w.expect(0, "Accepted: "+live, "resolve", "--live", live, "--as-served")
			w.expect(3, gone, watchArgs...) // behind a decision of a person it is an alarm
			w.lift()
			w.git("revert", "--no-edit", "HEAD")
			w.push()
			w.expect(0, "Nothing new", watchArgs...)
			if w.netlify.live != live || len(w.writes()) != count {
				t.Errorf("watch has sent %v", w.writes()[count:])
			}
		})
	}
}

// A single report goes live with --page, and then its source goes. The directory is again the one of the last release of the scope,
// and the report is still live: that is not "Nothing new" either.
func TestTheLostSourceOfASinglePageIsNamed(t *testing.T) {
	w := newWorld(t)
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	w.release("--commit", w.commit(second()), "--page", mipSource+"reports/2026/12/28/security-stock-isin-x/index.qmd", "--page", landingFile)
	live, count := w.netlify.live, len(w.writes())
	w.expect(0, "New 0, replaced 0", watchArgs...)
	w.git("revert", "--no-edit", "HEAD")
	w.push()
	w.expect(1, "the source of the published file", watchArgs...)
	if w.netlify.live != live || len(w.writes()) != count {
		t.Errorf("watch has sent %v", w.writes()[count:])
	}
}

func TestGuard(t *testing.T) {
	live := inventory{map[string]string{"/a": "1", "/b": "2"}, map[string]string{"chat": "x"}, nil}
	only := func(c change) bool { return c.Path == "/a" || c.Path == "/new" }
	ok := inventory{map[string]string{"/a": "9", "/b": "2", "/new": "3"}, live.Functions, nil}
	if err := guard(live, ok, only); err != nil {
		t.Fatal(err)
	}
	for reason, want := range map[string]inventory{
		"/b would disappear": {map[string]string{"/a": "1"}, live.Functions, nil}, "/b would change": {map[string]string{"/a": "1", "/b": "9"}, live.Functions, nil},
		"/c would be added": {map[string]string{"/a": "1", "/b": "2", "/c": "3"}, live.Functions, nil}, "functions": {live.Files, map[string]string{"chat": "y"}, nil}, "the functions": {live.Files, live.Functions, map[string]function{"chat": {Schedule: "@hourly"}}},
		"/New has capital letters": {map[string]string{"/a": "1", "/b": "2", "/New": "3"}, live.Functions, nil},
	} {
		if err := guard(live, want, only); err == nil || !strings.Contains(err.Error(), reason) {
			t.Errorf("%s: %v", reason, err)
		}
	}
}

// Rule 1: the packages are the published ones, from outside Git.
func TestPackages(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(example(""))
	file := filepath.Join(w.dir, "packages", goFunction("chat").Package+".zip")
	check(os.RemoveAll(w.state("packages"))) // otherwise the own copy counts, see TestBrokenApprovedPackage
	put(file, "other")
	w.expect(1, "not the published one", "plan", "--commit", commit, "--scope", "mip")
	check(os.Remove(file))
	w.expect(1, "no approved package", "plan", "--commit", commit, "--scope", "mip")
	put(file+".other", string(goPackage("chat")))
	check(os.Symlink(file+".other", file)) // the right bytes, but a link
	w.expect(1, "no approved package", "plan", "--commit", commit, "--scope", "mip")
	w.host["packages"] = filepath.Join(w.work, "packages")
	w.expect(1, "outside the repository", "plan", "--commit", commit, "--scope", "mip")
}

// Rule 3: menu, style and other pages of the named commit do not reach the output.
func TestOtherChangesStayOut(t *testing.T) {
	w := newWorld(t)
	clean := w.commit(example(""))
	want := regexpFind(w.expect(0, "", "plan", "--commit", clean, "--scope", "mip"), `(?s)(New .*)Fingerprint`)
	commit := w.commit(map[string]*string{"styles.css": str("LEAK"), "en/_menu.html": str(`<script src="https://foreign.example/LEAK.js"></script>`),
		"en/about.qmd": str("---\ntitle: \"LEAK\"\n---\n"), "ts/menu.ts": str("LEAK"), "en/_metadata.yml": str("LEAK"), "en/_quarto.yml": str("LEAK")})
	if got := regexpFind(w.expect(0, "", "plan", "--commit", commit, "--scope", "mip"), `(?s)(New .*)Fingerprint`); got != want {
		t.Errorf("the output differs:\n%s\n%s", want, got)
	}
	w.release("--commit", commit, "--scope", "mip")
	for name := range w.liveFiles() {
		if strings.Contains(w.liveFile(name), "LEAK") {
			t.Errorf("unselected change in %s", name)
		}
	}
	// A link to a page that is only in the commit is refused, until that page is selected too.
	commit = w.commit(map[string]*string{"en/new.qmd": str("---\ntitle: \"new\"\n---\n\n[Other](other.html)\n"), "en/other.qmd": str("---\ntitle: \"other\"\n---\n\nText\n")})
	w.expect(1, "neither live nor selected", "plan", "--commit", commit, "--page", "en/new.qmd")
	before := w.liveFiles()
	w.release("--commit", commit, "--page", "en/new.qmd", "--page", "en/other.qmd")
	names := slices.DeleteFunc(changed(before, w.liveFiles()), settings.isShared)
	if !slices.Equal(names, []string{"/new.html", "/other.html"}) {
		t.Errorf("changed: %v", names)
	}
}

func TestOnlyPushedCommits(t *testing.T) {
	w := newWorld(t)
	for name, data := range example("") {
		put(filepath.Join(w.work, name), *data)
	}
	w.git("add", "-A", "-f")
	w.git("commit", "-q", "-m", "local")
	w.expect(1, "is not pushed", "plan", "--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
	w.expect(1, "by its ID", "plan", "--commit", "main", "--scope", "mip")
	w.expect(1, "unknown commit", "plan", "--commit", strings.Repeat("a", 64), "--scope", "mip")
}

// D3 and "any page": finished files and pages in both languages.
func TestNamedPages(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(map[string]*string{"releases/r1/about.html": str(`<p><a href="/index.html">x</a></p>`), "releases/r1/search.json": str("[1]"),
		"de/about.qmd": str("---\ntitle: \"Über\"\n---\n\nNeu\n"), "en/results.qmd": str("---\ntitle: \"x\"\njupyter: x\n---\n"),
		"releases/r1/labs/market-intelligence-pulse/index.html": str("x"), "releases/r1/bad.html": str(`<script src="https://foreign.example/x.js"></script>`)})
	before := w.liveFiles()
	w.release("--commit", commit, "--page", "releases/r1/about.html", "--page", "releases/r1/search.json", "--page", "de/about.qmd")
	names := slices.DeleteFunc(changed(before, w.liveFiles()), settings.isShared)
	if !slices.Equal(names, []string{"/about.html", "/de/about.html", "/search.json"}) {
		t.Errorf("changed: %v", names)
	}
	if page := w.liveFile("/de/about.html"); strings.Contains(page, homeMark) || !strings.Contains(page, "Neu") ||
		!strings.Contains(page, `<a class="dropdown-item" hreflang="en" href="/about.html?aaLang=en">`) {
		t.Error("wrong German page")
	}
	for name, reason := range map[string]string{
		"en/results.qmd": "metadata jupyter", "releases/r1/labs/market-intelligence-pulse/index.html": "not a place", "releases/r1/bad.html": "foreign host",
		"en/_menu.html": "not a public file", "package.json": "not a public file", "en": "not a file", "en/none.qmd": "not a file",
		"../x": "unexpected path", "/en/about.qmd": "unexpected path", "en//about.qmd": "unexpected path", "en/./about.qmd": "unexpected path",
		"en/About.qmd": "not a file", "en/about.qmd\n": "unexpected path", "en/%61bout.qmd": "unexpected path", ":(top)en/about.qmd": "unexpected path",
	} {
		w.expect(1, reason, "plan", "--commit", commit, "--page", name)
	}
	w.expect(1, "two sources", "plan", "--commit", commit, "--page", "en/about.qmd", "--page", "releases/r1/about.html")
}

// Rule 4: the shell may not load from a foreign host, name a missing file, or have a script with unknown requests.
func TestSharedFiles(t *testing.T) {
	for reason, files := range map[string]map[string]*string{
		"foreign host":                {"en/_scripts.html": str(`<script src="https://foreign.example/x.js"></script>`)},
		`loads "https://foreign`:      {"ts/menu.ts": str(`import x from "https://foreign.example/x.js"`)},
		"which does not exist":        {"ts/menu.ts": str(`import x from "./missing.js"`)},
		"not listed under scripts":    {"ts/menu.ts": str(`fetch("/x.json")`)},
		"i18n.js changed":             {"ts/i18n.ts": str(`fetch("/other.json")`)},
		`loads "https://foreign.exam`: {"styles.css": str(`@import url(https://foreign.example/x.css);`)},
	} {
		w := newWorld(t)
		w.set("repository", "shellCommit", w.commit(files))
		w.expect(1, reason, "plan", "--commit", w.commit(example("")), "--scope", "mip")
	}
}

// A page whose shared files are all live and equal uses them where they are.
func TestLiveSharedFiles(t *testing.T) {
	w := newWorld(t)
	w.set("repository", "shellCommit", w.commit(map[string]*string{"en/_scripts.html": str(""), "styles.css": str("old style")}))
	commit := w.commit(map[string]*string{"en/about.qmd": str("---\ntitle: \"New\"\n---\n\nText\n")})
	before := w.liveFiles()
	w.release("--commit", commit, "--page", "en/about.qmd")
	if names := changed(before, w.liveFiles()); !slices.Equal(names, []string{"/about.html"}) {
		t.Errorf("changed: %v", names)
	}
	if !strings.Contains(w.liveFile("/about.html"), `href="/styles.css"`) {
		t.Error("the page does not use the live style")
	}
}

// Rule 5: the token stays in this process; the children get a fixed environment.
func TestTokenStaysHere(t *testing.T) {
	w := newWorld(t)
	t.Setenv("NETLIFY_AUTH_TOKEN", testToken)
	t.Setenv("OTHER_VALUE", "visible")
	// A program that prints everything it got and then fails, so that its output stands in the refusal.
	quarto := filepath.Join(w.dir, "bin/quarto")
	check(os.Rename(quarto, quarto+".real"))
	put(quarto, "#!/bin/sh\n{ env; echo \"$@\"; } >&2\nexit 1\n")
	check(os.Chmod(quarto, 0o755))
	w.set("limits", "message", 100000)
	commit := w.commit(example(""))
	data := w.expect(1, "quarto failed", "plan", "--commit", commit, "--scope", "mip")
	if !strings.Contains(data, "--no-execute") || !strings.Contains(data, "TMPDIR=") || strings.Contains(data, "OTHER_VALUE") || strings.Contains(data, "secrets") {
		t.Errorf("environment of the render:\n%s", data)
	}
	check(os.Rename(quarto+".real", quarto))
	w.release("--commit", commit, "--scope", "mip")
	check(filepath.WalkDir(filepath.Join(w.dir, "state"), func(name string, entry os.DirEntry, err error) error {
		if err == nil && !entry.IsDir() && strings.Contains(string(must(os.ReadFile(name))), testToken) {
			t.Errorf("the token is in %s", name)
		}
		return err
	}))
	// Also an error of the connection or of the server does not show it.
	// A changed configuration alone sends the token nowhere.
	count := len(w.writes())
	w.set("service", "api", "http://127.0.0.1:1/api/v1")
	w.expect(1, "does not allow the token for this service address", "check")
	if len(w.writes()) != count {
		t.Error("a request went out")
	}
	w.host["secret"].(map[string]any)["address"] = "http://127.0.0.1:1/api/v1"
	w.expect(1, "no answer from Netlify", "check")
	private(filepath.Join(w.dir, "secrets.json"), `{"netlify":{"pat":"`+testToken)
	w.expect(1, "cannot read the token", "check")
	w.set("service", "api", "http://example.org/api/v1")
	w.expect(1, "does not allow the token", "check")
}

// Rule 6: links in Git and spellings that differ only in case.
func TestUnusualFiles(t *testing.T) {
	w := newWorld(t)
	w.commit(example(""))
	link := filepath.Join(w.work, mipSource, "reports/2026/12/27")
	check(os.Symlink("28", link))
	w.expect(1, "not a regular file", "plan", "--commit", w.push(), "--scope", "mip")
	check(os.Remove(link))
	check(os.Symlink("/etc/passwd", filepath.Join(w.work, "releases-x")))
	check(os.MkdirAll(filepath.Join(w.work, "releases/r1"), 0o755))
	check(os.Symlink("/etc/passwd", filepath.Join(w.work, "releases/r1/x.txt")))
	w.expect(1, "not a regular file", "plan", "--commit", w.push(), "--page", "releases/r1/x.txt")
	check(os.Symlink("/etc/passwd", filepath.Join(w.work, "en/link.qmd")))
	shell := w.push()
	w.set("repository", "shellCommit", shell)
	w.expect(1, "not a regular file", "plan", "--commit", shell, "--page", "en/about.qmd")
	w.set("repository", "shellCommit", w.shell)
	commit := w.commit(map[string]*string{"releases/r2/About.html": str("<p>x</p>")})
	w.expect(1, "/About.html has capital letters", "plan", "--commit", commit, "--page", "releases/r2/About.html")
	if err := checkSpelling(map[string]string{"/About.html": "1", "/about.html": "2"}); err == nil || !strings.Contains(err.Error(), "upper and lower case") {
		t.Errorf("two spellings of one name: %v", err)
	}
	for _, bad := range []string{"", "/a", "a/", "a//b", "../a", "a/../b", "a/./b", ".git/x", "a/.x", "a b", "a%2fb", "a\\b", "ä", "a\x00", "x/_redirects", "_headers", "netlify.toml", "-x/..", strings.Repeat("a", 500)} {
		if settings.checkPath(bad) == nil {
			t.Errorf("path accepted: %q", bad)
		}
	}
}

// Rule 7: one release at a time, also together with tools/deploy.py.
func TestLock(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(example(""))
	state := filepath.Join(w.dir, "state")
	out := w.expect(0, "", "plan", "--commit", commit, "--scope", "mip")
	confirm := printRule.FindStringSubmatch(out)[1]
	busy := func() {
		t.Helper()
		w.expect(75, "Busy", "publish", "--commit", commit, "--scope", "mip", "--confirm", confirm)
		w.expect(75, "Busy", "watch", "--scope", "mip", "--publish")
		w.expect(75, "Busy", "rollback")
	}
	a := &app{config: settings}
	a.config.host.State = state
	release := must(a.lock())
	busy()
	python := func(code string) *exec.Cmd {
		cmd := exec.Command("python3", "-c", "import sys; sys.path.insert(0, sys.argv[1])\nimport pathlib; from tools import deploy as d; state = pathlib.Path(sys.argv[2])\n"+code, must(filepath.Abs("../..")), state)
		cmd.Env = append(os.Environ(), "PYTHONDONTWRITEBYTECODE=1")
		return cmd
	}
	if out, err := python("with d.site_lock(state): print('free')").CombinedOutput(); err == nil || !strings.Contains(string(out), "holds the site lock") {
		t.Errorf("tools/deploy.py got the lock: %v %s", err, out)
	}
	release()
	cmd := python("with d.site_lock(state):\n d.note(state, 'publish', 'live', deploy='c' * 24); print('held', flush=True); sys.stdin.read()")
	stdin, stdout := must(cmd.StdinPipe()), must(cmd.StdoutPipe())
	check(cmd.Start())
	must(stdout.Read(make([]byte, 4)))
	busy()
	check(stdin.Close())
	check(cmd.Wait())
	if len(w.writes()) != 0 {
		t.Errorf("a blocked run wrote: %v", w.writes())
	}
	w.release("--commit", commit, "--scope", "mip") // reads the line of deploy.py in the journal
}

func isCreate(r *http.Request) bool {
	return r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/deploys")
}

// creates counts the requests for a new deploy.
func (w *world) creates() (n int) {
	for _, r := range w.writes() {
		if strings.HasPrefix(r, "POST") && strings.HasSuffix(r, "/deploys") {
			n++
		}
	}
	return n
}

// Rule 7: another release in between stops the run before production changes.
func TestMovedProduction(t *testing.T) {
	w := newWorld(t)
	args := []string{"--commit", w.commit(example("")), "--scope", "mip"}
	confirm := printRule.FindStringSubmatch(w.expect(0, "", append([]string{"plan"}, args...)...))[1]
	other := strings.Repeat("b", 24)
	moved := *w.netlify.deploys[first]
	moved.Files = maps.Clone(moved.Files)
	moved.Files["/about.html"] = strings.Repeat("a", 40)
	w.netlify.deploys[other] = &moved
	w.netlify.live = other
	w.keep(other, goFunctions())
	w.expect(1, "not the confirmed one", append([]string{"publish", "--confirm", confirm}, args...)...)
	if w.creates() != 0 {
		t.Error("a run with an old plan wrote something")
	}
	w.netlify.live = first
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, done func()) bool {
		if isCreate(r) {
			w.netlify.live = other // moves while the draft is made
		}
		return false
	}
	w.expect(3, "production moved", append([]string{"publish", "--confirm", confirm}, args...)...)
	if w.creates() != 1 || w.netlify.live != other {
		t.Errorf("production changed: %v", w.writes())
	}
}

// Rule 7: after a write without an answer, the program reads the live deploy and never sends the request again.
func TestUnclearAnswers(t *testing.T) {
	for _, c := range []struct {
		name  string
		match func(r *http.Request, n int) bool
		done  bool // the server did the work, only the answer is lost
		code  int
		live  bool
		posts int
	}{
		{"draft lost", func(r *http.Request, n int) bool { return isCreate(r) && n == 1 }, true, 3, false, 1},
		{"production refused", func(r *http.Request, n int) bool { return isCreate(r) && n == 2 }, false, 3, false, 2},
		{"production lost before the uploads", func(r *http.Request, n int) bool { return isCreate(r) && n == 2 }, true, 3, false, 2},
	} {
		w := newWorld(t)
		posts := 0
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
			if isCreate(r) {
				posts++
			}
			if r.Method != http.MethodGet && c.match(r, posts) {
				if c.done {
					done()
				}
				panic(http.ErrAbortHandler)
			}
			return false
		}
		w.commit(example(""))
		out := w.expect(c.code, "", "watch", "--scope", "mip", "--publish")
		if got := w.netlify.live != first; got != c.live || posts != c.posts {
			t.Errorf("%s: live %v, %d creates\n%s", c.name, got, posts, out)
		}
		// The next pass is stopped; a person sees why.
		w.expect(0, "Stopped: ", "watch", "--scope", "mip", "--publish")
		if posts != c.posts {
			t.Errorf("%s: repeated", c.name)
		}
	}
}

// The answer to the last upload is lost, but the release is live: the run goes on with its checks.
func TestLostLastUpload(t *testing.T) {
	w := newWorld(t)
	posts, lost := 0, false
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, done func()) bool {
		if isCreate(r) {
			posts++
		}
		if r.Method == http.MethodPut && posts == 2 {
			done()
			if w.netlify.live != first {
				lost = true
				panic(http.ErrAbortHandler)
			}
			return true // done has read the body, so nobody else can answer
		}
		return false
	}
	w.commit(example(""))
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	w.expect(0, "are correct", "check")
	if !lost {
		t.Error("no answer was lost")
	}
}

// The program dies after the request. The next run reads the live deploy first.
func TestOpenRelease(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(example(""))
	w.release("--commit", commit, "--scope", "mip")
	journal := filepath.Join(w.dir, "state", settings.State.Journal)
	_, set := w.journalRecord()
	open := func(change func(*record)) {
		set(func(r *record) {
			r.State, r.Deploy = started, ""
			change(r)
		})
	}
	// It is live: the run only completes the journal.
	open(func(*record) {})
	count := len(w.writes())
	w.expect(0, "The earlier release is live", "watch", "--scope", "mip", "--publish")
	w.expect(0, "are correct", "check")
	if len(w.writes()) != count {
		t.Error("an open release that is live was sent again")
	}
	// It is not live yet: wait, and only then make a new release.
	w.netlify.live = first
	open(func(r *record) { r.Time = time.Now() })
	w.expect(1, "no clear result yet", "watch", "--scope", "mip", "--publish")
	if len(w.writes()) != count {
		t.Error("an open release was repeated too early")
	}
	open(func(r *record) { r.Time = time.Now().Add(-time.Hour) })
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	put(journal, "{damaged\n")
	w.expect(3, "journal is damaged", "watch", "--scope", "mip", "--publish")
	w.lift()
}

// Rule 8: the stop file, and the way back after a failed public read-back.
func TestStopAndWayBack(t *testing.T) {
	w := newWorld(t)
	stop := filepath.Join(w.dir, "state", settings.State.Stop)
	w.commit(example(""))
	put(stop, "by hand")
	private(filepath.Join(w.dir, "secrets.json"), "") // a stopped pass does not even read the token
	w.expect(0, "Stopped: by hand", "watch", "--scope", "mip", "--publish")
	private(filepath.Join(w.dir, "secrets.json"), `{"netlify":{"pat":"`+testToken+`"}}`)
	check(os.Remove(stop))
	w.expect(0, "Fingerprint", "watch", "--scope", "mip")
	if len(w.writes()) != 0 {
		t.Fatalf("a dry run wrote: %v", w.writes())
	}
	// The file appears while the draft is made.
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if isCreate(r) {
			put(stop, "now")
		}
		return false
	}
	w.expect(3, "stopped before the release", "watch", "--scope", "mip", "--publish")
	w.netlify.hook = nil
	check(os.Remove(stop))
	// The public page has other bytes than planned.
	w.netlify.public = func(name string, data []byte) []byte {
		if name == reportPage {
			return append(data, '!')
		}
		return data
	}
	w.expect(3, first+" is live again", "watch", "--scope", "mip", "--publish")
	if w.netlify.live != first {
		t.Error("the replaced deploy is not back")
	}
	w.expect(0, "Stopped: ", "watch", "--scope", "mip", "--publish")
	check(os.Remove(stop))
	// Another release came in between: it stays.
	other := strings.Repeat("b", 24)
	w.netlify.deploys[other] = w.netlify.deploys[first]
	w.set("times", "unclearWait", "0s")
	w.netlify.public = func(name string, data []byte) []byte {
		if name == reportPage {
			w.netlify.live = other
			return nil
		}
		return data
	}
	selected := []string{"--commit", w.git("rev-parse", "HEAD"), "--scope", "mip"} // after the way back it is one of a person
	print := printRule.FindStringSubmatch(w.expect(0, "Fingerprint", append([]string{"plan"}, selected...)...))[1]
	w.expect(3, "was not rolled back", append([]string{"publish", "--confirm", print}, selected...)...)
	if w.netlify.live != other {
		t.Error("a foreign release was replaced")
	}
}

func TestRollback(t *testing.T) {
	w := newWorld(t)
	w.expect(1, "no release of this program", "rollback")
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	own := w.netlify.live
	w.netlify.live = strings.Repeat("b", 24)
	w.netlify.deploys[w.netlify.live] = w.netlify.deploys[first]
	w.expect(1, "does not name the program", "rollback")
	w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionPublish, State: live, Deploy: w.netlify.live})
	w.expect(1, "it belongs to tools/deploy.py; use the rollback of tools/deploy.py", "rollback")
	w.netlify.live = own
	w.expect(0, "Live again: "+first, "rollback")
	w.expect(1, "no release of this program", "rollback")
	w.expect(0, "rollback of ", "watch", "--scope", "mip", "--publish")
}

// tools/deploy.py can take back its release on top of one of this program. Then the release of this program is live again,
// a plan builds on it, and the own rollback works as before.
func TestReleaseComesBackFromTheOtherProgram(t *testing.T) {
	w := newWorld(t)
	w.release("--commit", w.commit(example("")), "--scope", "mip")
	own, other := w.netlify.live, strings.Repeat("b", 24)
	add := func(action, state string) {
		w.line(record{Time: time.Now(), Tool: overlayTool, Action: action, State: state, Deploy: other, Previous: own})
	}
	w.netlify.deploys[other], w.netlify.live = w.netlify.deploys[own], other
	for _, state := range []string{"started", "created", "live"} {
		add("publish", state)
	}
	w.expect(1, "it belongs to tools/deploy.py", "rollback") // its release is live, so only it can take it back
	for _, state := range []string{"started", "rolled-back"} {
		add("rollback", state)
	}
	w.netlify.live = own
	commit := w.commit(second())
	if out := w.expect(0, "Fingerprint", "plan", "--commit", commit, "--scope", "mip"); !strings.Contains(out, own) {
		t.Errorf("the plan does not build on %s: %s", own, out)
	}
	w.expect(0, "Live again: "+first, "rollback")
	if w.netlify.live != first {
		t.Errorf("live: %s", w.netlify.live)
	}
}

// Rule 9: limits for pages and figures. Rule 10: they and all times come from the configuration.
func TestLimits(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(example(""))
	// The answers of the hosting service are larger than the kept state.
	w.set("limits", "file", len(must(os.ReadFile(w.state("good/"+first+".json"))))+50)
	w.expect(1, "incomplete answer", "plan", "--commit", commit, "--scope", "mip")
	w.set("limits", "file", settings.Limits.File)
	for key, c := range map[string]struct {
		value  any
		reason string
	}{"times.render": {"1ms", "took longer than"}, "times.git": {"1ms", "took longer than"}, "limits.file": {100, "incomplete answer"}, "limits.path": {10, "unexpected path"},
		"rules.pageLimit": {500, "limit 500"}, "rules.figureLimit": {300, "limit 300"}} {
		part, name, _ := strings.Cut(key, ".")
		fields := w.config[part].(map[string]any)
		if part == "rules" {
			fields = fields["report"].(map[string]any)
		}
		old := fields[name]
		fields[name] = c.value
		w.expect(1, c.reason, "plan", "--commit", commit, "--scope", "mip")
		fields[name] = old
	}
	if mip.rules.PageLimit != 1<<20 || mip.rules.FigureLimit != 512<<10 {
		t.Error("the limits are not those of the IDAO read-back")
	}
}

func TestSettingsOfTheSite(t *testing.T) {
	w := newWorld(t)
	commit := w.commit(example(""))
	w.netlify.pretty = true
	w.expect(1, "settings changed", "plan", "--commit", commit, "--scope", "mip")
}

func TestCommandLine(t *testing.T) {
	w := newWorld(t)
	before := string(must(os.ReadFile(w.state(settings.State.Journal))))
	for _, args := range [][]string{{"plan", "extra"}, {"publish", "--commit", "a"}, {"watch"}, {"unknown"}, {"plan", "--confirm", "x"}} {
		if code, _ := w.run(args...); code != exitUsage {
			t.Errorf("%v: code %d", args, code)
		}
	}
	w.expect(1, "name pages or a scope", "plan", "--commit", w.shell)
	w.expect(1, `no scope "all"`, "watch", "--scope", "all")
	w.expect(1, "name pages or a scope", "plan", "--commit", w.shell, "--scope", "mip", "--page", "en/about.qmd")
	if string(must(os.ReadFile(w.state(settings.State.Journal)))) != before {
		t.Error("a plan wrote a journal")
	}
}
