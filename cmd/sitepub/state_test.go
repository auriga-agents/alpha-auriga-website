package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"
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
	other  bool // a deploy that neither program made gets live just before the request; the run goes on
}

var faults = []fault{
	{name: "answer lost, effect", effect: true}, {name: "answer lost, no effect"}, {name: "answer lost, effect later", late: true},
	{name: "error answer", status: http.StatusBadGateway},
	{name: "process ends, effect", effect: true, kill: true}, {name: "process ends, no effect", kill: true},
}

var (
	ends       = fault{name: "process ends", kill: true}
	foreign    = fault{name: "another deploy appears", other: true}
	foreignEnd = fault{name: "another deploy appears, process ends", other: true, kill: true}
)

type stateWorld struct {
	*world
	scenario
	name    string
	wait    string   // unclearWait
	env     []string // of a process of sitepub
	child   *os.Process
	overlay int
	before  map[string]string // for each deploy that neither program made: what was live before it
	other   string            // the last of them
	limit   int               // so many bytes fit into a file, as if the disk were full then
}

// journalLines reads the journal without the code under test, and without the first line, with the state of the first deploy.
// shrunk makes the limits of the files smaller in some tests: a full journal of the real size takes long.
const shrunk = 64

// fillTo adds drafts to the journal until it has this size.
func (w *world) fillTo(size int) {
	w.set("limits", "file", settings.Limits.File/shrunk)
	w.set("limits", "journal", settings.Limits.Journal/shrunk)
	data, _ := os.ReadFile(w.state(settings.State.Journal))
	line := record{Time: time.Now().UTC(), Tool: pageTool, Action: actionDraft, State: created, Previous: first}
	line.Note = strings.Repeat("x", 1000)
	long := append(must(line.line()), '\n')
	for len(data)+2*len(long) < size {
		data = append(data, long...)
	}
	line.Note = ""
	line.Note = strings.Repeat("x", size-len(data)-len(must(line.line()))-1-len(`,"note":""`))
	w.own(settings.State.Journal, append(append(data, must(line.line())...), '\n'))
}

func (w *stateWorld) journalLines() (lines []map[string]any) {
	data, _ := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Journal))
	for i, line := range bytes.Split(bytes.TrimSpace(data), []byte("\n")) {
		if i == 0 && bytes.Contains(line, []byte(first)) && bytes.Contains(line, []byte(`"state":"live"`)) {
			continue
		}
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

// doubtElsewhere says that sitepub has an entry in doubt, and another deploy than the one of this entry is live.
func (w *stateWorld) doubtElsewhere() bool {
	doubt := map[any]bool{}
	for _, line := range w.journalLines() {
		if line["tool"] != pageTool {
			continue
		}
		switch line["state"] {
		case "unclear":
			doubt[line["deploy"]] = true
		case "rolled-back":
			delete(doubt, line["deploy"])
		case "accepted":
			clear(doubt)
		}
	}
	delete(doubt, w.netlify.live)
	return len(doubt) > 0
}

func (w *stateWorld) wrong() bool { return w.netlify.bad[w.netlify.live] }

// appear makes a deploy live that neither program made, with another page than before. It
// counts as wrong if an entry is open or in doubt: otherwise no program can know that somebody still has to look.

func (w *stateWorld) appear() {
	d := *w.netlify.deploys[w.netlify.live]
	other := []byte("Another program")
	d.Files = maps.Clone(d.Files)
	d.Files["/search.json"], w.netlify.bytes[fileDigest(other)] = fileDigest(other), other
	if w.before == nil {
		w.before = map[string]string{}
	}
	w.other = fmt.Sprintf("%s%02d", strings.Repeat("e", 22), len(w.before)) // a new deploy always has a new ID
	w.before[w.other] = w.netlify.live
	w.netlify.deploys[w.other], w.netlify.live = &d, w.other
	lines := w.journalLines()
	w.netlify.bad[w.other] = len(lines) > 0 && slices.Contains([]any{"started", "created", "unclear"}, lines[len(lines)-1]["state"])
}

// start runs one of the programs. With kill it is a process of its own.
func (w *stateWorld) start(tool string, args []string, child bool) (int, string) {
	defer func() { // the last request can still run on the server after the program has ended
		w.netlify.Lock()
		defer w.netlify.Unlock()
	}()
	var cmd *exec.Cmd
	var out bytes.Buffer
	host := w.file("host.json")
	w.set("times", "unclearWait", w.wait)
	if tool == settings.State.PageTool {
		if !child {
			return w.run(args...)
		}
		w.write()
		watched := w.watched(args)
		defer func() { watched(cmd.ProcessState.ExitCode(), out.String()) }()
		cmd = exec.Command(filepath.Join(w.dir, "bin/sitepub"), append([]string{args[0], "--config", w.file("publisher.json"), "--host", host}, args[1:]...)...)
		cmd.Env = append(os.Environ(), w.env...)
	} else {
		w.write()
		root := must(filepath.Abs("../.."))
		cmd = exec.Command("python3", append(append([]string{filepath.Join(root, "cmd/sitepub/testdata/overlay_tool.py"), root, w.file("publisher.json")}, args...), "--host", host)...)
		cmd.Env = append([]string{"PATH=" + os.Getenv("PATH"), "HOME=" + filepath.Join(w.dir, "home")}, w.env...)
	}
	if w.limit > 0 && tool == pageTool {
		cmd.Env = append(cmd.Env, "SITEPUB_LIMIT="+strconv.Itoa(w.limit))
	} else if w.limit > 0 {
		small := exec.Command("python3", append([]string{"-c", "import os, resource, sys; resource.setrlimit(resource.RLIMIT_FSIZE, (int(sys.argv[1]),) * 2); os.execvp(sys.argv[2], sys.argv[2:])", strconv.Itoa(w.limit)}, cmd.Args...)...)
		small.Env, cmd = cmd.Env, small
	}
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
func (w *stateWorld) step(tool string, args ...string) (code int, out string) {
	w.t.Helper()
	w.checked(tool, args, func() (func(), int, string) {
		code, out = w.start(tool, args, false)
		return nil, code, out
	})
	return code, out
}

func (w *stateWorld) checked(tool string, args []string, run func() (later func(), code int, out string)) func() {
	w.t.Helper()
	wrong, pending, before := w.wrong(), w.pending() && w.wait != "0s", w.writes()
	elsewhere := tool == pageTool && args[0] == "rollback" && w.doubtElsewhere()
	later, code, out := run()
	sent := w.writes()[len(before):]
	complain := func(what string) {
		w.t.Errorf("%s: %s %v: %s\n%s\nsent: %v\njournal: %v", w.name, tool, args, what, out, sent, w.journalLines())
	}
	if pending && len(sent) > 0 {
		complain("another request before the last one is clear")
	}
	if elsewhere && slices.ContainsFunc(sent, func(r string) bool { return strings.HasSuffix(r, "/restore") }) {
		complain("took back a release while another one is in doubt")
	}
	if slices.Contains(args, unplanned) && strings.Contains(out, "Plan changed or not confirmed") {
		complain("only the fingerprint stopped a release that has no plan")
	}
	if wrong && slices.ContainsFunc(sent, func(r string) bool { return strings.HasSuffix(r, "/deploys") }) {
		complain("built on a wrong site")
	}
	if code == 0 && w.wrong() && args[0] != "rollback" && !strings.Contains(out, "Stopped: ") {
		complain("called a wrong site good")
	}
	return later
}

const (
	pageTool    = "sitepub"
	overlayTool = "tools/deploy.py"
)

// unplanned stands for the fingerprint of a plan that was refused.
var unplanned = strings.Repeat("0", 64)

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
	if code != 0 { // for example in doubt, or without a kept state: then publish has to refuse for the same reason
		return []string{"publish", "--overlay", dir, "--confirm-plan", unplanned}
	}
	return []string{"publish", "--overlay", dir, "--confirm-plan", regexp.MustCompile(`"planSha256": "([0-9a-f]{64})"`).FindStringSubmatch(out)[1]}
}

// goBack puts the deploy before the last release live, in the interface of the hosting service.
func (w *stateWorld) goBack() {
	for _, line := range slices.Backward(w.journalLines()) {
		if line["action"] == "publish" && line["previous"] != nil && (line["deploy"] == w.netlify.live || line["deploy"] == nil) {
			w.netlify.live = line["previous"].(string)
			return
		}
	}
}

var watchArgs = []string{"watch", "--scope", "mip", "--publish"}

// personPublishes does what the alarm of watch says after a decision of a person: publish --scope with the branch as it is.
func (w *stateWorld) personPublishes(out string, say func(tool string, args ...string) (int, string)) bool {
	if !strings.Contains(out, "only publish --scope mip by a person ends this") {
		return false
	}
	if w.stopFile() != "" {
		w.lift()
	}
	selected := []string{"--commit", w.git("rev-parse", "HEAD"), "--scope", "mip"}
	_, out = say(pageTool, append([]string{"plan"}, selected...)...)
	if print := printRule.FindStringSubmatch(out); print != nil {
		say(pageTool, append([]string{"publish", "--confirm", print[1]}, selected...)...)
	}
	return true
}

// recover acts like a person: it reads the message, looks at the site and uses the documented command.
func (w *stateWorld) recover() {
	w.t.Helper()
	history := ""
	for range 12 {
		if w.stopFile() != "" {
			w.lift()
		}
		code, out := w.step(pageTool, watchArgs...)
		history += fmt.Sprintf("watch: %d %s\n", code, out)
		if w.stopFile() != "" {
			w.lift()
		}
		live := w.netlify.live
		if code == 0 && !w.wrong() {
			w.sound(w.name)
			if code, out := w.step(overlayTool, w.publishOverlay()...); code != 0 || w.wrong() {
				w.t.Errorf("%s: the other program is blocked: %s\n%s", w.name, out, history)
			}
			return
		}
		if before := w.before[live]; before != "" && w.wrong() {
			// Nobody builds on it. A person takes it back in the interface of the hosting service; the entry stays.
			w.step(pageTool, "check")
			w.step(overlayTool, append(w.publishOverlay(), "--despite-stop")...)
			w.netlify.live = before
			if w.doubtElsewhere() { // the good release from before is live again, and it must stay
				w.step(pageTool, "rollback")
			}
			continue
		}
		if w.wrong() && maker(must((&app{config: must(loadWorld(w.world))}).journal()), live) == "" {
			w.goBack() // the ID was lost, and nobody knows who made it: no program takes it back
			continue
		}
		if !w.wrong() && w.personPublishes(out, func(tool string, args ...string) (int, string) { return w.step(tool, args...) }) {
			continue
		}
		theirs := strings.Contains(out, "of "+overlayTool)
		tool, args := pageTool, []string{"rollback"}
		switch {
		case !w.wrong() && strings.Contains(out, "adopt --live "+live) && (w.before[live] != "" || w.scenario.name == "adopt"):
			args = []string{"adopt", "--live", live} // neither program made it. For an own release this would be a mistake
		case !w.wrong() && (theirs || strings.Contains(out, "doubt")):
			args = []string{"resolve", "--live", live}
			if theirs {
				tool = overlayTool
			}
		case !w.wrong():
			continue // the next pass reads it again
		case maker(must((&app{config: must(loadWorld(w.world))}).journal()), live) != pageTool:
			previous := ""
			for _, line := range w.journalLines() {
				if line["action"] == "publish" && line["tool"] == overlayTool && (line["deploy"] == live || line["deploy"] == nil) {
					previous, _ = line["previous"].(string)
				}
			}
			tool, args = overlayTool, []string{"rollback", "--expect", live, "--to", previous, "--despite-stop"}
		}
		code, out = w.step(tool, args...)
		history += fmt.Sprintf("%s %v: %d %s\n", tool, args, code, out)
		if named := "If the site is good as it is: " + tool + " resolve --live " + live + " --as-served"; code != 0 && args[0] == "resolve" && w.before[live] != "" && strings.Contains(out, named) {
			// Neither program made it, so nothing says what it should serve. For an own release the short form has to do.
			code, out = w.step(tool, append(args, "--as-served")...)
			history += fmt.Sprintf("%s %v, as served: %d %s\n", tool, args, code, out)
		}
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
	{"rollback of a wrong release", pageTool, "list", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.netlify.damage = "list"
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool { // the way back does not even start
			if strings.HasSuffix(r.URL.Path, "/deploys/"+first) && w.netlify.live != first {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			return false
		}
		w.start(pageTool, watchArgs, false)
		w.netlify.hook = nil
		w.lift()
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
	{"rollback of a wrong release", overlayTool, "list", false, func(w *stateWorld) []string {
		w.commit(finished())
		w.netlify.damage = "list"
		w.start(overlayTool, w.publishOverlay(), false)
		return []string{"rollback", "--expect", w.netlify.live, "--to", first, "--despite-stop"}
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
	w.set("times", "readBackWait", "0s") // one try, so that the number of requests does not depend on the clock
	args := s.prepare(w)
	w.netlify.damage, w.netlify.complete = s.damage, s.complete
	return w, args
}

// A moment is one request of an undisturbed run.
type moment struct {
	request string
	writes  bool
	entries int  // lines in the journal when it arrives
	open    bool // an entry has no result yet
	earlier int  // so often the same request came before in this run
}

func (w *stateWorld) moments(tool string, args []string) (all []moment) {
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		data, _ := os.ReadFile(filepath.Join(w.dir, "state", settings.State.Journal))
		lines, open := w.journalLines(), false
		if len(lines) > 0 {
			last := lines[len(lines)-1]["state"]
			open = last == "started" || last == "created"
		}
		one := moment{request: requestOf(r), writes: r.Method != http.MethodGet, entries: bytes.Count(data, []byte("\n")), open: open}
		for _, m := range all {
			if m.request == one.request {
				one.earlier++
			}
		}
		all = append(all, one)
		return false
	}
	w.start(tool, args, false)
	w.netlify.hook = nil
	return all
}

// requestOf says what a request is: its number would depend on everything that came before it.
func requestOf(r *http.Request) string { return r.Method + " " + r.URL.Path }

// strike starts a command and lets a fault hit one of its requests, or none if it has fewer. counts says which requests
// count. later is the effect that is still to come.
func (w *stateWorld) strike(tool string, args []string, at int, f fault, counts func(*http.Request) bool) (hit bool, later func(), code int, out string) {
	count := 0
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
		if !counts(r) {
			return false
		}
		if count++; count != at+1 {
			return false
		}
		hit = true
		if f.other {
			w.appear()
			if !f.kill {
				return false
			}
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
	code, out = w.start(tool, args, f.kill)
	w.netlify.hook = nil
	if lines := w.journalLines(); f.other && len(lines) > 0 && lines[len(lines)-1]["state"] == "failed" {
		w.netlify.bad[w.other] = false // the run saw that production moved, before it sent anything
	}
	return hit, later, code, out
}

// calm ends the damage of the hosting service, and time has passed.
func (w *stateWorld) calm() {
	w.heal()
	w.wait = "0s"
}

// heal ends the damage: new deploys are good, the damaged ones stay wrong.
func (w *stateWorld) heal() {
	if w.netlify.damage == "pages" {
		bad := w.netlify.bad
		w.netlify.public = func(_ string, data []byte) []byte {
			if bad[w.netlify.live] {
				return append(slices.Clone(data), '!')
			}
			return data
		}
	}
	w.netlify.damage, w.netlify.complete = "", false
}

// hit lets a fault hit the request at this place of the undisturbed run, for example the first upload of a function in
// production. Until then the run has to be the same.
func (w *stateWorld) hit(s scenario, args []string, all []moment, at int, f fault) {
	w.t.Helper()
	var began, want []string
	for _, m := range all[:at+1] {
		want = append(want, m.request)
	}
	reached := false
	hit, later, code, out := w.strike(s.tool, args, all[at].earlier, f, func(r *http.Request) bool {
		request := requestOf(r)
		if !reached {
			began = append(began, request)
		}
		reached = reached || request == all[at].request && slices.Equal(began, want)
		return request == all[at].request
	})
	if !hit || !slices.Equal(began, want) {
		w.t.Fatalf("%s: the run began in another way, hit %v, exit code %d\nrequests: %q\ninstead of: %q\n%s\njournal: %v", w.name, hit, code, began, want, out, w.journalLines())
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
	w.calm()
	w.recover()
}

// With -short, only every sixth case runs.
func TestStates(t *testing.T) {
	for _, s := range scenarios {
		t.Run(strings.ReplaceAll(s.tool+" "+s.name, "/", "-"), func(t *testing.T) {
			w, args := newStateWorld(t, s, "undisturbed")
			all := w.moments(s.tool, args)
			writes, cases := 0, 0
			for at, m := range all {
				var hits []fault
				if m.writes {
					writes++
					hits = faults
				} else if at+1 < len(all) && all[at+1].entries != m.entries || at > 0 && all[at-1].entries != m.entries || at == len(all)-1 {
					hits = []fault{ends} // before or after a journal entry
				}
				if m.open {
					hits = append(slices.Clone(hits), foreign, foreignEnd)
				}
				for _, f := range hits {
					if cases++; testing.Short() && cases%6 != 0 {
						continue
					}
					t.Run(fmt.Sprintf("%d %s", at, f.name), func(t *testing.T) {
						t.Parallel()
						w, args := newStateWorld(t, s, fmt.Sprintf("%d %s: %s", at, m.request, f.name))
						w.hit(s, args, all, at, f)
					})
				}
			}
			t.Logf("%d requests, %d of them write, %d cases", len(all), writes, cases)
		})
	}
}

// Several faults in a row, while a person or a schedule leads back from the first one. The sequences are random, but
// always the same: SITEPUB_SEED and SITEPUB_SEQUENCES choose others and more of them.
func TestStatesTwoFaults(t *testing.T) {
	number := func(name string, fallback int) int {
		if value := os.Getenv(name); value != "" {
			return must(strconv.Atoi(value))
		}
		return fallback
	}
	seed, sequences := number("SITEPUB_SEED", 1), number("SITEPUB_SEQUENCES", map[bool]int{true: 20, false: 90}[testing.Short()])
	for i := range sequences {
		t.Run(strconv.Itoa(i), func(t *testing.T) {
			t.Parallel()
			random := rand.New(rand.NewPCG(uint64(seed), uint64(i)))
			s := scenarios[random.IntN(len(scenarios))]
			w, args := newStateWorld(t, s, "sequence "+strconv.Itoa(i))
			w.wait = []string{"1h", "0s"}[random.IntN(2)]
			tool, live := s.tool, ""
			for range 2 + random.IntN(2) {
				f := append(slices.Clone(faults), foreign, foreignEnd)[random.IntN(len(faults)+2)]
				at, onlyWrites := random.IntN(6), random.IntN(3) > 0
				w.name += fmt.Sprintf(" | %s %v, wait %s, %d %s", tool, args, w.wait, at, f.name)
				later := w.checked(tool, args, func() (func(), int, string) {
					_, later, code, out := w.strike(tool, args, at, f, func(r *http.Request) bool { return !onlyWrites || r.Method != http.MethodGet })
					return later, code, out
				})
				if w.stopFile() != "" {
					w.lift()
				}
				if later != nil { // it comes before the waiting time is over: that is what the time is for
					later()
				}
				if later != nil || random.IntN(2) == 0 {
					w.wait = "0s"
				}
				live = w.netlify.live
				switch random.IntN(4) {
				case 0:
					tool, args = pageTool, watchArgs
				case 1:
					tool, args = pageTool, []string{"rollback"}
				case 2:
					if tool, args = []string{pageTool, overlayTool}[random.IntN(2)], []string{"resolve", "--live", live}; w.wrong() {
						tool, args = pageTool, []string{"rollback"}
					}
				case 3:
					tool, args = overlayTool, []string{"rollback", "--expect", live, "--to", first, "--despite-stop"}
				}
			}
			w.calm()
			w.recover()
		})
	}
}

// expects runs a command and compares its exit code and a part of its message.
func (w *stateWorld) expects(code int, part, tool string, args ...string) {
	w.t.Helper()
	if got, out := w.start(tool, args, false); got != code || !strings.Contains(out, part) {
		w.t.Fatalf("%s: %s %v: code %d, want %d with %q:\n%s\njournal: %v", w.name, tool, args, got, code, part, out, w.journalLines())
	}
	if w.stopFile() != "" {
		w.lift()
	}
}

// answer lets the first request that ends with a text fail with an error, with or without its effect.
func (w *stateWorld) answer(end string, creates int, effect bool) {
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
		if r.Method == http.MethodGet || !strings.HasSuffix(r.URL.Path, end) {
			return false
		}
		if creates--; creates != 0 {
			return false
		}
		if effect {
			done()
		}
		rw.WriteHeader(http.StatusBadGateway)
		return true
	}
}

// An entry in doubt blocks both programs, whatever it names, until the program that wrote it closes it.
func TestDoubtBlocks(t *testing.T) {
	good := scenario{tool: pageTool, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}
	for name, begin := range map[string]func(w *stateWorld){
		"release": func(w *stateWorld) {
			w.answer("/submit_post", 2, false)
			w.expects(3, "no clear result of the release", pageTool, watchArgs...)
		},
		"rollback": func(w *stateWorld) {
			w.mustRun(pageTool, watchArgs...)
			w.answer("/restore", 1, false)
			w.expects(3, "rollback without a clear result", pageTool, "rollback")
		},
	} {
		w, _ := newStateWorld(t, good, name)
		begin(w)
		w.netlify.hook = nil
		w.appear()
		w.expects(3, "has no good result", pageTool, watchArgs...)
		count := len(w.writes())
		for range 2 {
			w.expects(1, "is in doubt since a "+map[string]string{"release": "publish", "rollback": "rollback"}[name]+" of sitepub", pageTool, "check")
			w.expects(3, "is in doubt", pageTool, watchArgs...)
			w.expects(1, "is in doubt", overlayTool, append(w.publishOverlay(), "--despite-stop")...)
			if w.netlify.live == w.other { // nobody knows what this deploy should be
				w.expects(1, "resolve it there", overlayTool, "resolve", "--live", w.netlify.live)
			}
			w.netlify.live = w.before[w.other] // the same when the good deploy is back
		}
		if len(w.writes()) != count {
			t.Errorf("%s: a blocked run wrote: %v", name, w.writes()[count:])
		}
		// The good deploy has a kept state, so each program can close the entry of the other one, and the journal names both.
		if name == "release" {
			w.expects(0, "Accepted", pageTool, "resolve", "--live", w.netlify.live)
		} else {
			w.expects(0, "accepted", overlayTool, "resolve", "--live", w.netlify.live)
			if last := w.lastState(); last.Tool != overlayTool || last.Also != pageTool || !strings.Contains(last.Note, "it also closes the rollback of sitepub") {
				t.Errorf("journal %+v", last)
			}
		}
		if name == "release" {
			w.byAPerson()
		} else { // the rollback had no effect, so everything of the branch is live
			w.mustRun(pageTool, watchArgs...)
		}
	}
}

// The answer with the ID is lost, and the pages are wrong: the release gets its ID before anything else, so that a
// rollback closes it.
func TestLostID(t *testing.T) {
	bad := scenario{tool: pageTool, damage: "pages", complete: true, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}
	w, _ := newStateWorld(t, bad, "good way back")
	w.answer("/deploys", 2, true)
	w.expects(3, first+" is live again", pageTool, watchArgs...)
	w.calm()
	w.wait = "1h" // nothing is left to wait for
	w.expects(0, "", overlayTool, w.publishOverlay()...)
	w.byAPerson()

	w, _ = newStateWorld(t, bad, "lost way back")
	w.answer("/deploys", 2, true)
	inner := w.netlify.hook
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
		if strings.HasSuffix(r.URL.Path, "/restore") {
			rw.WriteHeader(http.StatusBadGateway)
			return true
		}
		return inner(rw, r, done)
	}
	w.expects(3, "was not rolled back", pageTool, watchArgs...)
	w.netlify.hook = nil
	w.calm()
	w.expects(0, "Live again: "+first, pageTool, "rollback")

	// The ID cannot be written: an alarm, and no further request.
	w, _ = newStateWorld(t, bad, "no journal")
	w.answer("/deploys", 2, true)
	inner = w.netlify.hook
	journal := filepath.Join(w.dir, "state", settings.State.Journal)
	w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, done func()) bool {
		hit := inner(rw, r, done)
		if hit {
			check(os.Chmod(journal, 0o400))
		}
		return hit
	}
	w.expects(3, "could not be written into the journal", pageTool, watchArgs...)
	check(os.Chmod(journal, 0o600))
	if sent := w.writes(); !strings.HasSuffix(sent[len(sent)-1], "/deploys") {
		t.Errorf("a request after the lost entry: %v", sent)
	}
}

// tools/deploy.py closes its own open rollback by the table, and then takes the wrong release back.
func TestOverlayRollbackAgain(t *testing.T) {
	bad := scenario{tool: overlayTool, damage: "list", prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}
	for _, effect := range []bool{false, true} {
		w, _ := newStateWorld(t, bad, fmt.Sprintf("effect %v", effect))
		w.expects(1, "Refused", overlayTool, w.publishOverlay()...)
		back := []string{"rollback", "--expect", w.netlify.live, "--to", first, "--despite-stop"}
		w.answer("/restore", 1, effect)
		w.expects(1, "Refused", overlayTool, back...)
		w.netlify.hook = nil
		count := len(w.writes())
		if effect {
			if code, out := w.step(overlayTool, back...); code != 0 || !strings.Contains(out, "the earlier rollback worked") || !strings.Contains(out, fromNowOn) {
				t.Errorf("%d %s", code, out)
			}
		} else {
			w.expects(1, "can still have an effect", overlayTool, back...)
		}
		if len(w.writes()) != count {
			t.Errorf("%s: sent again: %v", w.name, w.writes()[count:])
		}
		w.calm()
		if !effect {
			w.expects(0, "rolled back", overlayTool, back...)
		}
		if w.netlify.live != first || slices.ContainsFunc(w.journalLines(), func(line map[string]any) bool { return line["state"] == "accepted" }) {
			t.Errorf("%s: live %s, journal %v", w.name, w.netlify.live, w.journalLines())
		}
		w.byAPerson()
	}
}

// The answer to a rollback is lost, and it works a moment later: the next run says so, closes it and sends nothing.
func TestRollbackWorkedLater(t *testing.T) {
	w, _ := newStateWorld(t, scenario{tool: pageTool, prepare: func(w *stateWorld) []string { w.commit(finished()); return watchArgs }}, "later effect")
	w.mustRun(pageTool, watchArgs...)
	w.answer("/restore", 1, false)
	w.expects(3, "rollback without a clear result", pageTool, "rollback")
	w.netlify.hook = nil
	w.netlify.live = first
	count := len(w.writes())
	if out := w.expect(0, "The earlier rollback worked", "rollback"); !strings.Contains(out, fromNowOn) {
		t.Errorf("nobody says what follows: %s", out)
	}
	lines := w.journalLines()
	if last := lines[len(lines)-1]; last["state"] != "rolled-back" || len(w.writes()) != count {
		t.Errorf("closed as %v, sent %v", last["state"], w.writes()[count:])
	}
}

// A release gets live, and the program ends before it knows the ID. If the deploy is exactly the planned one, the next
// rollback knows that it is its own. If something in it is other, nobody knows who made it: no program takes it back. A
// person puts the good deploy live at Netlify, and the way out works.
func TestLostIDAfterAnEnd(t *testing.T) {
	for _, one := range []struct {
		tool    string
		request int
		damage  string
	}{{pageTool, 1, "list"}, {pageTool, 1, "pages"}, {overlayTool, 0, "list"}, {overlayTool, 0, ""}} { // sitepub makes its draft first
		tool, request := one.tool, one.request
		w, _ := newStateWorld(t, scenario{tool: tool, damage: one.damage, complete: true, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}, "rollback after the end")
		args := watchArgs
		if tool == overlayTool {
			args = w.publishOverlay()
		}
		hit, _, _, _ := w.strike(tool, args, request, fault{effect: true, kill: true}, func(r *http.Request) bool {
			return r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/deploys")
		})
		made := w.netlify.live
		if last := w.journalLines()[len(w.journalLines())-1]; !hit || made == first || last["state"] != "started" || last["deploy"] != nil {
			t.Fatalf("%s: not the case of this test: live %s, last line %v", w.name, made, last)
		}
		back := []string{"rollback"}
		if tool == overlayTool {
			back = append(back, "--expect", made, "--to", first)
		}
		w.start(tool, back, false)
		lines := w.journalLines()
		if one.damage == "list" {
			if w.netlify.live != made || slices.ContainsFunc(lines, func(line map[string]any) bool { return line["deploy"] == made }) {
				t.Errorf("%s: live %s, journal %v", w.name, w.netlify.live, lines)
			}
			w.netlify.live = first
			w.calm()
			if w.stopFile() != "" {
				w.lift()
			}
			w.expects(0, "ccepted", tool, "resolve", "--live", first)
			w.byAPerson()
			continue
		}
		own := slices.ContainsFunc(lines, func(line map[string]any) bool { return line["state"] == "created" && line["deploy"] == made })
		if !own || w.netlify.live != first || lines[len(lines)-1]["state"] != "rolled-back" {
			t.Errorf("%s: live %s, journal %v", w.name, w.netlify.live, lines)
		}
	}
}

// The ID of the new deploy cannot be written into the journal: no further request that writes, and the entry stays
// open without the ID. The next run finds the deploy.
func TestCreatedNotWritten(t *testing.T) {
	for _, tool := range []string{pageTool, overlayTool} {
		for _, complete := range []bool{false, true} {
			w, _ := newStateWorld(t, scenario{tool: tool, damage: "list", complete: complete, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}, fmt.Sprintf("complete %v", complete))
			args, creates := watchArgs, map[string]int{pageTool: 2, overlayTool: 1}[tool]
			if tool == overlayTool {
				args = w.publishOverlay()
			}
			journal, requests := filepath.Join(w.dir, "state", settings.State.Journal), []string{}
			w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
				if creates == 0 {
					requests = append(requests, r.Method+" "+r.URL.Path)
				} else if isCreate(r) {
					if creates--; creates == 0 {
						check(os.Chmod(journal, 0o400))
					}
				}
				return false
			}
			code, out := w.start(tool, args, false)
			w.netlify.hook = nil
			check(os.Chmod(journal, 0o600))
			lines := w.journalLines()
			if last := lines[len(lines)-1]; code == 0 || w.stopFile() == "" || last["state"] != "started" || last["deploy"] != nil {
				t.Errorf("%s: code %d, stop %q, last line %v\n%s", w.name, code, w.stopFile(), last, out)
			}
			// tools/deploy.py reads once more what is live, for its message.
			if tool == overlayTool && len(requests) == 1 && requests[0] == "GET /api/v1/sites/"+siteID {
				requests = nil
			}
			if len(requests) > 0 {
				t.Errorf("%s: requests after the lost line: %v", w.name, requests)
			}
			if tool == pageTool && !strings.Contains(out, "was created and could not be written into the journal") {
				t.Errorf("%s: %s", w.name, out)
			}
			w.lift()
			if made := w.netlify.live; complete { // it is live and other than planned, so no program calls it its own
				if code, out := w.start(tool, map[string][]string{pageTool: {"rollback"}, overlayTool: {"rollback", "--expect", made, "--to", first}}[tool], false); code == 0 || w.netlify.live != made || made == first {
					t.Errorf("%s: %s is live after the rollback of %s: %s", w.name, w.netlify.live, made, out)
				}
				w.netlify.live = first // at Netlify
				w.calm()
				once(w.state(settings.State.Stop))
				w.expects(0, "ccepted", tool, "resolve", "--live", first)
			}
		}
	}
}

// A release is in doubt, and the good one before it is live again. The hint does not lead to a rollback, and a rollback
// does not take back the good one. A person can still do it, in two steps.
func TestDoubtAndOlderRelease(t *testing.T) {
	w, args := newStateWorld(t, scenario{tool: pageTool, prepare: secondRelease}, "older release")
	good := w.netlify.live
	w.answer("/submit_post", 2, false)
	w.expects(3, "no clear result of the release", pageTool, args...)
	w.netlify.hook = nil
	w.appear()
	w.expects(3, "has no good result", pageTool, args...)
	other := w.netlify.live
	both := func(hint string) {
		t.Helper()
		for tool, args := range map[string][]string{pageTool: {"check"}, overlayTool: append(w.publishOverlay(), "--despite-stop")} {
			w.expects(1, w.netlify.live+" is live; look at the site, then use "+hint+" of sitepub", tool, args...)
		}
	}
	for _, live := range []string{other, good} {
		w.netlify.live = live
		both("resolve")
		count, lines := len(w.writes()), len(w.journalLines())
		w.expects(1, "nothing was taken back; look at the site, then use sitepub resolve --live "+live, pageTool, "rollback")
		if w.netlify.live != live || len(w.writes()) != count || len(w.journalLines()) != lines {
			t.Errorf("rollback with %s live: now %s, sent %v", live, w.netlify.live, w.writes()[count:])
		}
	}
	w.expects(0, "Accepted: "+good, pageTool, "resolve", "--live", good)
	w.expects(0, "are correct", pageTool, "check")
	w.expects(0, "Live again: "+first, pageTool, "rollback")

	// The release in doubt is live itself: the hint names rollback, and it takes this one back.
	w, args = newStateWorld(t, scenario{tool: pageTool, prepare: secondRelease}, "own release")
	good = w.netlify.live
	w.expects(0, "Live: ", pageTool, args...)
	_, set := w.journalRecord()
	set(func(r *record) { r.State = unclear })
	both("rollback or resolve")
	w.expects(0, "Live again: "+good, pageTool, "rollback")
	w.expects(0, "are correct", pageTool, "check")

	// The same hints for an entry of tools/deploy.py. Its rollback names the deploy that is live, so it cannot take back
	// another one.
	w, _ = newStateWorld(t, scenario{tool: overlayTool, damage: "list", prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}, "other program")
	w.expects(1, "Refused", overlayTool, w.publishOverlay()...)
	bad := w.netlify.live
	back := []string{"rollback", "--expect", bad, "--to", first, "--despite-stop"}
	w.answer("/restore", 1, false)
	w.expects(1, "Refused", overlayTool, back...)
	w.netlify.hook = nil
	w.appear()
	w.expects(1, "has no good result", overlayTool, back...)
	w.expects(1, "nobody can compare it", overlayTool, "resolve", "--live", w.netlify.live) // the journal names it only as the one before
	w.expects(0, "accepted", overlayTool, "resolve", "--live", w.netlify.live, "--as-served")
	w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionRollback, State: unclear, Deploy: bad, Previous: first})
	for live, hint := range map[string]string{w.netlify.live: "resolve", bad: "rollback or resolve"} {
		w.netlify.live = live
		w.expects(1, live+" is live; look at the site, then use "+hint+" of tools/deploy.py", pageTool, "check")
		w.expects(1, live+" is live; look at the site, then use "+hint+" of tools/deploy.py", overlayTool, append(w.publishOverlay(), "--despite-stop")...)
	}
	w.netlify.live = first
	count := len(w.writes())
	w.expects(1, "Another deploy is live", overlayTool, back...)
	if len(w.writes()) != count {
		t.Errorf("sent: %v", w.writes()[count:])
	}
}

// The other program has an open entry: the message names what it is, and does not lead a person to accept a wrong site.
func TestHintForAnOpenEntry(t *testing.T) {
	const byDesign = "look at the site; start the same rollback again, or use its resolve only if the site is good"
	prepare := func(w *stateWorld) []string { w.commit(finished()); return nil }
	w, _ := newStateWorld(t, scenario{tool: overlayTool, damage: "list", prepare: prepare}, "open entry")
	w.expects(1, "Refused", overlayTool, w.publishOverlay()...)
	w.expects(1, "the last publish of tools/deploy.py has no result yet; look at the site, then use its rollback or resolve", pageTool, "check")
	w.answer("/restore", 1, false)
	w.expects(1, "Refused", overlayTool, "rollback", "--expect", w.netlify.live, "--to", first)
	w.netlify.hook = nil
	for _, args := range [][]string{{"check"}, {"rollback"}, watchArgs} {
		w.expects(1, "the last rollback of tools/deploy.py has no result yet; "+byDesign, pageTool, args...)
	}
	w.expects(1, "The last rollback of this tool has no result yet; look at the site; start the same rollback again, or run resolve only if the site is good", overlayTool, append(w.publishOverlay(), "--despite-stop")...)

	w, _ = newStateWorld(t, scenario{tool: pageTool, prepare: prepare}, "open entry")
	w.answer("/submit_post", 2, false)
	w.expects(3, "no clear result of the release", pageTool, watchArgs...)
	w.netlify.hook = nil
	w.expects(1, "The last publish of sitepub has no result yet; let a run of it that may publish read the result, or look at the site, then use its rollback or resolve", overlayTool, w.publishOverlay()...)
	w, _ = newStateWorld(t, scenario{tool: pageTool, prepare: prepare}, "open rollback")
	w.mustRun(pageTool, watchArgs...)
	w.answer("/restore", 1, false)
	w.expects(3, "rollback without a clear result", pageTool, "rollback")
	w.netlify.hook = nil
	w.expects(1, "The last rollback of sitepub has no result yet; let a run of it that may publish read the result, or "+byDesign, overlayTool, w.publishOverlay()...)
}
