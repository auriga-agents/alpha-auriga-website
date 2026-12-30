package main

import (
	"encoding/json"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// A scheduled starts the program as the schedule does: tools/publisher_job.py, with the settings of its example and a stand-in for
// the program that sends messages.
type scheduled struct {
	w    *rulesWorld
	data map[string]any
}

func (w *rulesWorld) onSchedule() *scheduled {
	root := must(filepath.Abs("../.."))
	program := filepath.Join(w.dir, "reviewed/sitepub") // the digest takes no link
	put(program, string(must(os.ReadFile(must(os.Executable())))))
	check(os.Chmod(program, 0o700))
	for _, name := range []string{"publisher_job.py", "settings.py"} {
		put(filepath.Join(w.dir, "tools", name), string(must(os.ReadFile(filepath.Join(root, "tools", name)))))
	}
	sender := filepath.Join(w.dir, "send")
	put(sender, "#!/bin/sh\nprintf '%s\\0' \"$1\" >> \"$(dirname \"$0\")/sent\"\n")
	check(os.Chmod(sender, 0o700))
	s := &scheduled{w: w}
	check(json.Unmarshal(must(os.ReadFile(configurationDir+"/publisher-job.example.json")), &s.data))
	environment := map[string]any{"HOME": filepath.Join(w.dir, "home"), "PATH": os.Getenv("PATH")}
	s.data["$schema"] = filepath.Join(root, "configuration/publisher-job.schema.json")
	maps.Copy(s.data["copy"].(map[string]any), map[string]any{"directory": w.dir, "program": "reviewed/sitepub", "parts": []string{"reviewed", "configuration", "tools"}})
	s.data["host"], s.data["environment"] = w.file("host.json"), environment
	maps.Copy(s.data["alarm"].(map[string]any), map[string]any{"command": []string{sender, "{text}"}, "environment": environment})
	s.data["state"].(map[string]any)["directory"] = filepath.Join(w.dir, "job")
	return s
}

func (s *scheduled) command(name string) (int, string) {
	private(filepath.Join(s.w.dir, "job.json"), string(must(json.Marshal(s.data))))
	cmd := exec.Command("python3", "-I", filepath.Join(s.w.dir, "tools/publisher_job.py"), name, "--config", filepath.Join(s.w.dir, "job.json"))
	out, _ := cmd.CombinedOutput()
	return cmd.ProcessState.ExitCode(), strings.TrimSpace(string(out))
}

// pass is one pass; it returns the exit code and what a person was told in it.
func (s *scheduled) pass() (int, string) {
	s.w.write()
	_, s.data["copy"].(map[string]any)["digest"] = s.command("digest")
	before, _ := os.ReadFile(filepath.Join(s.w.dir, "sent"))
	code, out := s.command("pass")
	if out != "" {
		s.w.t.Errorf("the job says %s", out)
	}
	after, _ := os.ReadFile(filepath.Join(s.w.dir, "sent"))
	return code, string(after[len(before):])
}

// Each answer of watch that needs a person reaches one through the schedule: at once, once, with the way out in it. It never
// counts as "nothing new", nor as a refusal that can go away by itself.
func TestScheduleTellsAPerson(t *testing.T) {
	accept := func(w *rulesWorld, change func(d *fakeDeploy)) string { // a release whose files are other than planned, and a person accepts it
		w.commit(finished())
		w.asOverlay("schedule").mustRun(pageTool, watchArgs...)
		own := w.netlify.live
		_, set := w.journalRecord()
		set(func(r *record) { r.State = created })
		change(w.netlify.deploys[own])
		w.expect(0, "Accepted", "resolve", "--live", own, "--as-served")
		return own
	}
	for name, one := range map[string]struct {
		begin func(w *rulesWorld)
		says  []string
	}{
		"not as planned": {func(w *rulesWorld) {
			accept(w, func(d *fakeDeploy) { delete(d.Files, finishedPage) })
		}, []string{"a person has decided what is live", "nothing is published by itself", finishedPage, "plan --scope mip"}},
		"taken back": {func(w *rulesWorld) {
			w.commit(finished())
			w.expect(0, "Live: ", watchArgs...)
			w.expect(0, "Live again: "+first, "rollback")
			w.lift()
		}, []string{"a person has decided what is live", "nothing is published by itself", finishedPage, "publish --scope mip"}},
		"with --page": {func(w *rulesWorld) {
			accept(w, func(d *fakeDeploy) {
				served := append([]byte(w.liveFile(finishedPage)), ' ')
				d.Files[finishedPage] = fileDigest(served)
				w.netlify.bytes[d.Files[finishedPage]] = served
			})
		}, []string{"another source than the live one", "publish the file with --page"}},
		"a damaged line": {func(w *rulesWorld) { w.breakLine(len(w.records())) }, []string{"of the journal is damaged", "--mend-journal"}},
		"a full journal": {func(w *rulesWorld) { w.fillTo(settings.Limits.Journal/shrunk + 1) }, []string{"--new-journal"}},
		"a state that no line names": {func(w *rulesWorld) {
			journal, guarded := must(os.ReadFile(w.state(settings.State.Journal))), maps.Clone(w.entries)
			guarded["cleaner"] = cleaning(future)
			w.keep(other, guarded)
			w.own(settings.State.Journal, journal)
			w.commit(finished()) // it waits until a person has looked
		}, []string{"function cleaner had to stay until " + future.String()}},
	} {
		t.Run(name, func(t *testing.T) {
			w := newRulesWorld(t)
			one.begin(w)
			s, sent := w.onSchedule(), len(w.writes())
			code, told := s.pass()
			if code != 1 || strings.Count(told, "\x00") != 1 || !strings.Contains(told, "gestoppt") {
				t.Errorf("%d, told %q", code, told)
			}
			for _, text := range one.says {
				if !strings.Contains(told, text) {
					t.Errorf("no %q in %s", text, told)
				}
			}
			if code, told = s.pass(); code != 1 || told != "" {
				t.Errorf("again: %d, told %q", code, told)
			}
			if len(w.writes()) != sent {
				t.Errorf("sent: %v", w.writes()[sent:])
			}
			if code, state := s.command("state"); code != 1 || !strings.Contains(state, `"kind": "stopped"`) {
				t.Errorf("for the daily report: %d %s", code, state)
			}
		})
	}
	// Without such an answer nobody hears anything.
	w := newRulesWorld(t)
	w.commit(finished())
	s := w.onSchedule()
	for range 2 {
		if code, told := s.pass(); code != 0 || told != "" {
			_, state := s.command("state")
			t.Errorf("a good pass: %d, told %q, %s", code, told, state)
		}
	}
	if w.netlify.live == first {
		t.Error("nothing is published")
	}
}
