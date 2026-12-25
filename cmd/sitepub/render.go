package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// A page is one selected QMD file.
type page struct {
	source string // path in the repository
	output string // path on the site
	data   []byte
	report *report // set for the pages of a scope
	scope  *scope
	html   string // the rendered page
}

// A site is a temporary copy of the website project for one run: the shell comes from the last released commit,
// the selected sources from the named one. Every other page is only a stub, so it cannot reach the output.
type site struct {
	config config
	dir    string // temporary
	time   time.Time
}

const stub = "---\ntitle: \"Page\"\n---\n"

func (s *site) command(dir, name string, args ...string) error {
	home := filepath.Join(s.dir, "home")
	if err := os.MkdirAll(home, 0o700); err != nil {
		return err
	}
	profile, err := s.profile()
	if err != nil {
		return err
	}
	child := runner{limit: s.config.Times.Render.Duration, exit: s.config.Times.ChildExit.Duration, label: filepath.Base(name)}
	env := childEnv(home, "TMPDIR="+home, "npm_config_cache="+s.config.host.NpmCache, "NO_COLOR=1")
	_, err = child.run(dir, env, s.config.host.Sandbox.Program, append([]string{"-p", profile, name}, args...)...)
	return err
}

// profile describes the sandbox of a child process: it may read the programs and the npm cache, read and write the
// temporary directory, and nothing else. No network, no system services, no other file of this computer.
func (s *site) profile() (string, error) {
	quote := func(dir string) (string, error) {
		full, err := realPath(dir)
		if err != nil || strings.ContainsAny(full, "\"\\\n") {
			return "", refuse("unusable path for the sandbox: %q", dir)
		}
		return "(subpath \"" + full + "\")", nil
	}
	read := ""
	for _, dir := range append(slices.Clone(s.config.host.Sandbox.Read), s.config.host.NpmCache) {
		rule, err := quote(dir)
		if err != nil {
			return "", err
		}
		read += " " + rule
	}
	own, err := quote(s.dir)
	if err != nil {
		return "", err
	}
	return `(version 1)
(deny default)
(allow process-exec* process-fork sysctl-read file-read-metadata)
(allow signal (target same-sandbox))
(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom"))
(allow file-write-data (literal "/dev/null"))
(allow file-read*` + read + `)
(allow file-read* file-write* ` + own + ")\n", nil
}

// prepare exports the shell and compiles its scripts. The packages come from the cache; npm loads nothing.
func (s *site) prepare(repo repository, shell string) error {
	set := s.config.Shell
	var reports []string
	for _, x := range s.config.Scopes {
		reports = append(reports, x.Source)
	}
	if err := repo.export(shell, s.dir, set.Files, reports); err != nil {
		return err
	}
	if err := s.command(s.dir, s.config.host.Programs.Npm, set.Install...); err != nil {
		return err
	}
	if err := s.command(s.dir, filepath.Join(s.dir, set.Compiler), set.CompilerArguments...); err != nil {
		return err
	}
	for _, lang := range s.config.Languages {
		if err := s.prepareLanguage(filepath.Join(s.dir, lang.Directory)); err != nil {
			return err
		}
	}
	return nil
}

func (s *site) prepareLanguage(to string) error {
	set := s.config.Shell
	for _, c := range set.Copies {
		found, err := filepath.Glob(filepath.Join(s.dir, c.From))
		if err != nil || len(found) == 0 {
			return refuse("the released commit has no %s", c.From)
		}
		for _, file := range found {
			target := filepath.Join(to, c.To)
			if strings.HasSuffix(c.To, "/") {
				target = filepath.Join(target, filepath.Base(file))
			}
			if err := s.copy(file, target); err != nil {
				return err
			}
		}
	}
	for _, scope := range s.config.Scopes {
		for _, name := range scope.look.Files {
			if !filepath.IsLocal(name) {
				return refuse("a file of a style must be next to the configuration: %s", name)
			}
			data, err := os.ReadFile(filepath.Join(s.config.dir, name))
			if err != nil {
				return refuse("cannot read the style %s", name)
			}
			if err := s.write(filepath.Join(to, filepath.Base(name)), data); err != nil {
				return err
			}
		}
	}
	if s.config.Chat.State != chatOpen {
		if err := s.write(filepath.Join(to, s.config.Chat.File), nil); err != nil {
			return err
		}
	}
	return filepath.WalkDir(to, func(file string, entry os.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}
		if path.Ext(file) == "."+formatQMD {
			return s.write(file, []byte(stub))
		}
		if !slices.Contains(set.AddressFiles, path.Ext(file)) {
			return nil
		}
		data, err := s.read(file)
		if err != nil {
			return err
		}
		if entry.Name() == set.Settings {
			data = bytes.Replace(data, []byte(set.BuildOnly), nil, 1)
		}
		return s.write(file, s.ownAddress(data))
	})
}

// ownAddress puts the public address of the site in the place of a former one.
func (s *site) ownAddress(data []byte) []byte {
	for _, former := range s.config.Site.FormerAddresses {
		data = bytes.ReplaceAll(data, []byte(former), []byte(s.config.Site.Address))
	}
	return data
}

// inside refuses a file that is not really below the temporary directory. Code in the sandbox can only write there, but
// it could leave a link to another file, and this program runs outside the sandbox.
func (s *site) inside(name string) error {
	dir, err := realPath(s.dir)
	if err != nil {
		return err
	}
	file, err := realPath(name)
	if err != nil || !within(dir, file) {
		return refuse("a file of the render leads out of its directory: %s", filepath.Base(name))
	}
	return nil
}

func (s *site) write(name string, data []byte) error {
	if err := s.inside(name); err != nil {
		return err
	}
	return writeFile(name, data, s.time)
}

func (s *site) read(name string) ([]byte, error) {
	if err := s.inside(name); err != nil {
		return nil, err
	}
	return os.ReadFile(name)
}

func (s *site) copy(from, to string) error {
	return filepath.WalkDir(from, func(file string, entry os.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}
		data, err := s.read(file)
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(from, file)
		return s.write(filepath.Join(to, rel), data)
	})
}

// render writes the selected sources into the copy and runs Quarto, without execution of code.
func (s *site) render(pages []*page) error {
	set := s.config.Shell
	type group struct {
		lists      []string
		references map[*scope]string // address of the reference page of each scope, below the language
	}
	groups := map[string]*group{}
	for _, p := range pages {
		lang, _ := s.config.languageOf(p.source)
		g := groups[lang.Directory]
		if g == nil {
			g = &group{references: map[*scope]string{}}
			groups[lang.Directory] = g
		}
		data := p.data
		if p.scope != nil {
			data = p.report.quarto(p.scope.look)
			if g.references[p.scope] == "" {
				rel := set.Reference + "-" + p.scope.name + "." + formatQMD
				g.references[p.scope] = rel
				g.lists = append(g.lists, rel)
				if err := s.write(filepath.Join(s.dir, lang.Directory, rel), p.scope.rules.referencePage().quarto(p.scope.look)); err != nil {
					return err
				}
			}
		}
		if err := s.write(filepath.Join(s.dir, p.source), s.ownAddress(data)); err != nil {
			return err
		}
		g.lists = append(g.lists, strings.TrimPrefix(p.source, lang.Directory+"/"))
	}
	for _, dir := range slices.Sorted(maps.Keys(groups)) {
		// The menu needs all stubs; the selected pages can be in any directory.
		settings, err := json.Marshal(map[string]any{
			"project": map[string]any{"render": append([]string{set.MenuPages}, groups[dir].lists...)},
			"execute": map[string]any{"enabled": false},
		})
		if err != nil {
			return err
		}
		ending := path.Ext(set.Settings)
		file := strings.TrimSuffix(set.Settings, ending) + "-" + set.Profile + ending // the name that Quarto expects
		if err := s.write(filepath.Join(s.dir, dir, file), settings); err != nil {
			return err
		}
		for _, rel := range groups[dir].lists {
			err := s.command(filepath.Join(s.dir, dir), s.config.host.Programs.Quarto, "render", rel, "--profile", set.Profile, "--no-execute")
			if err != nil {
				return refuse("cannot render %s/%s: %v", dir, rel, err)
			}
		}
	}
	for _, p := range pages {
		var err error
		if p.html, err = s.output(p.source); err != nil {
			return err
		}
		if p.scope == nil {
			continue
		}
		lang, _ := s.config.languageOf(p.source)
		source := lang.Directory + "/" + groups[lang.Directory].references[p.scope]
		reference, err := s.output(source)
		if err != nil {
			return err
		}
		_, _, shell, err := p.scope.look.split(reference)
		if err != nil {
			return err
		}
		if p.html, err = p.report.checkRendered(p.scope.look, p.html, p.source, p.scope.rules.comparable(shell, source)); err != nil {
			return fmt.Errorf("%s: %w", p.source, err)
		}
		article, _, _, err := p.scope.look.split(p.html)
		if err == nil {
			err = s.config.checkOwnLinks(article, formatQMD, p.scope)
		}
		if err != nil {
			return fmt.Errorf("%s: %w", p.source, err)
		}
	}
	return nil
}

func (s *site) output(source string) (string, error) {
	data, err := s.read(filepath.Join(s.dir, s.config.Shell.Output, s.config.outputOf(source)))
	if err != nil {
		return "", refuse("Quarto wrote no page for %s", source)
	}
	return string(data), nil
}

var (
	moduleLoad = regexp.MustCompile("\\b(?:from|import)\\s*[\"']([^\"'\n]+)[\"']|\\bimport\\s*\\(\\s*[\"'`]([^\"'`\n]+)[\"'`]")
	ownLoad    = regexp.MustCompile(`\bfetch\s*\(|XMLHttpRequest|importScripts|new\s+(?:Shared)?Worker|sendBeacon|EventSource|WebSocket`)
	lineNote   = regexp.MustCompile(`(?m)^\s*(?://|\*|/\*).*$`)
)

// A bundle collects the shared files of one page, by their path below the language root.
type bundle struct {
	site  *site
	lang  language
	files map[string][]byte
	same  bool // every file is live and has the same bytes
	live  map[string]string
}

func (b *bundle) read(rel string) ([]byte, bool) {
	if b.site.config.checkPath(rel) != nil {
		return nil, false
	}
	for _, dir := range []string{b.site.config.Shell.Output + b.lang.Prefix, b.lang.Directory} {
		if data, err := b.site.read(filepath.Join(b.site.dir, dir, rel)); err == nil {
			return data, true
		}
	}
	return nil, false
}

// add takes a file and everything that the file itself loads.
func (b *bundle) add(rel string, module bool) error {
	if _, done := b.files[rel]; done {
		return nil
	}
	data, ok := b.read(rel)
	if !ok {
		return refuse("a page needs %s, which does not exist", rel)
	}
	b.files[rel] = data
	b.same = b.same && b.live[b.lang.Prefix+rel] == fileDigest(data)
	follow := func(address string, module bool) error {
		if strings.HasPrefix(address, "data:") || strings.HasPrefix(address, "#") {
			return nil
		}
		t, err := resolve(address, b.lang.Prefix+rel, b.site.config.Site.Domain)
		if err != nil {
			return err
		}
		if t.foreign || !strings.HasPrefix(t.path, b.lang.Prefix) || strings.HasPrefix(address, "/") {
			return refuse("%s loads %q", rel, address)
		}
		return b.add(strings.TrimPrefix(t.path, b.lang.Prefix), module)
	}
	switch path.Ext(rel) {
	case ".css":
		if cssOther.MatchString(blankComments(string(data))) {
			return refuse("%s loads in a form that is not supported", rel)
		}
		for _, m := range cssURL.FindAllStringSubmatch(blankComments(string(data)), -1) {
			if address := strings.Join(m[1:], ""); address != "" {
				if err := follow(address, false); err != nil {
					return err
				}
			}
		}
	case ".js":
		code := lineNote.ReplaceAllString(string(data), "")
		if module {
			for _, m := range moduleLoad.FindAllStringSubmatch(code, -1) {
				if err := follow(m[1]+m[2], true); err != nil {
					return err
				}
			}
		}
		known, listed := b.site.config.Scripts[rel]
		if !listed && ownLoad.MatchString(code) {
			return refuse("%s loads files itself and is not listed under scripts in the configuration", rel)
		}
		for _, r := range known.Replace {
			// The text must stand there once with and without the comments: the replacement works on the whole file.
			if strings.Count(code, r.From) != 1 || strings.Count(string(b.files[rel]), r.From) != 1 {
				return refuse("%s changed: %s is not there once", rel, r.From)
			}
			b.files[rel] = []byte(strings.Replace(string(b.files[rel]), r.From, r.To, 1))
		}
		for _, name := range known.Files {
			if err := b.add(name, false); err != nil {
				return err
			}
		}
		for _, name := range known.Site {
			if b.live[b.lang.Prefix+name] == "" {
				return refuse("%s needs %s%s on the live site", rel, b.lang.Prefix, name)
			}
		}
	}
	for _, c := range b.site.config.Shared.Companions {
		if c.Files.MatchString(rel) {
			if err := b.add(c.Add, false); err != nil {
				return err
			}
		}
	}
	return nil
}

// relocate points every load of a page to files that are certain to be there. If all shared files are live with the
// same bytes, the page uses them. Otherwise all of them go into one new directory, so that relative addresses between
// them stay valid. selected has the addresses that belong to the selection itself.
func (s *site) relocate(p *page, live map[string]string, selected func(string) bool) (map[string][]byte, error) {
	lang, _ := s.config.languageOf(p.source)
	host, root := s.config.Site.Domain, lang.Prefix
	b := &bundle{site: s, lang: lang, files: map[string][]byte{}, same: true, live: live}
	tokens, err := tokenize(p.html, true)
	if err != nil {
		return nil, err
	}
	modules := map[int]bool{}
	for _, t := range tokens {
		if kind, _ := t.attr("type"); t.name == "script" && kind == "module" {
			for _, a := range t.attrs {
				modules[a.start] = a.name == "src"
			}
		}
	}
	found, err := references(tokens, true)
	if err != nil {
		return nil, err
	}
	type change struct {
		reference
		rel, suffix string
	}
	var changes []change
	for _, r := range found {
		if !r.load || strings.HasPrefix(r.url, "data:") {
			continue
		}
		t, err := resolve(r.url, p.output, host)
		if err != nil {
			return nil, err
		}
		if t.foreign {
			return nil, refuse("the page loads %q from a foreign host", r.url)
		}
		if selected(t.path) {
			continue
		}
		rel, below := strings.CutPrefix(t.path, root)
		if _, ok := b.read(rel); !below || !ok {
			// Included HTML names its scripts relative to the language root, not to the page.
			if t, err = resolve(r.url, root, host); err != nil {
				return nil, err
			}
			rel = strings.TrimPrefix(t.path, root)
		}
		if err := b.add(rel, modules[r.start]); err != nil {
			return nil, err
		}
		if r.start < 0 {
			return nil, refuse("a style attribute loads %q", r.url)
		}
		changes = append(changes, change{r, rel, t.suffix})
	}
	digests := map[string]string{}
	for rel, data := range b.files {
		digests[rel] = sha(data)
	}
	base := root
	files := map[string][]byte{}
	if !b.same {
		base = s.config.Shared.Prefix + digestOf(digests)[:s.config.Shared.NameLength] + "/"
		for rel, data := range b.files {
			files[base+rel] = data
		}
	}
	slices.SortFunc(changes, func(x, y change) int { return y.start - x.start })
	for _, c := range changes {
		address := (&url.URL{Path: base + c.rel}).EscapedPath() + c.suffix
		p.html = p.html[:c.start] + escapeAttribute(address) + p.html[c.end:]
	}
	return files, nil
}

// linkLanguages writes the menu links to the same page in the other languages. If a language does not have the page, its
// link leads to the home page, and the page gets the mark that makes the menu script do the same.
func (s *site) linkLanguages(p *page, exists func(string) bool) error {
	menu, own := s.config.LanguageMenu, s.config.languageAt(p.output)
	complete := true
	for _, l := range s.config.Languages {
		if l == own {
			continue
		}
		address := l.Prefix + strings.TrimPrefix(p.output, own.Prefix)
		if !exists(address) {
			address, complete = l.Prefix, false
		}
		link, err := regexp.Compile(strings.ReplaceAll(menu.Link, "{code}", regexp.QuoteMeta(l.Code)))
		if err != nil {
			return refuse("invalid pattern of a menu link: %v", err)
		}
		p.html = link.ReplaceAllLiteralString(p.html, strings.NewReplacer("{code}", l.Code, "{address}", address).Replace(menu.Replacement))
	}
	if !complete && !strings.Contains(p.html, menu.HomeMark) {
		p.html = strings.Replace(p.html, "</head>", menu.HomeMark+"\n</head>", 1)
	}
	return nil
}
