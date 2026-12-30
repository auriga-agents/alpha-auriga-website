package main

import (
	"bytes"
	"fmt"
	"maps"
	"net/http"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"
)

// After a person has decided what is live, the next release of each scope is one of a person. Besides these cases, every pass of
// watch in all tests is held against this rule, see watched.

// The text of the alarm.
const afterDecision = "a person has decided what is live, or the journal has lost it, and no release of scope %s has followed, so nothing is published by itself"

// reports pushes finished reports for these days, and the first one. It returns the commit.
func (w *rulesWorld) reports(days ...string) string {
	files := finished()
	digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
	for _, day := range days {
		dir := "reports/" + day + "/"
		maps.Copy(files, inventedReport(dir))
		entry(files[finishedHome], dir, digest)
	}
	return w.commit(files)
}

// held says that watch raises one alarm with the way out in it, and sends nothing.
func (w *rulesWorld) held(scope string) {
	w.t.Helper()
	live, sent := w.netlify.live, len(w.writes())
	w.expect(3, fmt.Sprintf(afterDecision, scope), "watch", "--scope", scope, "--publish")
	if stop := w.stopFile(); !strings.Contains(stop, "only publish --scope "+scope+" by a person ends this") {
		w.t.Errorf("the way out is not named: %s", stop)
	}
	if w.lift(); w.netlify.live != live || len(w.writes()) != sent {
		w.t.Fatalf("watch has sent %v", w.writes()[sent:])
	}
}

// A person publishes a report, watch a newer one, and the person takes the newer one back. It stays away, whatever comes onto the
// branch, until the person publishes the scope. Then watch goes on by itself.
func TestTakenBackStaysAway(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, way := range []string{"service", "service, and watch has seen it", "rollback"} {
			for _, newer := range []bool{false, true} {
				t.Run(fmt.Sprint(way, ", newer ", newer), func(t *testing.T) {
					w := newRulesWorld(t)
					o := w.asOverlay(way)
					w.release("--commit", w.reports(), "--scope", "mip")
					before := w.netlify.live
					w.reports("2026/12/30")
					w.expect(0, "Live: ", watchArgs...)
					switch {
					case way != "rollback":
						w.netlify.live = before
						if way != "service" {
							w.expect(3, "is not live any more", watchArgs...)
							w.lift()
						}
						o.expects(0, fromNowOn, tool, "resolve", "--live", before, "--as-served")
					case tool == pageTool:
						o.expects(0, fromNowOn, tool, "rollback")
						once(w.state(settings.State.Stop))
					default: // tools/deploy.py takes back only its own release, and that is a decision, too
						before = w.netlify.live
						o.mustRun(tool, o.publishOverlay()...)
						o.expects(0, fromNowOn, tool, "rollback", "--expect", w.netlify.live, "--to", before)
						w.expect(0, "Nothing new", watchArgs...)
					}
					if w.netlify.live != before {
						t.Fatalf("live: %s", w.netlify.live)
					}
					days := []string{"2026/12/30"}
					if newer {
						days = append(days, "2026/12/31")
						w.reports(days...)
					}
					if newer || way != "rollback" || tool == pageTool {
						w.held("mip")
						w.held("mip") // lifting the stop file is no release
						w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
						w.expect(0, "Nothing new", watchArgs...)
						w.reports(append(days, "2027/01/01")...)
						w.expect(0, "Live: ", watchArgs...)
					}
					w.sound(way)
				})
			}
		}
	})
}

// Enki's case: the release of watch comes back without the files of the release before, and a person accepts that. The files that it
// did not bring itself are gone on purpose, too. This goes through the schedule.
func TestInheritedFilesStayAway(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("inherited")
		w.release("--commit", w.reports(), "--scope", "mip")
		inherited := maps.Clone(w.lastState().Files)
		w.reports("2026/12/30")
		w.expect(0, "Live: ", watchArgs...)
		own := w.netlify.live
		for file := range w.lastState().Files {
			delete(inherited, file)
		}
		if len(inherited) == 0 {
			t.Fatal("no inherited files")
		}
		w.netlify.live = first // both releases go back, and then only the one of watch comes again
		o.mustRun(tool, "resolve", "--live", first, "--as-served")
		w.netlify.live = own
		for file := range inherited {
			delete(w.netlify.deploys[own].Files, file)
		}
		o.expects(0, fmt.Sprintf("%d missing files", len(inherited)), tool, "resolve", "--live", own, "--as-served")
		w.commit(map[string]*string{finishedHome: str(w.git("show", "HEAD:"+finishedHome) + " \n")})
		s, sent := w.onSchedule(), len(w.writes())
		code, told := s.pass()
		if code != 1 || strings.Count(told, "\x00") != 1 || !strings.Contains(told, fmt.Sprintf(afterDecision, "mip")) || !strings.Contains(told, "publish --scope mip") {
			t.Errorf("%d, told %q", code, told)
		}
		if code, told = s.pass(); code != 1 || told != "" {
			t.Errorf("again: %d, told %q", code, told)
		}
		if len(w.writes()) != sent || w.netlify.live != own {
			t.Errorf("sent: %v", w.writes()[sent:])
		}
	})
}

// A release of watch fails its check and goes back by itself. After a person has lifted the stop file, watch does not try the same
// thing again.
func TestFailedCheckIsNotTriedAgain(t *testing.T) {
	w := newRulesWorld(t)
	w.reports()
	w.netlify.public = func(file string, data []byte) []byte {
		if file == finishedPage {
			return append(slices.Clone(data), '!')
		}
		return data
	}
	if out := w.expect(3, first+" is live again", watchArgs...); !strings.Contains(out, fromNowOn) {
		t.Errorf("nobody says what follows: %s", out)
	}
	w.netlify.public = nil
	w.lift()
	w.held("mip")
	w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
	w.reports("2026/12/30")
	w.expect(0, "Live: ", watchArgs...)
	w.sound("tried again by a person")
}

// The pages of a release are taken away, and its only line gets lost. Each scope waits for itself, in every new journal, whichever
// program makes it. Single pages do not end it, and a release that goes back begins it again.
func TestEachScopeWaits(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		for _, gone := range []bool{true, false} {
			w := newRulesWorld(t)
			o := w.asOverlay(fmt.Sprint("a lost line, pages gone ", gone))
			commit := w.releaseOfTwoScopes()
			own := w.netlify.live
			if gone {
				for file := range w.lastState().Files {
					delete(w.netlify.deploys[own].Files, file)
				}
				o.mustRun(tool, "resolve", "--live", own, "--as-served")
			}
			anew := func(program string) {
				t.Helper()
				w.fillTo(settings.Limits.Journal/shrunk + 1)
				o.expects(0, "journal begins anew", program, "resolve", "--live", w.netlify.live, "--new-journal")
			}
			anew(tool)
			w.breakLine(slices.IndexFunc(w.records(), func(r record) bool { return r.Action == actionPublish && r.Tool == pageTool }) + 1)
			o.expects(0, fromNowOn, tool, "resolve", "--live", own, "--mend-journal")
			if !gone {
				for _, scope := range []string{"mip", "notes"} {
					w.expect(0, "Nothing new", "watch", "--scope", scope, "--publish")
				}
				continue
			}
			w.held("mip")
			anew(again)
			w.held("mip")
			w.held("notes")
			w.release("--commit", commit, "--page", finishedHome, "--page", finishedFile)
			w.expect(0, "Nothing new", watchArgs...) // everything is there again, but the next one is still one of a person
			w.reports("2026/12/30")
			w.held("mip")
			w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
			w.expect(0, "Nothing new", watchArgs...)
			w.held("notes")
			w.expect(0, "Live again: ", "rollback")
			w.lift()
			w.held("mip")
			anew(tool)
			w.held("mip")
			for _, scope := range []string{"mip", "notes"} {
				w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", scope)
				w.expect(0, "Nothing new", "watch", "--scope", scope, "--publish")
			}
			w.sound("a lost line")
		}
	})
}

// The line with the result of a release is not there at all, and with it the word of the person. No damage says so. But a later release
// was built on it, so something is missing, and it can have been a decision.
func TestReleaseOfAMissingLine(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("a missing line")
	w.commit(finished())
	w.expect(0, "Live: ", watchArgs...)
	own := w.netlify.live
	for file := range w.lastState().Files {
		delete(w.netlify.deploys[own].Files, file)
	}
	w.expect(0, "Accepted: ", "resolve", "--live", own, "--as-served")
	lines := len(w.records())
	o.mustRun(overlayTool, o.publishOverlay()...)
	all := bytes.SplitAfter(must(os.ReadFile(w.state(settings.State.Journal))), []byte("\n"))
	w.own(settings.State.Journal, bytes.Join(slices.Delete(all, lines-2, lines), nil)) // the result, and the word
	w.held("mip")
	w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
	w.reports("2026/12/30")
	w.expect(0, "Live: ", watchArgs...)
}

// The word of the person is missing again, and this time the release that it was about has nothing to do with the scope. It can still
// have been about the whole site: here the person had taken a report of the scope away. So every scope waits, whichever program
// made that release, until a release of a person is live for this scope.
func TestMissingResultIsAboutTheWholeSite(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w := newRulesWorld(t)
		o := w.asOverlay("the whole site")
		w.release("--commit", w.reports(), "--scope", "mip")
		gone := maps.Clone(w.lastState().Files)
		delete(gone, mipPrefix+"index.html")
		inherits := w.releasedBy(o, overlayTool)
		for _, live := range []string{first, inherits} { // so no release of the scope counts any more
			w.netlify.live = live
			o.mustRun(again, "resolve", "--live", live, "--as-served")
		}
		landing := func(space string) {
			w.commit(map[string]*string{finishedHome: str(strings.TrimSpace(w.git("show", "HEAD:"+finishedHome)) + space)})
		}
		landing(" \n")
		w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip") // only the landing page
		own := w.releasedBy(o, tool)
		_, set := w.journalRecord()
		set(func(r *record) { r.State = created })
		for file := range gone {
			delete(w.netlify.deploys[own].Files, file)
		}
		o.mustRun(tool, "resolve", "--live", own, "--as-served")
		lines := len(w.records())
		w.releasedBy(o, again)
		landing("  \n")
		all := bytes.SplitAfter(must(os.ReadFile(w.state(settings.State.Journal))), []byte("\n"))
		w.own(settings.State.Journal, bytes.Join(slices.Delete(all, lines-1, lines), nil))
		for range 10 {
			w.held("mip")
		}
		w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
		for range 10 {
			w.expect(0, "Nothing new", watchArgs...)
		}
		if records := w.records(); waits(records, pageTool, "mip") || !waits(records, pageTool, "notes") {
			t.Error("the release of the person ends it for its own scope, and only for this one")
		}
		w.reports("2026/12/30")
		w.expect(0, "Live: ", watchArgs...)
		w.sound("the whole site")
	})
}

// A person wants a report to stay away: they take it from the site, accept that, take it out of the branch and publish the scope. From
// then on everything is as it should be. Nobody demands what was published before that decision and was gone at it.
func TestReportStaysAway(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w := newRulesWorld(t)
		o := w.asOverlay("stays away")
		w.release("--commit", w.reports(), "--scope", "mip")
		gone := maps.Clone(w.lastState().Files)
		delete(gone, mipPrefix+"index.html")
		w.reports("2026/12/30")
		w.expect(0, "Live: ", watchArgs...)
		for file := range gone {
			delete(w.netlify.deploys[w.netlify.live].Files, file)
		}
		o.mustRun(tool, "resolve", "--live", w.netlify.live, "--as-served")
		w.held("mip")
		files := finished()
		home := *files[finishedHome]
		from, to := strings.Index(home, "<li class"), strings.Index(home, "</li>")+len("</li>")
		digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
		for name := range files {
			files[name] = nil
		}
		files[finishedHome] = &home
		entry(files[finishedHome], "reports/2026/12/30/", digest)
		*files[finishedHome] = strings.Replace(*files[finishedHome], home[from:to], "", 1)
		w.release("--commit", w.commit(files), "--scope", "mip")
		for _, program := range []string{"", again, tool} {
			if program != "" {
				w.fillTo(settings.Limits.Journal/shrunk + 1)
				o.expects(0, "journal begins anew", program, "resolve", "--live", w.netlify.live, "--new-journal")
			}
			w.expect(0, "Nothing new", watchArgs...)
		}
		w.expect(0, "are correct", "check")
		w.sound("stays away")
	})
}

// The request of an earlier rollback had no effect, and a later run finds that. It is a decision all the same, so the run says so.
func TestRollbackWithoutAnEffect(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("no effect")
		w.reports()
		w.expect(0, "Live: ", watchArgs...)
		before := w.netlify.live
		own := w.releasedBy(o, tool)
		w.line(record{Tool: tool, Action: actionRollback, State: started, Deploy: own, Previous: before, Time: time.Now().Add(-time.Hour)})
		args, code := []string{"watch", "--scope", "mip", "--publish"}, 0
		if tool == overlayTool { // the new rollback is refused, so the sentence is about the earlier one
			args, code = []string{"rollback", "--expect", own, "--to", strings.Repeat("9", 24)}, 1
		}
		o.expects(code, fromNowOn, tool, args...)
		if w.netlify.live != own || !waits(w.records(), pageTool, "mip") || !slices.ContainsFunc(w.records(), func(r record) bool { return r.Action == actionRollback && r.State == abandoned }) {
			t.Errorf("live %s, journal %+v", w.netlify.live, w.lastState())
		}
		w.reports("2026/12/30")
		w.held("mip")
	})
}

// namedCommand returns the one command in a refusal about a kept state, with the program that it names.
func namedCommand(t *testing.T, out string) (tool string, args []string) {
	t.Helper()
	found := regexp.MustCompile(`(\S+) (resolve --live [0-9a-f]{24}(?: --[a-z-]+)*)`).FindAllStringSubmatch(out, -1)
	if len(found) != 1 {
		t.Fatalf("not one command, but %d in %s", len(found), out)
	}
	return found[0][1], strings.Fields(found[0][2])
}

// The kept state of the live deploy is lost or damaged, or an older one is damaged. Every refusal names exactly one command, with its
// program and the live deploy. It accepts what the journal says, so it leads out, and it accepts nothing else: it has no option.
func TestNamedCommandLeadsOut(t *testing.T) {
	for _, state := range []string{"lost", "damaged", "an older one is damaged"} {
		for _, one := range [][]string{{pageTool, "check"}, {pageTool, "adopt", "--live", ""}, {pageTool, "watch", "--scope", "mip"}, {pageTool, "rollback"}, append([]string{pageTool}, general...),
			{overlayTool, "plan", "--source", "live"}, {overlayTool, "rollback", "--expect", "", "--to", first}} {
			if state == "lost" && slices.Contains(one, "rollback") { // it needs the state of the deploy that comes back, and not this one
				continue
			}
			name := state + ", " + strings.Join(one, " ")
			w := newRulesWorld(t)
			o := w.asOverlay(name)
			older := w.releasedBy(o, overlayTool)
			live := w.releasedBy(o, one[0])
			file := map[bool]string{true: older, false: live}[state == "an older one is damaged"]
			if state == "lost" {
				check(os.Remove(w.state("good/" + file + ".json")))
			} else {
				check(os.Truncate(w.state("good/"+file+".json"), 60))
			}
			args := slices.Clone(one[1:])
			if at := slices.Index(args, ""); at >= 0 {
				args[at] = live
			}
			if state == "an older one is damaged" && args[0] == "adopt" { // the live deploy has a state
				continue
			}
			code, out := o.start(one[0], args, false)
			tool, named := namedCommand(t, out)
			if code == 0 || tool != pageTool || !slices.Equal(named, []string{"resolve", "--live", live}) {
				t.Errorf("%s: %d, %s %v in %s", name, code, tool, named, out)
				continue
			}
			o.expects(0, "ccepted", tool, named...)
			w.sound(name)
			w.expect(0, "Fingerprint", general...)
		}
	}
}

// The kept state is lost, and the site has a file that the journal does not know. The command that the refusals name says so first and
// accepts nothing. Only the longer form, which it names then, takes the site as it is, with either program.
func TestNamedCommandHidesNoDifference(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("lost, and other than the journal says")
		live := w.releasedBy(o, overlayTool)
		check(os.Remove(w.state("good/" + live + ".json")))
		data := []byte("Not planned")
		w.netlify.bytes[fileDigest(data)] = data
		w.netlify.deploys[live].Files["/another.html"] = fileDigest(data)
		journal := must(os.ReadFile(w.state(settings.State.Journal)))
		for _, one := range [][]string{append([]string{pageTool}, general...), {overlayTool, "plan", "--source", "live"}} {
			_, out := o.start(one[0], one[1:], false)
			program, named := namedCommand(t, out)
			o.expects(1, "is not the one that was released: other files or functions than the journal says", program, named...)
			o.expects(1, "resolve --live "+live+" --as-served if the site is good as it is", program, named...)
			if !bytes.Equal(journal, must(os.ReadFile(w.state(settings.State.Journal)))) || len(w.names("good")) != 1 {
				t.Errorf("something is accepted: %+v, %v", w.lastState(), w.names("good"))
			}
		}
		o.expects(0, "ccepted", tool, "resolve", "--live", live, "--as-served")
		w.sound("accepted as it is served")
	})
}

// A rollback of tools/deploy.py ends before its request to restore a deploy, and the program says so. The line in the journal
// is a decision all the same. sitepub checks everything before it writes a line, so it only refuses, and nothing follows.
func TestRollbackBeforeItsFirstRequest(t *testing.T) {
	const words = "This rollback sent no restore request. The attempt is recorded and counts as a decision."
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("before the first request")
		w.reports()
		w.expect(0, "Live: ", watchArgs...)
		before := w.netlify.live
		own, lines, sent, asked := w.releasedBy(o, tool), len(w.records()), len(w.writes()), 0
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if r.Method != http.MethodGet || !strings.HasSuffix(r.URL.Path, "/deploys/"+before) {
				return false
			}
			if asked++; asked == 1 && tool == overlayTool { // the comparison with the kept state comes first
				return false
			}
			rw.WriteHeader(http.StatusBadGateway)
			return true
		}
		code, out := o.start(tool, w.backBy(tool, before), false)
		w.netlify.hook = nil
		theirs := tool == overlayTool
		if code != 1 || strings.Contains(out, words) != theirs || strings.Contains(out, fromNowOn) != theirs || !strings.Contains(out, "Refused: ") {
			t.Errorf("%d %s", code, out)
		}
		if w.netlify.live != own || len(w.writes()) != sent || w.stopFile() != "" || (len(w.records()) == lines) == theirs || theirs && w.lastState().State != failed {
			t.Errorf("live %s, stop %q, sent %v, journal %+v", w.netlify.live, w.stopFile(), w.writes()[sent:], w.lastState())
		}
		o.expects(0, fromNowOn, tool, w.backBy(tool, before)...)
	})
	// Its request went out, and the answer is lost: then nobody says that there was none.
	w := newRulesWorld(t)
	o := w.asOverlay("after the first request")
	w.releasedBy(o, overlayTool)
	o.answer("/restore", 1, true)
	if code, out := o.start(overlayTool, w.backBy(overlayTool, first), false); code != 1 || strings.Contains(out, words) {
		t.Errorf("%d %s", code, out)
	}
}

// What must be live: the files of the baseline, and what sitepub has published since. TestSameLines has the cases of the baseline itself.
func TestDemanded(t *testing.T) {
	line := func(tool, action, state, deploy string, files map[string]string) record {
		return record{Tool: tool, Action: action, State: state, Deploy: deploy, Files: files}
	}
	a, b := line(pageTool, actionPublish, live, "a", map[string]string{"/m/1": "1", "/n": "1"}), line(pageTool, actionPublish, live, "b", map[string]string{"/m/2": "2"})
	word := line(overlayTool, actionResolve, accepted, "c", nil)
	for name, one := range map[string]struct {
		journal []record
		want    map[string]string
	}{
		"no decision":                          {[]record{a, b}, map[string]string{"/m/0": "0", "/m/1": "1", "/m/2": "2"}},
		"nothing since":                        {[]record{a, b, word}, map[string]string{"/m/0": "0"}},
		"a release since":                      {[]record{a, word, b}, map[string]string{"/m/0": "0", "/m/2": "2"}},
		"one without a result, and an overlay": {[]record{word, line(pageTool, actionPublish, created, "b", b.Files), line(overlayTool, actionPublish, live, "b", b.Files)}, map[string]string{"/m/0": "0"}},
	} {
		_, since := baseline(one.journal)
		if got := demanded(map[string]string{"/m/0": "0", "/n": "0"}, since, pageTool, "/m/"); !maps.Equal(got, one.want) {
			t.Errorf("%s: %v instead of %v", name, got, one.want)
		}
	}
}

// What was live at the last decision, and what was published behind it, must stay live. Somebody puts an older deploy live in the
// interface of the hosting service. It has a kept state, so it is a known one, and only this comparison finds what it lacks.
func TestLossAfterADecision(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, lost := range []string{"from before the decision", "from behind it"} {
			w := newRulesWorld(t)
			o := w.asOverlay(lost)
			landing := *finished()[finishedHome] + " \n"
			d := *w.netlify.deploys[first]
			d.Files = maps.Clone(d.Files)
			d.Files[mipPrefix+"index.html"] = fileDigest([]byte(landing))
			w.netlify.bytes[fileDigest([]byte(landing))] = []byte(landing)
			w.netlify.deploys[other] = &d
			w.keep(other, w.entries) // an older deploy with the same landing page as the last one, and without the report
			w.keep(first, w.entries)
			w.release("--commit", w.reports(), "--scope", "mip")
			decided := w.netlify.live
			o.mustRun(tool, "resolve", "--live", decided, "--as-served")
			w.commit(map[string]*string{finishedHome: &landing})
			w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
			w.expect(0, "Nothing new", watchArgs...)
			w.netlify.live = map[bool]string{true: other, false: decided}[lost == "from before the decision"]
			sent := len(w.writes())
			out := w.expect(3, "is not live any more", watchArgs...)
			if file := map[bool]string{true: mipPrefix + "reports/", false: mipPrefix + "index.html"}[lost == "from before the decision"]; !strings.Contains(out, "the published file "+file) || len(w.writes()) != sent {
				t.Errorf("%s: %s", lost, out)
			}
		}
	})
}

// lossWorld has a loss that only the baseline finds: an older deploy, known and with the landing page of the last release, is live
// again, and it lacks a report that was live when a person decided. It returns the deploy of that decision and the lost files.
func lossWorld(t *testing.T, tool string) (w *rulesWorld, o *stateWorld, decided string, gone map[string]string) {
	w = newRulesWorld(t)
	o = w.asOverlay("the baseline")
	landing := *finished()[finishedHome] + " \n"
	d := *w.netlify.deploys[first]
	d.Files = maps.Clone(d.Files)
	d.Files[mipPrefix+"index.html"] = fileDigest([]byte(landing))
	w.netlify.bytes[fileDigest([]byte(landing))] = []byte(landing)
	w.netlify.deploys[other] = &d
	w.keep(other, w.entries)
	w.keep(first, w.entries)
	w.release("--commit", w.reports(), "--scope", "mip")
	gone = maps.Clone(w.lastState().Files)
	delete(gone, mipPrefix+"index.html")
	decided = w.netlify.live
	o.mustRun(tool, "resolve", "--live", decided, "--as-served")
	w.release("--commit", w.commit(map[string]*string{finishedHome: &landing}), "--scope", "mip")
	w.expect(0, "Nothing new", watchArgs...)
	return w, o, decided, gone
}

// The state of the deploy that was live at the last decision stays, however many releases of either program follow that have nothing
// to do with it. So the loss is still found, and no later state takes its place. The next decision makes a new baseline, and the old one goes.
func TestBaselineStays(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w, o, decided, gone := lossWorld(t, tool)
		w.netlify.live = other
		for i := range settings.State.GoodStates + 3 {
			w.releasedBy(o, []string{tool, again}[i%2])
			if !slices.Contains(w.names("good"), decided+".json") {
				t.Errorf("the state is gone after %d releases: %v", i+1, w.names("good"))
				break
			}
		}
		lost := func() {
			t.Helper()
			live, sent := w.netlify.live, len(w.writes())
			w.expect(3, "is not live any more", watchArgs...)
			if once(w.state(settings.State.Stop)); w.netlify.live != live || len(w.writes()) != sent {
				t.Fatalf("watch has sent %v", w.writes()[sent:])
			}
		}
		lost()
		w.commit(map[string]*string{finishedHome: str(w.git("show", "HEAD:"+finishedHome) + " \n \n")})
		lost()
		for file := range gone {
			if w.liveFiles()[file] != "" {
				t.Errorf("%s is back", file)
			}
		}
		// A person accepts the site as it is. This is the new baseline, in every new journal.
		for _, program := range []string{tool, again} {
			w.fillTo(settings.Limits.Journal/shrunk + 1)
			o.expects(0, "journal begins anew", program, "resolve", "--live", w.netlify.live, "--new-journal")
			w.held("mip")
			if good := w.names("good"); slices.Contains(good, decided+".json") || !slices.Contains(good, w.netlify.live+".json") || len(good) > settings.State.GoodStates+2 {
				t.Errorf("states after a new decision: %v", good)
			}
		}
		w.sound("a new baseline")
	})
}

// Somebody has taken the state of the baseline away, or it is damaged. Nothing takes its place: watch raises an alarm that names the
// deploy and the command, until a person decides again. A release of the scope says nothing about the other files, so it does not end it.
func TestBaselineIsLost(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, damaged := range []bool{false, true} {
			w, o, decided, _ := lossWorld(t, tool)
			file := w.state("good/" + decided + ".json")
			alarm := func() {
				t.Helper()
				live, sent := w.netlify.live, len(w.writes())
				if damaged {
					w.expect(3, "the kept state of deploy "+decided+" is damaged; look at the site, then use sitepub resolve --live "+live, watchArgs...)
				} else {
					w.expect(3, "the kept state of deploy "+decided+" is missing", watchArgs...)
					if stop := w.stopFile(); !strings.Contains(stop, "resolve --live "+live+" --as-served") {
						t.Errorf("the way out is not named: %s", stop)
					}
				}
				if w.lift(); w.netlify.live != live || len(w.writes()) != sent {
					t.Fatalf("watch has sent %v", w.writes()[sent:])
				}
			}
			if damaged {
				check(os.WriteFile(file, []byte("{}"), 0o600))
			} else {
				check(os.Remove(file))
			}
			alarm()
			w.reports("2026/12/30")
			alarm()
			if !damaged { // otherwise no command goes on except resolve
				w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
				alarm()
				w.releasedBy(o, overlayTool)
				alarm()
			}
			o.mustRun(tool, "resolve", "--live", w.netlify.live, "--as-served")
			if damaged {
				w.held("mip")
				w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
			}
			w.expect(0, "Nothing new", watchArgs...)
			w.reports("2026/12/30", "2026/12/31")
			if !damaged {
				w.held("mip")
				w.release("--commit", w.git("rev-parse", "HEAD"), "--scope", "mip")
			}
			w.reports("2026/12/30", "2026/12/31", "2027/01/01")
			w.expect(0, "Live: ", watchArgs...)
			w.sound("a new baseline")
		}
	})
}

// The order of the lines is enough.
func TestWaits(t *testing.T) {
	at := func(state, scope string) record {
		return record{Tool: pageTool, Action: actionPublish, State: state, Deploy: "a", Previous: "x", Scope: scope}
	}
	word, ours := record{Tool: overlayTool, Action: actionResolve, State: accepted, Deploy: "x"}, at(live, "mip")
	theirs := ours
	theirs.Tool = overlayTool
	back := func(state string) record {
		return record{Tool: overlayTool, Action: actionRollback, State: state, Deploy: "a", Previous: "x"}
	}
	on := func(tool, state, scope string) record { // a release on top of the one above
		return record{Tool: tool, Action: actionPublish, State: state, Deploy: "b", Previous: "a", Scope: scope}
	}
	for name, one := range map[string]struct {
		journal []record
		waits   bool
	}{
		"a missing result":                        {[]record{ours, at(created, ""), on(overlayTool, started, "")}, true},
		"a missing result of the other program":   {[]record{ours, {Tool: overlayTool, Action: actionPublish, State: created, Deploy: "a", Previous: "x"}, on(pageTool, live, "")}, true},
		"then a release behind it":                {[]record{at(created, ""), on(overlayTool, started, ""), on(overlayTool, live, ""), at(live, "mip")}, false},
		"a missing result, and this very release": {[]record{at(created, ""), on(pageTool, started, "mip"), on(pageTool, created, "mip"), on(pageTool, live, "mip")}, false},
		"it counts once":                          {[]record{at(created, ""), on(overlayTool, live, ""), {Tool: pageTool, Action: actionPublish, State: live, Deploy: "c", Previous: "b", Scope: "mip"}, on(overlayTool, live, "")}, false},
		"the same in a new journal":               {[]record{at(created, ""), on(pageTool, live, "mip")}, false},
		"a release on top of one with its result": {[]record{ours, on(overlayTool, live, "")}, false},
		"a missing result, and only one scope":    {[]record{at(created, "mip"), on(pageTool, live, "notes")}, true},
		"nothing":                                 {nil, false},
		"no decision":                             {[]record{at(live, "")}, false},
		"a word":                                  {[]record{ours, word}, true},
		"then a release":                          {[]record{word, ours}, false},
		"then one of another scope":               {[]record{word, at(live, "notes")}, true},
		"then one of single pages":                {[]record{word, at(live, "")}, true},
		"then one of the other program":           {[]record{word, theirs}, true},
		"then one without a result":               {[]record{word, at(created, "mip")}, true},
		"then one that a person accepts":          {[]record{word, at(created, "mip"), word}, true},
		"a rollback":                              {[]record{ours, back(rolledBack)}, true},
		"a rollback without a result":             {[]record{ours, back(started)}, true},
		"a rollback without an effect":            {[]record{ours, back(abandoned)}, true},
		"a draft behind it":                       {[]record{ours, back(rolledBack), {Tool: pageTool, Action: actionDraft, State: live, Scope: "mip"}}, true},
	} {
		if got := waits(one.journal, pageTool, "mip"); got != one.waits {
			t.Errorf("%s: %v", name, got)
		}
	}
}
