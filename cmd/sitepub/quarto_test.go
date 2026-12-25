package main

import (
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// TestRealSite publishes the example report with the real website source, npm and Quarto, to the fake server. With
// SITEPUB_STYLE names another style of the configuration for the scope. With
// SITEPUB_OUT=DIR it leaves the resulting site there for tools/publisher-browser.cjs.
func TestRealSite(t *testing.T) {
	style := os.Getenv("SITEPUB_STYLE")
	quarto, err := exec.LookPath("quarto")
	npm, err2 := exec.LookPath("npm")
	if err != nil || err2 != nil || testing.Short() {
		t.Skip("needs Quarto and npm")
	}
	w := newWorld(t)
	root := must(filepath.Abs("../.."))
	source := strings.TrimSpace(string(must(exec.Command("git", "-C", root, "rev-parse", "HEAD").Output())))
	w.git("fetch", "-q", root, "HEAD")
	w.git("reset", "-q", "--hard", source)
	w.git("push", "-q", "--force", "origin", "HEAD:main")
	w.host["programs"] = map[string]any{"quarto": must(filepath.EvalSymlinks(quarto)), "npm": must(filepath.Abs(npm))}
	w.host["npmCache"] = strings.TrimSpace(string(must(exec.Command(npm, "config", "get", "cache").Output())))
	w.set("repository", "shellCommit", source)
	if style != "" {
		w.config["scopes"].(map[string]any)["mip"].(map[string]any)["style"] = style
	}
	files := w.netlify.deploys[first].Files
	for _, release := range []string{"2026-12-24-interim", "2026-12-24-reading", "2026-12-24-navigation", "2026-12-24-portraits", "2026-12-25-history-library", "2026-12-25-results"} {
		dir := filepath.Join(root, "releases", release)
		check(filepath.WalkDir(dir, func(name string, entry os.DirEntry, err error) error {
			if err == nil && !entry.IsDir() && entry.Name() != ".overlay.json" {
				rel, _ := filepath.Rel(dir, name)
				data := must(os.ReadFile(name))
				files["/"+rel] = fileDigest(data)
				w.netlify.bytes[fileDigest(data)] = data
			}
			return err
		}))
	}
	check(os.RemoveAll(filepath.Join(w.work, "en/labs"))) // only synthetic reports here
	report := example("")
	for name, data := range finished() { // one landing page for both formats
		if name != finishedHome {
			report[name] = data
		}
	}
	*report[landingFile] += "- [2026-12-29](reports/2026/12/29/security-stock-isin-xx0000000000/){data-assembly-digest=\"" +
		regexpFind(*report[finishedFile], `(sha256:[0-9a-f]{64})`) + "\"} [2 claims]{.report-info}\n"
	commit := w.commit(report)
	out := w.release("--commit", commit, "--scope", "mip")
	t.Log(out)
	if out := w.expect(0, "New 0, replaced 0", "plan", "--commit", commit, "--scope", "mip"); !strings.Contains(out, "Fingerprint") {
		t.Error("the second render differs")
	}
	page := w.liveFile(mipPrefix + "reports/2026/12/28/index.html")
	for _, part := range []string{`<title>Example report: Alpha &amp; Beta – it's synthetic</title>`, `alt="Two lines: Alpha rises, Beta doesn&#39;t"`,
		`Figure 1: Synthetic index values &amp; no market data`, `stayed at $100 `, `{"claims":[{"id":"analysis-1:clm.alpha","note":"&lt;plain text&gt; {{claim:analysis-1:clm.alpha}}"}]}`,
		`href="../../../../../../results.html"`, homeMark,
		`<p><a href="../../../../">Market Intelligence Pulse</a> <span class="report-badge">Report date 2026-12-28</span> <span class="report-badge">2 claims</span> <span class="report-badge">2 sources</span></p>`,
		`licensed under <a href="https://creativecommons.org/licenses/by/4.0/"`} {
		if !strings.Contains(page, part) {
			t.Errorf("missing in the page: %s", part)
		}
	}
	if strings.Contains(page, "chat") && strings.Contains(page, "chatbot.js") {
		t.Error("the page has the closed chat")
	}
	defer func() { // the site of the example, before the pages below
		if t.Failed() {
			t.Log(w.out.String())
		}
	}()
	if dir := os.Getenv("SITEPUB_OUT"); dir != "" {
		for name := range w.liveFiles() {
			put(filepath.Join(dir, name), w.liveFile(name))
		}
	}

	// Texts with characters that mean something in Markdown, YAML or HTML.
	special := example("security-stock-ticker-xnas-a--b")
	text := special[mipSource+"reports/2026/12/28/security-stock-ticker-xnas-a--b/index.qmd"]
	*text = strings.Replace(*text, `title: "Example report: Alpha & Beta – it's synthetic"`, `title: "A \"B\" <b> *x* {< env HOME >} $5 @c [d](e) #f: -- g\\h"`, 1)
	*text = strings.Replace(*text, "Figure 1: Synthetic index values & no market data", `Figure 1: Costs \*rose\* from \$5 to \$6 \[est.\], a \< b, that is a caption with much more than eighty characters`, 1)
	*text = strings.Replace(*text, `fig-alt="Two lines: Alpha rises, Beta doesn't"`, `fig-alt="A \"quote\", 1 < 2 & it's 5%"`, 1)
	*text += "\n## Überblick & Größe\n\nMail @user, $5 and $6, 1 < 2, a_b_c, x -- y ... \"z\" <https://example.org/?a=1&b=2>\n\n1. One\n2. Two\n\n> Quote\n\n***\n\n`code {x}`\n"
	delete(special, landingFile)
	maps.Copy(report, special)
	*report[landingFile] += "- [Second](reports/2026/12/28/security-stock-ticker-xnas-a--b/){data-assembly-digest=\"" + regexpFind(*text, `(sha256:[0-9a-f]{64})`) + "\"}\n"
	w.release("--commit", w.commit(report), "--scope", "mip")
	page = w.liveFile(mipPrefix + "reports/2026/12/28/security-stock-ticker-xnas-a--b/index.html")
	for _, part := range []string{`&lt;b&gt; *x* {&lt; env HOME &gt;} $5 @c [d](e) #f: -- g\h`, `alt="A &quot;quote&quot;, 1 &lt; 2 &amp; it&#39;s 5%"`,
		`Figure 1: Costs *rose* from $5 to $6 [est.], a &lt; b, that is a caption with much more than eighty characters`, `x -- y ... "z"`, `<code>code {x}</code>`} {
		if !strings.Contains(page, part) {
			t.Errorf("missing in the second page: %s", part)
		}
	}

	// Ordinary pages in both languages, with drawings, image maps and links to other pages.
	before := w.liveFiles()
	w.release("--commit", source, "--page", "en/about.qmd", "--page", "de/timeline.qmd", "--page", "en/index.qmd", "--page", "en/survey-presentation.qmd", "--page", "en/results.qmd", "--page", "de/results.qmd")
	for _, name := range changed(before, w.liveFiles()) {
		if name != "/about.html" && name != "/de/timeline.html" && name != "/index.html" && name != "/survey-presentation.html" && !strings.HasSuffix(name, "/results.html") && !settings.isShared(name) {
			t.Errorf("%s changed", name)
		}
	}
	for name, reason := range map[string]string{"en/discussion.qmd": "foreign host", "en/survey.qmd": "survey.js loads",
		"en/events.qmd": "only a part", "de/meet.qmd": "only a part", "en/bibliography.qmd": "only a part", "en/survey-concept.qmd": "runs code"} {
		w.expect(1, reason, "plan", "--commit", source, "--page", name)
	}
	for name := range w.liveFiles() {
		if html := w.liveFile(name); strings.HasSuffix(name, ".html") && before[name] != w.liveFiles()[name] && regexp.MustCompile(`alpha-auriga\\?\.netlify`).MatchString(html) {
			t.Errorf("%s names the former address", name)
		}
	}
	if !strings.Contains(page, `<meta property="og:image" content="https://alpha-auriga.com/labs/`) {
		t.Error("og:image does not have the public address")
	}

	// Another look is a matter of the configuration: here a style sheet that no release knows.
	look := w.config["styles"].(map[string]any)[w.config["scopes"].(map[string]any)["mip"].(map[string]any)["style"].(string)].(map[string]any)
	options := look["options"].([]any)
	for i, line := range options {
		if strings.HasPrefix(line.(string), "css: ") {
			options[i] = "css: /report-look.css"
		}
	}
	look["files"] = []any{"styles/report-look.css"}
	put(w.file("styles/report-look.css"), ".claim-card { border: 1px solid }")
	third := example("security-look")
	delete(third, landingFile)
	*report[landingFile] += "- [Third](reports/2026/12/28/security-look/){data-assembly-digest=\"" + regexpFind(*text, `(sha256:[0-9a-f]{64})`) + "\"}\n"
	maps.Copy(report, third)
	w.release("--commit", w.commit(report), "--scope", "mip")
	sheet := regexpFind(w.liveFile(mipPrefix+"reports/2026/12/28/security-look/index.html"), `href="(/shared/[^"]+/report-look\.css)"`)
	if !strings.Contains(w.liveFile(sheet), ".claim-card") {
		t.Error("the style sheet of the scope is missing")
	}
}
