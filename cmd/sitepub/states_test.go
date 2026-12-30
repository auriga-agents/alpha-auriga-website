package main

import (
	"cmp"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"
)

const bothTools = pageTool + " and " + overlayTool

// A situation is a state of the site and of this computer in which a refusal can name a command.
type situation struct {
	live string // the state of the live deploy: kept, lost, damaged; unknown: no line names the deploy; unfinished: its release has no result yet
	// lost result: another release stands on it, the line with its result and its state are gone, and it is live again. twice: the same with the
	// line of the result, but the line before it stands behind it once more
	open  string // the program with an operation that is open or in doubt, or none, or both of them
	state string // of this operation
	older string // of a deploy before: kept or damaged. pending: the pending state of the release without a result is damaged
	other bool   // the site has a file that nobody planned
	lines string // the damaged lines of the journal: none, one of a draft, the last one of the live release, or all
}

func (s situation) String() string {
	open := s.open + " " + s.state
	return strings.Join([]string{s.live, strings.TrimSpace(open), s.older, map[bool]string{true: "differs", false: "same"}[s.other], cmp.Or(s.lines, "-")}, " | ")
}

func situations() (all []situation) {
	for _, other := range []bool{false, true} {
		for _, older := range []string{"kept", "damaged"} {
			for _, live := range []string{"kept", "lost", "damaged", "unknown", "lost result", "twice"} {
				all = append(all, situation{live, "", "", older, other, ""})
				for _, open := range []string{pageTool, overlayTool, bothTools} {
					for _, state := range []string{created, unclear} {
						all = append(all, situation{live, open, state, older, other, ""})
					}
				}
			}
		}
		for _, older := range []string{"kept", "damaged", "pending"} {
			for _, open := range []string{pageTool, overlayTool} {
				for _, state := range []string{created, unclear} {
					all = append(all, situation{"unfinished", open, state, older, other, ""})
				}
			}
		}
		for _, lines := range []string{"draft", "last", "all"} {
			for _, older := range []string{"kept", "damaged"} {
				all = append(all, situation{"kept", "", "", older, other, lines})
			}
		}
	}
	return all
}

// asRepeated puts the line of a release without its result behind the one with it once more, or takes the one with the result away. The
// next release follows, so in both cases nobody knows with what the last operation of this deploy ended.
func asRepeated(lines []record, deploy string, repeated bool) (all []record) {
	var before record
	for _, r := range lines {
		result := r.Deploy == deploy && r.Action == actionPublish && r.State == live
		if r.Deploy == deploy && r.State == created {
			before = r
		}
		if !result || repeated {
			all = append(all, r)
		}
		if result && repeated {
			all = append(all, before)
		}
	}
	return all
}

// build makes it. An operation beside a finished live deploy is one of another deploy.
func (s situation) build(t *testing.T) (w *rulesWorld, o *stateWorld) {
	w = newRulesWorld(t)
	o = w.asOverlay(s.String())
	older := w.releasedBy(o, overlayTool)
	made := overlayTool
	if s.live == "unfinished" {
		made = s.open
	}
	live := w.releasedBy(o, made)
	file := w.state("good/" + live + ".json")
	switch s.live {
	case "lost":
		check(os.Remove(file))
	case "damaged":
		check(os.Truncate(file, 60))
	case "unknown":
		d := *w.netlify.deploys[live]
		d.Files = maps.Clone(d.Files)
		w.netlify.deploys[other], w.netlify.live = &d, other
	case "lost result", "twice":
		w.releasedBy(o, overlayTool)
		check(os.Remove(file))
		w.netlify.live = live
		w.lines(func(lines []record) []record { return asRepeated(lines, live, s.live == "twice") })
	case "unfinished":
		_, set := w.journalRecord()
		set(func(r *record) { r.State = s.state })
	}
	for i, tool := range []string{pageTool, overlayTool} {
		if s.live != "unfinished" && (s.open == tool || s.open == bothTools) {
			w.line(record{Time: time.Now(), Tool: tool, Action: actionPublish, State: s.state, Deploy: strings.Repeat(string("cd"[i]), 24), Previous: w.netlify.live})
		}
	}
	if s.older == "damaged" {
		check(os.Truncate(w.state("good/"+older+".json"), 60))
	}
	if s.older == "pending" {
		check(os.Truncate(w.state("good/"+w.lastState().Print+".pending"), 60))
	}
	if s.other {
		data := []byte("Not planned")
		w.netlify.bytes[fileDigest(data)] = data
		w.netlify.deploys[w.netlify.live].Files["/another.html"] = fileDigest(data)
	}
	if s.lines == "draft" {
		w.line(record{Time: time.Now(), Tool: pageTool, Action: actionDraft, State: started})
	}
	if count := len(w.records()); s.lines == "all" {
		for number := range count {
			w.breakLine(number + 1)
		}
	} else if s.lines != "" {
		w.breakLine(count)
	}
	return w, o
}

var (
	named = regexp.MustCompile(`(?:(` + regexp.QuoteMeta(pageTool) + `|` + regexp.QuoteMeta(overlayTool) + `) )?((?:resolve|adopt) --live [0-9a-f]{24}(?: --back-despite [a-z_0-9]+| --[a-z]+(?:-[a-z]+)*)*)`)
	owner = regexp.MustCompile(`resolve of (` + regexp.QuoteMeta(pageTool) + `|` + regexp.QuoteMeta(overlayTool) + `)$|the last publish of (` + regexp.QuoteMeta(overlayTool) + `) has no result yet`)
)

// next is the command that a refusal names, for a person who has program in hand.
func next(program, live, out string) (tool, command string) {
	out = strings.TrimSpace(strings.ReplaceAll(out, "--live DEPLOY", "--live "+live))
	if found := named.FindStringSubmatch(out); found != nil {
		return map[bool]string{true: program, false: found[1]}[found[1] == ""], found[2]
	}
	if found := owner.FindStringSubmatch(out); found != nil {
		return found[1] + found[2], "resolve --live " + live
	}
	return "", ""
}

// Every state in which a refusal names a command. Whoever follows the commands comes to an end, and each step on the way leads out, or it says
// what is other, or that nobody can compare the deploy, or which damaged line has to go. Nothing is accepted in silence, and no refusal writes.
func TestEverySituation(t *testing.T) {
	answers := [][2]string{{"is not the one that was released", "names a difference"}, {"has other files than its kept state", "names a difference"},
		{"nobody can compare it", "cannot compare"}, {"of the journal is damaged", "names a damaged line"}, {"of the journal are damaged", "names a damaged line"}}
	answer := func(out string) string {
		for _, one := range answers {
			if strings.Contains(out, one[0]) {
				return one[1]
			}
		}
		return ""
	}
	for _, s := range situations() {
		if testing.Short() && (s.older != "damaged" || !s.other) {
			continue
		}
		w, o := s.build(t)
		live, older, before := w.netlify.live, first, tree(w.state(""))
		data := must(os.ReadFile(w.state(settings.State.Journal)))
		records, _, _ := settings.readJournal(data)
		for _, r := range records {
			if r.Deploy == live && r.Previous != "" {
				older = r.Previous
			}
		}
		described := !slices.Contains([]string{"unknown", "lost result", "twice"}, s.live) && s.lines != "all"
		rows := map[string]string{}
		held := func() map[string]string { // without what each command may write
			files := tree(w.state(""))
			delete(files, settings.State.Lock)
			delete(files, settings.State.Stop)
			return files
		}
		for _, asks := range [][]string{{pageTool, "check"}, {pageTool, "adopt", "--live", live}, {pageTool, "watch", "--scope", "mip"}, append([]string{pageTool}, watchArgs...), append([]string{pageTool}, general...), {pageTool, "rollback"},
			{overlayTool, "plan", "--source", "live"}, {overlayTool, "rollback", "--expect", live, "--to", older}} {
			check(os.RemoveAll(w.state(""))) // each command begins with the same state
			for name, data := range before {
				private(filepath.Join(w.state(""), name), data)
			}
			for _, dir := range []string{"", "good", "packages"} {
				check(os.Chmod(w.state(dir), 0o700))
			}
			sent := len(w.writes())
			code, out := o.start(asks[0], asks[1:], false)
			if code == 0 || len(w.writes()) != sent {
				w.netlify.live = live
				continue
			}
			once(w.state(settings.State.Stop))
			tool, command := next(asks[0], live, out)
			if command == "" {
				continue
			}
			usable := s.live == "kept" && s.lines != "all" && s.lines != "last"
			if strings.HasPrefix(command, "resolve") && s.lines == "" && (tool == overlayTool) != (strings.Contains(s.open, overlayTool) && !usable) && !strings.Contains(out, "resolve of "+tool) && !strings.Contains(out, "of "+tool+" has no result yet") {
				t.Errorf("%s: %v names the wrong program: %s", s, asks, out)
			}
			if rows[tool+command] != "" {
				continue
			}
			first, warned := tool+command, answer(out) == "cannot compare"
			row := []string{}
			for range 5 {
				row = append(row, strings.ReplaceAll(tool+" "+command, live, "ID"))
				files := held()
				if code, out = o.start(tool, strings.Fields(command), false); code == 0 {
					break
				}
				said := answer(out)
				if !maps.Equal(files, held()) || said == "" {
					t.Errorf("%s: %v: a refusal without an answer, or one that writes: %s", s, row, out)
				}
				warned = warned || said == "names a difference" || said == "cannot compare"
				row = append(row, said)
				if tool, command = next(tool, live, out); command == "" {
					break
				}
			}
			if code != 0 {
				t.Errorf("%s: %v: no way out: %s", s, row, out)
			} else if (s.other || !described) && !warned && !strings.Contains(row[0], "adopt") {
				t.Errorf("%s: %v: accepted in silence", s, row)
			}
			rows[first] = strings.Join(append(row, "accepted"), " > ")
			t.Logf("TABLE | %s | %s | %s", s, strings.Join(asks[:2], " "), rows[first])
		}
		if len(rows) == 0 {
			t.Logf("TABLE | %s | - | nothing names a command", s)
			// Only a next run of sitepub is needed, or a file is other although everything is kept: the design calls that a break-in.
			if s.live != "kept" && s.live != "unfinished" || s.open != "" && s.open != pageTool || s.lines != "" {
				t.Errorf("%s: nobody says how to go on", s)
			}
		}
	}
}
