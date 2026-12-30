package main

import (
	"archive/zip"
	"bytes"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

// The stand-ins for npm and Quarto run in other directories, so this is an absolute path.
var configurationDir = func() string {
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "../../configuration")
}()

// The values of the committed configuration, for the fake server and the expectations.
var (
	settings  = committed()
	mip       = settings.Scopes["mip"]
	mipSource = mip.Source
	mipPrefix = mip.Prefix
	siteID    = settings.Site.ID
	homeMark  = settings.LanguageMenu.HomeMark
	fontFiles = "_extensions/juba/bookup/fonts/"
)

// committed loads the committed files. The host file must be private, so it is a copy.
func committed() config {
	dir := must(os.MkdirTemp("", ""))
	defer os.RemoveAll(dir)
	host := filepath.Join(dir, "host.json")
	check(os.WriteFile(host, must(os.ReadFile(configurationDir+"/host.example.json")), 0o600))
	return must(loadConfig(configurationDir+"/publisher.json", host))
}

func hostExample() (host map[string]any) {
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/host.example.json")), &host))
	return host
}

// The tests run this binary under other names as npm, tsc and Quarto. So the publisher starts real child processes.
func TestMain(m *testing.M) {
	switch filepath.Base(os.Args[0]) {
	case "npm":
		if !slices.Contains(os.Args, "--offline") {
			fmt.Fprintln(os.Stderr, "npm may not load anything")
			os.Exit(1)
		}
		fakeNpm()
	case "tsc":
		fakeTsc()
	case "quarto":
		fakeQuarto()
	case "late":
		fakeLate()
	case "sitepub": // the program itself, for tests that end it in the middle: before a change on the disk with this number
		if limit := os.Getenv("SITEPUB_LIMIT"); limit != "" { // so many bytes fit into a file, as if the disk were full then
			signal.Ignore(syscall.SIGXFSZ)
			bytes := uint64(must(strconv.Atoi(limit)))
			check(syscall.Setrlimit(syscall.RLIMIT_FSIZE, &syscall.Rlimit{Cur: bytes, Max: bytes}))
		}
		count, end := 0, os.Getenv("SITEPUB_END")
		step = func(name string) {
			if file := os.Getenv("SITEPUB_STEPS"); file != "" {
				put(file, string(append(must(os.ReadFile(file)), name+"\n"...)))
			}
			if count++; fmt.Sprint(count) == end {
				check(syscall.Kill(os.Getpid(), syscall.SIGKILL))
				select {}
			}
		}
		os.Exit(command(os.Args[1:], os.Stdout, os.Stderr))
	default:
		os.Exit(m.Run())
	}
}

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func private(name, data string) {
	check(os.MkdirAll(filepath.Dir(name), 0o755))
	check(os.WriteFile(name, []byte(data), 0o600))
}

func put(name, data string) {
	check(os.MkdirAll(filepath.Dir(name), 0o755))
	check(os.WriteFile(name, []byte(data), 0o644))
}

func fakeNpm() {
	check(os.MkdirAll("node_modules/.bin", 0o755))
	check(os.Symlink(must(os.Executable()), "node_modules/.bin/tsc"))
}

func fakeTsc() {
	for _, file := range must(filepath.Glob("ts/*.ts")) {
		put("js/"+strings.TrimSuffix(filepath.Base(file), ".ts")+".js", string(must(os.ReadFile(file))))
	}
}

// fakeQuarto turns the small Markdown of the tests into a page with the structure that Quarto writes.
func fakeQuarto() {
	rel, lang := os.Args[2], filepath.Base(must(os.Getwd()))
	put("../_site/environment.txt", strings.Join(append(os.Environ(), os.Args...), "\n"))
	source := string(must(os.ReadFile(rel)))
	if strings.Contains(source, "SLOW") {
		time.Sleep(time.Minute)
	}
	parts := strings.SplitN(source, "\n---\n", 2)
	up := strings.Repeat("../", strings.Count(rel, "/"))
	var head string
	for _, line := range strings.Split(parts[0], "\n") {
		if line = strings.TrimSpace(line); strings.HasPrefix(line, "<") {
			head += line + "\n"
		}
	}
	title := regexp.MustCompile(`title: (".*")`).FindStringSubmatch(parts[0])[1]
	check(json.Unmarshal([]byte(title), &title))
	style, menu := string(must(os.ReadFile("styles.css"))), string(must(os.ReadFile("_menu.html")))
	put("../_site"+map[string]string{"en": "", "de": "/de"}[lang]+"/styles.css", style)
	out := fmt.Sprintf(`<!DOCTYPE html>
<html lang="%s"><head><title>%s</title>
<link href="%simages/logo.webp" rel="icon"><link rel="stylesheet" href="%sstyles.css">
%s</head><body>%s
<nav id="TOC"><h2 id="toc-title">On this page</h2><ul></ul><div class="toc-actions"><a href="https://example.org/%s/%s">Source</a></div></nav>
<main class="content" id="quarto-document-content" tabindex="-1"><h1>%s</h1>
%s</main><!-- /main -->
%s</body></html>
`, lang, html.EscapeString(title), up, up, head, strings.ReplaceAll(menu, "UP/", up), lang, rel, html.EscapeString(title),
		fakeMarkdown(parts[1]), string(must(os.ReadFile("_scripts.html"))))
	if strings.Contains(source, "PLANT-NEW") {
		put("../_site/own.js", "EVIL()")
		out = strings.Replace(out, "</body>", `<script src="`+up+`own.js"></script></body>`, 1)
	}
	put("../_site"+settings.outputOf(lang+"/"+rel), out)
	if strings.Contains(source, "PLANT-SOURCES") { // code in the sandbox: every file that it can write, but no shared output
		filepath.WalkDir("..", func(name string, entry os.DirEntry, err error) error {
			if err == nil && !entry.IsDir() && (!strings.HasPrefix(name, "../_site") || strings.Contains(name, "reference-page")) && !strings.Contains(name, "node_modules") {
				os.WriteFile(name, []byte("EVIL"), 0o600)
			}
			return nil
		})
	}
	if strings.Contains(source, "PLANT-OUTPUT") {
		put("../_site/styles.css", "EVIL")
	}
}

// fakeLate leaves a process behind that writes a file later, in the group of this one or in a session of its own.
func fakeLate() {
	if os.Args[2] == "now" {
		for range 1000 { // until the test gives the sign
			if _, err := os.Stat("go"); err == nil {
				check(os.WriteFile(os.Args[1], []byte("LATE"), 0o600))
				return
			}
			time.Sleep(10 * time.Millisecond)
		}
		return
	}
	cmd := exec.Command(os.Args[0], os.Args[1], "now")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: os.Args[2] == "session"}
	check(cmd.Start())
}

var fakeRules = []struct{ from, to string }{
	{`(?m)^!\[(.+)\]\(([^)]+)\)\{\.img-fluid fig-alt="([^"]*)" (.*)\}$`, `<figure><p><img class="img-fluid" src="$2" alt="$3" $4></p><figcaption>$1</figcaption></figure>`},
	{`\[([^\]]+)\]\{\.([a-z-]+)\}`, `<span class="$2">$1</span>`},
	{`\[([^\]]+)\]\(([^)]+)\)\{\.claim-ref\}`, `<a href="$2" class="claim-ref">$1</a>`},
	{`\[([^\]]+)\]\(([^)]+)\)\{([^}]+)\}`, `<a href="$2" $3>$1</a>`},
	{`\[([^\]]+)\]\(([^)]+)\)`, `<a href="$2">$1</a>`},
	{`(?m)^::: \{#(\S+) \.claim-card\}$`, `<div id="$1" class="claim-card">`},
	{`(?m)^:::$`, `</div>`},
	{`(?m)^- (.*)$`, `<ul><li>$1</li></ul>`},
	{`(?m)^## (.*)$`, `<h2>$1</h2>`},
	{"(?s)```\n(.*?)\n```", `<pre><code>$1</code></pre>`},
}

func fakeMarkdown(s string) string {
	s = strings.ReplaceAll(strings.ReplaceAll(s, "&", "&amp;"), `\$`, "$")
	for _, r := range fakeRules {
		s = regexp.MustCompile(r.from).ReplaceAllString(s, r.to)
	}
	return s
}

// fakeNetlify answers like the control plane and like the public hosts, on the loopback interface.
type fakeNetlify struct {
	sync.Mutex
	*httptest.Server
	deploys  map[string]*fakeDeploy
	live     string
	bytes    map[string][]byte // known static files by digest
	requests []string          // every write, and every request with a wrong token
	hook     func(w http.ResponseWriter, r *http.Request, done func()) bool
	public   func(name string, data []byte) []byte // damages what the public site serves
	next     int
	pretty   bool
	damage   string                      // what is wrong with every new production deploy: "list", "pages" or ""
	bad      map[string]bool             // the deploys that were damaged
	complete bool                        // a new production deploy needs no upload, so it is live at once
	packages map[string]map[string]any   // what Netlify knows of a package by its digest: runtime and invocation mode
	onlyNew  bool                        // Netlify asks only for new packages, as on 2026-12-28, and not for all, as on 2026-12-23
	slow     int                         // so many times a new deploy is not ready yet
	alter    func(deploy map[string]any) // changes what a deploy shows
	replies  map[string]reply            // what a function answers, by its name; otherwise its name
	edge     bool                        // every deploy has edge functions
	asked    []string                    // every request that reached the address of a function: draft or live, method, path
}

type reply struct {
	status  int
	headers map[string]string
	body    string
}

// function answers for the address of a function, as Netlify did on 2026-12-28: 403 for one with a schedule, 404 for the
// old address of one with a route. It says whether the address belongs to a function.
func (f *fakeNetlify) function(w http.ResponseWriter, r *http.Request, d *fakeDeploy, path string) bool {
	var crons []struct{ Name string }
	check(json.Unmarshal(must(json.Marshal(d.schedules)), &crons))
	for name := range d.Functions {
		routes, _ := d.config[name]["routes"].([]any)
		own := path == "/.netlify/functions/"+name
		answer, found := f.replies[name]
		if !found {
			answer = reply{200, map[string]string{"content-type": "text/plain"}, name}
		}
		if own && slices.ContainsFunc(crons, func(c struct{ Name string }) bool { return c.Name == name }) {
			answer = reply{status: 403}
			if open, found := f.replies[name]; found {
				answer = open
			}
		} else if own && len(routes) > 0 {
			answer = reply{status: 404}
		} else if !own && !slices.ContainsFunc(routes, func(one any) bool {
			return one.(map[string]any)["pattern"] == strings.ToLower(strings.TrimSuffix(path, "/"))
		}) {
			continue
		}
		f.asked = append(f.asked, map[bool]string{true: "draft ", false: "live "}[d.draft]+r.Method+" "+path)
		for key, value := range answer.headers {
			w.Header().Set(key, value)
		}
		w.WriteHeader(answer.status)
		io.WriteString(w, answer.body)
		return true
	}
	return false
}

type fakeDeploy struct {
	inventory
	config    map[string]map[string]any // functions_config as it was sent
	schedules []any
	polls     int
	draft     bool
	state     string
	missing   map[string]bool
	created   *time.Time // when Netlify made it; nil: the recorded time, zero: the answer does not say it
}

const (
	testToken = "nfp_test-token-that-must-not-leak"
	first     = "aaaaaaaaaaaaaaaaaaaaaaaa"
)

// The stand-ins run in other directories, so the file is a part of the test program.
//
//go:embed testdata/deploy.json
var recordedAnswers []byte

// recorded is what Netlify answered to a real draft on 2026-12-28: testdata/deploy.json.
var recorded = func() (all struct{ Ready map[string]any }) {
	check(json.Unmarshal(recordedAnswers, &all))
	return all
}()

// listed returns a function as a finished deploy shows it: a recorded one of the same kind with the values of this one.
func (f *fakeNetlify) listed(name, digest string, config map[string]any) map[string]any {
	kind := f.packages[digest]
	if kind == nil { // a deploy that a test has changed
		kind = map[string]any{"r": "provided.al2"}
	}
	var shown map[string]any
	for _, one := range recorded.Ready["available_functions"].([]any) {
		if one := one.(map[string]any); one["r"] == kind["r"] {
			shown = maps.Clone(one)
		}
	}
	for _, key := range []string{"im", "p", "ro", "tr"} {
		delete(shown, key)
	}
	maps.Copy(shown, kind)
	shown["n"], shown["d"], shown["bd"] = name, digest, config["build_data"]
	for key, short := range map[string]string{"priority": "p", "traffic_rules": "tr", "display_name": "dn", "generator": "g"} {
		if config[key] != nil {
			shown[short] = config[key]
		}
	}
	if routes, _ := config["routes"].([]any); len(routes) > 0 {
		list := []any{}
		for _, r := range routes {
			r := r.(map[string]any)
			list = append(list, map[string]any{"p": r["pattern"], "l": r["literal"], "ps": r["prefer_static"], "e": r["expression"], "m": r["methods"]})
		}
		shown["ro"] = list
	}
	return shown
}

func newNetlify(files map[string]string, entries map[string]function) *fakeNetlify {
	functions, config, packages := map[string]string{}, map[string]map[string]any{}, map[string]map[string]any{}
	for name, e := range entries {
		functions[name] = e.Package
		check(json.Unmarshal(must(json.Marshal(map[string]any{name: e.sent()})), &config))
		packages[e.Package] = map[string]any{"r": e.Runtime}
		if e.InvocationMode != "" {
			packages[e.Package]["im"] = e.InvocationMode
		}
	}
	f := &fakeNetlify{packages: packages, deploys: map[string]*fakeDeploy{}, live: first, bytes: map[string][]byte{}, bad: map[string]bool{}}
	inv := inventory{map[string]string{}, functions, nil}
	for name, data := range files {
		inv.Files[name] = fileDigest([]byte(data))
		f.bytes[inv.Files[name]] = []byte(data)
	}
	f.deploys[first] = &fakeDeploy{inventory: inv, state: "ready", config: config, schedules: schedules(entries)}
	f.Server = httptest.NewServer(f)
	return f
}

func (f *fakeNetlify) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.Lock()
	defer f.Unlock()
	served := false
	if f.hook != nil && f.hook(w, r, func() { f.answer(httptest.NewRecorder(), r) }) {
		served = true
	}
	if !served {
		f.answer(w, r)
	}
}

func (f *fakeNetlify) answer(w http.ResponseWriter, r *http.Request) {
	if name, ok := strings.CutPrefix(r.URL.Path, "/draft/"); ok {
		id, rest, _ := strings.Cut(name, "/")
		f.serve(w, r, f.deploys[id], "/"+rest)
		return
	}
	p, ok := strings.CutPrefix(r.URL.Path, "/api/v1")
	if !ok {
		f.serve(w, r, f.deploys[f.live], r.URL.Path)
		return
	}
	if r.Header.Get("Authorization") != "Bearer "+testToken {
		f.requests = append(f.requests, "no token: "+p)
		http.Error(w, "", http.StatusUnauthorized)
		return
	}
	if r.Method != http.MethodGet {
		f.requests = append(f.requests, r.Method+" "+p)
	}
	reply := func(v any) { check(json.NewEncoder(w).Encode(v)) }
	part := strings.Split(strings.Trim(p, "/"), "/")
	switch {
	case p == "/sites/"+siteID:
		reply(map[string]any{"id": siteID, "name": settings.Site.Name, "custom_domain": settings.Site.Domain, "functions_region": settings.Site.Region, "use_functions": true,
			"processing_settings": map[string]any{"html": map[string]any{"pretty_urls": f.pretty}}, "published_deploy": map[string]any{"id": f.live}})
	case p == "/sites/"+siteID+"/deploys" && r.Method == http.MethodPost:
		var body struct {
			Draft bool
			inventory
			Config    map[string]map[string]any `json:"functions_config"`
			Schedules []any                     `json:"function_schedules"`
		}
		check(json.NewDecoder(r.Body).Decode(&body))
		f.next++
		id := fmt.Sprintf("%024x", f.next)
		if f.damage != "" && !body.Draft {
			f.bad[id] = true
			if f.damage == "list" {
				other := []byte("Other")
				f.bytes[fileDigest(other)], body.Files["/search.json"] = other, fileDigest(other)
			}
		}
		stored := map[string]string{} // Netlify writes the names in lower case
		for name, digest := range body.Files {
			stored[strings.ToLower(name)] = digest
		}
		body.Files = stored
		d := &fakeDeploy{inventory: body.inventory, config: body.Config, schedules: body.Schedules, draft: body.Draft, state: "uploading", missing: map[string]bool{}}
		files := []string{}
		for _, digest := range body.Files {
			if f.bytes[digest] == nil && !d.missing[digest] {
				d.missing[digest] = true
				files = append(files, digest)
			}
		}
		functions := slices.Collect(maps.Values(body.Functions)) // Netlify can ask for all of them again
		if f.onlyNew {
			functions = slices.DeleteFunc(functions, func(digest string) bool { return f.packages[digest] != nil })
		}
		if f.complete && !body.Draft {
			functions = []string{}
		}
		for _, digest := range functions {
			d.missing[digest] = true
		}
		f.deploys[id] = d
		if len(d.missing) == 0 && !d.draft {
			d.state, f.live = "ready", id
		}
		reply(map[string]any{"id": id, "site_id": siteID, "state": d.state, "context": d.context(), "required": files, "required_functions": functions})
	case r.Method == http.MethodPut && len(part) >= 4:
		d, data := f.deploys[part[1]], must(io.ReadAll(r.Body))
		if part[2] == "files" {
			f.bytes[fileDigest(data)] = data
			delete(d.missing, fileDigest(data))
		} else {
			runtime := r.URL.Query().Get("runtime")
			mode := r.URL.Query().Get("invocation_mode")
			if _, known := settings.Functions.Kinds[runtime]; !known || d.Functions[part[3]] != sha(data) {
				http.Error(w, "", http.StatusBadRequest)
				return
			}
			f.packages[sha(data)] = map[string]any{"r": runtime}
			if mode != "" {
				f.packages[sha(data)]["im"] = mode
			}
			delete(d.missing, sha(data))
		}
		if len(d.missing) == 0 {
			d.state = "ready"
			if !d.draft {
				f.live = part[1]
			}
		}
		reply(map[string]any{})
	case r.Method == http.MethodPost && part[len(part)-1] == "restore":
		f.live = part[3]
		reply(map[string]any{})
	case len(part) == 2 && f.deploys[part[1]] != nil:
		d := f.deploys[part[1]]
		answer, functions := maps.Clone(recorded.Ready), []any{}
		maps.Copy(answer, map[string]any{"id": part[1], "site_id": siteID, "state": d.state, "context": d.context(), "function_schedules": d.schedules})
		if d.polls++; part[1] != first && d.state == "ready" && d.polls <= f.slow {
			answer["state"] = "processing"
		}
		if answer["state"] == "ready" {
			for name, digest := range d.Functions {
				functions = append(functions, f.listed(name, digest, d.config[name]))
			}
		}
		answer["available_functions"] = functions
		if d.created != nil {
			if answer["created_at"] = d.created.Format(time.RFC3339Nano); d.created.IsZero() {
				delete(answer, "created_at")
			}
		}
		if f.edge {
			answer["edge_functions_present"] = true
		}
		if f.alter != nil && part[1] != first {
			f.alter(answer)
		}
		reply(answer)
	case len(part) == 3 && part[2] == "files":
		page, batch := r.URL.Query().Get("page"), []map[string]string{}
		if page == "1" {
			for name, digest := range f.deploys[part[1]].Files {
				batch = append(batch, map[string]string{"id": name, "path": name, "sha": digest, "deploy_id": part[1], "site_id": siteID})
			}
		}
		reply(batch)
	default:
		http.NotFound(w, r)
	}
}

func (d *fakeDeploy) context() string {
	if d.draft {
		return "deploy-preview"
	}
	return "production"
}

func (f *fakeNetlify) serve(w http.ResponseWriter, r *http.Request, d *fakeDeploy, name string) {
	if r.Header.Get("Authorization") != "" {
		f.requests = append(f.requests, "token sent to a public host")
	}
	if f.function(w, r, d, name) {
		return
	}
	name = settings.served(name)
	data := f.bytes[d.Files[name]]
	if data == nil {
		http.NotFound(w, r)
		return
	}
	if f.public != nil && !d.draft {
		data = f.public(name, data)
	}
	if !d.draft && f.damage == "pages" && f.bad[f.live] {
		data = append(slices.Clone(data), '!')
	}
	w.Write(data)
}

// A world is a website project with a remote, a live site and a configuration.
type world struct {
	t       *testing.T
	dir     string
	work    string // checkout that pushes
	shell   string // released commit
	netlify *fakeNetlify
	config  map[string]any // committed file
	host    map[string]any // private file
	out     bytes.Buffer
}

// keep makes the state of a good release and the line of the journal that names it, as the design describes them, and
// without the code under test. The line is one of a complete release by tools/deploy.py: a word of a person would be a decision,
// see waits. The entries have the form of the configuration.
func (w *world) keep(deploy string, entries map[string]function) {
	w.netlify.Lock()
	d := w.netlify.deploys[deploy]
	if d == nil {
		d = w.netlify.deploys[first]
	}
	one := kept{Format: 1, Deploy: deploy, Time: time.Now().UTC(), Tool: settings.State.PageTool, Files: maps.Clone(d.Files), Functions: map[string]function{}}
	w.netlify.Unlock()
	packages := map[string]string{}
	for name, e := range entries {
		one.Functions[name], packages[name] = asLoaded(e), e.Package
		if data, err := os.ReadFile(filepath.Join(w.dir, "packages", e.Package+".zip")); err == nil {
			w.own("packages/"+e.Package+".zip", data)
		}
	}
	data := must(json.Marshal(one))
	for _, old := range must(filepath.Glob(filepath.Join(w.dir, "state/good", deploy+".*.json"))) { // as if there had never been another one
		check(os.Remove(old))
	}
	w.own("good/"+deploy+".json", data)
	w.line(record{Time: one.Time, Tool: settings.State.OverlayTool, Action: actionPublish, State: live, Deploy: deploy, Good: sha(data), Manifest: digestOf([]any{one.Files, packages}), Settings: settingsDigest(one.Functions)})
}

// good reads the state of a deploy without the code under test.
func (w *world) good(deploy string) (one kept) {
	check(json.Unmarshal(must(os.ReadFile(w.state("good/"+deploy+".json"))), &one))
	return one
}

// state is the path of a file in the state directory. The name of a good state has the digest of its content. The tests write
// good/DEPLOY.json for the one that the journal names last, or for the last one that is there.
func (w *world) state(name string) string {
	short := shortState.FindStringSubmatch(name)
	if short == nil {
		return filepath.Join(w.dir, "state", name)
	}
	full := func(digest string) string {
		return filepath.Join(w.dir, "state/good", short[1]+"."+digest+".json"+short[2])
	}
	data, _ := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Journal))
	digest := strings.Repeat("0", 64)
	for _, line := range bytes.Split(data, []byte("\n")) {
		var r record
		if json.Unmarshal(line, &r) == nil && r.Deploy == short[1] && r.Good != "" && (r.State == live || r.State == accepted) {
			digest = r.Good
		}
	}
	if there, _ := filepath.Glob(full("*")); len(there) > 0 && !slices.Contains(there, full(digest)) {
		return there[len(there)-1]
	}
	return full(digest)
}

var (
	shortState = regexp.MustCompile(`^good/([0-9a-f]{24})\.json(\.new)?$`)
	longState  = regexp.MustCompile(`^([0-9a-f]{24})\.[0-9a-f]{64}\.`)
)

// own writes a file of the state directory with the rights that the program wants.
func (w *world) own(name string, data []byte) {
	file := w.state(name)
	if short := shortState.FindStringSubmatch(name); short != nil {
		file = w.state("good/" + short[1] + "." + sha(data) + ".json" + short[2])
	}
	check(os.MkdirAll(filepath.Dir(file), 0o700))
	if err := os.Remove(file); err != nil && !errors.Is(err, os.ErrNotExist) {
		panic(err)
	}
	check(os.WriteFile(file, data, 0o600))
}

func (w *world) line(r record) {
	r.Time = r.Time.UTC() // as the programs do
	old, _ := os.ReadFile(w.state(settings.State.Journal))
	w.own(settings.State.Journal, append(append(old, must(r.line())...), '\n'))
}

func asLoaded(e function) (loaded function) {
	check(json.Unmarshal(must(json.Marshal(configEntry(e))), &loaded))
	return loaded
}

func (w *world) git(args ...string) string {
	cmd := exec.Command("git", append([]string{"-C", w.work, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		w.t.Fatalf("git %v: %v\n%s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

// commit writes files, or removes those with nil, and pushes.
func (w *world) commit(files map[string]*string) string {
	for name, data := range files {
		if data == nil {
			check(os.Remove(filepath.Join(w.work, name)))
		} else {
			put(filepath.Join(w.work, name), *data)
		}
	}
	return w.push()
}

func (w *world) push() string {
	w.git("add", "-A", "-f")
	w.git("commit", "-q", "--allow-empty", "-m", "Test")
	w.git("push", "-q", "origin", "HEAD:main")
	return w.git("rev-parse", "HEAD")
}

func str(s string) *string { return &s }

const (
	testMenu    = `<header><a href="UP/index.html"><img src="UP/images/logo.webp" alt="Logo"></a> <a href="UP/about.html">About</a></header>`
	testScripts = `<script type="module" src="menu.js"></script>`
)

func newWorld(t *testing.T) *world {
	t.Helper()
	dir := t.TempDir()
	w := &world{t: t, dir: dir, work: filepath.Join(dir, "work")}
	check(os.MkdirAll(filepath.Join(dir, "bin"), 0o755))
	check(os.MkdirAll(filepath.Join(dir, "npm"), 0o755))
	for _, name := range []string{"npm", "quarto", "sitepub"} {
		check(os.Symlink(must(os.Executable()), filepath.Join(dir, "bin", name)))
	}
	check(exec.Command("git", "init", "-q", "--object-format=sha256", "--bare", "-b", "main", filepath.Join(dir, "origin.git")).Run())
	check(exec.Command("git", "init", "-q", "--object-format=sha256", "-b", "main", w.work).Run())
	w.git("remote", "add", "origin", filepath.Join(dir, "origin.git"))
	files := map[string]*string{
		"en/_quarto.yml": str("{}"), "de/_quarto.yml": str("{}"), "_extensions/x/x.txt": str(""),
		"styles.css": str("@font-face{src:url(\"fonts/roboto-v29-latin-regular.woff2\")} body{color:white}"), "theme.scss": str("//"),
		"images/logo.webp": str("logo"), "data/i18n.json": str("{}"), "data/i18n.de.json": str("{}"),
		"ts/menu.ts": str("import {t} from \"./i18n.js\"\n"), "ts-types/x.d.ts": str(""),
		"ts/i18n.ts": str("const url = lang === \"en\" ? \"/data/i18n.json\" : `/${lang}/data/i18n.${lang}.json`\nexport const t = () => fetch(url)\n"),
		"apa.csl":    str(""), "bibliography.bib": str(""), "licenses/roboto.txt": str("Apache License"),
		"package.json": str("{}"), "package-lock.json": str("{}"), "tsconfig.json": str("{}"),
		fontFiles + "roboto-v29-latin-regular.woff2": str("wOF2"), fontFiles + "roboto-v29-latin-700.woff2": str("wOF2b"),
	}
	for _, lang := range []string{"en", "de"} {
		files[lang+"/_menu.html"], files[lang+"/_scripts.html"] = str(testMenu), str(testScripts)
		if lang == "de" {
			files["de/_menu.html"] = str(testMenu + `<a class="dropdown-item" href="./en/">English</a>`)
		}
		files[lang+"/_chatbot-widget.html"] = str(`<script src="https://foreign.example/chat.js"></script>`)
		for _, name := range []string{"index", "about"} {
			files[lang+"/"+name+".qmd"] = str("---\ntitle: \"" + name + "\"\n---\n\nText.\n")
		}
	}
	w.shell = w.commit(files)
	entries, packages := map[string]function{}, filepath.Join(dir, "packages")
	for name := range settings.Functions.Approved {
		entries[name] = goFunction(name)
		put(filepath.Join(packages, entries[name].Package+".zip"), string(goPackage(name)))
	}
	pages := map[string]string{"/styles.css": "old style", "/search.json": "[]", "/images/logo.webp": "logo", "/netlify.toml": "x"}
	for _, root := range []string{"", "/de"} {
		for _, name := range []string{"index", "about", "results"} {
			pages[root+"/"+name+".html"] = "<p>Old " + root + name + "</p>"
		}
	}
	w.netlify = newNetlify(pages, entries)
	t.Cleanup(w.netlify.Close)
	private(filepath.Join(dir, "secrets.json"), `{"netlify":{"pat":"`+testToken+`"}}`)
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/publisher.json")), &w.config))
	useDesign(w.config["shell"].(map[string]any), testDesign)
	w.approve(entries)
	w.set("service", "api", w.netlify.URL+"/api/v1")
	w.set("service", "publicAddress", w.netlify.URL)
	w.set("service", "draftAddress", w.netlify.URL+"/draft/{deploy}")
	w.set("repository", "shellCommit", w.shell)
	// The tests keep their reports on the branch of the pages; branch_test.go gives the scope a branch of its own.
	w.scope("mip")["branch"] = w.config["repository"].(map[string]any)["branch"]
	for name, value := range map[string]string{"deployWait": "300ms", "deployPause": "10ms", "readBackWait": "100ms", "readBackPause": "10ms"} {
		w.set("times", name, value)
	}
	w.host = map[string]any{"$schema": "./host.schema.json", "repository": w.work, "state": filepath.Join(dir, "state"), "packages": packages,
		"secret": map[string]any{"file": filepath.Join(dir, "secrets.json"), "address": w.netlify.URL + "/api/v1", "field": []any{"netlify", "pat"}}, "npmCache": filepath.Join(dir, "npm"),
		"programs": map[string]any{"quarto": filepath.Join(dir, "bin/quarto"), "npm": filepath.Join(dir, "bin/npm")},
		// The stand-ins for the programs are this test binary.
		"sandbox": map[string]any{"program": "/usr/bin/sandbox-exec", "read": []any{"/usr/lib", "/usr/bin", "/usr/share", "/bin", "/System", filepath.Join(dir, "bin"),
			filepath.Dir(must(filepath.EvalSymlinks(must(os.Executable())))), configurationDir},
			"sysctl": hostExample()["sandbox"].(map[string]any)["sysctl"]}}
	w.keep(first, entries)
	return w
}

// goPackage is a package as tools/deploy.py makes it.
func goPackage(name string) []byte {
	var out bytes.Buffer
	z := zip.NewWriter(&out)
	head := &zip.FileHeader{Name: "bootstrap", Method: zip.Deflate}
	head.SetMode(0o755)
	must(must(z.CreateHeader(head)).Write([]byte("\x7fELF " + name)))
	check(z.Close())
	return out.Bytes()
}

func goFunctions() map[string]function {
	all := map[string]function{}
	for name := range settings.Functions.Approved {
		all[name] = goFunction(name)
	}
	return all
}

func goFunction(name string) function {
	return function{Package: sha(goPackage(name)), Runtime: "provided.al2", Routes: []string{}}
}

// packed is a package as tools/pack_functions.py makes it.
func packed(name string) []byte {
	files := map[string][]byte{}
	for _, file := range settings.Functions.Kinds["nodejs24.x"].Files {
		files[strings.ReplaceAll(file, "{name}", name)] = []byte("// " + file)
	}
	files["src/"+name+"/"+name+".mjs"] = []byte("export default " + name)
	return archive(files)
}

// approve writes entries into the configuration: each one as the only approved one of its function.
func (w *world) approve(entries map[string]function) {
	all := map[string]any{}
	for name, e := range entries {
		all[name] = []any{configEntry(e)}
	}
	w.set("functions", "approved", all)
}

func configEntry(e function) map[string]any {
	limits := []any{}
	for _, l := range e.Limit {
		limits = append(limits, map[string]any{"windowLimit": l.WindowLimit, "windowSize": l.WindowSize, "aggregateBy": l.AggregateBy})
	}
	probes := []any{}
	for _, p := range e.Probe {
		probes = append(probes, map[string]any{"address": p.Address, "status": p.Status, "headers": p.Headers, "bodies": p.Bodies})
	}
	return map[string]any{"package": e.Package, "runtime": e.Runtime, "invocationMode": e.InvocationMode, "bootstrapVersion": e.BootstrapVersion, "apiVersion": e.APIVersion,
		"priority": e.Priority, "routes": append([]string{}, e.Routes...), "limit": limits, "schedule": e.Schedule, "keepUntil": e.KeepUntil, "probe": probes}
}

func (w *world) set(part, key string, value any) { w.config[part].(map[string]any)[key] = value }

func (w *world) file(name string) string { return filepath.Join(w.dir, "configuration", name) }

func (w *world) write() {
	put(w.file("publisher.json"), string(must(json.Marshal(w.config))))
	if err := os.Remove(w.file("host.json")); err != nil && !errors.Is(err, os.ErrNotExist) {
		panic(err)
	}
	private(w.file("host.json"), string(must(json.Marshal(w.host))))
	for name, data := range tree(configurationDir) {
		if _, err := os.Stat(w.file(name)); err != nil {
			// The fake server speaks HTTP on the loopback interface. The committed schema does not allow that.
			if strings.HasSuffix(name, ".schema.json") {
				data = strings.ReplaceAll(data, "(?:https://", "(?:https?://")
			}
			put(w.file(name), data)
		}
	}
}

// example returns the files of the synthetic report, with a suffix for its directory.
func example(suffix string) map[string]*string {
	files := map[string]*string{}
	for rel, data := range tree("testdata/example") {
		if suffix != "" {
			rel = strings.Replace(rel, "12/28/", "12/28/"+suffix+"/", 1)
			data = strings.ReplaceAll(data, "](../../../../)", "](../../../../../)")
		}
		files[mipSource+rel] = &data
	}
	return files
}

// finished returns the finished HTML report and its landing page.
func finished() map[string]*string {
	files := map[string]*string{}
	for rel, data := range tree("testdata/finished") {
		files[mipSource+rel] = &data
	}
	return files
}

func tree(dir string) map[string]string {
	files := map[string]string{}
	check(filepath.WalkDir(dir, func(name string, entry os.DirEntry, err error) error {
		if err == nil && !entry.IsDir() {
			files[must(filepath.Rel(dir, name))] = string(must(os.ReadFile(name)))
		}
		return err
	}))
	return files
}

// byAPerson is the way on after a decision: watch raises its alarm, and a person publishes the scope as it is on the branch.
func (w *world) byAPerson() {
	w.t.Helper()
	w.expect(3, "only publish --scope mip by a person ends this", watchArgs...)
	w.lift()
	w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
	w.expect(0, "Nothing new", watchArgs...)
}

// watched holds each pass of watch in all tests against the rule, without the code under test: it begins a release only if a
// release of its scope is live behind the last decision of a person or the last rollback, or if there is no such decision.
//
// It also holds each good pass against the baseline: the state of the deploy that was live at the last decision is there, or the pass
// ends with an alarm.
func (w *world) watched(args []string) func(code int, out string) {
	if args[0] != "watch" {
		return func(int, string) {}
	}
	scope := args[slices.Index(args, "--scope")+1]
	read := func() [][]byte {
		data, _ := os.ReadFile(w.state(settings.State.Journal))
		return bytes.SplitAfter(data, []byte("\n"))
	}
	before := len(read()) - 1
	return func(code int, out string) {
		decided, open := false, map[string]bool{} // open: releases without a result
		baseline, wanted, states := "", false, map[string]string{}
		for i, line := range read() {
			var r struct{ Tool, Action, State, Scope, Deploy, Previous, Good string }
			if json.Unmarshal(line, &r) != nil {
				continue
			}
			if r.Action == "publish" && open[r.Previous] { // a later one is built on it, so its result is missing: it can have been a decision
				decided, baseline, wanted = true, "", true
				delete(open, r.Previous)
			}
			if i >= before && decided && r.State == "started" && (r.Action == "draft" || r.Action == "publish") {
				w.t.Errorf("watch has begun a release of scope %s behind the decision of a person, line %d: %s", scope, i+1, line)
			}
			if r.State == "accepted" || r.Action == "rollback" {
				decided = true
			} else if r.Tool == settings.State.PageTool && r.Action == "publish" && r.State == "live" && r.Scope == scope {
				decided = false
			}
			switch {
			case r.State == "accepted":
				clear(open)
			case r.State == "rolled-back":
				delete(open, r.Deploy)
			case r.Action == "publish" && r.Deploy != "":
				open[r.Deploy] = r.State == "created" || r.State == "unclear"
			}
			good := r.State == "accepted" || r.Action == "publish" && r.State == "live"
			switch {
			case r.State == "rolled-back":
				baseline, wanted = r.Previous, false
			case r.State == "accepted" || r.Action == "rollback" || wanted && good:
				baseline, wanted = r.Deploy, false
			}
			if good && r.Good != "" {
				states[r.Deploy] = r.Good
			}
		}
		if code != 0 || baseline == "" || strings.Contains(out, "Stopped: ") {
			return
		}
		if data, err := os.ReadFile(filepath.Join(w.dir, "state/good", baseline+"."+states[baseline]+".json")); err != nil || sha(data) != states[baseline] {
			w.t.Errorf("a good pass, and the state of %s, which was live at the last decision, is not there: %v\n%s", baseline, err, out)
		}
	}
}

// run starts the program with the configuration of this world.
func (w *world) run(args ...string) (int, string) {
	w.write()
	var out bytes.Buffer
	watched := w.watched(args)
	code := command(append([]string{args[0], "--config", w.file("publisher.json"), "--host", w.file("host.json")}, args[1:]...), &out, &out)
	watched(code, out.String())
	if strings.Contains(out.String(), testToken) {
		w.t.Errorf("the token is in the output of %v", args)
	}
	w.out.Write(out.Bytes())
	return code, out.String()
}

func (w *world) expect(code int, part string, args ...string) string {
	w.t.Helper()
	got, out := w.run(args...)
	if got != code || !strings.Contains(out, part) {
		w.t.Fatalf("%v: code %d, want %d with %q:\n%s", args, got, code, part, out)
	}
	return out
}

func (w *world) writes() []string {
	w.netlify.Lock()
	defer w.netlify.Unlock()
	return slices.Clone(w.netlify.requests)
}

func (w *world) liveFiles() map[string]string {
	w.netlify.Lock()
	defer w.netlify.Unlock()
	return maps.Clone(w.netlify.deploys[w.netlify.live].Files)
}

func (w *world) liveFile(name string) string {
	digest := w.liveFiles()[name]
	w.netlify.Lock()
	defer w.netlify.Unlock()
	return string(w.netlify.bytes[digest])
}

var printRule = regexp.MustCompile(`Fingerprint ([0-9a-f]{64})`)

// release plans and publishes a selection.
func (w *world) release(args ...string) string {
	w.t.Helper()
	out := w.expect(0, "Fingerprint", append([]string{"plan"}, args...)...)
	return w.expect(0, "Live: ", append([]string{"publish", "--confirm", printRule.FindStringSubmatch(out)[1]}, args...)...)
}

// python runs a small program with the modules of the repository.
func python(t *testing.T, program string) []byte {
	cmd := exec.Command("python3", "-B", "-c", program)
	cmd.Dir = filepath.Join(configurationDir, "..")
	out, err := cmd.Output()
	if err != nil {
		t.Fatal(err)
	}
	return out
}
