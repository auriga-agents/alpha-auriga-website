package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
)

// The table "States of the journal" in DEPLOYER-DESIGN.md, for both programs on one server and one journal: every
// request that writes loses its answer in each way, and the process ends before and after every journal entry. Then the
// next commands run as a person or a schedule would start them. Three things always hold:
//  1. A wrong live site is never called good and never built upon.
//  2. While the result of a request is not clear, no command sends another one.
//  3. The documented commands lead back to a good site that both programs can change.

// A fault hits one request of a run.
type fault struct {
	name   string
	effect bool // the server does the work
	late   bool // but only after the next commands
	kill   bool // the process ends here
	status int  // an answer with this status, otherwise none
}

var faults = []fault{
	{name: "answer lost, effect", effect: true}, {name: "answer lost, no effect"}, {name: "answer lost, effect later", late: true},
	{name: "error answer", status: http.StatusBadGateway},
	{name: "process ends, effect", effect: true, kill: true}, {name: "process ends, no effect", kill: true},
}

type stateWorld struct {
	*world
	scenario
	name    string
	wait    string // unclearWait
	child   *os.Process
	overlay int
}

// journalLines reads the journal without the code under test.
func (w *stateWorld) journalLines() (lines []map[string]any) {
	data, _ := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Journal))
	for _, line := range bytes.Split(bytes.TrimSpace(data), []byte("\n")) {
		var entry map[string]any
		if json.Unmarshal(line, &entry) == nil && entry["action"] != "draft" {
			lines = append(lines, entry)
		}
	}
	return lines
}

// pending says that the last request can still have an effect: its entry is open, and the site is as it was before.
func (w *stateWorld) pending() bool {
	lines := w.journalLines()
	if len(lines) == 0 {
		return false
	}
	last := lines[len(lines)-1]
	before := last["previous"]
	if last["action"] == "rollback" {
		before = last["deploy"]
	}
	return (last["state"] == "started" || last["state"] == "created") && w.netlify.live == before
}

func (w *stateWorld) wrong() bool { return w.netlify.bad[w.netlify.live] }

// start runs one of the programs. With kill it is a process of its own.
func (w *stateWorld) start(tool string, args []string, child bool) (int, string) {
	var cmd *exec.Cmd
	host := w.file("host.json")
	if tool == settings.State.PageTool {
		w.set("times", "unclearWait", w.wait)
		if !child {
			return w.run(args...)
		}
		w.write()
		cmd = exec.Command(filepath.Join(w.dir, "bin/sitepub"), append([]string{args[0], "--config", w.file("publisher.json"), "--host", host}, args[1:]...)...)
	} else {
		w.write()
		root := must(filepath.Abs("../.."))
		if args[0] != "plan" {
			args = append(slices.Clone(args), "--host", host)
		}
		cmd = exec.Command("python3", append([]string{filepath.Join(root, "cmd/sitepub/testdata/overlay_tool.py"), root, strings.TrimPrefix(w.netlify.URL, "http://"), w.wait}, args...)...)
		cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + filepath.Join(w.dir, "home")}
	}
	var out bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &out
	w.netlify.Lock()
	err := cmd.Start()
	w.child = cmd.Process
	w.netlify.Unlock()
	check(err)
	err = cmd.Wait()
	var exit *exec.ExitError
	if err != nil && !errors.As(err, &exit) {
		panic(err)
	}
	return cmd.ProcessState.ExitCode(), out.String()
}

// step runs a command and checks the first two rules.
func (w *stateWorld) step(tool string, args ...string) (int, string) {
	w.t.Helper()
	wrong, pending, before := w.wrong(), w.pending() && w.wait != "0s", w.writes()
	code, out := w.start(tool, args, false)
	sent := w.writes()[len(before):]
	complain := func(what string) {
		w.t.Errorf("%s: %s %v: %s\n%s\nsent: %v\njournal: %v", w.name, tool, args, what, out, sent, w.journalLines())
	}
	if pending && len(sent) > 0 {
		complain("another request before the last one is clear")
	}
	if wrong && slices.ContainsFunc(sent, func(r string) bool { return strings.HasSuffix(r, "/deploys") }) {
		complain("built on a wrong site")
	}
	if code == 0 && w.wrong() && args[0] != "rollback" && !strings.Contains(out, "Stopped: ") {
		complain("called a wrong site good")
	}
	return code, out
}

const (
	pageTool    = "sitepub"
	overlayTool = "tools/deploy.py"
)

// publishOverlay prepares a small overlay for the live deploy and publishes it.
func (w *stateWorld) publishOverlay() []string {
	w.overlay++
	dir := filepath.Join(w.dir, fmt.Sprintf("overlay-%d", w.overlay))
	put(filepath.Join(dir, "about.html"), fmt.Sprintf("<p>Overlay %d</p>", w.overlay))
	data := must(os.ReadFile(filepath.Join(dir, "about.html")))
	if w.scenario.complete { // the server has the bytes from an earlier draft
		w.netlify.bytes[fileDigest(data)] = data
	}
	put(filepath.Join(dir, ".overlay.json"), string(must(json.Marshal(map[string]any{"baseDeploy": w.netlify.live, "replace": map[string]string{"/about.html": w.liveFiles()["/about.html"]}, "delete": map[string]string{}}))))
	code, out := w.start(overlayTool, []string{"plan", "--overlay", dir, "--for-publish"}, false)
	if code != 0 {
		w.t.Fatalf("%s: no plan: %s", w.name, out)
	}
	return []string{"publish", "--overlay", dir, "--confirm-plan", regexp.MustCompile(`"planSha256": "([0-9a-f]{64})"`).FindStringSubmatch(out)[1]}
}

var watchArgs = []string{"watch", "--scope", "mip", "--publish"}

// recover acts like a person: it reads the message, looks at the site and uses the documented command.
func (w *stateWorld) recover() {
	w.t.Helper()
	history := ""
	for range 8 {
		if w.stopFile() != "" {
			w.lift()
		}
		code, out := w.step(pageTool, watchArgs...)
		history += fmt.Sprintf("watch: %d %s\n", code, out)
		live := w.netlify.live
		if code == 0 && !w.wrong() && w.stopFile() == "" {
			if code, out := w.step(overlayTool, w.publishOverlay()...); code != 0 || w.wrong() {
				w.t.Errorf("%s: the other program is blocked: %s\n%s", w.name, out, history)
			}
			return
		}
		theirs := strings.Contains(out, overlayTool)
		tool, args := pageTool, []string{"rollback"}
		switch {
		case !w.wrong() && (theirs || strings.Contains(out, "doubt")):
			args = []string{"resolve", "--live", live}
			if theirs {
				tool = overlayTool
			}
		case !w.wrong():
			continue // the next pass reads it again
		case theirs:
			lines, previous := w.journalLines(), ""
			for _, line := range lines {
				if line["action"] == "publish" && line["tool"] == overlayTool {
					previous, _ = line["previous"].(string)
				}
			}
			tool, args = overlayTool, []string{"rollback", "--expect", live, "--to", previous, "--despite-stop"}
		}
		code, out = w.step(tool, args...)
		history += fmt.Sprintf("%s %v: %d %s\n", tool, args, code, out)
		if strings.Contains(out, "belongs to "+pageTool) { // the deploy before is one of the other program
			w.netlify.bad[live] = false // a person accepts it and publishes a corrected overlay next
			code, out = w.step(overlayTool, "resolve", "--live", live)
			history += fmt.Sprintf("resolve: %d %s\n", code, out)
		}
	}
	w.t.Errorf("%s: no way back to a good site; live %s, wrong %v\n%s\njournal: %v", w.name, w.netlify.live, w.wrong(), history, w.journalLines())
}

// A scenario prepares a world and names the run that is hit.
type scenario struct {
	name, tool string
	damage     string // of the production deploy that the run makes
	complete   bool   // this deploy needs no upload: it is live also if nobody gets its ID
	prepare    func(w *stateWorld) []string
}

var scenarios = []scenario{
	{"publish", pageTool, "", false, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"publish, other list", pageTool, "list", false, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"publish, other pages", pageTool, "pages", false, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"publish without uploads, other list", pageTool, "list", true, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"publish without uploads, other pages", pageTool, "pages", true, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"publish without uploads", pageTool, "", true, func(w *stateWorld) []string { w.commit(finished()); return watchArgs }},
	{"second publish", pageTool, "", false, secondRelease},
	{"second publish, other list", pageTool, "list", false, secondRelease},
	{"rollback", pageTool, "", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.mustRun(pageTool, watchArgs...)
		return []string{"rollback"}
	}},
	{"publish", overlayTool, "", false, func(w *stateWorld) []string { w.commit(finished()); return w.publishOverlay() }},
	{"publish, other list", overlayTool, "list", false, func(w *stateWorld) []string { w.commit(finished()); return w.publishOverlay() }},
	{"publish without uploads, other list", overlayTool, "list", true, func(w *stateWorld) []string { w.commit(finished()); return w.publishOverlay() }},
	{"second publish", overlayTool, "", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.mustRun(overlayTool, w.publishOverlay()...)
		return w.publishOverlay()
	}},
	{"publish on a release of sitepub, other list", overlayTool, "list", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.mustRun(pageTool, watchArgs...)
		return w.publishOverlay()
	}},
	{"rollback", overlayTool, "", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.mustRun(overlayTool, w.publishOverlay()...)
		return []string{"rollback", "--expect", w.netlify.live, "--to", first}
	}},
}

// secondRelease publishes on a good release of the same program: that one must stay.
func secondRelease(w *stateWorld) []string {
	files := finished()
	w.commit(files)
	w.mustRun(pageTool, watchArgs...)
	const dir = "reports/2026/12/30/"
	digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
	maps.Copy(files, inventedReport(dir))
	entry(files[finishedHome], dir, digest)
	w.commit(files)
	return watchArgs
}

func (w *stateWorld) mustRun(tool string, args ...string) {
	if code, out := w.start(tool, args, false); code != 0 {
		w.t.Fatalf("%s: %v: %d %s", w.name, args, code, out)
	}
}

func newStateWorld(t *testing.T, s scenario, name string) (*stateWorld, []string) {
	w := &stateWorld{world: newWorld(t), scenario: s, name: s.tool + " " + s.name + ", " + name, wait: "1h"}
	private(filepath.Join(w.dir, "home/.openclaw/secrets.json"), `{"netlify":{"pat":"`+testToken+`"}}`)
	args := s.prepare(w)
	w.netlify.damage, w.netlify.complete = s.damage, s.complete
	return w, args
}

// A moment is one request of an undisturbed run.
type moment struct {
	request string
	writes  bool
	entries int // lines in the journal when it arrives
}

func (w *stateWorld) moments(tool string, args []string) (all []moment) {
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		data, _ := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Journal))
		all = append(all, moment{r.Method + " " + r.URL.Path, r.Method != http.MethodGet, bytes.Count(data, []byte("\n"))})
		return false
	}
	w.start(tool, args, false)
	w.netlify.hook = nil
	return all
}

func (w *stateWorld) hit(s scenario, args []string, at int, f fault) {
	w.t.Helper()
	count := 0
	var later func()
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
		if count++; count != at+1 {
			return false
		}
		if f.late {
			body := must(io.ReadAll(r.Body))
			again := r.Clone(r.Context())
			later = func() {
				again.Body = io.NopCloser(bytes.NewReader(body))
				w.netlify.Lock()
				defer w.netlify.Unlock()
				w.netlify.answer(httptest.NewRecorder(), again)
			}
		}
		if f.effect {
			done()
		}
		if f.kill {
			w.child.Kill()
		}
		if f.status != 0 {
			rw.WriteHeader(f.status)
			return true
		}
		panic(http.ErrAbortHandler)
	}
	w.start(s.tool, args, f.kill)
	w.netlify.hook = nil
	if count <= at {
		w.t.Fatalf("%s: the run ended before the request", w.name)
	}
	stopped := w.stopFile() != ""
	if code, out := w.step(pageTool, "check"); code == 0 && w.wrong() {
		w.t.Errorf("%s: check: %s", w.name, out)
	}
	if stopped {
		w.lift()
	}
	if w.pending() { // too early for everything
		live := w.netlify.live
		for _, args := range [][]string{watchArgs, {"rollback"}, {"resolve", "--live", live}} {
			w.step(pageTool, args...)
		}
		w.step(overlayTool, append(w.publishOverlay(), "--despite-stop")...)
		target := first // a deploy that could really come back, if there is one
		if live == first {
			target = strings.Repeat("0", 23) + "1"
		}
		w.step(overlayTool, "rollback", "--expect", live, "--to", target, "--despite-stop")
		w.step(overlayTool, "resolve", "--live", live)
		if !w.pending() {
			w.t.Errorf("%s: closed before the waiting time was over: %v", w.name, w.journalLines())
		}
	}
	w.step(pageTool, "watch", "--scope", "mip") // a dry run
	if later != nil {
		later()
	}
	w.netlify.damage = map[bool]string{true: "pages"}[s.damage == "pages"]
	w.netlify.complete = false
	if s.damage == "pages" { // new deploys are good from now on; the damaged one stays wrong
		damaged := w.netlify.bad
		w.netlify.damage = ""
		w.netlify.public = func(_ string, data []byte) []byte {
			if damaged[w.netlify.live] {
				return append(slices.Clone(data), '!')
			}
			return data
		}
	}
	w.wait = "0s"
	w.recover()
}

// With -short, only the first and the last of several uploads in a row are hit.
func TestStates(t *testing.T) {
	for _, s := range scenarios {
		t.Run(strings.ReplaceAll(s.tool+" "+s.name, "/", "-"), func(t *testing.T) {
			w, args := newStateWorld(t, s, "undisturbed")
			all := w.moments(s.tool, args)
			writes, cases := 0, 0
			upload := func(at int) bool {
				return at >= 0 && at < len(all) && strings.HasPrefix(all[at].request, http.MethodPut)
			}
			for at, m := range all {
				var hits []fault
				if m.writes {
					writes++
					if hits = faults; testing.Short() && upload(at-1) && upload(at) && upload(at+1) {
						hits = nil
					}
				} else if at+1 < len(all) && all[at+1].entries != m.entries || at > 0 && all[at-1].entries != m.entries || at == len(all)-1 {
					hits = faults[5:] // the process ends before or after a journal entry
				}
				for _, f := range hits {
					cases++
					t.Run(fmt.Sprintf("%d %s", at, f.name), func(t *testing.T) {
						t.Parallel()
						w, args := newStateWorld(t, s, fmt.Sprintf("%d %s: %s", at, m.request, f.name))
						w.hit(s, args, at, f)
					})
				}
			}
			t.Logf("%d requests, %d of them write, %d cases", len(all), writes, cases)
		})
	}
}
