package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"fmt"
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

// Two damages that only a person can lift, each with an option of resolve: a damaged line of the journal, and a line with a
// time in the future.

// breakLine damages a line of the journal; the first one has the number 1.
func (w *world) breakLine(number int) {
	lines := bytes.Split(must(os.ReadFile(w.state(settings.State.Journal))), []byte("\n"))
	lines[number-1] = append([]byte("\x00\xff"), lines[number-1][2:]...)
	w.own(settings.State.Journal, bytes.Join(lines, []byte("\n")))
}

// everyCommand has each command of both programs that reads the journal.
func (w *rulesWorld) everyCommand(o *stateWorld) map[string][][]string {
	live, none := w.netlify.live, strings.Repeat("0", 64)
	return map[string][][]string{
		pageTool: {{"check"}, general, append([]string{"plan"}, w.page()...), {"publish", "--functions", "--confirm", none}, {"draft", "--functions", "--confirm", none}, {"rollback"},
			{"resolve", "--live", live}, {"resolve", "--live", live, "--as-served"}, {"adopt", "--live", live}, {"watch", "--scope", "mip"}, watchArgs},
		overlayTool: {{"plan", "--source", "live"}, {"publish", "--confirm-plan", none}, {"draft", "--confirm-plan", none}, {"rollback", "--expect", live, "--to", first},
			{"resolve", "--live", live}, {"resolve", "--live", live, "--as-served"}},
	}
}

// refusedEverywhere says that no command goes on, that each names the way out, and that nothing changes.
func (w *rulesWorld) refusedEverywhere(o *stateWorld, texts ...string) {
	w.t.Helper()
	commands := w.everyCommand(o)
	before, count := tree(w.state("")), len(w.writes())
	for tool, all := range commands {
		for _, args := range all {
			code, out := o.start(tool, args, false)
			for _, text := range texts {
				if code == 0 || !strings.Contains(out, text) {
					w.t.Errorf("%s %v: %d, no %q in %s", tool, args, code, text, out)
				}
			}
			once(w.state(settings.State.Stop))
		}
	}
	after := tree(w.state(""))
	delete(before, settings.State.Lock)
	delete(after, settings.State.Lock)
	if !maps.Equal(before, after) || len(w.writes()) != count {
		w.t.Errorf("something changed: %v, sent %v", slices.Sorted(maps.Keys(after)), w.writes()[count:])
	}
}

// brokenWorld has releases of both programs, the last one live, an entry of each program that is open or in doubt, and a
// kept state with a time that no line names after the damage.
func brokenWorld(t *testing.T) (*rulesWorld, *stateWorld, string) {
	w := newRulesWorld(t)
	guarded := maps.Clone(w.entries)
	guarded["cleaner"] = cleaning(future)
	w.keep(other, guarded) // this line gets lost
	number := len(w.records())
	o := w.asOverlay("mend")
	w.approves("cleaner", guarded["cleaner"])
	w.entries = guarded
	own := first
	d := *w.netlify.deploys[first]
	w.netlify.deploys[first] = &d
	w.keep(first, guarded)
	w.releasedBy(o, overlayTool)
	own = w.releasedBy(o, pageTool)
	w.line(record{Time: time.Now(), Tool: pageTool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: own})
	w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionRollback, State: unclear, Deploy: strings.Repeat("d", 24), Previous: strings.Repeat("e", 24)})
	w.breakLine(number)
	w.breakLine(number + 3)
	return w, o, fmt.Sprintf("lines %d, %d of the journal are damaged", number, number+3)
}

func TestMendJournal(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w, o, reason := brokenWorld(t)
		w.refusedEverywhere(o, reason, "resolve --live DEPLOY --mend-journal")
		old, own := must(os.ReadFile(w.state(settings.State.Journal))), w.netlify.live
		code, out := o.start(tool, []string{"resolve", "--live", own, "--mend-journal"}, false)
		aside := settings.State.WrongStates + "/"
		for _, text := range []string{"ccepted", reason, aside + settings.State.Journal + ".1", other + ".json", aside + other + ".json.1", "function cleaner had to stay until " + future.String()} {
			if code != 0 || !strings.Contains(out, text) {
				t.Errorf("%d, no %q in %s", code, text, out)
			}
		}
		if !bytes.Equal(old, must(os.ReadFile(w.state(aside+settings.State.Journal+".1")))) {
			t.Error("the old journal is not the same in set-aside")
		}
		// Every other line is there, in the old order, and then the one of this resolve.
		var want [][]byte
		for _, line := range bytes.Split(bytes.TrimSpace(old), []byte("\n")) {
			if json.Valid(line) {
				want = append(want, line)
			}
		}
		now := bytes.Split(bytes.TrimSpace(must(os.ReadFile(w.state(settings.State.Journal)))), []byte("\n"))
		if len(now) != len(want)+1 || !slices.EqualFunc(now[:len(want)], want, bytes.Equal) {
			t.Fatalf("%d lines instead of %d and one", len(now), len(want))
		}
		theirs := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		if last := w.lastState(); last.State != accepted || last.Tool != tool || last.Also != theirs || !strings.Contains(last.Note, reason) || !strings.Contains(last.Note, aside+settings.State.Journal+".1") {
			t.Errorf("journal %+v", last)
		}
		w.sound("mended")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
		// The option without a damage is no reason to refuse.
		o.expects(0, "--mend-journal was not needed", tool, "resolve", "--live", own, "--mend-journal")
		if len(w.names(settings.State.WrongStates)) != 2 {
			t.Errorf("set aside: %v", w.names(settings.State.WrongStates))
		}
	})
	// The first line is damaged, so the live deploy has no kept state: it is made from what is served.
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		for number := range len(w.records()) { // records reads no damaged line, so it comes first
			w.breakLine(number + 1)
		}
		o := w.asOverlay("nothing left")
		o.expects(0, "ccepted", tool, "resolve", "--live", first, "--mend-journal")
		w.sound("nothing left")
		if got := w.names(settings.State.WrongStates); !slices.Equal(got, []string{first + ".json.1", settings.State.Journal + ".1"}) {
			t.Errorf("set aside: %v", got)
		}
	})
}

// An end at any step leaves the old journal or the new one, and the same command leads out.
func TestMendingEndsAtEachStep(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		variable := map[string]string{pageTool: "SITEPUB", overlayTool: "OVERLAY"}[tool]
		w, o, _ := brokenWorld(t)
		list := filepath.Join(w.dir, "steps.txt")
		put(list, "")
		o.env = []string{variable + "_STEPS=" + list}
		mend := func(w *rulesWorld) []string { return []string{"resolve", "--live", w.netlify.live, "--mend-journal"} }
		if code, out := o.start(tool, mend(w), tool == pageTool); code != 0 {
			t.Fatal(out)
		}
		steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
		if len(steps) < 6 {
			t.Fatalf("steps: %v", steps)
		}
		for i, step := range steps {
			t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
				t.Parallel()
				w, o, _ := brokenWorld(t)
				old := must(os.ReadFile(w.state(settings.State.Journal)))
				o.env = []string{variable + "_END=" + fmt.Sprint(i+1)}
				if code, out := o.start(tool, mend(w), tool == pageTool); code != -1 {
					t.Fatalf("the program did not end: %d %s", code, out)
				}
				o.env = nil
				if now := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.Equal(now, old) {
					if last := w.lastState(); last.State != accepted || last.Deploy != w.netlify.live { // records also refuses a damaged line
						t.Errorf("neither the old journal nor the new one: %s", now)
					}
				}
				there := false
				for _, dir := range []string{"good", settings.State.WrongStates} {
					there = there || slices.ContainsFunc(w.names(dir), func(name string) bool { return strings.HasPrefix(name, other) })
				}
				if !there {
					t.Error("the state that no line names is gone")
				}
				o.expects(0, "ccepted", tool, mend(w)...)
				w.sound(step)
				if !slices.ContainsFunc(w.names(settings.State.WrongStates), func(name string) bool {
					return strings.HasPrefix(name, settings.State.Journal) && bytes.Equal(old, must(os.ReadFile(w.state(settings.State.WrongStates+"/"+name))))
				}) {
					t.Error("the old journal is not in set-aside")
				}
				w.expect(0, "Fingerprint", general...)
			})
		}
	})
}

// Both programs call the same lines damaged. Otherwise one of them would mend what the other one cannot read. The Python test
// of the same file is in tests/test_kept.py.
func TestSameLines(t *testing.T) {
	var all struct {
		Cases []struct {
			Name, Line, Hex string
			Good            bool
		}
	}
	check(json.Unmarshal(must(os.ReadFile("testdata/journal-lines.json")), &all))
	for _, one := range all.Cases {
		line := []byte(one.Line)
		if one.Hex != "" {
			line = must(hex.DecodeString(one.Hex))
		}
		if _, _, lost := readJournal(append(line, '\n')); (len(lost) == 0) != one.Good {
			t.Errorf("%s: damaged %v: %s", one.Name, lost, line)
		}
	}
	t.Logf("%d lines", len(all.Cases))
}

// A line has a time in the future. Only a person can say that the clock is right now, and only if it is.
func TestClockIsRight(t *testing.T) {
	const reason = "the clock is before the last line of the journal"
	both(t, func(t *testing.T, tool string) {
		begin := func() (*rulesWorld, *stateWorld, []string) {
			w := newRulesWorld(t)
			o := w.asOverlay("clock")
			w.releasedBy(o, tool)
			w.line(record{Time: time.Now().Add(48 * time.Hour), Tool: tool, Action: actionDraft, State: started})
			w.line(record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started}) // it does not matter that a later line is right
			return w, o, []string{"resolve", "--live", w.netlify.live, "--clock-is-right"}
		}
		w, o, args := begin()
		w.commit(example("")) // so that watch has something to do
		commands := w.everyCommand(o)
		for other, all := range commands {
			for _, command := range all {
				if command[0] == "check" || command[0] == "adopt" || command[0] == "publish" && other == pageTool || command[0] == "draft" && other == pageTool {
					continue // they end earlier, or do not need a clock
				}
				if other != tool && (command[0] == "rollback" || command[0] == "resolve") {
					continue // it is not its release, and nothing is open
				}
				if code, out := o.start(other, command, false); code == 0 || !strings.Contains(out, reason) || !strings.Contains(out, "resolve --live DEPLOY --clock-is-right") {
					if command[0] != "resolve" { // without an option, nothing is open
						t.Errorf("%s %v: %d %s", other, command, code, out)
					}
				}
				once(w.state(settings.State.Stop))
			}
		}
		// The clock of the hosting service says something else.
		shift := func(by time.Duration) {
			w.netlify.hook = func(rw http.ResponseWriter, _ *http.Request, _ func()) bool {
				rw.Header().Set("Date", time.Now().Add(by).UTC().Format(http.TimeFormat))
				return false
			}
		}
		lines := len(w.records())
		for _, by := range []time.Duration{3 * time.Minute, -3 * time.Minute, 48 * time.Hour} {
			shift(by)
			o.expects(1, "correct the clock", tool, args...)
		}
		w.netlify.hook = func(rw http.ResponseWriter, _ *http.Request, _ func()) bool {
			rw.Header()["Date"] = nil
			return false
		}
		o.expects(1, "does not say what time it is", tool, args...)
		if len(w.records()) != lines {
			t.Errorf("journal %+v", w.records()[lines:])
		}
		shift(time.Minute)
		o.expects(0, "ccepted", tool, args...)
		w.netlify.hook = nil
		if last := w.lastState(); last.State != accepted || !last.ClockIsRight || !strings.Contains(last.Note, "clock") {
			t.Errorf("journal %+v", last)
		}
		w.sound("clock")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
		o.expects(0, "--clock-is-right was not needed", tool, args...)
		if w.lastState().ClockIsRight {
			t.Error("a word that was not needed is in the journal")
		}
		// It counts for the lines before. A later one in the future needs a new word.
		w.line(record{Time: time.Now().Add(time.Hour), Tool: tool, Action: actionDraft, State: started})
		w.expect(1, reason, general...)
		o.expects(1, reason, overlayTool, "plan", "--source", "live")

		// Nobody waits for an entry with a time in the future; for one of a moment ago, everybody does.
		for at, code := range map[time.Duration]int{48 * time.Hour: 0, -time.Minute: 1} {
			w := newRulesWorld(t)
			o := w.asOverlay("open")
			o.wait = "1h"
			w.line(record{Time: time.Now().Add(at), Tool: tool, Action: actionPublish, State: started, Previous: first})
			w.line(record{Time: time.Now().Add(48 * time.Hour), Tool: tool, Action: actionDraft, State: started})
			o.expects(1, reason, tool, "resolve", "--live", first)
			o.expects(code, map[int]string{0: "ccepted", 1: "again"}[code], tool, "resolve", "--live", first, "--clock-is-right")
		}
	})
	// A later run closes nothing with a wrong clock: it would not know whether a request can still have an effect.
	w := newRulesWorld(t)
	w.line(record{Time: time.Now().Add(time.Hour), Tool: pageTool, Action: actionPublish, State: started, Previous: first})
	w.set("times", "unclearWait", "0s")
	w.expect(3, reason, watchArgs...)
	w.lift()
	w.expect(1, reason, "rollback")
	if last := w.lastState(); last.State != started {
		t.Errorf("journal %+v", last)
	}
	o := w.asOverlay("open rollback")
	w = newRulesWorld(t)
	o = w.asOverlay("open rollback")
	own := w.releasedBy(o, overlayTool)
	w.line(record{Time: time.Now().Add(time.Hour), Tool: overlayTool, Action: actionRollback, State: started, Deploy: own, Previous: first})
	o.expects(1, reason, overlayTool, "rollback", "--expect", own, "--to", first)
	if last := w.lastState(); last.State != started {
		t.Errorf("journal %+v", last)
	}
	// Whole seconds: the two programs write their times differently.
	for _, now := range []time.Duration{0, 999 * time.Millisecond} {
		second := time.Now().Truncate(time.Second)
		a := &app{}
		if err := a.checkClock([]record{{Time: second.Add(999 * time.Millisecond)}}, second.Add(now)); err != nil {
			t.Errorf("%v: %v", now, err)
		}
		if err := a.checkClock([]record{{Time: second.Add(time.Second)}, {Time: second}}, second.Add(now)); err == nil {
			t.Errorf("%v: a line of the next second counts as past", now)
		}
	}
}

// It does not matter which line is damaged: releases of both programs, one on top of the other, and the first line, too.
func TestAnyDamagedLine(t *testing.T) {
	begin := func(t *testing.T, name string) *stateWorld {
		w, args := newStateWorld(t, scenario{name: "any line", tool: pageTool, prepare: secondRelease}, name)
		w.mustRun(overlayTool, w.publishOverlay()...)
		w.mustRun(pageTool, args...)
		w.mustRun(overlayTool, w.publishOverlay()...)
		w.calm()
		return w
	}
	for number := range len(begin(t, "count").records()) {
		t.Run(fmt.Sprint(number+1), func(t *testing.T) {
			t.Parallel()
			w := begin(t, fmt.Sprint("line ", number+1))
			w.breakLine(number + 1)
			w.leadOut(w.name)
		})
	}
}

// The live deploy changes while resolve or adopt compares it, or nobody can say any more which one is live. Then nothing is
// changed on the disk, and a person has to look again.
func TestLiveChangesDuringResolve(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for name, begin := range map[string]func(w *rulesWorld, o *stateWorld) []string{
			"resolve": func(w *rulesWorld, o *stateWorld) []string {
				w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: first})
				return nil
			},
			"claim": func(w *rulesWorld, o *stateWorld) []string {
				w.releasedBy(o, tool)
				_, set := w.journalRecord()
				set(func(r *record) { r.State, r.Deploy = started, "" })
				return nil
			},
			"mend": func(w *rulesWorld, o *stateWorld) []string {
				w.keep(other, w.entries)
				w.breakLine(len(w.records()))
				return []string{"--mend-journal"}
			},
			"damaged state": func(w *rulesWorld, o *stateWorld) []string {
				w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: first})
				o.truncate("")
				return nil
			},
		} {
			for _, answers := range []bool{true, false} {
				w := newRulesWorld(t)
				o := w.asOverlay(name)
				more := begin(w, o)
				check(os.RemoveAll(w.state("packages")))
				live := w.netlify.live
				d := *w.netlify.deploys[live]
				w.netlify.deploys[strings.Repeat("9", 24)] = &d
				changed, before := false, tree(w.state(""))
				w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, _ func()) bool {
					if strings.HasSuffix(r.URL.Path, "/deploys/"+live) {
						changed = true
						if answers {
							w.netlify.live = strings.Repeat("9", 24)
						}
					}
					if changed && !answers && strings.HasSuffix(r.URL.Path, "/sites/"+siteID) {
						rw.WriteHeader(http.StatusBadGateway)
						return true
					}
					return false
				}
				code, out := o.start(tool, append([]string{"resolve", "--live", live}, more...), false)
				w.netlify.hook = nil
				after := tree(w.state(""))
				delete(before, settings.State.Lock)
				delete(after, settings.State.Lock)
				if code != 1 || !changed || !maps.Equal(before, after) || answers && !strings.Contains(out, strings.Repeat("9", 24)) {
					t.Errorf("%s, answers %v: %d %s\n%v instead of %v", name, answers, code, out, slices.Sorted(maps.Keys(after)), slices.Sorted(maps.Keys(before)))
				}
			}
		}
	})
	w := newRulesWorld(t)
	d := *w.netlify.deploys[first]
	w.netlify.deploys[other], w.netlify.live = &d, other
	before := tree(w.state(""))
	w.netlify.hook = func(_ http.ResponseWriter, r *http.Request, _ func()) bool {
		if strings.HasSuffix(r.URL.Path, "/deploys/"+other) {
			w.netlify.live = first
		}
		return false
	}
	w.expect(1, first, "adopt", "--live", other)
	after := tree(w.state(""))
	delete(before, settings.State.Lock)
	delete(after, settings.State.Lock)
	if !maps.Equal(before, after) {
		t.Errorf("adopt: %v", slices.Sorted(maps.Keys(after)))
	}
}

// The clock of the reader is a little behind, in the same second as an open release: nobody says that the clock is wrong, so
// the wait holds in both programs.
func TestWaitInTheSameSecond(t *testing.T) {
	w := newRulesWorld(t)
	w.set("times", "unclearWait", "30m")
	w.write()
	now := time.Now().UTC().Truncate(time.Second)
	entry := record{Time: now.Add(850 * time.Millisecond), Tool: pageTool, Action: actionPublish, State: started, Previous: first}
	w.line(entry)
	before := must(os.ReadFile(w.state(settings.State.Journal)))
	cmd := exec.Command("python3", "-B", "-c", `import datetime, runpy, sys; root, when, *args = sys.argv[1:]; sys.path.insert(0, root); from tools import kept
kept.now = lambda: datetime.datetime.fromisoformat(when)
sys.argv = [root + '/cmd/sitepub/testdata/overlay_tool.py', root, *args]; runpy.run_path(sys.argv[0])`,
		must(filepath.Abs("../..")), now.Format(time.RFC3339), w.file("publisher.json"), "resolve", "--live", first, "--host", w.file("host.json"))
	cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + filepath.Join(w.dir, "home")}
	if out, err := cmd.CombinedOutput(); err == nil || !strings.Contains(string(out), "can still have an effect") || !bytes.Equal(before, must(os.ReadFile(w.state(settings.State.Journal)))) {
		t.Errorf("%v %s", err, out)
	}
	a := &app{config: must(loadWorld(w.world))}
	for time.Now().Nanosecond() > 100e6 { // so that the entry is ahead of the clock, and still in the same second
		time.Sleep(time.Millisecond)
	}
	entry.Time = time.Now().Truncate(time.Second).Add(999 * time.Millisecond)
	if err := a.tooEarly(&entry, first); err == nil {
		t.Error("sitepub does not wait")
	}
}
