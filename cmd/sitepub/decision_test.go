package main

import (
	"bytes"
	"fmt"
	"maps"
	"os"
	"slices"
	"strings"
	"testing"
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
	for name, one := range map[string]struct {
		journal []record
		waits   bool
	}{
		"nothing":                        {nil, false},
		"no decision":                    {[]record{at(live, "")}, false},
		"a word":                         {[]record{ours, word}, true},
		"then a release":                 {[]record{word, ours}, false},
		"then one of another scope":      {[]record{word, at(live, "notes")}, true},
		"then one of single pages":       {[]record{word, at(live, "")}, true},
		"then one of the other program":  {[]record{word, theirs}, true},
		"then one without a result":      {[]record{word, at(created, "mip")}, true},
		"then one that a person accepts": {[]record{word, at(created, "mip"), word}, true},
		"a rollback":                     {[]record{ours, back(rolledBack)}, true},
		"a rollback without a result":    {[]record{ours, back(started)}, true},
		"a rollback without an effect":   {[]record{ours, back(abandoned)}, true},
		"a draft behind it":              {[]record{ours, back(rolledBack), {Tool: pageTool, Action: actionDraft, State: live, Scope: "mip"}}, true},
	} {
		if got := waits(one.journal, pageTool, "mip"); got != one.waits {
			t.Errorf("%s: %v", name, got)
		}
	}
}
