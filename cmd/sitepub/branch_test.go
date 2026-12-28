package main

import (
	"maps"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

const reportBranch = "market-reports"

// onBranch makes a commit with exactly these files on a branch without a common history with main.
func (w *world) onBranch(name string, files map[string]*string) string {
	w.t.Helper()
	w.git("checkout", "-q", "--orphan", "next")
	w.git("rm", "-r", "-q", "-f", "--ignore-unmatch", ".")
	return w.addOnBranch(name, files)
}

// addOnBranch commits on what is checked out and goes back to main.
func (w *world) addOnBranch(name string, files map[string]*string) string {
	w.t.Helper()
	for file, data := range files {
		put(filepath.Join(w.work, file), *data)
	}
	w.git("add", "-A", "-f")
	w.git("commit", "-q", "-m", "Reports")
	w.git("push", "-q", "--force", "origin", "HEAD:"+name)
	commit := w.git("rev-parse", "HEAD")
	w.git("checkout", "-q", "main")
	if name := w.git("branch", "--list", "next"); name != "" {
		w.git("branch", "-q", "-D", "next")
	}
	return commit
}

func (w *world) scope(name string) map[string]any {
	return w.config["scopes"].(map[string]any)[name].(map[string]any)
}

// A scope with a branch of its own: its commits come only from there, and that branch brings nothing else.
func TestBranchOfAScope(t *testing.T) {
	w := newWorld(t)
	w.scope("mip")["branch"] = reportBranch
	w.expect(1, "git failed", "watch", "--scope", "mip", "--publish") // the branch does not exist
	files := example("")
	base := w.onBranch(reportBranch, files)
	if len(w.writes()) != 0 {
		t.Fatal("something was sent without the branch")
	}
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	if w.liveFile(reportPage) == "" {
		t.Fatal("the report of the branch is not live")
	}
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")

	// The other pages come from the branch of the repository, also if the other branch has a file with this name.
	page := str("---\ntitle: \"New\"\n---\n\nText\n")
	decoy := second()
	decoy["en/about.qmd"] = page
	onMain := w.commit(decoy) // with a report, which nothing may publish from here
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")
	w.expect(1, "is not pushed to "+reportBranch, "plan", "--commit", onMain, "--scope", "mip")
	w.git("checkout", "-q", "-b", "next", base)
	both := w.addOnBranch(reportBranch, map[string]*string{"en/about.qmd": str(strings.Replace(*page, "Text", "Planted", 1))})
	w.expect(1, "is not pushed to main", "plan", "--commit", both, "--page", "en/about.qmd")
	w.expect(1, "is not pushed to "+reportBranch, "plan", "--commit", onMain, "--page", reportQMD)
	w.expect(1, "is not pushed to main", "plan", "--commit", both, "--page", reportQMD, "--page", "en/about.qmd")
	w.expect(1, "is not pushed to "+reportBranch, "plan", "--commit", onMain, "--page", "en/about.qmd", "--page", reportQMD)
	w.release("--commit", onMain, "--page", "en/about.qmd")
	w.expect(0, "Nothing new", "watch", "--scope", "mip", "--publish")
	if w.liveFile(secondPage) != "" {
		t.Error("a report of the other branch is live")
	}

	// A correction by hand and the next report come from the branch of the scope.
	fixed := edit(files, reportQMD, "This report is synthetic", "This corrected report is synthetic")
	w.git("checkout", "-q", "-b", "next", both)
	correction := w.addOnBranch(reportBranch, fixed)
	w.release("--commit", correction, "--page", reportQMD)
	next := second()
	next[reportQMD] = fixed[reportQMD]
	w.git("checkout", "-q", "-b", "next", correction)
	w.addOnBranch(reportBranch, next)
	w.expect(0, "Live: ", "watch", "--scope", "mip", "--publish")
	if w.liveFile(secondPage) == "" || !strings.Contains(w.liveFile(reportPage), "corrected") {
		t.Error("the second report or the correction is not live")
	}
	if about := w.liveFile("/about.html"); strings.Contains(about, "Planted") || !strings.Contains(about, "Text") {
		t.Error("the branch of the scope changed another page")
	}

	// A branch that lost a published commit stops the run, and so does the commit of the website on the wrong branch.
	count := len(w.writes())
	w.onBranch(reportBranch, next)
	w.expect(1, "the branch "+reportBranch+" no longer has the published commit", "watch", "--scope", "mip", "--publish")
	if len(w.writes()) != count {
		t.Error("the run after a lost commit wrote something")
	}
	w = newWorld(t)
	w.scope("mip")["branch"] = reportBranch
	w.set("repository", "shellCommit", w.onBranch(reportBranch, files))
	w.expect(1, "is not pushed to main", "watch", "--scope", "mip", "--publish")
	if len(w.writes()) != 0 {
		t.Error("the run with a wrong website commit wrote something")
	}
}

// The table of contents has classes that the text of a report may not have: one of them hides its content.
func TestClassesOfTheContents(t *testing.T) {
	page := func(contents, article string) string {
		return `<html><head><title>T</title></head><body><nav><h2 id="toc-title">On this page</h2>` + contents + `<div class="toc-actions"></div></nav>
<main class="content" id="quarto-document-content" tabindex="-1">` + article + `</main></body></html>`
	}
	const text = `<h2 id="a">A</h2><h3 id="b">B</h3>`
	_, _, shell, err := mip.look.split(page(`<ul></ul>`, text))
	if err != nil {
		t.Fatal(err)
	}
	reference, r := mip.rules.comparable(shell, "x"), report{rules: mip.rules, landing: true}
	nested := func(class string) string {
		return `<ul><li><a href="#a">A</a><ul class="` + class + `"><li><a href="#b">B</a></li></ul></li></ul>`
	}
	before := slices.Clone(mip.rules.Article.Classes)
	for _, x := range []struct{ contents, article, reason string }{
		{nested("collapse"), text, ""},
		{nested("modal"), text, `class="modal"`},
		{nested("collapse"), text + `<p>x <span class="collapse">hidden</span></p>`, `class="collapse"`},
		{`<ul></ul>`, text + `<div class="claim-card collapse">hidden</div>`, "collapse"},
		{`<ul class="collapse"><li><script>x</script></li></ul>`, text, "script"},
	} {
		_, err := r.checkRendered(mip.look, page(x.contents, x.article), "x", reference)
		if (err == nil) != (x.reason == "") || err != nil && !strings.Contains(err.Error(), x.reason) {
			t.Errorf("%s %s: %v", x.contents, x.article, err)
		}
	}
	if !slices.Equal(before, mip.rules.Article.Classes) {
		t.Error("the check changed the list of the text")
	}
}

// The user that writes the reports may not write to the branch of the pages, so the real settings keep the two apart.
func TestReportsHaveTheirOwnBranch(t *testing.T) {
	if settings.Scopes["mip"].Branch == settings.Repository.Branch {
		t.Errorf("the scope mip reads the reports from %s, the branch of the pages", settings.Repository.Branch)
	}
}

// Invalid names of branches and overlapping scopes stop every command, also those that read no branch.
func TestScopeSettings(t *testing.T) {
	w := newWorld(t)
	for _, part := range []map[string]any{w.config["repository"].(map[string]any), w.scope("mip")} {
		before := part["branch"]
		for _, name := range []string{"", "bad branch", ".hidden", "a..b", "a.", "-a", "a/-b", "/a", "a/", "a//b", "a/.b", "a:b", "a~1", "+a", "main\n"} {
			part["branch"] = name
			w.expect(1, "branch", "check")
		}
		part["branch"] = before
	}
	for _, name := range []string{"market-reports", "dione/page-publisher", "v1.2", "a_b"} {
		w.scope("mip")["branch"] = name
		w.expect(1, "the journal has no release", "check")
	}
	w.scope("mip")["branch"] = "main"
	other := maps.Clone(w.scope("mip"))
	w.config["scopes"].(map[string]any)["other"] = other
	for _, x := range []struct{ source, prefix string }{
		{"en/labs/market-intelligence-pulse/", "/other/"}, {"en/labs/market-intelligence-pulse/reports/", "/other/"}, {"en/labs/", "/other/"},
		{"en/other/", "/labs/market-intelligence-pulse/"}, {"en/other/", "/labs/market-intelligence-pulse/reports/"}, {"en/other/", "/labs/"},
	} {
		other["source"], other["prefix"] = x.source, x.prefix
		w.expect(1, "scopes mip and other overlap", "check")
	}
	other["source"], other["prefix"] = "en/labs/market-intelligence-pulse-2/", "/labs/market-intelligence-pulse-2/"
	w.expect(1, "the journal has no release", "check")
}
