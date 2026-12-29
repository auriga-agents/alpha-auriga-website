package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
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
	if strings.Contains(texts[len(texts)-1], "--new-journal") { // see TestRollbackAboveTheLimit
		for tool, all := range commands {
			commands[tool] = slices.DeleteFunc(all, func(args []string) bool { return args[0] == "rollback" })
		}
	}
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
		aside, moved := settings.State.WrongStates+"/", filepath.Base(w.state("good/"+other+".json"))
		code, out := o.start(tool, []string{"resolve", "--live", own, "--mend-journal"}, false)
		for _, text := range []string{"ccepted", reason, aside + settings.State.Journal + ".1", moved, aside + moved + ".1", "function cleaner had to stay until " + future.String()} {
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
		if len(w.names(settings.State.WrongStates)) != 2 { // the journal and the state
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
				code, ended := o.start(tool, mend(w), tool == pageTool)
				if code != -1 {
					t.Fatalf("the program did not end: %d %s", code, ended)
				}
				o.env = nil
				mended := !bytes.Equal(old, must(os.ReadFile(w.state(settings.State.Journal))))
				if now := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.Equal(now, old) {
					if last := w.lastState(); last.State != accepted || last.Deploy != w.netlify.live { // records also refuses a damaged line
						t.Errorf("neither the old journal nor the new one: %s", now)
					}
				}
				moved := slices.ContainsFunc(w.names(settings.State.WrongStates), func(name string) bool { return strings.HasPrefix(name, other) })
				if moved && (!strings.Contains(ended, other) || !strings.Contains(ended, "function cleaner had to stay until "+future.String())) {
					t.Errorf("the state is moved, and nobody has heard of its time: %s", ended)
				}
				there := false
				for _, dir := range []string{"good", settings.State.WrongStates} {
					there = there || slices.ContainsFunc(w.names(dir), func(name string) bool { return strings.HasPrefix(name, other) })
				}
				if !there {
					t.Error("the state that no line names is gone")
				}
				again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool] // the other program goes on, and says it, too
				code, out := o.start(again, mend(w), false)
				if note := w.lastState().Note; code != 0 || !mended && (!strings.Contains(out, "function cleaner had to stay until "+future.String()) || !strings.Contains(note, "cleaner")) {
					t.Errorf("%d %s\n%s", code, out, note)
				}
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
		Journals []struct {
			Name, Text string
			Damaged    []int
			Behind     int // the first line without a check behind a damaged one of which nobody can say that it had one
		}
	}
	check(json.Unmarshal(must(os.ReadFile("testdata/journal-lines.json")), &all))
	for _, one := range all.Cases {
		line := []byte(one.Line)
		if one.Hex != "" {
			line = must(hex.DecodeString(one.Hex))
		}
		if _, _, lost := settings.readJournal(append(line, '\n')); (len(lost) == 0) != one.Good {
			t.Errorf("%s: damaged %v: %s", one.Name, lost, line)
		}
	}
	for _, one := range all.Journals {
		if _, _, lost := settings.readJournal([]byte(one.Text)); !slices.Equal(lost, one.Damaged) {
			t.Errorf("%s: damaged %v instead of %v", one.Name, lost, one.Damaged)
		}
		if behind := settings.behindDamage([]byte(one.Text), one.Damaged); behind != one.Behind {
			t.Errorf("%s: behind it %d instead of %d", one.Name, behind, one.Behind)
		}
	}
	t.Logf("%d lines, %d journals", len(all.Cases), len(all.Journals))
}

// A journal in the form of the real one at the switch: 45 lines of the older programs, then the new ones. The first new line ends the
// old ones, also if it is damaged. One old line that is damaged takes none of the others along.
func TestOldLinesEndAtTheFirstNewOne(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		id := func(number int) string { return fmt.Sprintf("%024x", 0xf000+number) }
		plain := func(r record) []byte { r.Time = time.Now().UTC().Add(-240 * time.Hour); return must(json.Marshal(r)) }
		var old [][]byte
		for number := range 15 {
			line := record{Tool: pageTool, Action: actionDraft, State: started, Previous: id(number), Print: strings.Repeat("a", 64), Scope: "x", Files: map[string]string{"/x.html": "1"}}
			if number%3 == 2 {
				line = record{Tool: overlayTool, Action: actionPublish, State: created, Previous: id(number), Deploy: id(number + 1), Print: strings.Repeat("a", 64)}
			}
			old = append(old, plain(line))
			line.Action, line.State = actionPublish, started
			old = append(old, plain(line))
			line.State, line.Deploy = live, id(number+1)
			old = append(old, plain(line))
		}
		draft := must((record{Time: time.Now().UTC(), Tool: pageTool, Action: actionDraft, State: started}).line())
		digit, name := bytes.Clone(draft), bytes.Replace(draft, []byte(`"sum"`), []byte(`"sun"`), 1)
		digit[len(digit)-3] ^= 1
		late := plain(record{Tool: pageTool, Action: actionPublish, State: live, Deploy: other, Previous: first, Commit: strings.Repeat("d", 64), Scope: "mip", Files: map[string]string{mipPrefix + "index.html": "x"}})
		for _, one := range []struct {
			name   string
			damage int // the number of an old line
			more   [][]byte
			says   string
			late   bool // the line behind it is still there afterwards
		}{
			{"another digit", 0, [][]byte{digit, late}, "lines 46, 47 of the journal are damaged;", false},
			{"another name of the check", 0, [][]byte{name, late}, "lines 46, 47 of the journal are damaged;", false},
			{"half a line", 0, [][]byte{draft[:40], late}, "line 46 of the journal is damaged; line 47 behind it has no check of its bytes", true},
			{"an old line", 10, nil, "line 10 of the journal is damaged; line 11 behind it has no check of its bytes", false},
			{"the last old line", 45, nil, "line 45 of the journal is damaged; look", false},
		} {
			w := newRulesWorld(t)
			o := w.asOverlay(one.name)
			world := must(os.ReadFile(w.state(settings.State.Journal)))
			lines := slices.Clone(old)
			if one.damage > 0 {
				lines[one.damage-1] = lines[one.damage-1][:50]
			}
			w.own(settings.State.Journal, append(append(bytes.Join(append(lines, one.more...), []byte("\n")), '\n'), world...))
			for program, args := range map[string][]string{pageTool: {"check"}, overlayTool: {"plan", "--source", "live"}} {
				o.expects(1, one.says, program, args...)
			}
			o.expects(0, strings.TrimSuffix(one.says, " look"), tool, "resolve", "--live", first, "--mend-journal")
			if note := w.lastState().Note; !strings.Contains(note, strings.TrimSuffix(one.says, " look")) {
				t.Errorf("%s: the note says %s", one.name, note)
			}
			left := must(os.ReadFile(w.state(settings.State.Journal)))
			for number, line := range old {
				if bytes.Contains(left, line) == (number+1 == one.damage) {
					t.Errorf("%s: line %d", one.name, number+1)
				}
			}
			if bytes.Contains(left, late) != one.late {
				t.Errorf("%s: the late line without a check: %s", one.name, left)
			}
			if !one.late { // its commit is none of the branch, so watch would refuse
				w.expect(0, "Nothing new", watchArgs...)
				w.sound(one.name)
			}
		}
	})
}

// A history with every kind of line that the two programs write. Whatever byte of a line changes, both readers call the line
// damaged: no damage gives a line another meaning.
func TestEveryByteCounts(t *testing.T) {
	w := newRulesWorld(t)
	o := w.asOverlay("bytes")
	w.commit(finished())
	o.mustRun(pageTool, watchArgs...)
	before := w.netlify.live
	o.mustRun(overlayTool, o.publishOverlay()...)
	o.mustRun(overlayTool, "rollback", "--expect", w.netlify.live, "--to", before)
	o.mustRun(pageTool, "rollback")
	w.lift()
	o.another()
	for _, tool := range []string{pageTool, overlayTool} {
		w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: first})
		o.mustRun(tool, "resolve", "--live", first, "--as-served")
	}
	overlay := o.publishOverlay()[1:3]
	_, out := o.start(overlayTool, append([]string{"plan"}, overlay...), false)
	o.mustRun(overlayTool, append(append([]string{"draft"}, overlay...), "--confirm-plan", regexpFind(out, `"planSha256": "([0-9a-f]{64})"`))...)
	kinds := map[string]bool{}
	for _, r := range w.records() {
		kinds[r.Tool+" "+r.Action+" "+r.State] = true
	}
	for _, kind := range []string{"publish started", "publish created", "publish live", "rollback started", "rollback rolled-back", "resolve accepted", "draft started", "draft created", "draft done"} {
		for _, tool := range []string{pageTool, overlayTool} {
			if !kinds[tool+" "+kind] && (tool == overlayTool || kind != "draft created" && kind != "draft done") { // sitepub writes one line for a draft
				t.Errorf("no line %s %s in %v", tool, kind, slices.Sorted(maps.Keys(kinds)))
			}
		}
	}
	lines := bytes.SplitAfter(must(os.ReadFile(w.state(settings.State.Journal))), []byte("\n"))
	lines = lines[:len(lines)-1]
	from := 0
	for !bytes.Contains(lines[from], []byte(`,"sum":"`)) {
		from++
	}
	lines = lines[from:]
	places := 0
	for number, line := range lines {
		alone := number == len(lines)-1
		for at, old := range line {
			for _, other := range []byte{old ^ 1, old ^ ' ', ' ', '"', '\n'} {
				if other == old {
					continue
				}
				changed := bytes.Clone(line)
				changed[at] = other
				if !alone {
					changed = append(changed, lines[number+1]...)
				}
				if records, _, lost := settings.readJournal(changed); len(lost) == 0 {
					t.Fatalf("line %d, byte %d, %q: %+v\n%s", number+1, at, other, records, changed)
				}
			}
			places++
		}
		// Only its last byte is missing: damage. More is missing: it can be the beginning of a line, as an end of the program leaves it.
		for size := range len(line) {
			if _, _, lost := settings.readJournal(line[:size]); (len(lost) == 1) != (size == len(line)-1) {
				t.Fatalf("line %d, the first %d of %d bytes: %v", number+1, size, len(line), lost)
			}
		}
	}
	file := filepath.Join(w.dir, "lines")
	check(os.WriteFile(file, bytes.Join(lines, nil), 0o600))
	python := exec.Command("python3", "-B", "-c", `import sys; sys.path.insert(0, sys.argv[1]); from tools import deploy
lines, places = open(sys.argv[2], 'rb').read().splitlines(True), 0
for number, line in enumerate(lines):
    after = b''.join(lines[number + 1:number + 2])
    for at, old in enumerate(line):
        for other in {old ^ 1, old ^ 32, 32, 34, 10} - {old}:
            changed = line[:at] + bytes([other]) + line[at + 1:] + after
            if not deploy.read_journal(changed)[2]:
                sys.exit(f'line {number + 1}, byte {at}: {changed}')
        places += 1
    for size in range(len(line)):
        if (len(deploy.read_journal(line[:size])[2]) == 1) != (size == len(line) - 1):
            sys.exit(f'line {number + 1}, the first {size} bytes')
print(places)`, must(filepath.Abs("../..")), file)
	if out, err := python.CombinedOutput(); err != nil || strings.TrimSpace(string(out)) != fmt.Sprint(places) {
		t.Errorf("tools/deploy.py: %v %s, and not %d places", err, out, places)
	}
	t.Logf("%d lines, %d places", len(lines), places)
}

// The line of a request that is on its way loses its last byte. It is there as a whole, so nobody may take it for one that was
// never written: with it, the time of the request would be gone. A person mends it, and only when nothing can come any more.
func TestLineWithoutItsEnd(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("the last byte")
		w.commit(finished())
		var sent []byte // the journal at the moment of the request for production
		creates := 0
		w.netlify.hook = func(rw http.ResponseWriter, r *http.Request, answer func()) bool {
			if isCreate(r) {
				if creates++; creates == 2 {
					sent = must(os.ReadFile(w.state(settings.State.Journal)))
					rw.WriteHeader(http.StatusBadGateway)
					return true
				}
			}
			return false
		}
		o.expects(3, "no clear result of the release", pageTool, watchArgs...)
		w.netlify.hook = nil
		once(w.state(settings.State.Stop))
		w.own(settings.State.Journal, sent)
		if last := w.lastState(); last.Action != actionPublish || last.State != started || last.Good == "" {
			t.Fatalf("journal %+v", last)
		}
		w.own(settings.State.Journal, sent[:len(sent)-1])
		o.wait = "30m"
		w.refusedEverywhere(o, "of the journal is damaged", "resolve --live DEPLOY --mend-journal")
		mend := []string{"resolve", "--live", first, "--mend-journal"}
		o.expects(1, "a damaged line can be from a request that can still have an effect", tool, mend...)
		if !bytes.Equal(must(os.ReadFile(w.state(settings.State.Journal))), sent[:len(sent)-1]) {
			t.Error("the journal has changed")
		}
		w.writtenAt(time.Now().Add(-31 * time.Minute))
		o.expects(0, "ccepted", tool, mend...)
		w.sound("mended")
	})
	// It happens while a run goes on. That run has read everything already, and it cuts nothing off.
	w := newRulesWorld(t)
	w.asOverlay("in a run")
	w.write()
	a := &app{config: must(loadConfig(w.file("publisher.json"), w.file("host.json"))), out: &w.out}
	data := must(os.ReadFile(w.state(settings.State.Journal)))
	w.own(settings.State.Journal, data[:len(data)-1])
	line := must((record{Time: time.Now().UTC(), Tool: pageTool, Action: actionDraft, State: started}).line())
	check(a.appendLine(line))
	if got := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.Equal(got, append(append(data, line...), '\n')) || !strings.Contains(w.out.String(), "had lost its end") {
		t.Errorf("%s\n%s", got, w.out.String())
	}
}

// Enki's cases: one other letter in a name or in a tool makes a line damaged, and never one with another meaning.
func TestOneOtherLetter(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, one := range [][2]string{{`"good":`, `"goof":`}, {`"time":`, `"tine":`}, {`"tool":"sitepub"`, `"tool":"sitepuc"`}, {`"sum":`, `"sun":`}} {
			w := newRulesWorld(t)
			o := w.asOverlay(one[1])
			w.releasedBy(o, pageTool)
			_, set := w.journalRecord()
			set(func(r *record) { r.State = created })
			w.netlify.live = first
			o.wait = "30m"
			o.expects(1, map[string]string{pageTool: "try again in", overlayTool: "can still have an effect"}[tool], tool, "resolve", "--live", first, "--as-served")
			data := must(os.ReadFile(w.state(settings.State.Journal)))
			at := bytes.LastIndex(data, []byte(one[0]))
			copy(data[at:], one[1])
			w.own(settings.State.Journal, data)
			w.refusedEverywhere(o, "of the journal is damaged", "resolve --live DEPLOY --mend-journal")
		}
	})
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

// It does not matter which line is damaged: releases of both programs, one on top of the other, and the first line, too. The
// same after a release that a person accepted as it is served, after a rollback, and with two states of the same deploy.
func TestAnyDamagedLine(t *testing.T) {
	asServed := func(w *stateWorld, tool string) {
		w.another()
		w.mustRun(tool, "resolve", "--live", w.netlify.live, "--as-served")
	}
	for name, history := range map[string]func(w *stateWorld, args []string){
		"releases": func(w *stateWorld, args []string) {
			w.mustRun(overlayTool, w.publishOverlay()...)
			w.mustRun(pageTool, args...)
			w.mustRun(overlayTool, w.publishOverlay()...)
		},
		"as served": func(w *stateWorld, args []string) {
			w.mustRun(pageTool, args...)
			asServed(w, pageTool)
			w.mustRun(overlayTool, w.publishOverlay()...)
		},
		"rollback": func(w *stateWorld, args []string) {
			w.mustRun(pageTool, args...)
			w.mustRun(pageTool, "rollback")
			w.lift()
			before := w.netlify.live
			w.mustRun(overlayTool, w.publishOverlay()...)
			w.mustRun(overlayTool, "rollback", "--expect", w.netlify.live, "--to", before)
		},
		"accepted twice": func(w *stateWorld, args []string) {
			w.mustRun(overlayTool, w.publishOverlay()...)
			asServed(w, pageTool)
			w.netlify.deploys[w.netlify.live].Files["/another.html"] = fileDigest([]byte("Not planned"))
			w.mustRun(overlayTool, "resolve", "--live", w.netlify.live, "--as-served")
			w.mustRun(pageTool, args...)
		},
	} {
		begin := func(t *testing.T, context string) *stateWorld {
			w, args := newStateWorld(t, scenario{name: "any line, " + name, tool: pageTool, prepare: secondRelease}, context)
			history(w, args)
			w.calm()
			return w
		}
		for number := range len(begin(t, "count").records()) {
			t.Run(fmt.Sprint(name, " ", number+1), func(t *testing.T) {
				t.Parallel()
				w := begin(t, fmt.Sprint("line ", number+1))
				w.breakLine(number + 1)
				w.leadOut(w.name)
			})
		}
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

// A line that can be read and lacks the field that names its state would survive every repair, and stop every plan.
func TestMendALineWithoutItsDeploy(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, field := range []string{"deploy", "manifest"} {
			w := newRulesWorld(t)
			o := w.asOverlay("without a field")
			data := string(must(os.ReadFile(w.state(settings.State.Journal))))
			w.own(settings.State.Journal, []byte(strings.Replace(data, `"`+field+`":`, `"`+field[:3]+`x":`, 1)))
			w.breakLine(2)
			w.refusedEverywhere(o, "lines 1, 2 of the journal are damaged")
			o.expects(0, "ccepted", tool, "resolve", "--live", first, "--mend-journal")
			w.sound(field)
			w.expect(0, "Fingerprint", general...)
			o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
		}
	})
}

// The net under the repair: a new journal that the next run could not use never takes the place of the old one.
func TestNewJournalIsReadBefore(t *testing.T) {
	good := func(w *rulesWorld) []byte { return must(os.ReadFile(w.state(settings.State.Journal))) }
	for name, damage := range map[string]func(w *rulesWorld) []byte{
		"right":                       good,
		"a damaged line":              func(w *rulesWorld) []byte { return append(good(w), "x\n"...) },
		"no state of the live deploy": func(w *rulesWorld) []byte { return []byte("\n") },
		"a damaged state":             func(w *rulesWorld) []byte { check(os.Truncate(w.state("good/"+first+".json"), 30)); return good(w) },
		"another damaged state": func(w *rulesWorld) []byte {
			w.keep(other, w.entries)
			check(os.Truncate(w.state("good/"+other+".json"), 30))
			return good(w)
		},
		"an open entry": func(w *rulesWorld) []byte {
			w.line(record{Time: time.Now(), Tool: overlayTool, Action: actionPublish, State: started, Previous: first})
			return good(w)
		},
		"a time in the future": func(w *rulesWorld) []byte {
			w.line(record{Time: time.Now().Add(time.Hour), Tool: overlayTool, Action: actionDraft, State: started})
			return good(w)
		},
	} {
		w := newRulesWorld(t)
		data := damage(w)
		a := &app{config: must(loadWorld(w.world)), out: io.Discard, netlify: &netlify{}}
		a.netlify.config = a.config
		if err := a.readAgain(data, first, true); (err == nil) != (name == "right") {
			t.Errorf("%s: %v", name, err)
		}
		file := filepath.Join(w.dir, "new journal")
		check(os.WriteFile(file, data, 0o600))
		out := string(python(t, fmt.Sprintf(`import json; from tools import deploy; from pathlib import Path
deploy.SETTINGS.update(json.loads(Path(%q).read_text()))
try:
    deploy.read_again(json.loads(Path(%q).read_text()), Path(%q).read_bytes(), %q, True)
    print('right')
except deploy.Refusal as error:
    print(error)`, w.written("publisher.json"), w.written("host.json"), file, first)))
		if (strings.TrimSpace(out) == "right") != (name == "right") {
			t.Errorf("%s: tools/deploy.py: %s", name, out)
		}
	}
	// Such a journal does not go to its place.
	w := newRulesWorld(t)
	a := &app{config: must(loadWorld(w.world)), out: io.Discard, netlify: &netlify{}}
	a.netlify.config = a.config
	before := good(w)
	a.held = &draft{old: before, lines: [][]byte{[]byte("x")}, lost: []int{1}}
	if err := a.endDraft(first, true); err == nil || !bytes.Equal(before, good(w)) {
		t.Errorf("%v %s", err, good(w))
	}
}

// A release was accepted as it was served, and a later one was built on it. Then exactly the line with that word is lost.
// That a later one was built on it says that it was good, and nothing about its content: nobody may take the planned bytes
// for the served ones. What is live comes from the state of the later release, and a person reads that.
func TestInferredReleaseHasNoContent(t *testing.T) {
	for _, history := range []string{"as served", "with a rollback", "as planned"} {
		t.Run(history, func(t *testing.T) {
			both(t, func(t *testing.T, tool string) {
				w := newRulesWorld(t)
				o := w.asOverlay("inferred")
				commit := w.commit(finished())
				o.mustRun(pageTool, watchArgs...)
				own := w.netlify.live
				_, set := w.journalRecord()
				set(func(r *record) { r.State = created })
				d := w.netlify.deploys[own]
				name := finishedPage
				if d.Files[name] == "" {
					t.Fatalf("no %s in %v", name, slices.Sorted(maps.Keys(d.Files)))
				}
				if history != "as planned" {
					served := append(slices.Clone(w.netlify.bytes[d.Files[name]]), ' ')
					d.Files[name] = fileDigest(served)
					w.netlify.bytes[d.Files[name]] = served
				}
				o.mustRun(pageTool, "resolve", "--live", own, "--as-served")
				lost := len(w.records())
				if history == "with a rollback" {
					o.mustRun(overlayTool, o.publishOverlay()...)
					o.mustRun(overlayTool, "rollback", "--expect", w.netlify.live, "--to", own)
				}
				o.mustRun(overlayTool, o.publishOverlay()...)
				w.expect(0, "are correct", "check")
				watch := func() string { // a report with other bytes is not what the branch says; without a doubt watch is content
					t.Helper()
					if history == "as planned" {
						return w.expect(0, "Nothing new", "watch", "--scope", "mip")
					}
					return w.expect(3, name+" has another source than the live one; release "+own+" is not live as it was planned", "watch", "--scope", "mip")
				}
				watch()
				w.breakLine(lost)
				later := w.netlify.live
				o.expects(0, "ccepted", tool, "resolve", "--live", later, "--mend-journal")
				var found record
				for _, r := range operations(w.records()) {
					if r.Deploy == own && r.Action == actionPublish {
						found = r
					}
				}
				if found.State != live || !found.inferred || found.Good != "" || found.Manifest != "" || found.Settings != "" || slices.ContainsFunc(slices.Collect(maps.Values(found.Files)), func(digest string) bool { return digest != "" }) {
					t.Errorf("the entry has a content: %+v", found)
				}
				const words = "what is live comes from the kept state"
				for _, args := range [][]string{{"check"}, {"check", "--all"}, {"watch", "--scope", "mip"}, append([]string{"plan"}, w.page()...)} {
					out := ""
					if args[0] == "watch" {
						out = watch()
					} else {
						out = w.expect(0, "", args...)
					}
					if !strings.Contains(out, "The content of release "+own+" is not known") || !strings.Contains(out, words) {
						t.Errorf("%v does not say it: %s", args, out)
					}
				}
				o.expects(0, "The content of release "+own+" is not known", overlayTool, "plan", "--source", "live")
				// A change of a file that this release brought is still seen.
				changed := w.netlify.deploys[later]
				old := changed.Files[name]
				changed.Files[name] = fileDigest([]byte("x"))
				w.expect(1, "other files than its kept state", "check")
				changed.Files[name] = old
				w.netlify.public = func(file string, data []byte) []byte {
					if file == name {
						return append(slices.Clone(data), '!')
					}
					return data
				}
				w.expect(1, "other bytes than planned", "check")
				w.netlify.public = nil
				// It is live again, by hand: a person accepts it, and from then on its content is known.
				w.netlify.live = own
				w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: later})
				o.expects(0, "ccepted", tool, "resolve", "--live", own)
				w.sound("accepted again")
				for _, r := range operations(w.records()) {
					if r.Deploy == own && r.Files[strings.TrimPrefix(name, "/")] == "" && r.Files[name] == "" {
						t.Errorf("a file of it has no digest: %v", r.Files)
					}
				}
				if out := w.expect(0, "are correct", "check"); strings.Contains(out, "is not known") {
					t.Errorf("its content is known now: %s", out)
				}
				// A person puts the report of the branch back, and then watch is content.
				if history != "as planned" {
					watch()
					w.release("--commit", commit, "--page", finishedFile)
				}
				w.expect(0, "Nothing new", watchArgs...)
			})
		})
	}
}

// The journal has a limit of its own. From a share of it on both programs say so, and at the limit no command goes on except
// the one that begins a new journal: with the lines that still count, and the whole old one stays in set-aside.
func TestJournalIsFull(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		limit, anew := settings.Limits.Journal/shrunk, func(w *rulesWorld) []string { return []string{"resolve", "--live", w.netlify.live, "--new-journal"} }
		begin := func(size int) (*rulesWorld, *stateWorld) {
			w := newRulesWorld(t)
			o := w.asOverlay("full")
			w.releasedBy(o, overlayTool)
			w.releasedBy(o, pageTool)
			w.fillTo(size)
			return w, o
		}
		share := limit / 100 * settings.Limits.JournalShare
		full := fmt.Sprintf("of %d bytes", limit)
		for size, says := range map[int]bool{share - 5000: false, share + 5000: true, limit: true} {
			w, o := begin(size)
			for program, args := range map[string][]string{pageTool + " check": {"check"}, pageTool + " watch": {"watch", "--scope", "mip"}, overlayTool + " plan": {"plan", "--source", "live"}} {
				program, _, _ = strings.Cut(program, " ")
				if code, out := o.start(program, args, false); code != 0 || says != (strings.Contains(out, full) && strings.Contains(out, "resolve --live DEPLOY --new-journal")) {
					t.Errorf("%d bytes, %s %v: %d %s", size, program, args, code, out)
				}
			}
			if !says {
				old := len(w.records())
				o.expects(0, "--new-journal was not needed", tool, anew(w)...)
				if len(w.records()) != old+1 || len(w.names(settings.State.WrongStates)) > 0 {
					t.Error("a new journal without a reason")
				}
			}
		}
		w, o := begin(limit + 1)
		w.refusedEverywhere(o, fmt.Sprintf("the journal has %d bytes, and %d are possible", limit+1, limit), "resolve --live DEPLOY --new-journal")
		old, before := must(os.ReadFile(w.state(settings.State.Journal))), w.records()
		o.expects(0, settings.State.WrongStates+"/"+settings.State.Journal+".1", tool, anew(w)...)
		if !bytes.Equal(old, must(os.ReadFile(w.state(settings.State.WrongStates+"/"+settings.State.Journal+".1")))) || len(w.names(settings.State.WrongStates)) != 1 {
			t.Errorf("set aside: %v", w.names(settings.State.WrongStates))
		}
		now := w.records()
		for _, r := range now {
			if r.Action == actionDraft || r.inDoubt() {
				t.Errorf("not needed: %+v", r)
			}
		}
		if left := len(now) - 1; left >= len(before) || !reflect.DeepEqual(operations(before), operations(now[:left])) || !reflect.DeepEqual(goodLines(before), goodLines(now[:left])) {
			t.Errorf("the new journal says something else: %+v", now)
		}
		if last := now[len(now)-1]; last.State != accepted || last.Tool != tool || !strings.Contains(last.Note, settings.State.WrongStates+"/"+settings.State.Journal+".1") {
			t.Errorf("journal %+v", last)
		}
		w.sound("new journal")
		w.expect(0, "Fingerprint", general...)
		o.expects(0, "planSha256", overlayTool, "plan", "--source", "live")
		w.releasedBy(o, overlayTool)
		w.releasedBy(o, pageTool)
		w.expect(0, "Live again", "rollback")

		// With a damaged line both options are needed. Open entries stay open, if this program cannot close them.
		w, o = begin(limit + 1)
		w.breakLine(len(w.records()) - 1)
		o.expects(1, "resolve --live DEPLOY --new-journal", tool, "resolve", "--live", w.netlify.live, "--mend-journal")
		o.expects(1, "resolve --live DEPLOY --mend-journal", tool, anew(w)...)
		o.expects(0, "ccepted", tool, append(anew(w), "--mend-journal")...)
		w.sound("mended and new")

		// If the lines that still count are too many, only a person can give the journal more room.
		w, o = begin(limit + limit/10)
		var lines []byte
		for _, r := range w.records() {
			if r.Action == actionDraft {
				r.Action, r.State = actionPublish, abandoned
			}
			lines = append(append(lines, must(r.line())...), '\n')
		}
		w.own(settings.State.Journal, lines)
		old = must(os.ReadFile(w.state(settings.State.Journal)))
		o.expects(1, "limits.journal", tool, anew(w)...)
		if !bytes.Equal(old, must(os.ReadFile(w.state(settings.State.Journal)))) {
			t.Error("the journal has changed")
		}
		w.set("limits", "journal", 2*limit)
		o.expects(0, "ccepted", tool, "resolve", "--live", w.netlify.live, "--as-served")
	})
}

// What is open for the other program stays open in the new journal, if only that program can close it.
func TestNewJournalKeepsWhatIsOpen(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		theirs := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w := newRulesWorld(t)
		o := w.asOverlay("open")
		live := w.releasedBy(o, theirs)
		once(w.state("good/" + live + ".json")) // nobody knows any more what is live
		w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: unclear, Deploy: strings.Repeat("c", 24), Previous: live})
		w.line(record{Time: time.Now(), Tool: theirs, Action: actionRollback, State: unclear, Deploy: strings.Repeat("d", 24), Previous: strings.Repeat("e", 24)})
		w.fillTo(settings.Limits.Journal/shrunk + 1)
		for _, program := range []string{tool, theirs} {
			o.expects(0, "ccepted", program, "resolve", "--live", live, "--as-served", "--new-journal")
		}
		w.sound("open")
	})
}

// An end before each change on the disk leaves the old journal or the new one, and the other program goes on from there.
func TestNewJournalEndsAtEachStep(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		variable := map[string]string{pageTool: "SITEPUB", overlayTool: "OVERLAY"}[tool]
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		begin := func() (*rulesWorld, *stateWorld, []byte, []string) {
			w := newRulesWorld(t)
			o := w.asOverlay("ends")
			w.releasedBy(o, overlayTool)
			w.releasedBy(o, pageTool)
			w.fillTo(settings.Limits.Journal/shrunk + 1)
			return w, o, must(os.ReadFile(w.state(settings.State.Journal))), []string{"resolve", "--live", w.netlify.live, "--new-journal"}
		}
		w, o, _, args := begin()
		list := filepath.Join(w.dir, "steps.txt")
		put(list, "")
		o.env = []string{variable + "_STEPS=" + list}
		if code, out := o.start(tool, args, tool == pageTool); code != 0 {
			t.Fatal(out)
		}
		steps := strings.Split(strings.TrimSpace(string(must(os.ReadFile(list)))), "\n")
		if len(steps) < 4 {
			t.Fatalf("steps: %v", steps)
		}
		for i, step := range steps {
			t.Run(fmt.Sprintf("%d %s", i+1, strings.ReplaceAll(step, "/", "-")), func(t *testing.T) {
				w, o, old, args := begin()
				o.env = []string{variable + "_END=" + fmt.Sprint(i+1)}
				if code, out := o.start(tool, args, tool == pageTool); code != -1 {
					t.Fatalf("the program did not end: %d %s", code, out)
				}
				o.env = nil
				if now := must(os.ReadFile(w.state(settings.State.Journal))); !bytes.Equal(now, old) {
					if last := w.lastState(); last.State != accepted || last.Deploy != w.netlify.live || len(now) > len(old)/2 {
						t.Errorf("neither the old journal nor the new one: %d bytes, %+v", len(now), last)
					}
				}
				o.expects(0, "ccepted", again, args...)
				w.sound(step)
				// The whole old journal is there, and only once.
				if names := w.names(settings.State.WrongStates); len(names) != 1 || !bytes.Equal(old, must(os.ReadFile(w.state(settings.State.WrongStates+"/"+names[0])))) {
					t.Errorf("set aside: %v", names)
				}
				w.expect(0, "are correct", "check")
			})
		}
	})
}

// writtenAt changes the time when the journal was written last.
func (w *world) writtenAt(at time.Time) { check(os.Chtimes(w.state(settings.State.Journal), at, at)) }

// The damaged line is the one of a request that can still have an effect: with it, its time is lost. So a person can mend the
// journal only when nothing of that request can come any more.
func TestWaitAfterADamage(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, state := range []string{started, created} {
			w := newRulesWorld(t)
			o := w.asOverlay("wait " + state)
			w.releasedBy(o, pageTool)
			_, set := w.journalRecord()
			set(func(r *record) {
				if r.State = state; state == started {
					r.Deploy = ""
				}
			})
			w.netlify.live = first
			w.breakLine(len(w.records()))
			mend := []string{"resolve", "--live", first, "--mend-journal"}
			o.wait = "30m"
			refused := func(text string, args ...string) {
				t.Helper()
				before := tree(w.state(""))
				o.expects(1, text, tool, args...)
				after := tree(w.state(""))
				delete(before, settings.State.Lock)
				delete(after, settings.State.Lock)
				if !maps.Equal(before, after) {
					t.Errorf("something changed: %v", slices.Sorted(maps.Keys(after)))
				}
			}
			refused("a damaged line can be from a request that can still have an effect", mend...)
			w.writtenAt(time.Now().Add(-20 * time.Minute))
			refused("try again in 600s", mend...)
			// A time of the file in the future is a matter of the clock, with the same way out.
			w.writtenAt(time.Now().Add(48 * time.Hour))
			refused("the clock is before the last line of the journal", mend...)
			o.expects(0, "ccepted", tool, append(mend, "--clock-is-right")...)
			if last := w.lastState(); !last.ClockIsRight {
				t.Errorf("journal %+v", last)
			}
			w.sound("another clock")
			w.breakLine(1)
			w.writtenAt(time.Now().Add(-31 * time.Minute))
			o.expects(0, "ccepted", tool, mend...)
			w.sound("later")
		}
	})
}

// No line names a state any more, and every line that is there can be read. If a time in the state is still to come, it goes to
// set-aside with its words; the same with one that cannot be read. One without such a time goes as before.
func TestStateWithoutALine(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("no line")
		journal := must(os.ReadFile(w.state(settings.State.Journal)))
		guarded, over := maps.Clone(w.entries), maps.Clone(w.entries)
		guarded["cleaner"], over["cleaner"] = cleaning(future), cleaning(past)
		w.keep(other, guarded)
		w.keep(strings.Repeat("c", 24), over)
		w.keep(strings.Repeat("d", 24), over)
		check(os.Truncate(w.state("good/"+strings.Repeat("d", 24)+".json"), 20))
		w.own(settings.State.Journal, journal)
		name := filepath.Base(w.state("good/" + other + ".json"))
		const words = "In it, function cleaner had to stay until "
		code, out := o.start(tool, []string{"resolve", "--live", first, "--as-served"}, false)
		for _, text := range []string{"No line of the journal names " + name + " any more", words + future.String(), name + " is now " + settings.State.WrongStates + "/" + name + ".1", "It cannot be read"} {
			if code != 0 || !strings.Contains(out, text) {
				t.Errorf("%d, no %q in %s", code, text, out)
			}
		}
		if strings.Index(out, words) > strings.Index(out, name+" is now ") {
			t.Errorf("the words come after the change: %s", out)
		}
		if good, aside := w.names("good"), w.names(settings.State.WrongStates); !slices.Equal(good, []string{first + ".json"}) || !slices.Equal(aside, []string{other + ".json.1", strings.Repeat("d", 24) + ".json.1"}) {
			t.Errorf("good %v, set aside %v", good, aside)
		}
		w.sound("no line")
		// The next damage says it again, also if another program and another reason have moved it. A list is not needed.
		w.own(settings.State.WrongStates+"/moved-states.json.1", []byte("[[\"x"))
		again := map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]
		w.line(record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started})
		w.breakLine(len(w.records()))
		code, out = o.start(again, []string{"resolve", "--live", first, "--mend-journal"}, false)
		if code != 0 || !strings.Contains(out, settings.State.WrongStates+"/"+name+".1 was put there earlier") || !strings.Contains(out, words+future.String()) || !strings.Contains(w.lastState().Note, name) {
			t.Errorf("%d %s\n%+v", code, out, w.lastState())
		}
		// One that is back in its place protects its time itself, and one whose time is over is nothing to tell.
		check(os.WriteFile(w.state("good/"+name), must(os.ReadFile(w.state(settings.State.WrongStates+"/"+name+".1"))), 0o600))
		w.line(record{Time: time.Now(), Tool: pageTool, Action: actionResolve, State: accepted, Deploy: other, Good: sha(must(os.ReadFile(w.state("good/" + name)))),
			Manifest: w.good(other).inventory().digest(), Settings: settingsDigest(guarded)})
		w.breakLine(1)
		if code, out = o.start(again, []string{"resolve", "--live", first, "--mend-journal", "--back-despite", "cleaner"}, false); code != 0 || strings.Contains(out, name+".1 was put there earlier") {
			t.Errorf("it is back: %d %s", code, out)
		}
	})
}

// The name of a function in an old state is text of a file. Only one with the form of a name is shown; for another one a fixed text
// stands there, so each warning stays one line. Its time is said all the same, and no way out depends on the name.
func TestNamesInAnOldState(t *testing.T) {
	texts := map[string]string{}
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("names")
		journal := must(os.ReadFile(w.state(settings.State.Journal)))
		guarded := maps.Clone(w.entries)
		for _, name := range []string{"clean\ner", "clean\x1b[2Jer", "once_approved"} {
			guarded[name] = cleaning(future)
		}
		w.keep(other, guarded)
		w.own(settings.State.Journal, journal)
		file := filepath.Base(w.state("good/" + other + ".json"))
		words := []string{unfitName + " had to stay until " + future.String(), unfitName + " had to stay until " + future.String(), "function once_approved had to stay until " + future.String()}
		said := func(out, begin string) {
			t.Helper()
			var lines []string
			for _, line := range strings.Split(out, "\n") {
				if strings.HasPrefix(line, "In it, ") {
					lines = append(lines, strings.TrimPrefix(line, "In it, "))
				}
			}
			if !slices.Equal(lines, words) || !strings.Contains(out, begin) || strings.ContainsRune(out, '\x1b') {
				t.Errorf("%q in %q", lines, out)
			}
		}
		_, out := o.start(tool, []string{"resolve", "--live", first, "--as-served"}, false)
		said(out, file+" is now "+settings.State.WrongStates+"/"+file+".1")
		w.line(record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started})
		w.breakLine(len(w.records()))
		code, out := o.start(tool, []string{"resolve", "--live", first, "--mend-journal"}, false)
		said(out, file+".1 was put there earlier")
		note := w.lastState().Note
		var want string
		for _, one := range words {
			want += "; in " + settings.State.WrongStates + "/" + file + ".1, " + one
		}
		if code != 0 || !strings.Contains(note, want) || strings.ContainsAny(note, "\n\x1b") {
			t.Errorf("%d, the note says %q", code, note)
		}
		texts[tool] = strings.ReplaceAll(note[strings.Index(note, "; in "):], file, "FILE")
		w.sound("names")
	})
	if texts[pageTool] != texts[overlayTool] {
		t.Errorf("the texts differ: %q", texts)
	}
}

// A run ends between its pending state and the line that names it. The draft before it has the same fingerprint, and so has the line
// of an earlier attempt that is settled. Both name another thing: a time in the state never goes in silence. The state of the
// settled attempt itself goes as always.
func TestPendingStateWithoutItsLine(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, name := range []string{"a draft", "an earlier attempt", "settled"} {
			begin := func() (*rulesWorld, *stateWorld, []string) {
				w := newRulesWorld(t)
				o := w.asOverlay(name)
				cleaner := w.changed("cleaner", func(e *function) { e.KeepUntil = future })
				w.without(first, "cleaner")
				delete(w.entries, "cleaner")
				w.approves("cleaner", cleaner)
				return w, o, w.confirmed("--back-despite", "cleaner")
			}
			w, o, args := begin()
			list := filepath.Join(w.dir, "steps")
			put(list, "")
			o.env = []string{"SITEPUB_STEPS=" + list}
			if code, out := o.start(pageTool, args, true); code != 0 {
				t.Fatal(out)
			}
			at := 0 // the step that writes the line behind the pending state
			for i, step := range strings.Split(string(must(os.ReadFile(list))), "\n") {
				if strings.HasPrefix(step, "sync ") && strings.HasSuffix(step, ".pending") {
					at = -1
				} else if at < 0 && step == "write "+settings.State.Journal {
					at = i + 1
				}
			}
			if at <= 0 {
				t.Fatalf("no such step in %s", must(os.ReadFile(list)))
			}
			w, o, args = begin()
			o.env = []string{fmt.Sprintf("SITEPUB_END=%d", at)}
			if code, out := o.start(pageTool, args, true); code != -1 {
				t.Fatalf("the program did not end: %d %s", code, out)
			}
			o.env = nil
			last := w.lastState()
			pending := last.Print + ".pending"
			if last.Action != actionDraft || !slices.Contains(w.names("good"), pending) {
				t.Fatalf("journal %+v, states %v", last, w.names("good"))
			}
			if name != "a draft" {
				last.Action, last.State, last.Good = actionPublish, started, strings.Repeat("9", 64)
				if name == "settled" {
					last.Good = sha(must(os.ReadFile(w.state("good/" + pending))))
				}
				last.Time = time.Now()
				w.line(last)
				last.State = abandoned
				w.line(last)
			}
			code, out := o.start(tool, []string{"resolve", "--live", first, "--as-served"}, false)
			const words = "In it, function cleaner had to stay until "
			silent := name == "settled"
			if code != 0 || strings.Contains(out, words+future.String()) == silent || strings.Contains(out, "No line of the journal names "+pending) == silent {
				t.Errorf("%s: %d %s", name, code, out)
			}
			if slices.Contains(w.names("good"), pending) || slices.Contains(w.names(settings.State.WrongStates), pending+".1") == silent {
				t.Errorf("%s: good %v, set aside %v", name, w.names("good"), w.names(settings.State.WrongStates))
			}
			w.sound(name)
		}
	})
}

// A journal that begins anew has room for the line of this run, too.
func TestNewJournalFits(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("fits")
		limit := settings.Limits.Journal / shrunk
		begin := must(os.ReadFile(w.state(settings.State.Journal)))
		for _, room := range []int{100, 2000} {
			w.own(settings.State.Journal, begin)
			line := record{Time: time.Now().UTC(), Tool: pageTool, Action: actionPublish, Previous: first, State: abandoned, Note: "x"}
			line.Note = strings.Repeat("q", limit-len(begin)-len(must(line.line()))-room)
			w.line(line)
			w.fillTo(limit + 4000)
			before := tree(w.state(""))
			code, out := o.start(tool, []string{"resolve", "--live", first, "--new-journal"}, false)
			after, size := tree(w.state("")), len(must(os.ReadFile(w.state(settings.State.Journal))))
			delete(before, settings.State.Lock)
			delete(after, settings.State.Lock)
			if room == 100 && (code != 1 || !strings.Contains(out, "raise limits.journal") || !maps.Equal(before, after)) {
				t.Errorf("too large: %d %s\n%v", code, out, slices.Sorted(maps.Keys(after)))
			}
			if room > 100 && (code != 0 || size > limit) {
				t.Errorf("%d %s\n%d bytes", code, out, size)
			}
		}
	})
}

// A person accepts a release without its files, or nobody knows any more what they accepted. Then the branch says nothing about
// what is live: watch names the files and publishes nothing by itself, until a person publishes.
func TestReleaseWithoutItsFiles(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, lost := range []bool{false, true} {
			w := newRulesWorld(t)
			o := w.asOverlay(fmt.Sprint("without files, lost ", lost))
			commit := w.commit(finished())
			o.mustRun(pageTool, watchArgs...)
			own := w.netlify.live
			_, set := w.journalRecord()
			set(func(r *record) { r.State = created })
			files := w.lastState().Files
			for file := range files {
				delete(w.netlify.deploys[own].Files, file)
			}
			o.mustRun(pageTool, "resolve", "--live", own, "--as-served")
			if last := w.lastState(); last.Files == nil || len(last.Files) > 0 {
				t.Errorf("the empty list is not in the journal: %+v", last)
			}
			number := len(w.records())
			w.expect(0, "0 files are correct", "check")
			o.mustRun(overlayTool, o.publishOverlay()...)
			if lost {
				w.breakLine(number)
				o.mustRun(tool, "resolve", "--live", w.netlify.live, "--mend-journal")
			}
			live, sent := w.netlify.live, len(w.writes())
			for _, args := range [][]string{{"watch", "--scope", "mip"}, watchArgs} {
				out := w.expect(3, "nothing is published by itself", args...)
				for file := range files {
					if !strings.Contains(out, "+ "+file) {
						t.Errorf("%s is not named: %s", file, out)
					}
				}
			}
			w.lift()
			if len(w.writes()) != sent || w.netlify.live != live {
				t.Fatalf("watch has sent something: %v", w.writes()[sent:])
			}
			w.release("--commit", commit, "--scope", "mip") // a person
			w.expect(0, "Nothing new", watchArgs...)
			w.expect(0, "are correct", "check")
			w.sound("published by a person")
		}
	})
}

const notes = "de/notizen/"

// releaseOfTwoScopes publishes the pages of mip and of an invented second scope by hand, with --page. It returns the commit.
func (w *rulesWorld) releaseOfTwoScopes() string {
	w.t.Helper()
	var copied map[string]any
	check(json.Unmarshal(must(json.Marshal(w.config["scopes"].(map[string]any)["mip"])), &copied))
	maps.Copy(copied, map[string]any{"source": notes, "prefix": "/" + notes, "landing": "start", "formats": []string{"html"},
		"pages": `^n/\d{4}/index$`, "new": []string{"^n/"}, "change": []string{`^start\.html$`}, "withoutMarkers": []string{"start", "n/2026/index"}})
	w.config["scopes"].(map[string]any)["notes"] = copied
	files := finished()
	files[notes+"start.html"], files[notes+"n/2026/index.html"] = str(`<p><a href="n/2026/">x</a></p>`), str(`<p><a href="../../start.html">x</a></p>`)
	commit := w.commit(files)
	args := []string{"--commit", commit}
	for _, name := range slices.Sorted(maps.Keys(files)) {
		if strings.HasSuffix(name, ".html") {
			args = append(args, "--page", name)
		}
	}
	w.release(args...)
	return commit
}

// A person publishes single pages, takes them away again and accepts the site, once or several times and with either program. The
// release still belongs to every scope that it was about: watch puts nothing back by itself, until a person publishes the scope.
func TestReleaseKeepsItsPlan(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		for _, one := range []struct {
			name  string
			gone  func(file string) bool
			times int
			lost  bool // the first word of the person, so the release is inferred
		}{
			{"the landing page", func(file string) bool { return file == mipPrefix+"index.html" || file == "/"+notes+"start.html" }, 1, false},
			{"all files", func(string) bool { return true }, 1, false},
			{"all files, twice", func(string) bool { return true }, 2, false},
			{"all files, three times", func(string) bool { return true }, 3, false},
			{"all files, and the word is lost", func(string) bool { return true }, 1, true},
		} {
			t.Run(one.name, func(t *testing.T) {
				w := newRulesWorld(t)
				o := w.asOverlay(one.name)
				commit := w.releaseOfTwoScopes()
				own := w.netlify.live
				release := w.lastState()
				if release.Scope != "" || len(release.Files) < 5 {
					t.Fatalf("journal %+v", release)
				}
				var gone []string
				for file := range release.Files {
					if one.gone(file) {
						delete(w.netlify.deploys[own].Files, file)
						gone = append(gone, file)
					}
				}
				for i := range one.times {
					program := []string{tool, map[string]string{pageTool: overlayTool, overlayTool: pageTool}[tool]}[i%2]
					o.mustRun(program, "resolve", "--live", own, "--as-served")
				}
				if one.lost {
					number := len(w.records())
					o.mustRun(overlayTool, o.publishOverlay()...)
					w.breakLine(number)
					w.breakLine(number - 1) // its result
					o.mustRun(tool, "resolve", "--live", w.netlify.live, "--mend-journal")
				}
				before, sent := w.netlify.live, len(w.writes())
				for _, scope := range []string{"mip", "notes"} {
					out := w.expect(3, "nothing is published by itself", "watch", "--scope", scope, "--publish")
					for _, file := range gone {
						if strings.HasPrefix(file, w.scope(scope)["prefix"].(string)) && !strings.Contains(out, "+ "+file) {
							t.Errorf("%s is not named: %s", file, out)
						}
					}
					w.lift()
				}
				if w.netlify.live != before || len(w.writes()) != sent {
					t.Fatalf("watch has sent something: %v", w.writes()[sent:])
				}
				// A person ends it for the scope that they publish, and only for this one.
				w.release("--commit", commit, "--scope", "mip")
				w.expect(0, "Nothing new", watchArgs...)
				w.expect(3, "nothing is published by itself", "watch", "--scope", "notes", "--publish")
				w.lift()
				w.release("--commit", commit, "--scope", "notes")
				w.expect(0, "Nothing new", "watch", "--scope", "notes", "--publish")
				w.expect(0, "are correct", "check")
				w.sound("published by a person")
			})
		}
	})
}

// A person takes the pages of a release away, and later the only line of this release is damaged. Nobody knows any more what it was
// about, so the next release of each scope is one of a person. The word for this stays in every new journal, whichever program
// makes it, until a release of the scope is live. If all pages are live, nobody hears anything.
func TestReleaseOfALostLine(t *testing.T) {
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
			watch := func(scope string, waits bool) {
				t.Helper()
				args := []string{"watch", "--scope", scope, "--publish"}
				if !waits {
					w.expect(0, "Nothing new", args...)
					return
				}
				live, sent := w.netlify.live, len(w.writes())
				w.expect(3, "a line of the journal is lost, and no release of scope "+scope+" has followed, so nothing is published by itself", args...)
				if stop := w.stopFile(); !strings.Contains(stop, "publish --scope "+scope+" by a person ends this") {
					t.Errorf("the way out is not named: %s", stop)
				}
				if w.lift(); w.netlify.live != live || len(w.writes()) != sent {
					t.Fatalf("watch has sent %v", w.writes()[sent:])
				}
			}
			anew(tool)
			w.breakLine(slices.IndexFunc(w.records(), func(r record) bool { return r.Action == actionPublish }) + 1)
			o.expects(0, "watch publishes nothing new of a scope by itself until a person has used publish --scope for it", tool, "resolve", "--live", own, "--mend-journal")
			if last := w.lastState(); !last.Mended || last.Tool != tool {
				t.Errorf("journal %+v", last)
			}
			watch("mip", gone)
			anew(again)
			watch("mip", gone)
			watch("notes", gone)
			if !gone {
				continue
			}
			w.release("--commit", commit, "--scope", "mip")
			anew(tool)
			watch("mip", false)
			watch("notes", true)
			// The release of the person goes back, so nobody has answered for this scope any more.
			w.expect(0, "Live again: "+own, "rollback")
			w.lift()
			watch("mip", true)
			anew(again)
			watch("mip", true)
			watch("notes", true)
			for _, scope := range []string{"mip", "notes"} {
				w.release("--commit", commit, "--scope", scope)
				watch(scope, false)
			}
			// From now on watch publishes a new report by itself again.
			const dir = "reports/2026/12/30/"
			files := finished()
			digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
			maps.Copy(files, inventedReport(dir))
			entry(files[finishedHome], dir, digest)
			w.commit(files)
			w.expect(0, "Live: ", watchArgs...)
			w.sound("a lost line")
		}
	})
}

// The release of a person can also be one that they had to accept, because its result was not clear.
func TestLostSince(t *testing.T) {
	at := func(state, deploy, scope string) record {
		return record{Tool: pageTool, Action: actionPublish, State: state, Deploy: deploy, Previous: "x", Scope: scope}
	}
	mended := record{Tool: overlayTool, Action: actionResolve, State: accepted, Deploy: "x", Good: "g", Mended: true}
	word := record{Tool: pageTool, Action: actionResolve, State: accepted, Deploy: "a", Good: "g"}
	for name, one := range map[string]struct {
		journal []record
		lost    bool
	}{
		"nothing lost":                    {[]record{at(live, "a", "")}, false},
		"lost":                            {[]record{at(live, "a", "mip"), mended}, true},
		"then a release of the scope":     {[]record{mended, at(live, "a", "mip")}, false},
		"then one of another scope":       {[]record{mended, at(live, "a", "notes")}, true},
		"then one of single pages":        {[]record{mended, at(live, "a", "")}, true},
		"then one without a result":       {[]record{mended, at(created, "a", "mip")}, true},
		"then one that a person accepted": {[]record{mended, at(created, "a", "mip"), at(unclear, "a", "mip"), word}, false},
		"then one that went back":         {[]record{mended, at(live, "a", "mip"), {Tool: pageTool, Action: actionRollback, State: rolledBack, Deploy: "a", Previous: "x"}}, true},
		"lost twice":                      {[]record{mended, at(live, "a", "mip"), mended}, true},
	} {
		if got := lostSince(one.journal, pageTool, "mip"); got != one.lost {
			t.Errorf("%s: %v", name, got)
		}
	}
}

// Both programs write that a live release has none of its files any more.
func TestAcceptedWithoutItsFiles(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("taken away")
		w.commit(finished())
		o.mustRun(pageTool, watchArgs...)
		own := w.netlify.live
		for file := range w.lastState().Files {
			delete(w.netlify.deploys[own].Files, file)
		}
		o.mustRun(tool, "resolve", "--live", own, "--as-served")
		if last := w.lastState(); last.Tool != tool || last.Files == nil || len(last.Files) > 0 {
			t.Errorf("journal %+v", last)
		}
		w.expect(0, "0 files are correct", "check")
		w.expect(3, "nothing is published by itself", watchArgs...)
	})
}

// The same with rendered reports that are all live. watch goes on as always, but the sources of such a release are no proof:
// the next new report is one for a person, and then the sources are on record again.
func TestSourcesOfAnUnknownRelease(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("sources")
		files := finished()
		digest := regexpFind(*files[finishedFile], `(sha256:[0-9a-f]{64})`)
		for name, data := range example("") {
			if name != landingFile {
				files[name] = data
			}
		}
		entry(files[finishedHome], "reports/2026/12/28/", regexpFind(*files[reportQMD], `(sha256:[0-9a-f]{64})`))
		w.commit(files)
		o.mustRun(pageTool, watchArgs...)
		source := w.lastState().Sources[reportPage]
		number := len(w.records())
		o.mustRun(overlayTool, o.publishOverlay()...)
		w.breakLine(number)
		o.mustRun(tool, "resolve", "--live", w.netlify.live, "--mend-journal")
		w.expect(0, "Nothing new", watchArgs...)
		more := func(dir string) string {
			maps.Copy(files, inventedReport(dir))
			entry(files[finishedHome], dir, digest)
			return w.commit(files)
		}
		commit := more("reports/2026/12/30/")
		out := w.expect(3, "nothing is published by itself", watchArgs...)
		w.lift()
		if source == "" || !strings.Contains(out, "nobody knows whether from its source: "+reportPage) {
			t.Errorf("the report is not named: %s", out)
		}
		w.release("--commit", commit, "--scope", "mip")
		known, unproven := publishedSources(w.records(), pageTool)
		if known[reportPage] != source || unproven[reportPage] != "" {
			t.Errorf("on record %v, not proven %v", known, unproven)
		}
		more("reports/2026/12/31/")
		w.expect(0, "Live: ", watchArgs...) // by itself again
	})
}

// A release takes the journal over the limit itself, and it is a bad one. The way back works at once, without a person who
// calls it good first.
func TestRollbackAboveTheLimit(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("above the limit")
		limit := settings.Limits.Journal / shrunk
		w.commit(finished())
		w.fillTo(limit - 100)
		before, args := w.netlify.live, watchArgs
		if tool == overlayTool {
			args = o.publishOverlay()
		}
		o.mustRun(tool, args...)
		if size := len(must(os.ReadFile(w.state(settings.State.Journal)))); size <= limit {
			t.Fatalf("%d bytes", size)
		}
		o.expects(1, "resolve --live DEPLOY --new-journal", tool, map[string][]string{pageTool: {"check"}, overlayTool: {"plan", "--source", "live"}}[tool]...)
		back := map[string][]string{pageTool: {"rollback"}, overlayTool: {"rollback", "--expect", w.netlify.live, "--to", before}}[tool]
		code, out := o.start(tool, back, false)
		if code != 0 || w.netlify.live != before || !strings.Contains(out, fmt.Sprintf("of %d bytes; look at the site, then use resolve --live DEPLOY --new-journal", limit)) {
			t.Errorf("%d %s", code, out)
		}
		once(w.state(settings.State.Stop))
		o.expects(0, "ccepted", tool, "resolve", "--live", before, "--new-journal")
		w.sound("a new journal")
	})
}

// The directory for what cannot be trusted has rights that others could use. Nobody writes there, and nobody searches forever.
func TestSetAsideIsPrivate(t *testing.T) {
	both(t, func(t *testing.T, tool string) {
		w := newRulesWorld(t)
		o := w.asOverlay("set-aside")
		w.line(record{Time: time.Now(), Tool: tool, Action: actionDraft, State: started})
		w.breakLine(len(w.records()))
		aside := w.state(settings.State.WrongStates)
		check(os.Mkdir(aside, 0o700))
		check(os.Chmod(aside, 0o755))
		mend := []string{"resolve", "--live", first, "--mend-journal"}
		in(t, func() {
			o.expects(1, settings.State.WrongStates+" in the state directory must be a directory that only its owner can use", tool, mend...)
		})
		check(os.Chmod(aside, 0o700))
		o.expects(0, "ccepted", tool, mend...)
	})
}
