package main

import (
	"html"
	"net/url"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

// A token is a tag, a comment or a piece of text. Start and end are byte positions in the page.
type token struct {
	kind       tokenKind
	name       string // lower-case tag name
	attrs      []attr
	text       string // text, comment, or the content of a script or style
	start, end int
}

type tokenKind int

const (
	startTag tokenKind = iota
	endTag
	text
	raw // content of a script, style, title or textarea
	comment
)

// The value is decoded. Start and end mark the value as written, without its quotes.
type attr struct {
	name, value string
	start, end  int
}

func (t token) attr(name string) (string, bool) {
	for _, a := range t.attrs {
		if a.name == name {
			return a.value, true
		}
	}
	return "", false
}

// closed says whether a tag ends itself, as an element of a drawing can: <path d="x"/>. The slash of <a b=c/> belongs to
// the value.
func (t token) closed(page string) bool {
	n := len(t.attrs)
	return page[t.end-2] == '/' && (n == 0 || t.attrs[n-1].end < t.end-1)
}

const attrPattern = `\s+([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>` + "`" + `]+)))?`

var (
	attrRule   = regexp.MustCompile(attrPattern)
	startRule  = regexp.MustCompile(`^<([a-zA-Z][a-zA-Z0-9-]*)((?:` + attrPattern + `)*)\s*/?>`)
	looseAttr  = regexp.MustCompile(`[\s/]*([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?`)
	looseStart = regexp.MustCompile(`^<([a-zA-Z][^\s/>]*)((?:[^>"']|"[^"]*"|'[^']*')*)>`)
	endRule    = regexp.MustCompile(`^</([a-zA-Z][a-zA-Z0-9-]*)\s*>`)
	docRule    = regexp.MustCompile(`(?i)^<!doctype html[^<>]*>`)
	// The end of an element whose content is text, by the rules of HTML. Only ASCII letters count, and the search runs on
	// the page itself: a changed copy, for example in lower case, can have other positions.
	scriptStart = tagRule("<", "script")
	rawEnds     = map[string]*regexp.Regexp{"script": rawEnd("script"), "style": rawEnd("style"), "title": rawEnd("title"), "textarea": rawEnd("textarea")}
)

func rawEnd(name string) *regexp.Regexp { return tagRule("</", name) }

func tagRule(pattern, name string) *regexp.Regexp {
	for _, letter := range name {
		pattern += "[" + string(letter) + strings.ToUpper(string(letter)) + "]"
	}
	return regexp.MustCompile(pattern + `[\t\n\f\r />]`)
}

// tokenize reads a page strictly: every "<" outside a script, a comment or an attribute must start a complete tag.
// So a browser cannot find markup that this program did not see. A finished page that a person names was reviewed and
// can have unusual markup: then exact is false, and an unclear bracket is text.
func tokenize(page string, exact bool) ([]token, error) {
	starts, attributes := startRule, attrRule
	if !exact {
		starts, attributes = looseStart, looseAttr
	}
	var tokens []token
	var drawing []string // open elements of a drawing or formula
	for i := 0; i < len(page); {
		if page[i] != '<' {
			n := strings.IndexByte(page[i:], '<')
			if n < 0 {
				n = len(page) - i
			}
			tokens = append(tokens, token{kind: text, text: page[i : i+n], start: i, end: i + n})
			i += n
			continue
		}
		rest := page[i:]
		if strings.HasPrefix(rest, "<!--") {
			// A browser also ends a comment at "--!>", ">" or "->"; none of these may occur.
			n := strings.Index(rest, "-->")
			if !exact && n < len("<!--") {
				n = max(n, len(rest)-len("-->"))
			}
			if n < len("<!--") || exact && (strings.Contains(rest[len("<!--"):n], "--!>") || strings.HasPrefix(rest[len("<!--"):], ">") || strings.HasPrefix(rest[len("<!--"):], "->")) {
				return nil, refuse("unclear comment in a page at byte %d", i)
			}
			tokens = append(tokens, token{kind: comment, text: rest[len("<!--"):n], start: i, end: i + n + len("-->")})
			i += n + len("-->")
			continue
		}
		if m := docRule.FindString(rest); m != "" && len(tokens) == 0 {
			i += len(m)
			continue
		}
		if m := endRule.FindStringSubmatch(rest); m != nil {
			name := strings.ToLower(m[1])
			if n := len(drawing); exact && n > 0 {
				if drawing[n-1] != name {
					return nil, refuse("</%s> does not fit in a drawing", name)
				}
				drawing = drawing[:n-1]
			}
			tokens = append(tokens, token{kind: endTag, name: name, start: i, end: i + len(m[0])})
			i += len(m[0])
			continue
		}
		m := starts.FindStringSubmatchIndex(rest)
		if m == nil && !exact {
			tokens = append(tokens, token{kind: text, text: "<", start: i, end: i + 1})
			i++
			continue
		}
		if m == nil {
			return nil, refuse("bracket without a tag in a page at byte %d", i)
		}
		t := token{kind: startTag, name: strings.ToLower(rest[m[2]:m[3]]), start: i, end: i + m[1]}
		for _, a := range attributes.FindAllStringSubmatchIndex(rest[m[4]:m[5]], -1) {
			found := attr{name: strings.ToLower(rest[m[4]+a[2] : m[4]+a[3]])}
			for group := 4; group < len(a); group += 2 {
				if a[group] >= 0 {
					found.start, found.end = i+m[4]+a[group], i+m[4]+a[group+1]
					found.value = html.UnescapeString(page[found.start:found.end])
				}
			}
			if _, twice := t.attr(found.name); twice && !exact {
				continue // a browser takes the first one
			} else if twice {
				return nil, refuse("repeated attribute %q in <%s>", found.name, t.name)
			}
			t.attrs = append(t.attrs, found)
		}
		tokens = append(tokens, t)
		i = t.end
		if rule := rawEnds[t.name]; rule != nil {
			n := len(page) - i
			if at := rule.FindStringIndex(page[i:]); at != nil {
				n = at[0]
			} else if exact {
				return nil, refuse("<%s> without an end", t.name)
			}
			// Between <!-- and --> a start tag makes a browser look for a later end of the script.
			for rest := page[i : i+n]; exact && t.name == "script"; {
				_, after, found := strings.Cut(rest, "<!--")
				if !found {
					break
				}
				var hidden string
				if hidden, rest, _ = strings.Cut(after, "-->"); scriptStart.MatchString(hidden) {
					return nil, refuse("a script inside a comment of a script")
				}
			}
			// In a drawing a browser reads this content as markup, and decodes styles and scripts, too. Without these signs
			// both ways are the same.
			if signs := map[bool]string{true: "<", false: "<&"}[t.name == "title" || t.name == "textarea"]; len(drawing) > 0 && strings.ContainsAny(page[i:i+n], signs) {
				return nil, refuse("markup in <%s> of a drawing", t.name)
			}
			tokens = append(tokens, token{kind: raw, name: t.name, text: page[i : i+n], start: i, end: i + n})
			i += n
		}
		if exact && (len(drawing) > 0 || t.name == "svg" || t.name == "math") && !t.closed(page) {
			drawing = append(drawing, t.name)
		}
	}
	return tokens, nil
}

// A reference is an address in a page. A load is fetched by the browser itself, a link only after a click.
type reference struct {
	url        string
	load       bool
	start, end int // position of the address in the page
}

var (
	loadRels  = regexp.MustCompile(`(?i)(?:^|\s)(?:stylesheet|(?:\S+-)?icon|preload|modulepreload|prefetch|manifest)(?:\s|$)`)
	cssURL    = regexp.MustCompile(`(?i)url\(\s*(?:"([^"]*)"|'([^']*)'|([^\s"')]*))\s*\)|@import\s+(?:"([^"]*)"|'([^']*)')`)
	loadAttrs = map[string]bool{"src": true, "poster": true, "data-src": true, "data-background-image": true, "data-background-video": true}
	// Elements that load, or whose content a browser reads by other rules than this program.
	refusedTags = map[string]bool{"iframe": true, "frame": true, "object": true, "embed": true, "base": true, "applet": true, "portal": true,
		"noscript": true, "xmp": true, "noembed": true, "noframes": true, "plaintext": true, "template": true}
	// A string or an escaped character can contain the signs of a comment, so all three are read in one go.
	cssParts  = regexp.MustCompile(`(?s)"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|\\.|/\*.*?\*/`)
	cssEscape = regexp.MustCompile(`(?s)\\(?:([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|(.))`)
	// In url(a/*) no comment starts.
	cssUnclear = regexp.MustCompile(`(?i)url\(\s*[^\s"'()]*/\*`)
	cssOther   = regexp.MustCompile(`(?i)image-set\(|\bsrc\(|\bimage\(`)
)

// blankComments writes spaces over the comments of a style, so that every position stays the same.
func blankComments(css string) string {
	return cssParts.ReplaceAllStringFunc(css, func(s string) string {
		if !strings.HasPrefix(s, "/*") {
			return s
		}
		return strings.Repeat(" ", len(s))
	})
}

// checkCSS refuses a style that loads in a form that this program does not follow, also one that is hidden behind
// escaped characters: with and without them, the style must load the same addresses.
func checkCSS(css string) error {
	decode := func(css string) string {
		return cssEscape.ReplaceAllStringFunc(css, func(s string) string {
			m := cssEscape.FindStringSubmatch(s)
			if m[1] == "" {
				return m[2]
			}
			code, _ := strconv.ParseInt(m[1], 16, 32)
			return string(rune(code))
		})
	}
	if cssUnclear.MatchString(css) || cssUnclear.MatchString(decode(css)) {
		return refuse("a style has the start of a comment in an address")
	}
	css = blankComments(css)
	plain := decode(css)
	if cssOther.MatchString(plain) {
		return refuse("a style loads in a form that is not supported")
	}
	if !slices.Equal(cssURL.FindAllString(css, -1), cssURL.FindAllString(plain, -1)) {
		return refuse("a style loads an address with escaped characters")
	}
	return nil
}

// references lists every address that a page loads or links to, also in its styles.
func references(tokens []token, exact bool) ([]reference, error) {
	var found []reference
	addStyle := func(css string, start int) error {
		if exact {
			if err := checkCSS(css); err != nil {
				return err
			}
		}
		css = blankComments(css)
		for _, m := range cssURL.FindAllStringSubmatchIndex(css, -1) {
			for g := 2; g < len(m); g += 2 {
				if m[g] >= 0 && m[g] < m[g+1] {
					found = append(found, reference{html.UnescapeString(css[m[g]:m[g+1]]), true, start + m[g], start + m[g+1]})
				}
			}
		}
		return nil
	}
	for _, t := range tokens {
		if t.kind == raw && t.name == "style" {
			if err := addStyle(t.text, t.start); err != nil {
				return nil, err
			}
		}
		if t.kind != startTag {
			continue
		}
		if exact && refusedTags[t.name] {
			return nil, refuse("a page may not contain <%s>", t.name)
		}
		for _, a := range t.attrs {
			switch {
			case a.name == "style" && strings.ContainsAny(a.value, `(\`):
				if err := addStyle(a.value, -1); err != nil { // decoded text has no position; such an address cannot be moved
					return nil, err
				}
			case loadAttrs[a.name] || a.name == "data" && t.name == "object":
				found = append(found, reference{a.value, true, a.start, a.end})
			case !exact && (a.name == "srcset" || a.name == "data-srcset"):
				for _, part := range strings.Split(a.value, ",") {
					if fields := strings.Fields(part); len(fields) > 0 {
						found = append(found, reference{fields[0], true, a.start, a.end})
					}
				}
			case a.name == "srcset" || a.name == "data-srcset" || a.name == "background" || a.name == "ping":
				return nil, refuse("attribute %q in <%s> is not supported", a.name, t.name)
			case a.name == "href" || a.name == "xlink:href" || a.name == "action" || a.name == "formaction":
				rel, _ := t.attr("rel")
				switch t.name {
				case "link":
					if loadRels.MatchString(rel) {
						found = append(found, reference{a.value, true, a.start, a.end})
					}
				case "a", "area", "form", "button", "input":
					found = append(found, reference{a.value, false, a.start, a.end})
				default: // <use>, <image> and other drawing elements
					found = append(found, reference{a.value, true, a.start, a.end})
				}
			}
		}
	}
	return found, nil
}

// A target is a resolved address: a path of this site, a foreign address, or neither (data:, mailto:).
type target struct {
	path    string // absolute path on this site
	suffix  string // query and fragment
	foreign bool
}

// resolve reads an address the way a browser does on the given page. host is the public host of the site.
func resolve(address, page, host string) (target, error) {
	if strings.ContainsAny(address, "\\\t\r\n") || strings.TrimSpace(address) != address {
		return target{}, refuse("unclear address %q", address)
	}
	u, err := url.Parse(address)
	if err != nil {
		return target{}, refuse("invalid address %q", address)
	}
	switch strings.ToLower(u.Scheme) {
	case "", "http", "https":
	case "data", "mailto":
		return target{}, nil
	default:
		return target{}, refuse("address with scheme %q", u.Scheme)
	}
	base := &url.URL{Scheme: "https", Host: host, Path: page}
	full := base.ResolveReference(u)
	if full.User != nil {
		return target{}, refuse("address with a user name: %q", address)
	}
	port := full.Port()
	if !strings.EqualFold(strings.TrimSuffix(full.Hostname(), "."), host) ||
		port != "" && port != map[string]string{"http": "80", "https": "443"}[strings.ToLower(full.Scheme)] {
		return target{foreign: true}, nil
	}
	if full.Path == "" {
		full.Path = "/" // as a browser does
	}
	clean := path.Clean(full.Path)
	if strings.HasSuffix(full.Path, "/") && clean != "/" {
		clean += "/"
	}
	t := target{path: clean}
	if full.RawQuery != "" {
		t.suffix = "?" + full.RawQuery
	}
	if full.Fragment != "" {
		t.suffix += "#" + full.EscapedFragment()
	}
	return t, nil
}
