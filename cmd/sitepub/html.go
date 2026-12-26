package main

import (
	"encoding/base64"
	"html"
	"net/url"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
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
	loadRels = regexp.MustCompile(`(?i)(?:^|\s)(?:stylesheet|(?:\S+-)?icon|preload|modulepreload|prefetch|manifest)(?:\s|$)`)
	// Every way of a style to name an address, and the simple forms of it that this program reads. An @import with url()
	// is read at its url().
	cssStart  = regexp.MustCompile(`(?i)url\(|@import`)
	cssURL    = regexp.MustCompile(`(?i)^(?:@import\s*(?:"([^"\\\r\n\f]*)"|'([^'\\\r\n\f]*)')|url\(\s*(?:"([^"\\\r\n\f]*)"|'([^'\\\r\n\f]*)'|([^\s"'()\\]*))\s*\))`)
	cssImport = regexp.MustCompile(`(?i)^@import\s*url\(`)
	loadAttrs = map[string]bool{"src": true, "poster": true, "data-src": true, "data-background-image": true, "data-background-video": true}
	// Elements that load, or whose content a browser reads by other rules than this program.
	refusedTags = map[string]bool{"iframe": true, "frame": true, "object": true, "embed": true, "base": true, "applet": true, "portal": true,
		"noscript": true, "xmp": true, "noembed": true, "noframes": true, "plaintext": true, "template": true,
		"set": true, "animate": true, "animatemotion": true, "animatetransform": true, "animatecolor": true, "discard": true}
	cssEscape = regexp.MustCompile(`(?s)\\(?:([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|(.))`)
	cssOther  = regexp.MustCompile(`(?i)image-set\(|\bsrc\(|\bimage\(`)
	// Bytes that stand in the page itself. Two slashes in them mean nothing.
	embedded      = regexp.MustCompile(`(?i)data:[a-z0-9.+/;=-]*;base64,[a-z0-9+/=]*`)
	embeddedStyle = regexp.MustCompile(`(?is)^\s*data:\s*text/css[^,]*?(;\s*base64\s*)?,(.*)$`)
	// An address with a host, wherever it stands in a value.
	withHost = regexp.MustCompile(`(?i)(?:\b(?:https?|wss?|ftp):|//)[^\s"'()<>,;]*`)
)

// withoutEscapes writes the escaped characters of a style as what they mean.
func withoutEscapes(css string) string {
	return cssEscape.ReplaceAllStringFunc(css, func(s string) string {
		m := cssEscape.FindStringSubmatch(s)
		if m[1] == "" {
			return m[2]
		}
		code, _ := strconv.ParseInt(m[1], 16, 32)
		return string(rune(code))
	})
}

// styleAddresses returns the positions of all addresses in a style, also of those in a comment or a string: this program
// does not decide where a comment ends. With exact, it refuses everything that has not one of the simple forms, or that
// looks different without its escaped characters.
func styleAddresses(css string, exact bool) ([][2]int, error) {
	read := func(css string) (found [][2]int, err error) {
		for _, start := range cssStart.FindAllStringIndex(css, -1) {
			rest := css[start[0]:]
			m := cssURL.FindStringSubmatchIndex(rest)
			if m == nil && exact && !cssImport.MatchString(rest) {
				return nil, refuse("a style has an address in a form that is not supported")
			}
			for group := 2; group < len(m); group += 2 {
				if m[group] >= 0 {
					found = append(found, [2]int{start[0] + m[group], start[0] + m[group+1]})
				}
			}
		}
		return found, nil
	}
	found, err := read(css)
	if err != nil || !exact {
		return found, err
	}
	plain := withoutEscapes(css)
	// In some character sets a control character makes the ones behind it disappear, and a style can choose its set.
	control := strings.ContainsFunc(css, func(r rune) bool { return unicode.IsControl(r) && !strings.ContainsRune("\t\n\f\r", r) })
	if !utf8.ValidString(css) || control || cssOther.MatchString(plain) {
		return nil, refuse("a style loads in a form that is not supported")
	}
	other, err := read(plain)
	if err != nil {
		return nil, err
	}
	same := func(x, y [2]int) bool { return css[x[0]:x[1]] == plain[y[0]:y[1]] }
	if !slices.EqualFunc(found, other, same) {
		return nil, refuse("a style has an address with escaped characters")
	}
	return found, nil
}

// checkEmbedded reads a style sheet that stands in a data: address. It may load only what is embedded, too. Other content
// of a data: address is a picture, a font or a script and loads no further file by itself.
func checkEmbedded(address string) error {
	parts := embeddedStyle.FindStringSubmatch(address)
	if parts == nil {
		return nil
	}
	css, err := url.PathUnescape(parts[2])
	if err == nil && parts[1] != "" {
		var data []byte
		data, err = base64.StdEncoding.DecodeString(css)
		css = string(data)
	}
	if err != nil {
		return refuse("an embedded style that cannot be read")
	}
	addresses, err := styleAddresses(css, true)
	for _, at := range addresses {
		inner := css[at[0]:at[1]]
		if embeddedStyle.MatchString(inner) || !strings.HasPrefix(inner, "data:") && !strings.HasPrefix(inner, "#") && inner != "" {
			return refuse("an embedded style loads %.80q", inner)
		}
	}
	return err
}

// foreignIn returns an address of another host in the value of any attribute, or "". It also reads the spellings that a
// browser repairs, and those of a style, because some attributes of a drawing are styles.
func (c *config) foreignIn(value string) string {
	repaired := strings.NewReplacer("\t", "", "\n", "", "\r", "", `\`, "/")
	for _, text := range []string{repaired.Replace(value), repaired.Replace(withoutEscapes(value))} {
		for _, address := range withHost.FindAllString(embedded.ReplaceAllString(text, ""), -1) {
			if t, err := resolve(address, "/", c.Site.Domain); err != nil || t.foreign {
				return address
			}
		}
	}
	return ""
}

// checkAttribute refuses a foreign address in every place that is not known to load nothing: a link that a person has
// to click, the address of the page itself or of another version of it, and texts for search engines.
func (c *config) checkAttribute(t token, a attr) error {
	rel, _ := t.attr("rel")
	_, named := t.attr("name")
	_, property := t.attr("property")
	switch {
	case t.name == "a" && a.name == "href", t.name == "link" && a.name == "href" && pointsOnly(rel), t.name == "meta" && a.name == "content" && (named || property),
		a.name == "xmlns" || strings.HasPrefix(a.name, "xmlns:"): // the name of a format, never an address
		return nil
	}
	if address := c.foreignIn(a.value); address != "" {
		return refuse("the page names %.80q of a foreign host in the attribute %q of <%s>", address, a.name, t.name)
	}
	return nil
}

// pointsOnly says that a <link> loads nothing.
func pointsOnly(rel string) bool {
	kinds := strings.Fields(strings.ToLower(rel))
	return len(kinds) > 0 && !slices.ContainsFunc(kinds, func(kind string) bool { return kind != "canonical" && kind != "alternate" })
}

// references lists every address that a page loads or links to, also in its styles.
func (c *config) references(tokens []token, exact bool) ([]reference, error) {
	var found []reference
	addStyle := func(css string, start int) error {
		addresses, err := styleAddresses(css, exact)
		for _, at := range addresses {
			if at[0] < at[1] {
				found = append(found, reference{css[at[0]:at[1]], true, start + at[0], start + at[1]})
			}
		}
		return err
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
		rel, _ := t.attr("rel")
		if exact {
			_, header := t.attr("http-equiv")
			if refusedTags[t.name] || header {
				return nil, refuse("a page may not contain <%s>", map[bool]string{true: t.name + " http-equiv", false: t.name}[header])
			}
			for _, kind := range strings.Fields(strings.ToLower(rel)) {
				if t.name == "link" && !slices.Contains(c.Shell.LinkKinds, kind) {
					return nil, refuse("a page may not contain <link rel=%q>", rel)
				}
			}
			for _, a := range t.attrs {
				if err := c.checkAttribute(t, a); err != nil {
					return nil, err
				}
				if t.name == "script" && strings.HasPrefix(strings.ToLower(strings.TrimSpace(a.value)), "data:") {
					return nil, refuse("a script in an address, which nobody reads")
				}
			}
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
			case a.name == "srcset" || a.name == "data-srcset" || a.name == "imagesrcset" || a.name == "background" || a.name == "ping":
				return nil, refuse("attribute %q in <%s> is not supported", a.name, t.name)
			case a.name == "href" || a.name == "xlink:href" || a.name == "action" || a.name == "formaction":
				switch t.name {
				case "link":
					if exact && !pointsOnly(rel) || !exact && loadRels.MatchString(rel) {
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
	for _, r := range found {
		if err := checkEmbedded(r.url); exact && err != nil {
			return nil, err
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
