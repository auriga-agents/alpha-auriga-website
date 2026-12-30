package main

import (
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	gotoken "go/token"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"testing"
)

// Values that also occur in the configuration or look like a setting, but belong to a protocol or a format.
var exceptions = map[string]string{
	"qmd": "name of a format that the code implements", "html": "name of a format that the code implements", "file": "name of a format that the code implements",
	"class": "HTML attribute", "content": "HTML attribute", "canonical": "value of rel in HTML that loads nothing", "alternate": "value of rel in HTML that loads nothing", "id": "HTML attribute", "href": "HTML attribute", "src": "HTML attribute", "type": "HTML attribute", "name": "HTML attribute", "style": "HTML element and attribute",
	"alt": "HTML attribute", "data": "HTML attribute", "script": "HTML element", "title": "HTML element and metadata field", "date": "metadata field of QMD", "description": "metadata field of QMD",
	"figure": "HTML element", "img": "HTML element", "a": "HTML element", "li": "HTML element", "link": "HTML element", "meta": "HTML element", "button": "HTML element", "svg": "SVG element", "object": "HTML element and JSON Schema type",
	"d": "field of a function in the Netlify API", "g": "field of a function in the Netlify API", "m": "field of a function in the Netlify API", "n": "field of a function in the Netlify API",
	"r": "field of a function in the Netlify API", "bd": "field of a function in the Netlify API", "dn": "field of a function in the Netlify API", "rg": "field of a function in the Netlify API",
	"p": "field of a function in the Netlify API", "tr": "field of a function in the Netlify API",
	"application/json": "media type of the Netlify API",
	"packed":           "name of a form that the code implements", "binary": "name of a form that the code implements",
	"text": "HTML token", "-": "separator of a date", "/": "separator of paths", "header": "HTML element", "{name}": "placeholder of the configuration",
	"/sites/": "Netlify API", "/deploys": "Netlify API", "/deploys/": "Netlify API", "/files": "Netlify API", "/functions/": "Netlify API", "/restore": "Netlify API",
	"^sha256:[0-9a-f]{64}$": "form of a digest", `^\d{4}-\d{2}-\d{2}$`: "form of a date", "http://www.w3.org/2000/svg": "XML namespace of SVG",
	"-p":                                    "option of sandbox-exec",
	"/deploys/%s/files?page=%d&per_page=%d": "Netlify API",
}

var numberExceptions = map[string]string{
	"0o600": "file mode", "0o077": "file mode", "0o022": "file mode", "0o700": "file mode", "100": "HTTP status classes", "75": "exit code of the command line, EX_TEMPFAIL", "3": "exit code of the command line; fields of git ls-tree; groups of a match",
	"4": "groups of a match", "5": "groups of a match", "6": "groups of a match", "7": "groups of a match", "16": "base of a hexadecimal number", "32": "bits of a character",
	"20": "version 2.0 in a zip header", "0x21": "the first of January 1980 in a zip header", "0x0314": "made on Unix, in a zip header", "0o100644": "file mode in a zip", "0o755": "file mode in a zip",
	"18": "place of the size in a zip header", "26": "place of the length of the name in a zip header", "30": "length of a zip header", "22": "length of the end of a zip",
}

var suspicious = []*regexp.Regexp{
	regexp.MustCompile(`https?://[A-Za-z0-9]`), regexp.MustCompile(`(?i)\b[a-z0-9-]+\.(?:com|org|net|app|io|dev|de|eu)\b`),
	regexp.MustCompile(`[0-9a-f]{12,}`), regexp.MustCompile(`^(?:~|\.)?/[A-Za-z.]`), regexp.MustCompile(`(?i)\b(?:Users|home|\.config|\.local|\.openclaw)/`),
	regexp.MustCompile(`^\d+(?:ms|s|m|h)$`), regexp.MustCompile(`^[\w-]+\.(?:json|jsonl|lock|zip|css|js|ya?ml)$`),
}

// configured collects every value of the configuration, and the names that it gives to scopes, rules and styles.
func configured(value any, into map[string]bool) {
	switch v := value.(type) {
	case string:
		into[v] = true
	case []any:
		for _, x := range v {
			configured(x, into)
		}
	case map[string]any:
		for _, x := range v {
			configured(x, into)
		}
	}
}

func settingsIn(t *testing.T, dir string) (found []string) {
	t.Helper()
	values := map[string]bool{}
	for _, name := range []string{"publisher.json", "host.example.json"} {
		var all map[string]any
		check(json.Unmarshal(must(os.ReadFile(filepath.Join(configurationDir, name))), &all))
		configured(all, values)
		for _, key := range []string{"scopes", "styles", "scripts"} {
			names, _ := all[key].(map[string]any)
			for name := range names {
				values[name] = true
			}
		}
		if functions, ok := all["functions"].(map[string]any); ok {
			for name := range functions["approved"].(map[string]any) {
				values[name] = true
			}
		}
	}
	delete(values, "")
	files := must(filepath.Glob(filepath.Join(dir, "*.go")))
	if len(files) == 0 {
		t.Fatal("no source files")
	}
	for _, file := range files {
		if strings.HasSuffix(file, "_test.go") {
			continue
		}
		set := gotoken.NewFileSet()
		report := func(node ast.Node, format string, args ...any) {
			at := set.Position(node.Pos())
			found = append(found, fmt.Sprintf("%s:%d: ", filepath.Base(at.Filename), at.Line)+fmt.Sprintf(format, args...))
		}
		skip := map[ast.Node]bool{}
		ast.Inspect(must(parser.ParseFile(set, file, nil, 0)), func(node ast.Node) bool {
			switch n := node.(type) {
			case *ast.ImportSpec:
				return false
			case *ast.Field:
				if n.Tag != nil {
					skip[n.Tag] = true // names of JSON fields
				}
			case *ast.SelectorExpr:
				if x, ok := n.X.(*ast.Ident); ok && x.Name == "time" && slices.Contains([]string{"Millisecond", "Second", "Minute", "Hour"}, n.Sel.Name) {
					report(n, "a time: time.%s", n.Sel.Name)
				}
			case *ast.CallExpr:
				if f, ok := n.Fun.(*ast.SelectorExpr); ok && f.Sel.Name == "Getenv" {
					if name, ok := n.Args[0].(*ast.BasicLit); !ok || name.Value != `"PATH"` {
						report(n, "a setting from the environment")
					}
				}
			case *ast.BasicLit:
				if skip[n] {
					return false
				}
				if n.Kind == gotoken.INT && len(n.Value) > 0 && !slices.Contains([]string{"0", "1", "2"}, n.Value) && numberExceptions[n.Value] == "" {
					report(n, "a number: %s", n.Value)
				}
				if n.Kind != gotoken.STRING {
					return false
				}
				text := must(strconv.Unquote(n.Value))
				if exceptions[text] != "" {
					return false
				}
				for value := range values {
					// A plain word counts only as a whole value; an address, path or name with a sign also inside a text.
					if text == value || len(value) >= 6 && strings.ContainsAny(value, "./_-:0123456789") && exceptions[value] == "" && regexp.MustCompile(`(?:^|\W)`+regexp.QuoteMeta(value)+`(?:\W|$)`).MatchString(text) {
						report(n, "a value of the configuration: %q in %q", value, text)
						return false
					}
				}
				for _, rule := range suspicious {
					if rule.MatchString(text) {
						report(n, "looks like a setting: %q", text)
						return false
					}
				}
			}
			return true
		})
	}
	return found
}

// No address, domain, ID, site path, function name, time or limit may stand in the source. SITEPUB_SOURCE names
// another directory, for example an old version, to see the test fail.
func TestNoSettingsInTheSource(t *testing.T) {
	dir := os.Getenv("SITEPUB_SOURCE")
	if dir == "" {
		dir = "."
	}
	for _, line := range settingsIn(t, dir) {
		t.Error(line)
	}
}

// The test itself must find each kind of setting.
func TestSettingsAreFound(t *testing.T) {
	for name, code := range map[string]string{
		"address": `const x = "https://example.org/a"`, "domain": `const x = "www.example.org"`, "id": `const x = "6b2e7986857b388b35c8a473"`,
		"site path": `const x = "/labs/x/"`, "function": `var x = []string{"submit_post"}`, "time": `var x = 5 * time.Minute`, "short time": `const x = "90s"`,
		"limit": `const x = 1048576`, "scope": `const x = "mip"`, "host path": `const x = "~/.config/x"`, "environment": `var x = os.Getenv("SITE_STATE_DIR")`,
		"file": `const x = "journal.jsonl"`, "agent": `const x = "alpha-auriga-publisher"`, "shell file": `const x = "_quarto.yml"`,
	} {
		dir := t.TempDir()
		put(filepath.Join(dir, "x.go"), "package x\n\nimport (\"os\"; \"time\")\n\nvar _, _ = os.Args, time.Now\n\n"+code+"\n")
		if len(settingsIn(t, dir)) != 1 {
			t.Errorf("%s: %v", name, settingsIn(t, dir))
		}
	}
}

// Every field of both files is required and named in the refusal, and an unknown one is refused.
func TestNoDefaults(t *testing.T) {
	w := newWorld(t)
	version := w.config["functions"].(map[string]any)["approved"].(map[string]any)["version"].([]any)
	version[0].(map[string]any)["routes"] = []any{"/api/version"}
	version[0].(map[string]any)["probe"] = []any{map[string]any{"address": "/api/version", "status": 200, "headers": map[string]any{"content-type": "text/plain"}, "bodies": []any{"x"}}}
	w.set("functions", "removed", map[string]any{"version": []any{strings.Repeat("0", 64)}})
	version[0].(map[string]any)["limit"] = []any{map[string]any{"windowLimit": 1, "windowSize": 60, "aggregateBy": []any{"ip"}}}
	for file, original := range map[string]map[string]any{"publisher.json": w.config, "host.json": w.host} {
		var visit func(value any, at string)
		count := 0
		refused := func(at, reason string) {
			t.Helper()
			w.write()
			if _, err := loadConfig(w.file("publisher.json"), w.file("host.json")); err == nil || !strings.Contains(err.Error(), reason+": "+at) {
				t.Errorf("%s: %s %s: %v", file, at, reason, err)
			}
			count++
		}
		visit = func(value any, at string) {
			if list, ok := value.([]any); ok {
				for i, one := range list {
					visit(one, fmt.Sprintf("%s[%d]", at, i))
				}
			}
			fields, ok := value.(map[string]any)
			if !ok {
				return
			}
			free := strings.Count(at, ".") == 1 && regexp.MustCompile(`\.(?:scopes|rules|styles|scripts)$`).MatchString(at) || strings.HasSuffix(at, ".attributes") || strings.HasSuffix(at, ".headers") || at == "configuration.functions.removed" || strings.HasSuffix(at, ".pageMetadata") || at == "configuration.functions.approved" || at == "configuration.functions.kinds"
			for _, name := range slices.Sorted(maps.Keys(fields)) {
				old := fields[name]
				if !free && name != "$schema" {
					delete(fields, name)
					refused(at+"."+name, "Missing key")
					fields[name] = old
				}
				visit(old, at+"."+name)
			}
			if !free {
				fields["unexpected"] = 1
				refused(at+".unexpected", "Unknown key")
				delete(fields, "unexpected")
			}
		}
		visit(original, "configuration")
		t.Logf("%s: %d cases", file, count)
	}
	w.write()
	must(loadConfig(w.file("publisher.json"), w.file("host.json")))
	twice := strings.Replace(string(must(os.ReadFile(w.file("publisher.json")))), `"chat":`, `"chat":{"state":"open","file":"x"},"chat":`, 1)
	put(w.file("twice.json"), twice)
	if _, err := loadConfig(w.file("twice.json"), w.file("host.json")); err == nil || !strings.Contains(err.Error(), "Repeated key: chat") {
		t.Errorf("repeated key: %v", err)
	}
	// The committed files are valid. The example of the host is one, too.
	must(loadConfig(filepath.Join(configurationDir, "publisher.json"), filepath.Join(configurationDir, "host.example.json")))
	for _, c := range []struct{ part, key, value, reason string }{
		{"service", "api", "ftp://example.org/api", "Unexpected value"}, {"times", "request", "soon", "Unexpected value"}, {"site", "address", "https://user@example.org", "Unexpected value"},
	} {
		part := w.config[c.part].(map[string]any)
		old := part[c.key]
		part[c.key] = c.value
		w.write()
		if _, err := loadConfig(w.file("publisher.json"), w.file("host.json")); err == nil || !strings.Contains(err.Error(), c.reason) {
			t.Errorf("%s: %v", c.value, err)
		}
		part[c.key] = old
	}
}
