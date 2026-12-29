package main

import (
	"strings"
	"testing"
)

// The commit of a release comes out of the journal. A value that begins with a hyphen would be an option for Git, so only the ID of a commit gets
// there: contains neither says yes nor no to anything else.
func TestCommitIsNoOption(t *testing.T) {
	w := newWorld(t)
	w.write()
	repo := (&app{config: must(loadConfig(w.file("publisher.json"), w.file("host.json")))}).repository()
	if ok, err := repo.contains(w.shell, w.shell); !ok || err != nil {
		t.Errorf("the own commit: %v %v", ok, err)
	}
	for _, commit := range []string{"--all", "-a", "--octopus", "--help", "HEAD", "", w.shell + "\n"} {
		if ok, err := repo.contains(w.shell, commit); ok || err == nil || !strings.Contains(err.Error(), "by its ID") {
			t.Errorf("%q: %v %v", commit, ok, err)
		}
	}
}
