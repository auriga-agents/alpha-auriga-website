package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"
)

// The one rule above all others: from every state that an end, a lost answer or a damaged file leaves, a person leads out
// with two steps. They put a good deploy live, if necessary, and say `resolve --live DEPLOY --as-served`.

// leadOut is this person. It reads only which program the message names.
func (w *stateWorld) leadOut(context string) {
	w.t.Helper()
	history := ""
	say := func(tool string, args ...string) (int, string) {
		if w.stopFile() != "" {
			w.lift()
		}
		code, out := w.start(tool, args, false)
		history += fmt.Sprintf("%s %v: %d %s\n", tool, args, code, out)
		return code, out
	}
	live, requests := w.netlify.live, len(w.writes())
	tool, options := pageTool, []string{"--as-served"}
	for range 6 {
		code, out := say(tool, append([]string{"resolve", "--live", live}, options...)...)
		if code != 0 { // the person adds the option that the message names, and nothing else
			if named := regexp.MustCompile(`resolve --live DEPLOY (--[a-z-]+)`).FindStringSubmatch(out); named != nil && !slices.Contains(options, named[1]) {
				options = append(options, named[1])
				continue
			}
		}
		if strings.Contains(out, "of "+overlayTool) && code != 0 {
			tool = overlayTool
		} else if tool = pageTool; code == 0 && !strings.Contains(out, "once more") {
			break
		}
	}
	if len(w.writes()) != requests {
		w.t.Errorf("%s: resolve sent something", context)
	}
	if code, out := say(pageTool, "check"); code != 0 && !strings.Contains(out, "the journal has no release of this program") {
		w.t.Errorf("%s: check is not content\n%s", context, history)
		return
	}
	for _, next := range [][]string{{pageTool, "watch", "--scope", "mip"}, {overlayTool, "plan", "--source", "live"}} {
		if code, _ := say(next[0], next[1:]...); code != 0 {
			w.t.Errorf("%s: %v does not run\n%s\n%v", context, next, history, w.journalLines())
			return
		}
	}
	w.sound(context)
}

// damages are what can happen to the site and to the files of the states.
var damages = map[string]func(w *stateWorld){
	"nothing":                    func(*stateWorld) {},
	"another list":               (*stateWorld).another,
	"pending states damaged":     func(w *stateWorld) { w.truncate(".pending") },
	"all states damaged":         func(w *stateWorld) { w.truncate("") },
	"both":                       func(w *stateWorld) { w.another(); w.truncate("") },
	"damaged line in the middle": (*stateWorld).breakMiddle,
	"line in the future": func(w *stateWorld) {
		w.line(record{Time: time.Now().Add(48 * time.Hour), Tool: overlayTool, Action: actionDraft, State: started})
	},
	"both lines": func(w *stateWorld) {
		w.line(record{Time: time.Now().Add(48 * time.Hour), Tool: pageTool, Action: actionDraft, State: started})
		w.breakMiddle()
	},
}

// another gives the live deploy a file that nobody planned.
func (w *stateWorld) another() {
	d := *w.netlify.deploys[w.netlify.live]
	data := []byte("Not planned")
	d.Files = maps.Clone(d.Files)
	d.Files["/search.json"], w.netlify.bytes[fileDigest(data)] = fileDigest(data), data
	w.netlify.deploys[w.netlify.live] = &d
}

// breakMiddle damages the line in the middle of the journal, if there is one.
func (w *stateWorld) breakMiddle() {
	data, _ := os.ReadFile(w.state(settings.State.Journal))
	if lines := bytes.Count(data, []byte("\n")); lines > 0 {
		w.breakLine((lines + 1) / 2)
	}
}

func (w *stateWorld) truncate(ending string) {
	for _, name := range w.names("good") {
		if strings.HasSuffix(name, ending) {
			check(os.Truncate(w.state("good/"+name), 20))
		}
	}
}

// leaveAt ends the run of a scenario before each change on the disk and gives the world to a check of its own.
func leaveAt(t *testing.T, name, tool, variable string, one ending, each func(w *stateWorld)) {
	s := scenario{name, tool, one.damage, false, one.prepare}
	w, args := newStateWorld(t, s, "steps")
	list := filepath.Join(w.dir, "steps.txt")
	put(list, "")
	w.env = []string{variable + "_STEPS=" + list}
	w.start(tool, args, tool == pageTool)
	steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
	for i, step := range steps {
		if testing.Short() && i%6 != 0 {
			continue
		}
		t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
			t.Parallel()
			w, args := newStateWorld(t, s, fmt.Sprintf("before %d %s", i+1, step))
			w.env = []string{variable + "_END=" + fmt.Sprint(i+1)}
			if code, out := w.start(tool, args, tool == pageTool); code != -1 {
				t.Fatalf("the program did not end: %d %s", code, out)
			}
			w.env = nil
			w.calm()
			w.netlify.public = nil // the person says that the site is good
			each(w)
		})
	}
}

func TestTheWayOut(t *testing.T) {
	for _, program := range []struct {
		tool, variable string
		endings        map[string]ending
	}{{pageTool, "SITEPUB", pageEndings()}, {overlayTool, "OVERLAY", overlayEndings()}} {
		for name, one := range program.endings {
			for what, damage := range damages {
				for _, back := range []bool{false, true} {
					context := fmt.Sprintf("%s %s, %s, back %v", program.tool, name, what, back)
					t.Run(strings.ReplaceAll(context, "/", "-"), func(t *testing.T) {
						t.Parallel()
						leaveAt(t, name, program.tool, program.variable, one, func(w *stateWorld) {
							if back { // in the interface of the hosting service
								if w.netlify.live == first {
									return
								}
								for _, line := range slices.Backward(w.journalLines()) {
									if line["deploy"] == w.netlify.live && line["previous"] != nil {
										w.netlify.live = line["previous"].(string)
										break
									}
								}
							}
							damage(w)
							w.leadOut(context)
						})
					})
				}
			}
		}
	}
}

// both runs a check for each of the two programs.
func both(t *testing.T, one func(t *testing.T, tool string)) {
	for _, tool := range []string{pageTool, overlayTool} {
		t.Run(strings.ReplaceAll(tool, "/", "-"), func(t *testing.T) { one(t, tool) })
	}
}

// A release gives a function more time, its check fails, and the way back does not even start. The deploy before has the
// same function with a time that is still to come, so it may come back, and a person may also take the release as it is.
func TestMoreTimeAndNoResult(t *testing.T) {
	begin := func(until deadline) (*rulesWorld, string) {
		w := newRulesWorld(t)
		w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = until })
		w.keep(first, w.entries)
		w.approves("cleaner", w.changed("cleaner", func(e *function) { e.KeepUntil = later }))
		despite := []string{}
		if until == past {
			despite = []string{"--back-despite", "cleaner"}
		}
		args := w.confirmed(despite...)
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
			if w.netlify.live != first && strings.HasSuffix(r.URL.Path, "/deploys/"+first) {
				rw.WriteHeader(http.StatusBadGateway)
				return true
			}
			if w.netlify.live != first && strings.Contains(r.URL.Path, "/deploys/"+w.netlify.live+"/files") {
				w.netlify.deploys[w.netlify.live].Files["/unexpected.html"] = fileDigest([]byte("bad"))
			}
			return false
		}
		w.expect(3, "was not rolled back", args...)
		w.netlify.hook = nil
		w.lift()
		return w, w.netlify.live
	}
	w, own := begin(future)
	w.expect(1, "is not the one that was released: 1 additional files, for example /unexpected.html; use rollback, or resolve --live "+own+" --as-served", "resolve", "--live", own)
	w.expect(0, "Live again: "+first, "rollback")
	w.lift()
	w.expect(0, "are correct", append([]string{"check"}, w.after()...)...)
	w, own = begin(future)
	w.expect(0, "Accepted as it is served: 1 additional files, for example /unexpected.html", "resolve", "--live", own, "--as-served")
	if one, last := w.good(own), w.lastState(); !one.Functions["cleaner"].KeepUntil.Equal(later.Time) || one.Previous != first || !strings.Contains(last.Note, "/unexpected.html") {
		t.Errorf("state %+v, journal %+v", one, last)
	}
	w.sound("as served")
	w.expect(1, "keepUntil of function cleaner may not end before", "rollback") // it is a good release now
	// The time of the deploy before is over: going back stops the function, so a person has to name it.
	w, _ = begin(past)
	w.expect(1, "keepUntil of function cleaner may not end before", "rollback")
	w.expect(0, "Live again: "+first, "rollback", "--back-despite", "cleaner")
}

// resolve looks at the live deploy also if it has a kept state: the clock, rule 4, and what is served.
func TestResolveLooksAtAKeptDeploy(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		begin := func() (*stateWorld, string) { // `first` has no cleaner, the release after it has one, and `first` is live again
			w := newRulesWorld(t)
			w.set("state", "goodStates", 1)
			cleaner := w.changed("cleaner", func(e *function) { e.KeepUntil = future })
			delete(w.entries, "cleaner")
			d := w.netlify.deploys[first]
			d.Functions = maps.Clone(d.Functions)
			delete(d.Functions, "cleaner")
			delete(d.config, "cleaner")
			d.schedules = []any{}
			w.keep(first, w.entries)
			w.approves("cleaner", cleaner)
			w.expect(0, "Live: ", w.confirmed("--back-despite", "cleaner")...)
			guard := w.netlify.live
			w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: other, Previous: guard, Manifest: "x"})
			return w.asOverlay("kept"), guard
		}
		w, guard := begin()
		w.netlify.live = first
		for range 2 {
			w.expects(1, "function cleaner may not disappear before", tool, "resolve", "--live", first)
			w.expects(1, "function cleaner may not disappear before", tool, "resolve", "--live", first, "--as-served")
		}
		if !slices.Contains(w.names("good"), guard+".json") {
			t.Errorf("the state with the time is gone: %v", w.names("good"))
		}
		w, guard = begin()
		w.netlify.deploys[guard].Files["/other.html"] = fileDigest([]byte("x"))
		w.expects(1, "--as-served", tool, "resolve", "--live", guard)
		w.expects(0, "1 additional files, for example /other.html", tool, "resolve", "--live", guard, "--as-served")
		w.sound("as served")
		// A package that is lost is a warning: the deploy is live anyway.
		w, guard = begin()
		check(os.RemoveAll(filepath.Join(w.dir, "packages")))
		check(os.MkdirAll(filepath.Join(w.dir, "packages"), 0o700))
		check(os.RemoveAll(w.state("packages")))
		w.expects(0, "Before the next release: no approved package for function chat", tool, "resolve", "--live", guard)
		w, guard = begin()
		w.line(record{Time: time.Now().Add(time.Hour), Tool: tool, Action: actionDraft, State: started})
		w.expects(1, "the clock is before", tool, "resolve", "--live", guard)
	})
}

// A state whose time is still to come stays, however old it is: rule 4 needs it.
func TestTidyKeepsATime(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for until, stays := range map[deadline]bool{future: true, past: false} {
			w := newRulesWorld(t)
			w.set("state", "goodStates", 1)
			w.entries["cleaner"] = w.changed("cleaner", func(e *function) { e.KeepUntil = until })
			w.approves("cleaner", w.entries["cleaner"])
			w.keep(other, w.entries)
			w.keep(first, w.entries)
			o := w.asOverlay("time")
			for range 2 {
				if tool == overlayTool {
					o.mustRun(tool, o.publishOverlay()...)
				} else {
					text := fmt.Sprintf("---\ntitle: \"about\"\n---\n\nNew %d.\n", len(w.records()))
					w.release("--commit", w.commit(map[string]*string{"en/about.qmd": &text}), "--page", "en/about.qmd")
				}
			}
			if slices.Contains(w.names("good"), other+".json") != stays {
				t.Errorf("until %v: %v", until, w.names("good"))
			}
		}
	})
}

// The disk is full in the middle of a line: the journal stays as it was, and the same command works later.
func TestFullDisk(t *testing.T) {
	const limit = 1 << 18
	both(t, func(t *testing.T, tool string) {
		w, _ := newStateWorld(t, scenario{tool: tool, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}, "full disk")
		w.wait = "0s"
		w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: other, Previous: first})
		filler := record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started}
		used := len(must(os.ReadFile(w.state(settings.State.Journal)))) + len(must(json.Marshal(filler))) + len(`,"note":""`) + 1
		filler.Note = strings.Repeat("x", limit-used-30)
		w.line(filler)
		before := must(os.ReadFile(w.state(settings.State.Journal)))
		w.limit = limit
		if code, out := w.start(tool, []string{"resolve", "--live", first}, true); code != 1 {
			t.Errorf("code %d: %s", code, out)
		}
		if after := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.Equal(before, after) {
			t.Errorf("the journal has %d bytes instead of %d", len(after), len(before))
		}
		w.limit = 0
		w.expects(0, "ccepted", tool, "resolve", "--live", first)
	})
}

// A last line without its end was never written. Reading leaves it out, and the next line takes its place.
func TestHalfALine(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w, _ := newStateWorld(t, scenario{tool: tool, prepare: func(w *stateWorld) []string { w.commit(finished()); return nil }}, "half a line")
		w.wait = "0s"
		w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: other, Previous: first})
		whole := must(os.ReadFile(w.state(settings.State.Journal)))
		half := append(slices.Clone(whole), `{"time":"2026-12-28T1`...)
		w.own(settings.State.Journal, half)
		w.expects(1, "in doubt", overlayTool, "plan", "--source", "live")
		w.expects(1, "in doubt", pageTool, "check")
		if !bytes.Equal(half, must(os.ReadFile(w.state(settings.State.Journal)))) {
			t.Error("reading has changed the journal")
		}
		w.expects(0, "The journal ended in the middle of a line; these 21 bytes were never valid", tool, "resolve", "--live", first)
		if now := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.HasPrefix(now, whole) || len(w.records()) != 3 {
			t.Errorf("journal: %s", now)
		}
	})
}

// The good deploy is live again, and the other program has the entry: one command of either program closes it, also with a
// damaged pending state, and the line names both.
func TestResolveClosesForBoth(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		theirs := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w := newRulesWorld(t)
		o := w.asOverlay("for both")
		if theirs == overlayTool {
			o.mustRun(theirs, o.publishOverlay()...)
		} else {
			w.release(w.page()...)
		}
		_, set := w.journalRecord()
		set(func(r *record) { r.State = unclear })
		o.truncate(".pending")
		w.netlify.live = first
		o.expects(0, "Not used any more: ", tool, "resolve", "--live", first)
		if last := w.lastState(); last.Tool != tool || last.Also != theirs || !strings.Contains(last.Note, "it also closes the publish of "+theirs) {
			t.Errorf("journal %+v", last)
		}
		if moved := w.names(settings.State.WrongStates); len(moved) != 1 || !strings.HasSuffix(moved[0], ".pending.1") {
			t.Errorf("moved: %v", moved)
		}
		w.sound("for both")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
	})
}

// A deploy from before site.oldestDeploy can have the answers of single people. No program ever calls it good or brings it
// back, and no option lifts this. There is no list of deploys any more.
func TestOldestDeploy(t *testing.T) {
	limit := settings.Site.OldestDeploy
	const reason = "is from before"
	both(t, func(t *testing.T, tool string) {
		begin := func(created time.Time) (*rulesWorld, *stateWorld) { // a release on a deploy with this age
			w := newRulesWorld(t)
			o := w.asOverlay("oldest deploy")
			if tool == overlayTool {
				o.mustRun(tool, o.publishOverlay()...)
			} else {
				w.release(w.page()...)
			}
			w.netlify.deploys[first].created = &created
			return w, o
		}
		back := func(w *rulesWorld, more ...string) []string {
			if tool == overlayTool {
				return append([]string{"rollback", "--expect", w.netlify.live, "--to", first}, more...)
			}
			return append([]string{"rollback"}, more...)
		}
		for _, created := range []time.Time{limit.Add(-time.Second), {}} {
			w, o := begin(created)
			own, count := w.netlify.live, len(w.writes())
			o.expects(1, reason, tool, back(w)...)
			w.approves("taker", w.changed("taker", func(e *function) { e.Priority = 11 }))
			o.expects(1, reason, tool, back(w, "--back-despite", "taker")...)
			if w.netlify.live != own || len(w.writes()) != count {
				t.Errorf("live %s, sent %v", w.netlify.live, w.writes()[count:])
			}
			w, o = begin(created)
			_, set := w.journalRecord()
			set(func(r *record) { r.State = unclear })
			w.netlify.live = first
			lines := len(w.records())
			for _, more := range [][]string{nil, {"--as-served"}} {
				args := append([]string{"resolve", "--live", first}, more...)
				o.expects(1, reason, tool, args...)
				if _, out := o.start(tool, args, false); strings.Contains(out, "--as-served") {
					t.Errorf("the message names an option that does not help: %s", out)
				}
			}
			if len(w.records()) != lines {
				t.Errorf("journal: %+v", w.records()[lines:])
			}
		}
		w, o := begin(limit)
		o.expects(0, "", tool, back(w)...)
		if w.netlify.live != first {
			t.Error("a deploy of exactly this time does not come back")
		}
	})
	old := limit.Add(-time.Second)
	w := newRulesWorld(t)
	w.netlify.deploys[first].created = &old
	w.expect(1, reason, general...)
	w.expect(1, reason, append([]string{"plan"}, w.page()...)...)
	w.asOverlay("plan").expects(1, reason, overlayTool, "plan", "--source", "live")
	w.commit(example(""))
	w.expect(3, reason, watchArgs...) // otherwise the reports would stop in silence
	w = newRulesWorld(t)
	w.own(settings.State.Journal, nil)
	check(os.RemoveAll(w.state("good")))
	w.netlify.deploys[first].created = &old
	w.expect(1, reason, "adopt", "--live", first)
	w.untouched()
}
