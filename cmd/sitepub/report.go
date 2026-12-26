package main

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"html"
	"io"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

// The rules for report pages that are published without a person reading them first.
// docs/QMD-REPORT-FORMAT.md describes the same rules for authors.

// rules say what a page of a scope may contain. The names and lists come from the configuration; the code knows the
// syntax of QMD, HTML and SVG.
type rules struct {
	Markers     struct{ Digest, Count, Card, Entry, Asset string }
	SourceCount string
	ClaimAnchor string
	Article     allowed
	Contents    struct{ Classes []string } // only in the table of contents
	Finished    struct {
		allowed
		Metadata       pattern
		Scripts        []string
		StyleRules     []string
		StyleFunctions []string
	}
	Figure struct {
		File, Label  string
		Number, Size string // parts of a pattern
		Elements     []string
		Attributes   map[string]pattern
	}
	PageLimit, FigureLimit, AttachmentLimit int

	digest, count, cardOpen, figureLine, figureFile *regexp.Regexp
}

// A line that can start or end a metadata block. Pandoc also reads a block inside a quote, a list or another element, so
// no line may end with a separate ---.
const metadataLine = `(?m)(?:^|[ \t>])---[ \t]*$|^[ \t>]*\.\.\.[ \t]*$`

const digestText = `sha256:[0-9a-f]{64}`

func (r *rules) compile() (err error) {
	quote := regexp.QuoteMeta
	label := strings.ReplaceAll(quote(r.Figure.Label), quote("{number}"), `(`+r.Figure.Number+`)`)
	file := strings.NewReplacer(quote("{number}"), `(`+r.Figure.Number+`)`, quote("{digest}"), `([0-9a-f]{64})`).Replace(quote(r.Figure.File))
	for _, x := range []struct {
		to   **regexp.Regexp
		text string
	}{
		{&r.digest, `name="` + quote(r.Markers.Digest) + `" content="(` + digestText + `)"`},
		{&r.count, `name="` + quote(r.Markers.Count) + `" content="(\d+)"`},
		{&r.cardOpen, `^::: \{#` + quote(r.ClaimAnchor) + `[A-Za-z0-9][A-Za-z0-9._:-]* \.` + quote(r.Markers.Card) + `\}$`},
		{&r.figureFile, `^` + file + `$`},
		{&r.figureLine, `^!\[` + label + `((?:[^\]\\]|\\.)+)\]\((` + file + `)\)\{fig-alt="((?:[^"\\]|\\.)+)" ` +
			quote(r.Markers.Asset) + `="(` + digestText + `)" width="(` + r.Figure.Size + `)" height="(` + r.Figure.Size + `)"\}$`},
	} {
		if *x.to, err = regexp.Compile(x.text); err != nil {
			return err
		}
	}
	return nil
}

var (
	frontRule  = regexp.MustCompile(`(?s)\A---\n(.*?)\n---\n(.*)\z`)
	fieldRule  = regexp.MustCompile(`^([a-z-]+): (.+)$`)
	digestRule = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	dateRule   = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

	// What the text of a report must not contain. Everything else is checked again after the render.
	refusedText = []struct {
		rule   *regexp.Regexp
		reason string
	}{
		{regexp.MustCompile("(?m)(?:`{3,}|~{3,})[ \t]*[^\\s`~]"), "a code block with a language or options"},
		{regexp.MustCompile("`\\{|\\{="), "code with options or a raw block"},
		{regexp.MustCompile(metadataLine), "a line that ends with ---, or has only ... (it could start metadata)"},
	}
	markup      = regexp.MustCompile(`(\\*)<[A-Za-z/!?]`)
	autolink    = regexp.MustCompile(`^<https?://[^\s<>"]+>`)
	fencedLine  = regexp.MustCompile(`(?m)^.*:::.*$`)
	pictureLine = regexp.MustCompile(`(?m)^.*(?:^|[^\\\n])!\[.*$`)
	escaped     = regexp.MustCompile(`\\([!-/:-@\[-` + "`" + `{-~])`)
)

type figure struct {
	number                     int
	path, digest, alt, caption string
}

// A report is a checked source: a report page or the landing page.
type report struct {
	rules       *rules
	landing     bool
	title       string
	description string
	date        string
	assembly    string // sha256:…
	claims      int
	sources     int
	home        string // address of the landing page, relative to the page
	body        string
	figures     []figure
}

func (rules *rules) parse(data []byte, landing bool) (report, error) {
	r := report{rules: rules, landing: landing}
	if !utf8.Valid(data) {
		return r, refuse("not UTF-8")
	}
	for _, c := range string(data) {
		if c != '\n' && (unicode.Is(unicode.Cc, c) || unicode.Is(unicode.Cf, c) || c == '\u2028' || c == '\u2029') {
			return r, refuse("invisible character U+%04X", c)
		}
	}
	parts := frontRule.FindStringSubmatch(string(data))
	if parts == nil {
		return r, refuse("no metadata block at the start")
	}
	r.body = parts[2]
	if err := r.metadata(parts[1]); err != nil {
		return r, err
	}
	// Quarto resolves a shortcode in the metadata and in attributes also when each character is escaped.
	if shortcode(parts[1]) || shortcode(r.title) || shortcode(r.description) || shortcode(r.body) {
		return r, refuse("a shortcode or include ({{)")
	}
	for _, x := range refusedText {
		if m := x.rule.FindString(r.body); m != "" {
			return r, refuse("%s: %q", x.reason, strings.TrimSpace(m))
		}
	}
	for _, at := range markup.FindAllStringSubmatchIndex(r.body, -1) {
		// An odd number of backslashes makes the bracket a character of the text.
		if found := r.body[at[3]:]; (at[3]-at[2])%2 == 0 && !autolink.MatchString(found) {
			return r, refuse("HTML markup: %q", strings.SplitN(found, "\n", 2)[0])
		}
	}
	cards := 0
	for _, line := range fencedLine.FindAllString(r.body, -1) {
		if rules.cardOpen.MatchString(line) {
			cards++
		} else if line != ":::" {
			return r, refuse("only claim cards may use :::, found %q", line)
		}
	}
	if cards != r.claims {
		return r, refuse("%d claim cards, but %s is %d", cards, rules.Markers.Count, r.claims)
	}
	for _, line := range pictureLine.FindAllString(r.body, -1) {
		m := rules.figureLine.FindStringSubmatch(line)
		if m == nil || landing {
			return r, refuse("unexpected picture: %q", line)
		}
		n := len(r.figures) + 1
		if m[1] != strconv.Itoa(n) || m[4] != m[1] || "sha256:"+m[5] != m[7] {
			return r, refuse("figure %d has a wrong number or digest", n)
		}
		r.figures = append(r.figures, figure{n, m[3], "sha256:" + m[5], escaped.ReplaceAllString(m[6], "$1"), escaped.ReplaceAllString(m[2], "$1")})
	}
	return r, nil
}

func shortcode(s string) bool {
	return strings.Contains(html.UnescapeString(strings.ReplaceAll(s, `\`, "")), "{{")
}

// metadata reads the few allowed fields. The file never reaches a YAML parser: the program writes its own block.
func (r *report) metadata(block string) error {
	seen, names := map[string]bool{}, r.rules.Markers
	for _, line := range strings.Split(block, "\n") {
		m := fieldRule.FindStringSubmatch(line)
		if m == nil || seen[m[1]] {
			return refuse("unexpected metadata line %q", line)
		}
		key, value := m[1], m[2]
		seen[key] = true
		if strings.HasPrefix(value, `"`) {
			if json.Unmarshal([]byte(value), &value) != nil || strings.ContainsFunc(value, unicode.IsControl) {
				return refuse("invalid text in metadata field %s", key)
			}
		} else if key == "title" || key == "description" {
			return refuse("metadata field %s needs double quotes", key)
		}
		switch {
		case key == "title" && strings.TrimSpace(value) != "":
			r.title = value
		case key == "description" && strings.TrimSpace(value) != "":
			r.description = value
		case key == "date" && !r.landing && dateRule.MatchString(value):
			r.date = value
		case key == names.Digest && !r.landing && digestRule.MatchString(value):
			r.assembly = value
		case (key == names.Count || key == r.rules.SourceCount) && !r.landing:
			n, err := strconv.Atoi(value)
			if err != nil || n < 0 || strconv.Itoa(n) != value {
				return refuse("invalid %s", key)
			}
			if key == names.Count {
				r.claims = n
			} else {
				r.sources = n
			}
		default:
			return refuse("metadata field %q is unknown or invalid", key)
		}
	}
	need := []string{"title"}
	if !r.landing {
		need = []string{"title", "date", names.Digest, names.Count, r.rules.SourceCount}
	}
	for _, key := range need {
		if !seen[key] {
			return refuse("metadata field %s is missing", key)
		}
	}
	return nil
}

var punctuation = regexp.MustCompile(`[!-/:-@\[-` + "`" + `{-~]`)

func plainText(s string) string {
	quoted, _ := json.Marshal(punctuation.ReplaceAllString(s, `\$0`))
	return string(quoted)
}

// quarto returns the file for the render: the program's own metadata, the options of the style and the checked text.
func (r report) quarto(look *style) []byte {
	var b strings.Builder
	fmt.Fprintf(&b, "---\ntitle: %s\n", plainText(r.title))
	if r.description != "" {
		fmt.Fprintf(&b, "description: %s\n", plainText(r.description))
	}
	if r.date != "" {
		fmt.Fprintf(&b, "date: \"%s\"\n", r.date)
	}
	for _, line := range look.Options {
		b.WriteString(line + "\n")
	}
	if !r.landing {
		fmt.Fprintf(&b, "include-in-header:\n  - text: |\n      %s\n      %s\n", r.rules.digestMeta(r.assembly), r.rules.countMeta(r.claims))
	}
	b.WriteString("---\n")
	if !r.landing {
		b.WriteString("\n" + strings.NewReplacer("{landing}", r.home, "{date}", r.date, "{claims}", strconv.Itoa(r.claims),
			"{sources}", strconv.Itoa(r.sources)).Replace(look.Introduction) + "\n")
	}
	b.WriteString(pictureLine.ReplaceAllStringFunc(r.body, func(line string) string {
		return strings.Replace(line, "{fig-alt=", "{."+look.FigureClass+" fig-alt=", 1)
	}))
	return []byte(b.String())
}

func (r *rules) digestMeta(digest string) string {
	return `<meta name="` + r.Markers.Digest + `" content="` + digest + `">`
}

func (r *rules) countMeta(claims int) string {
	return fmt.Sprintf(`<meta name="%s" content="%d">`, r.Markers.Count, claims)
}

// referencePage has the same settings as a report, but fixed text. Its menu, styles and scripts are what every
// report must have, byte for byte.
func (r *rules) referencePage() report {
	return report{rules: r, title: "Reference", assembly: "sha256:" + sha(nil), home: "/", body: "\n## Reference\n\nText.\n"}
}

// split cuts a rendered page into the parts that the report wrote (article and table of contents) and the shell.
func (look *style) split(page string) (article, contents, shell string, err error) {
	cut := func(s, from, to string) (before, inside, after string) {
		i, j := strings.Index(s, from), strings.Index(s, to)
		if err != nil || i < 0 || j < i || strings.Count(s, from) != 1 || strings.Count(s, to) != 1 {
			err = refuse("unexpected structure of a rendered report (is there a ## heading?)")
			return
		}
		return s[:i], s[i : j+len(to)], s[j+len(to):]
	}
	head, article, tail := cut(page, look.Article.Start, look.Article.End)
	before, contents, after := cut(head, look.Contents.Start, look.Contents.End)
	contents = strings.TrimSuffix(strings.TrimPrefix(contents, look.Contents.Start), look.Contents.End)
	return article, contents, before + "<toc>" + after + "<main>" + tail, err
}

var (
	variableHead = regexp.MustCompile(`<title>[^<]*</title>|<meta (?:name|property)="(?:og:[a-z:]+|twitter:[a-z:]+|description|dcterms\.date)" content="[^"]*">`)
	parentSteps  = regexp.MustCompile(`(?:\.\./)+`)
	blank        = regexp.MustCompile(`\s+`)
)

// comparable removes what may differ between the shells of two reports: title, metadata, depth and source address.
func (r *rules) comparable(shell, source string) string {
	for _, marker := range []*regexp.Regexp{r.digest, r.count} {
		shell = strings.ReplaceAll(shell, "<meta "+marker.FindString(shell)+">", "")
	}
	shell = variableHead.ReplaceAllString(shell, "")
	shell = parentSteps.ReplaceAllString(strings.ReplaceAll(shell, source, "SOURCE"), "")
	return blank.ReplaceAllString(shell, " ")
}

// checkElements accepts only the elements and attributes that the configuration names. figures has the pictures that
// the page may show, ids the places that a link may jump to.
func (list allowed) checkElements(tokens []token, figures []figure, ids map[string]int, content func(token) error) error {
	for _, t := range tokens {
		if t.kind == comment && strings.TrimSpace(t.text) != "" {
			return refuse("a comment in the text of a report")
		}
		if t.kind == raw {
			if err := content(t); err != nil {
				return err
			}
		}
		if (t.kind == startTag || t.kind == endTag) && !slices.Contains(list.Elements, t.name) {
			return refuse("unexpected element <%s> in the text of a report", t.name)
		}
		for _, a := range t.attrs {
			rule, known := list.Attributes[a.name]
			ok := known && rule.MatchString(a.value)
			switch {
			case a.name == "class" && !known:
				ok = !slices.ContainsFunc(strings.Fields(a.value), func(c string) bool { return !slices.Contains(list.Classes, c) })
			case a.name == "href" && t.name == "a":
				ok = strings.HasPrefix(a.value, "#") || strings.HasPrefix(a.value, "https://") ||
					strings.HasPrefix(a.value, "http://") || !strings.ContainsAny(a.value, ":") && !strings.HasPrefix(a.value, "//")
				if id, jump := strings.CutPrefix(a.value, "#"); jump && ids[id] == 0 {
					return refuse("jump to a missing place: %q", a.value)
				}
			case a.name == "href" && t.name == "link":
				ok = true // checked by the caller
			case a.name == "src":
				ok = t.name == "img" && slices.ContainsFunc(figures, func(f figure) bool { return f.path == a.value })
			}
			if a.name == "id" && ids[a.value] != 1 {
				return refuse("repeated ID %q", a.value)
			}
			if !ok {
				return refuse("unexpected attribute %s=%q in <%s>", a.name, a.value, t.name)
			}
		}
	}
	return nil
}

func countIDs(tokens []token) map[string]int {
	ids := map[string]int{}
	for _, t := range tokens {
		if id, ok := t.attr("id"); ok {
			ids[id]++
		}
	}
	return ids
}

// readFinished checks a finished HTML page. It is published byte for byte, so there is nothing to repair: the page
// has only known elements, no script except the known ones, and no load except its figures. address is its own one.
func (r *rules) readFinished(data []byte, address string, marked bool) (report, error) {
	page, result := string(data), report{rules: r}
	if !utf8.Valid(data) {
		return result, refuse("not UTF-8")
	}
	if at := strings.IndexFunc(page, func(c rune) bool { return unicode.IsControl(c) && c != '\n' && c != '\t' }); at >= 0 {
		return result, refuse("a control character at byte %d", at)
	}
	tokens, err := tokenize(page, true)
	if err != nil {
		return result, err
	}
	if result.figures, err = r.figures(tokens); err != nil {
		return result, err
	}
	err = r.Finished.checkElements(tokens, result.figures, countIDs(tokens), func(t token) error {
		if t.name == "script" && !slices.Contains(r.Finished.Scripts, sha([]byte(t.text))) {
			return refuse("an unknown script")
		}
		if t.name == "style" {
			return r.checkStyle(t.text)
		}
		return nil
	})
	if err != nil {
		return result, err
	}
	for _, t := range tokens {
		if t.kind != startTag {
			continue
		}
		if name, ok := t.attr("name"); t.name == "meta" && ok && !r.Finished.Metadata.MatchString(name) {
			return result, refuse("unexpected metadata %q", name)
		}
		if t.name == "link" {
			rel, _ := t.attr("rel")
			if href, _ := t.attr("href"); rel != "canonical" || href != address {
				return result, refuse("unexpected <link>, or a canonical address that is not %s", address)
			}
		}
	}
	if m := r.digest.FindStringSubmatch(page); m != nil || marked {
		if err := r.checkMarkers(page, nil); err != nil {
			return result, err
		}
		result.assembly = m[1]
	}
	return result, nil
}

var (
	styleRule     = regexp.MustCompile(`@([^\s({;"']*)`)
	styleFunction = regexp.MustCompile(`([^\s(){}\[\];:,"'+*/<>=!]*)\(`)
)

// checkStyle accepts only the @ rules and functions of the configuration. None of them loads anything. Without
// comments and escapes there is only one spelling of each name.
func (r *rules) checkStyle(css string) error {
	if strings.Contains(css, "/*") || strings.Contains(css, `\`) {
		return refuse("a comment or an escaped character in a style")
	}
	for _, x := range []struct {
		rule *regexp.Regexp
		list []string
	}{{styleRule, r.Finished.StyleRules}, {styleFunction, r.Finished.StyleFunctions}} {
		for _, m := range x.rule.FindAllStringSubmatch(css, -1) {
			if x.rule == styleFunction && (m[1] == "" || m[1][0] == '@') {
				continue // only a bracket, or a rule that the first pattern has checked
			}
			if !slices.Contains(x.list, m[1]) {
				return refuse("%q is not allowed in a style", m[0])
			}
		}
	}
	return nil
}

// figures returns the pictures of a page. The digest stands in the picture or in the <figure> around it.
func (r *rules) figures(tokens []token) (found []figure, err error) {
	outer := ""
	for _, t := range tokens {
		switch {
		case t.name == "figure" && t.kind == startTag:
			outer, _ = t.attr(r.Markers.Asset)
		case t.name == "figure" && t.kind == endTag:
			outer = ""
		case t.name == "img" && t.kind == startTag:
			digest, ok := t.attr(r.Markers.Asset)
			if !ok {
				digest = outer
			}
			src, _ := t.attr("src")
			m := r.figureFile.FindStringSubmatch(src)
			if m == nil && digest == "" {
				continue // not a figure; checkElements refuses it in a text
			}
			if m == nil || "sha256:"+m[2] != digest || m[1] != strconv.Itoa(len(found)+1) {
				return nil, refuse("figure %d has a wrong file name, number or digest", len(found)+1)
			}
			found = append(found, figure{number: len(found) + 1, path: src, digest: digest})
		}
	}
	return found, nil
}

// A report may not contain "{{" or an HTML tag, also not in a data block. So the writer uses the escapes of JSON there,
// and the page shows the original text again.
var (
	codeBlock  = regexp.MustCompile(`(?s)<pre><code>.*?</code></pre>`)
	jsonEscape = regexp.MustCompile(`\\+u00(?:7b|7d|3c|3e)`)
	originals  = map[string]string{"7b": "{", "7d": "}", "3c": "&lt;", "3e": "&gt;"}
)

func showOriginal(block string) string {
	return jsonEscape.ReplaceAllStringFunc(block, func(s string) string {
		slashes, code, _ := strings.Cut(s, "u00")
		if len(slashes)%2 == 0 {
			return s // a backslash of the text, followed by letters
		}
		return slashes[1:] + originals[code]
	})
}

// checkRendered compares a rendered report with the reference page and checks its text. It returns the page with
// the alternative texts written as the read-back of IDAO expects them.
func (r report) checkRendered(look *style, page, source, reference string) (string, error) {
	article, contents, shell, err := look.split(page)
	if err != nil {
		return "", err
	}
	if r.rules.comparable(shell, source) != reference {
		return "", refuse("the text of the report changes the page around it")
	}
	tokens, err := tokenize(page, true)
	if err != nil {
		return "", err
	}
	list := r.rules.Article
	for i, part := range []string{article, contents} {
		if i > 0 { // the program that renders writes these classes, not the report
			list.Classes = slices.Concat(list.Classes, r.rules.Contents.Classes)
		}
		inside, err := tokenize(part, true)
		if err != nil {
			return "", err
		}
		err = list.checkElements(inside, r.figures, countIDs(tokens), func(token) error {
			return refuse("a script or style in the text of a report")
		})
		if err != nil {
			return "", err
		}
	}
	page = strings.Replace(page, article, codeBlock.ReplaceAllStringFunc(article, showOriginal), 1)
	if tokens, err = tokenize(page, true); err != nil {
		return "", err
	}
	for i := len(tokens) - 1; i >= 0; i-- {
		for _, a := range tokens[i].attrs {
			if tokens[i].name == "img" && a.name == "alt" {
				page = page[:a.start] + escapeAttribute(a.value) + page[a.end:]
			}
		}
	}
	if r.landing {
		return page, nil
	}
	for _, f := range r.figures {
		for _, part := range []string{`src="` + f.path + `"`, `alt="` + escapeAttribute(f.alt) + `"`, r.rules.Markers.Asset + `="` + f.digest + `"`,
			strings.ReplaceAll(r.rules.Figure.Label, "{number}", strconv.Itoa(f.number)) + escapeText(f.caption)} {
			if !strings.Contains(page, part) {
				return "", refuse("figure %d is not in the page as written; escape Markdown characters in its texts", f.number)
			}
		}
	}
	if !strings.Contains(page, r.rules.digestMeta(r.assembly)) || !strings.Contains(page, r.rules.countMeta(r.claims)) {
		return "", refuse("the page lost its assembly marker")
	}
	return page, r.rules.checkMarkers(page, nil)
}

var (
	textEscapes      = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;")
	attributeEscapes = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;", `"`, "&quot;", "'", "&#39;")
)

// These two are the escapes of IDAO, which searches for the exact bytes.
func escapeText(s string) string      { return textEscapes.Replace(s) }
func escapeAttribute(s string) string { return attributeEscapes.Replace(s) }

// checkMarkers reads a page as IDAO's pageServed does. asset, if given, returns the served bytes of a figure.
func (r *rules) checkMarkers(page string, asset func(src string) ([]byte, error)) error {
	digest, count := r.digest.FindAllString(page, -1), r.count.FindAllStringSubmatch(page, -1)
	if len(digest) != 1 || len(count) != 1 || strconv.Itoa(strings.Count(page, `class="`+r.Markers.Card+`"`)) != count[0][1] {
		return refuse("digest marker, claim count and claim cards do not match")
	}
	if asset == nil {
		return nil
	}
	tokens, err := tokenize(page, true)
	if err != nil {
		return err
	}
	figures, err := r.figures(tokens)
	if err != nil {
		return err
	}
	for _, f := range figures {
		data, err := asset(f.path)
		if err != nil {
			return err
		}
		if "sha256:"+sha(data) != f.digest {
			return refuse("a figure differs from its digest: %s", f.path)
		}
	}
	return nil
}

// checkLanding reads the landing page as IDAO's landingServed does: the list entry with the link has the digest.
// An empty digest asks only for the link.
func (r *rules) checkLanding(page, link, digest string) error {
	at := strings.Index(page, `href="`+link+`"`)
	if at < 0 {
		return refuse("the landing page has no link to %s", link)
	}
	if digest == "" {
		return nil
	}
	start, end := strings.LastIndex(page[:at], "<li"), strings.Index(page[at:], "</li>")
	if start < 0 || end < 0 || !strings.Contains(page[start:at+end], r.Markers.Entry+`="`+digest+`"`) {
		return refuse("the landing page does not name the assembly digest of %s", link)
	}
	return nil
}

// checkFigure accepts a drawing without scripts, styles, links and loads.
func (r *rules) checkFigure(data []byte) error {
	const namespace = "http://www.w3.org/2000/svg"
	decoder, depth, roots := xml.NewDecoder(bytes.NewReader(data)), 0, 0
	for {
		t, err := decoder.Token()
		if err == io.EOF {
			if roots != 1 {
				return refuse("a figure must be one drawing")
			}
			return nil
		}
		if err != nil {
			return refuse("a figure is not valid XML")
		}
		switch t := t.(type) {
		case xml.StartElement:
			if depth == 0 {
				roots++
				if t.Name.Local != "svg" {
					return refuse("a figure must be an SVG drawing")
				}
			}
			depth++
			if t.Name.Space != namespace || !slices.Contains(r.Figure.Elements, t.Name.Local) {
				return refuse("unexpected element <%s> in a figure", t.Name.Local)
			}
			for _, a := range t.Attr {
				if a.Name.Local == "xmlns" && a.Name.Space == "" && a.Value == namespace {
					continue
				}
				if rule, known := r.Figure.Attributes[a.Name.Local]; a.Name.Space != "" || !known || !rule.MatchString(a.Value) {
					return refuse("unexpected attribute %s=%q in a figure", a.Name.Local, a.Value)
				}
			}
		case xml.EndElement:
			depth--
		case xml.Directive, xml.ProcInst, xml.Comment:
			return refuse("an instruction or comment in a figure")
		}
	}
}
