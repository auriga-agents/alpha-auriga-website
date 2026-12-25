package main

import (
	"os"
	"regexp"
	"strings"
	"testing"
)

func exampleReport(t *testing.T) string {
	t.Helper()
	return string(must(os.ReadFile("testdata/example/reports/2026/12/28/index.qmd")))
}

// Each case adds one hostile or unclear thing to the valid example.
func TestHostileReports(t *testing.T) {
	good := exampleReport(t)
	if _, err := mip.rules.parse([]byte(good), false); err != nil {
		t.Fatal(err)
	}
	for name, c := range map[string]struct{ add, reason string }{
		"python cell":              {"```{python}\nprint(1)\n```", "code block with a language"},
		"r cell with tildes":       {"~~~ {r}\n1\n~~~", "code block with a language"},
		"cell in a list":           {"- ```{ojs}\n  1\n  ```", "code block with a language"},
		"mermaid":                  {"```{mermaid}\nflowchart\n```", "code block with a language"},
		"language only":            {"```python\n1\n```", "code block with a language"},
		"inline code":              {"`{python} 1+1`", "code with options"},
		"raw inline":               {"`<b>`{=html}", "code with options"},
		"raw block":                {"```{=html}\n<b>\n```", "code block with a language"},
		"include":                  {"{{< include /etc/passwd >}}", "shortcode"},
		"environment":              {"{{< env HOME >}}", "shortcode"},
		"meta shortcode":           {"{{< meta title >}}", "shortcode"},
		"video":                    {"{{< video https://example.org/x >}}", "shortcode"},
		"escaped shortcode":        {`\{\{\< env HOME \>\}\}`, "shortcode"},
		"encoded shortcode":        {`&#123;{< env HOME >}}`, "shortcode"},
		"script":                   {"<script>alert(1)</script>", "HTML markup"},
		"script in capitals":       {"<SCRIPT src=x></SCRIPT>", "HTML markup"},
		"event handler":            {`<img src=x onerror=alert(1)>`, "HTML markup"},
		"form":                     {`<form action="/x"><input></form>`, "HTML markup"},
		"frame":                    {`<iframe src="https://example.org"></iframe>`, "HTML markup"},
		"hidden comment":           {"<!-- x -->", "HTML markup"},
		"escaped backslash":        {`\\<script>alert(1)</script>`, "HTML markup"},
		"broken autolink":          {`<https://example.org/" onclick="x">`, "HTML markup"},
		"second metadata":          {"---\nfilters: [x.lua]\n---", "metadata"},
		"metadata end":             {"...\n", "metadata"},
		"metadata in a quote":      {"> ---\n> filters: [x.lua]\n> ---", "metadata"},
		"metadata in a list":       {"- a\n\n  ---\n  filters: [x.lua]\n  ---", "metadata"},
		"metadata in a definition": {"x\n: ---\n  filters: [x.lua]\n  ---", "metadata"},
		"metadata with a dot end":  {"1. a\n\n   ---\n   filters: [x.lua]\n   ...", "metadata"},
		"other block":              {"::: {.callout-note}\nx\n:::", "only claim cards"},
		"card with handler":        {`::: {#claim-x .claim-card onclick="x"}` + "\nx\n:::", "only claim cards"},
		"extra card":               {"::: {#claim-x .claim-card}\nx\n:::", "3 claim cards"},
		"foreign picture":          {"![x](https://example.org/x.png)", "unexpected picture"},
		"picture outside":          {"![x](../../../../../../images/logo.webp)", "unexpected picture"},
		"picture in a line":        {"Text ![x](assets/x.svg)", "unexpected picture"},
		"invisible character":      {"a\u200bb", "invisible character"},
		"direction override":       {"a\u202eb", "invisible character"},
		"carriage return":          {"a\rb", "invisible character"},
		"not UTF-8":                {"a\xffb", "not UTF-8"},
	} {
		_, err := mip.rules.parse([]byte(good+"\n"+c.add+"\n"), false)
		if err == nil || !strings.Contains(err.Error(), c.reason) {
			t.Errorf("%s: %v, want %q", name, err, c.reason)
		}
	}
	for _, text := range []string{"a \\<b> c", "1 < 2 and 3 > 2", "`x{y}`", "<https://example.org/a?b=1&c=2>", "***"} {
		if _, err := mip.rules.parse([]byte(good+"\n"+text+"\n"), false); err != nil {
			t.Errorf("%q: %v", text, err)
		}
	}
}

func TestMetadata(t *testing.T) {
	good := exampleReport(t)
	for name, line := range map[string]string{
		"filter": "filters: [evil.lua]", "header file": "include-in-header: /etc/passwd", "metadata file": "metadata-files: [x.yml]",
		"engine": "jupyter: python3", "bibliography": "bibliography: /etc/passwd", "resources": "resources: ['/etc/*']", "format": "format: revealjs",
		"nested": "format:\n  html:\n    include-in-header: x", "anchor": "title: &x \"y\"", "list": "- x", "repeated": `title: "Again"`,
		"shortcode": `description: "{{< env HOME >}}"`, "encoded shortcode": `description: "\u007b\u007b< env HOME >}}"`,
		"unknown": "author: x", "template": "template: x.html", "execute": "execute: true", "theme": "theme: x.scss", "tag": "!!python/object x: y",
	} {
		if _, err := mip.rules.parse([]byte(strings.Replace(good, "\n---\n", "\n"+line+"\n---\n", 1)), false); err == nil {
			t.Errorf("%s: metadata accepted", name)
		}
	}
	for old, wrong := range map[string]string{
		"date: 2026-12-28": "date: today", "idao-claim-ledger-count: 2": "idao-claim-ledger-count: 02", "source-count: 2\n": "", "source-count: 2": "source-count: many",
		`idao-assembly-digest: "sha256:`: `idao-assembly-digest: "sha256:x`, "title: ": "titel: ",
	} {
		if _, err := mip.rules.parse([]byte(strings.Replace(good, old, wrong, 1)), false); err == nil {
			t.Errorf("%s accepted", wrong)
		}
	}
	// A title is text, also when it looks like Markdown, HTML or YAML.
	r := report{rules: mip.rules, title: `</title><script>x</script> "q" \ *a*` + ": #", body: "\n## A\n"}
	if q := string(r.quarto(mip.look)); strings.Contains(q, "<script") {
		t.Errorf("title not escaped: %s", q)
	}
}

// The text can pass the first check and still produce something else. Then the rendered page is refused.
func TestRenderedReport(t *testing.T) {
	page := func(article string) string {
		return `<html><head><title>T</title></head><body><nav><h2 id="toc-title">On this page</h2><ul></ul><div class="toc-actions"></div></nav>
<main class="content" id="quarto-document-content" tabindex="-1">` + article + `</main></body></html>`
	}
	_, _, shell, err := mip.look.split(page("<p>Reference</p>"))
	if err != nil {
		t.Fatal(err)
	}
	reference := mip.rules.comparable(shell, "x")
	r := report{rules: mip.rules, landing: true}
	if _, err := r.checkRendered(mip.look, page(`<h2 id="a">A</h2><p><a href="#a">x</a> <a href="https://example.org/">y</a></p>`), "x", reference); err != nil {
		t.Fatal(err)
	}
	for _, article := range []string{
		`<script>x</script>`, `<p onclick="x">y</p>`, `<form></form>`, `<input>`, `<button>x</button>`, `<iframe></iframe>`, `<svg></svg>`,
		`<p style="background:url(x)">y</p>`, `<p class="modal">y</p>`, `<a href="javascript:x">y</a>`, `<a href="JAVASCRIPT:x">y</a>`,
		`<a href="java&#115;cript:x">y</a>`, `<a href="//example.org">y</a>`, `<a href="data:x">y</a>`, `<a href="#missing">y</a>`,
		`<img src="assets/x.svg">`, `<p id="toc-title">y</p>`, `<p id="a">y</p><p id="a">z</p>`, `<!-- x --><p>y</p>`, `<p a="1" a="2">y</p>`, `a < b`,
	} {
		if _, err := r.checkRendered(mip.look, page(article), "x", reference); err == nil {
			t.Errorf("accepted: %s", article)
		}
	}
	changed := strings.Replace(page("<p>x</p>"), "</head>", `<script src="x.js"></script></head>`, 1)
	if _, err := r.checkRendered(mip.look, changed, "x", reference); err == nil || !strings.Contains(err.Error(), "around it") {
		t.Errorf("changed shell: %v", err)
	}
}

func TestFigures(t *testing.T) {
	svg := func(inside string) []byte {
		return []byte(`<svg xmlns="http://www.w3.org/2000/svg" width="10">` + inside + `</svg>`)
	}
	if err := mip.rules.checkFigure(svg(`<g><text x="1">a &amp; b</text><line data-values="1,2//3"/></g>`)); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{
		`<script>x</script>`, `<g onload="x"/>`, `<style>x</style>`, `<image href="x"/>`, `<a href="https://example.org"><text/></a>`, `<use href="#a"/>`,
		`<foreignObject/>`, `<rect fill="url(https://example.org/x)"/>`, `<rect style="x"/>`, `<!-- x -->`, `<?x y?>`, `<g`, `<animate attributeName="x"/>`,
		`<x:rect xmlns:x="http://www.w3.org/1999/xhtml"/>`, `<rect xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="x"/>`,
	} {
		if mip.rules.checkFigure(svg(bad)) == nil {
			t.Errorf("accepted: %s", bad)
		}
	}
	for _, bad := range []string{"", "text", "<html></html>", `<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>`,
		`<svg xmlns="http://www.w3.org/2000/svg"/><svg xmlns="http://www.w3.org/2000/svg"/>`} {
		if mip.rules.checkFigure([]byte(bad)) == nil {
			t.Errorf("accepted: %s", bad)
		}
	}
	good := exampleReport(t)
	digest := regexpFind(good, `assets/figure-1-([0-9a-f]{64})`)
	for name, change := range map[string][2]string{
		"number": {"![Figure 1:", "![Figure 2:"}, "digest": {`data-asset-digest="sha256:` + digest, `data-asset-digest="sha256:` + strings.Repeat("0", 64)},
		"shortcode": {`fig-alt="Two`, `fig-alt="\{\{< env HOME >\}\} Two`}, "no text": {`fig-alt="Two`, `alt="Two`}, "handler": {` width="640"`, ` onload="x" width="640"`},
	} {
		if _, err := mip.rules.parse([]byte(strings.Replace(good, change[0], change[1], 1)), false); err == nil {
			t.Errorf("figure with wrong %s accepted", name)
		}
	}
}

// The markers must be exactly those that IDAO searches for in GitFullReportPublicationPort.
func TestMarkers(t *testing.T) {
	digest := "sha256:" + strings.Repeat("a", 64)
	page := mip.rules.digestMeta(digest) + mip.rules.countMeta(2) + strings.Repeat(`<div class="claim-card">`, 2) + `<img src="assets/figure-1-` + sha([]byte("x")) + `.svg" data-asset-digest="sha256:` + sha([]byte("x")) + `">`
	asset := func(data string) func(string) ([]byte, error) {
		return func(string) ([]byte, error) { return []byte(data), nil }
	}
	if err := mip.rules.checkMarkers(page, asset("x")); err != nil {
		t.Fatal(err)
	}
	if mip.rules.checkMarkers(page, asset("y")) == nil {
		t.Error("figure with other bytes accepted")
	}
	for _, bad := range []string{strings.Replace(page, `class="claim-card"`, `class="card"`, 1), page + mip.rules.digestMeta(digest), strings.Replace(page, digest, "sha256:0", 1)} {
		if mip.rules.checkMarkers(bad, nil) == nil {
			t.Error("damaged markers accepted")
		}
	}
	entry := `<ul><li><a href="reports/a/" data-assembly-digest="` + digest + `">a</a></li><li><a href="reports/b/">b</a></li></ul>`
	for link, ok := range map[string]bool{"reports/a/": true, "reports/b/": false, "reports/c/": false} {
		if err := mip.rules.checkLanding(entry, link, digest); (err == nil) != ok {
			t.Errorf("%s: %v", link, err)
		}
	}
	if got := escapeAttribute(`a&<>"'`); got != "a&amp;&lt;&gt;&quot;&#39;" {
		t.Error(got)
	}
}

func TestPages(t *testing.T) {
	good := "---\ntitle: \"x\"\n---\n\nText\n"
	for _, ok := range []string{good, good + "```{=html}\n<form></form>\n```\n", good + "```{.text}\nx\n```\n"} {
		if err := settings.checkPlainPage([]byte(ok)); err != nil {
			t.Errorf("%q: %v", ok, err)
		}
	}
	for _, bad := range []string{good + "```{python}\n1\n```\n", good + "  ~~~ { r }\n1\n~~~\n", good + "`{python} 1`", good + "`r 1`", good + "{{< env X >}}",
		"---\nfilters: [x.lua]\n---\n", "---\nformat: {html: {\"filters\": [x]}}\n---\n", "---\njupyter: x\n---\n", "---\n\"\\x66ilters\": x\n---\n", "Text", good + "<!-- events -->\n"} {
		if settings.checkPlainPage([]byte(bad)) == nil {
			t.Errorf("accepted: %q", bad)
		}
	}
}

func TestAddresses(t *testing.T) {
	for address, want := range map[string]string{
		"a.html": "/x/y/a.html", "../": "/x/", "./": "/x/y/", "/a?b#c": "/a", "https://alpha-auriga.com/z/": "/z/", "https://alpha-auriga.com": "/", "https://alpha-auriga.com?a=b": "/", "../../../../a": "/a", "%2e%2e/a": "/x/a",
		"https://example.org/a": "foreign", "//example.org/a": "foreign", "mailto:a@example.org": "", "data:x": "", "#a": "/x/y/index.html",
	} {
		got, err := resolve(address, "/x/y/index.html", "alpha-auriga.com")
		if name := map[bool]string{true: "foreign", false: got.path}[got.foreign]; err != nil || name != want {
			t.Errorf("%s: %q %v, want %q", address, name, err, want)
		}
	}
	for _, address := range []string{"javascript:x", `\\example.org`, " a", "java\tscript:x", "https://u:p@alpha-auriga.com/", "vbscript:x", "%zz"} {
		if got, err := resolve(address, "/x", "alpha-auriga.com"); err == nil {
			t.Errorf("%q accepted: %v", address, got)
		}
	}
	for _, html := range []string{"<a", "a < b", `<a b="1" b="2">`, "<!-- a", "<!--> x -->", "<script>x", `<p a="x"b>`} {
		if _, err := tokenize(html, true); err == nil {
			t.Errorf("accepted: %s", html)
		}
	}
}

func regexpFind(s, pattern string) string {
	return regexp.MustCompile(pattern).FindStringSubmatch(s)[1]
}

// The data block shows the original text of JSON escapes that the writer needs.
func TestOriginalText(t *testing.T) {
	for in, want := range map[string]string{
		`"\u007b\u007bclaim:x}}"`: `"{{claim:x}}"`, `\u003cb\u003e`: "&lt;b&gt;", `\\u007b`: `\\u007b`, `\\\u007b`: `\\{`, `\u0041`: `\u0041`, "u007b": "u007b",
	} {
		if got := showOriginal(in); got != want {
			t.Errorf("%s: %s, want %s", in, got, want)
		}
	}
}
