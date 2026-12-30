package main

import (
	"encoding/json"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"
)

// The guide for the switch, docs/PUBLISHER-SWITCH.md: its commands run here as they are written, against the test server and
// an invented state directory with a journal of the older programs. Only step 4 with npm, and step 10, do not run.
func TestSwitchGuide(t *testing.T) {
	if testing.Short() {
		t.Skip("builds two programs")
	}
	const before = "f5b55a5" // the programs that know only the journal
	repository := filepath.Join(configurationDir, "..")
	guide := string(must(os.ReadFile(filepath.Join(repository, "docs/PUBLISHER-SWITCH.md"))))
	w := newWorld(t)
	entries := goFunctions()
	version := entries["version"]
	version.Package, version.Runtime, version.InvocationMode, version.BootstrapVersion, version.APIVersion, version.Priority = sha(packed("version")), "nodejs24.x", "stream", "2.33.0", 2, 10
	put(filepath.Join(w.dir, "packages", version.Package+".zip"), string(packed("version")))
	for name := range entries { // the older programs look for these names
		put(filepath.Join(w.dir, "packages", name+".zip"), string(goPackage(name)))
	}
	list := w.config["functions"].(map[string]any)["approved"].(map[string]any)
	list["version"] = []any{configEntry(version), configEntry(entries["version"])}
	w.write()
	run := func(dir, name string, args ...string) string {
		t.Helper()
		cmd := exec.Command(name, args...)
		cmd.Dir = dir
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("%s %v: %v\n%s", name, args, err, out)
		}
		return string(out)
	}
	// Both versions of the programs, with the configuration of the test site. The test server speaks HTTP.
	install := func(dir string, own bool) {
		config := maps.Clone(w.config)
		if own {
			run(repository, "sh", "-c", `git ls-files -z | grep -zv '^\(releases\|images\|en\|de\)/' | tar --null -T - -cf - | tar -xf - -C "$0"`, dir)
		} else {
			run(repository, "sh", "-c", `git archive `+before+` cmd tools configuration go.mod go.sum | tar -xf - -C "$0"`, dir)
			var old map[string]any
			check(json.Unmarshal(must(os.ReadFile(filepath.Join(dir, "configuration/publisher.json"))), &old))
			for _, part := range []string{"functions", "state"} {
				config[part] = old[part]
			}
			for _, part := range []string{"site", "times", "limits"} {
				config[part] = maps.Clone(w.config[part].(map[string]any))
				maps.DeleteFunc(config[part].(map[string]any), func(name string, _ any) bool { return old[part].(map[string]any)[name] == nil })
			}
		}
		put(filepath.Join(dir, "configuration/publisher.json"), string(must(json.Marshal(config))))
		put(filepath.Join(dir, "configuration/site-files.json"), `{"$schema": "./site-files.schema.json", "files": {}, "kept": {}}`)
		for _, name := range []string{"publisher.schema.json", "host.schema.json"} {
			file := filepath.Join(dir, "configuration", name)
			put(file, strings.ReplaceAll(string(must(os.ReadFile(file))), "(?:https://", "(?:https?://"))
		}
		// The small site has none of the reviewed files.
		schema := filepath.Join(dir, "configuration/site-files.schema.json")
		put(schema, strings.ReplaceAll(string(must(os.ReadFile(schema))), `"minProperties": 1`, `"minProperties": 0`))
		program := filepath.Join(dir, "tools/deploy.py")
		put(program, strings.ReplaceAll(string(must(os.ReadFile(program))), "HTTPSConnection", "HTTPConnection"))
		run(dir, "go", "build", "-o", "sitepub", "./cmd/sitepub")
	}
	programs, next := filepath.Join(w.dir, "programs"), filepath.Join(w.dir, "next")
	check(os.MkdirAll(programs, 0o755))
	check(os.MkdirAll(next, 0o755))
	install(programs, false)
	install(next, true)
	// The older program has published a report, and its state directory has other rights, as if somebody had changed them.
	check(os.RemoveAll(w.state("")))
	w.commit(example(""))
	host := w.file("host.json")
	old := func(args ...string) string {
		return run(programs, "./sitepub", append([]string{args[0], "--config", "configuration/publisher.json", "--host", host}, args[1:]...)...)
	}
	old(watchArgs...)
	live := w.netlify.live
	check(os.Chmod(w.state(""), 0o755))
	check(os.Chmod(w.state(settings.State.Journal), 0o644))
	count := len(w.writes())

	blocks := func(step string) (all []string) {
		text := regexp.MustCompile(`(?s)\n### ` + step + `\. .*?(?:\n### |\z)`).FindString(guide)
		for _, found := range regexp.MustCompile("(?s)```sh\n(.*?)```").FindAllStringSubmatch(text, -1) {
			all = append(all, found[1])
		}
		if len(all) == 0 {
			t.Fatalf("step %s has no commands", step)
		}
		return all
	}
	shell := func(code int, directory, commands string, texts ...string) string {
		t.Helper()
		head := `COMMIT=none
STATE=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["state"])' "$HOST_FILE")
sitepub() { one=$1; shift; "$DIRECTORY/sitepub" "$one" --config "$DIRECTORY/configuration/publisher.json" --host "$HOST_FILE" "$@"; }
`
		cmd := exec.Command("sh", "-c", head+strings.ReplaceAll(commands, "DEPLOY", live))
		cmd.Dir = w.dir
		cmd.Env = append(os.Environ(), "HOST_FILE="+host, "PROGRAMS="+programs, "NEXT="+next, "DIRECTORY="+directory)
		out, _ := cmd.CombinedOutput()
		for _, text := range texts {
			if cmd.ProcessState.ExitCode() != code || !strings.Contains(string(out), text) {
				t.Fatalf("code %d instead of %d, or no %q:\n%s\n%s", cmd.ProcessState.ExitCode(), code, text, commands, out)
			}
		}
		return string(out)
	}
	one := blocks("1")
	shell(0, programs, one[0], "")
	if out := old("watch", "--scope", "mip"); !strings.Contains(out, "Stopped: switch of the publishers") {
		t.Errorf("step 1: %s", out)
	}
	for _, commands := range one[1:] {
		shell(0, programs, commands, "")
	}
	for name, mode := range map[string]os.FileMode{"": 0o700, settings.State.Journal: 0o600, settings.State.Lock: 0o600, settings.State.Stop: 0o600} {
		if info := must(os.Stat(w.state(name))); info.Mode().Perm() != mode {
			t.Errorf("step 1: %q has %v", name, info.Mode())
		}
	}
	shell(0, next, blocks("2")[0], "The host file is right")
	shell(0, next, blocks("3")[0], "Nothing is open or in doubt. Last good release: "+live+" of sitepub")
	journal := must(os.ReadFile(w.state(settings.State.Journal)))
	w.own(settings.State.Journal, nil)
	w.line(record{Time: time.Now(), Tool: pageTool, Action: actionDraft, State: started})
	shell(0, next, blocks("3")[0], "Wrong: nothing is open or in doubt, but the journal names no release that is live")
	w.own(settings.State.Journal, journal)
	shell(0, next, blocks("4")[0], "version provided.al2 "+entries["version"].Package+" is there", "chat provided.al2 "+entries["chat"].Package+" is there")
	for _, command := range strings.Split(strings.TrimSpace(blocks("5")[0]), "\n") { // both refuse
		shell(1, next, command, "no kept state of deploy "+live+"; look at the site, then use sitepub adopt --live "+live)
	}
	shell(0, next, blocks("6")[0], "")
	shell(0, programs, "sitepub 2>&1 | grep adopt", "adopt")
	shell(0, programs, blocks("7")[0], "Accepted: "+live)
	shell(0, programs, blocks("8")[0], "are correct")
	out := shell(0, programs, strings.ReplaceAll(blocks("9")[0], "\nrm ", "\nrm "), "~ version", "Fingerprint", `"newVsLiveDigests": 0`, `"previous": "`+live+`"`, "Nothing new")
	if strings.Contains(out, "Refused") || w.stopFile() != "" {
		t.Errorf("step 9: stop %q, %s", w.stopFile(), out)
	}
	w.sound("switched")
	if len(w.writes()) != count || w.netlify.live != live {
		t.Errorf("sent %v", w.writes()[count:])
	}
	// The way back of step 6, and forward again.
	back := blocks("6")
	shell(0, programs, back[1], "")
	if out := old("check"); !strings.Contains(out, "are correct") {
		t.Errorf("the older program: %s", out)
	}
	if !slices.Contains(w.names("good"), live+".json") {
		t.Error("the state is gone")
	}
}
