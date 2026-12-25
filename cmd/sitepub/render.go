package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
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
	copy   *site  // where it was rendered
}

// A site is a temporary copy of the website project: the shell comes from the last released commit, and every page is
// only a stub, so it cannot reach the output. The program makes one clean site, whose render never sees a selected
// page, and from it one copy for each selected page. What a selected page could write is never trusted: the shared
// files and the reference page come from the clean site.
type site struct {
	config config
	dir    string // temporary; the sandbox of its commands can write only here
	root   *os.Root
	time   time.Time
	read   map[string][]byte // results by name; each file is read once, so all steps see the same bytes
}

const stub = "---\ntitle: \"Page\"\n---\n"

func newSite(c config, at time.Time) (*site, error) {
	dir, err := os.MkdirTemp("", "")
	if err != nil {
		return nil, err
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return nil, errors.Join(err, os.RemoveAll(dir))
	}
	return &site{config: c, dir: dir, root: root, time: at, read: map[string][]byte{}}, nil
}

func (s *site) close() {
	s.root.Close()
	os.RemoveAll(s.dir)
}

// command runs a program in the sandbox. Only the installation of the packages gets their cache: a page could embed a
// file of it. dir is below the site.
func (s *site) command(dir, cache, name string, args ...string) error {
	if err := s.directory("home"); err != nil {
		return err
	}
	home := filepath.Join(s.dir, "home")
	extra := []string{"TMPDIR=" + home, "NO_COLOR=1"}
	if cache != "" {
		extra = append(extra, "npm_config_cache="+cache)
	}
	profile, err := s.profile(cache)
	if err != nil {
		return err
	}
	child := runner{limit: s.config.Times.Render.Duration, exit: s.config.Times.ChildExit.Duration, label: filepath.Base(name), group: true}
	_, err = child.run(filepath.Join(s.dir, dir), childEnv(home, extra...), s.config.host.Sandbox.Program, append([]string{"-p", profile, name}, args...)...)
	return err
}

// profile describes the sandbox of a child process: it may read the programs, read and write its own site, and nothing
// else. No network, no system services, no other file, and no look at the other processes of this computer. For the
// last one both rules are needed, the one for process-info* and the list for sysctl-read: each alone leaves a way to
// read the arguments and the environment of a process.
func (s *site) profile(cache string) (string, error) {
	quote := func(dir string) (string, error) {
		full, err := realPath(dir)
		if err != nil || strings.ContainsAny(full, "\"\\\n") {
			return "", refuse("unusable path for the sandbox: %q", dir)
		}
		return "(subpath \"" + full + "\")", nil
	}
	dirs, read, values := slices.Clone(s.config.host.Sandbox.Read), "", ""
	if cache != "" {
		dirs = append(dirs, cache)
	}
	for _, dir := range dirs {
		rule, err := quote(dir)
		if err != nil {
			return "", err
		}
		read += " " + rule
	}
	for _, name := range s.config.host.Sandbox.Sysctl { // the schema allows no quotes
		values += " (sysctl-name \"" + name + "\")"
	}
	own, err := quote(s.dir)
	if err != nil {
		return "", err
	}
	return `(version 1)
(deny default)
(allow process-exec* process-fork file-read-metadata)
(deny process-info*)
(allow process-info* (target same-sandbox))
(allow sysctl-read` + values + `)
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
	if err := s.command("", s.config.host.NpmCache, s.config.host.Programs.Npm, set.Install...); err != nil {
		return err
	}
	if err := s.command("", "", filepath.Join(s.dir, set.Compiler), set.CompilerArguments...); err != nil {
		return err
	}
	for _, lang := range s.config.Languages {
		if err := s.prepareLanguage(lang.Directory); err != nil {
			return err
		}
	}
	return nil
}

func (s *site) prepareLanguage(to string) error {
	set := s.config.Shell
	for _, c := range set.Copies {
		found, err := fs.Glob(s.root.FS(), c.From)
		if err != nil || len(found) == 0 {
			return refuse("the released commit has no %s", c.From)
		}
		for _, file := range found {
			target := path.Join(to, c.To)
			if strings.HasSuffix(c.To, "/") {
				target = path.Join(target, path.Base(file))
			}
			err := s.files(file, func(name string) error {
				data, err := s.load(name)
				if err != nil {
					return err
				}
				return s.write(target+strings.TrimPrefix(name, file), data)
			})
			if err != nil {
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
			if err := s.write(path.Join(to, path.Base(name)), data); err != nil {
				return err
			}
		}
	}
	if s.config.Chat.State != chatOpen {
		if err := s.write(path.Join(to, s.config.Chat.File), nil); err != nil {
			return err
		}
	}
	return s.files(to, func(file string) error {
		if path.Ext(file) == "."+formatQMD {
			return s.write(file, []byte(stub))
		}
		if !slices.Contains(set.AddressFiles, path.Ext(file)) {
			return nil
		}
		data, err := s.load(file)
		if err != nil {
			return err
		}
		if path.Base(file) == set.Settings {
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

// directory makes a directory of the site with its parents.
func (s *site) directory(name string) error {
	if name == "." {
		return nil
	}
	parts := strings.Split(name, "/")
	for i := range parts {
		if err := s.root.Mkdir(strings.Join(parts[:i+1], "/"), 0o700); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
	}
	return nil
}

// write writes a file of the site. Like every access to it, it goes through os.Root: code in the sandbox could leave a
// link, and this program runs outside the sandbox. A pipe must not block it.
func (s *site) write(name string, data []byte) error {
	if err := s.directory(path.Dir(name)); err != nil {
		return err
	}
	file, err := s.root.OpenFile(name, os.O_CREATE|os.O_WRONLY|os.O_TRUNC|syscall.O_NONBLOCK, 0o600)
	if err != nil {
		return err
	}
	defer file.Close()
	if _, err := file.Write(data); err != nil {
		return err
	}
	at := syscall.NsecToTimeval(s.time.UnixNano())
	return syscall.Futimes(int(file.Fd()), []syscall.Timeval{at, at})
}

// load reads a file of the site.
func (s *site) load(name string) ([]byte, error) {
	file, err := s.root.OpenFile(name, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if info, err := file.Stat(); err != nil || !info.Mode().IsRegular() {
		return nil, refuse("not a regular file: %s", name)
	}
	data, err := io.ReadAll(io.LimitReader(file, int64(s.config.Limits.File)+1))
	if err == nil && len(data) > s.config.Limits.File {
		err = refuse("%s has more than %d bytes", name, s.config.Limits.File)
	}
	return data, err
}

// result reads a file that a render wrote, once. Later changes, for example by a process that is still there, have no
// effect: every check and the upload use these bytes.
func (s *site) result(name string) ([]byte, bool) {
	if data, done := s.read[name]; done {
		return data, data != nil
	}
	data, err := s.load(name)
	if err != nil {
		data = nil
	} else if data == nil {
		data = []byte{}
	}
	s.read[name] = data
	return data, data != nil
}

// files calls do for every file below a directory of the site.
func (s *site) files(dir string, do func(name string) error) error {
	return fs.WalkDir(s.root.FS(), dir, func(name string, entry fs.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return err
		}
		return do(name)
	})
}

// copyFor makes a site of its own for a page, with one language directory of the clean one.
func (s *site) copyFor(lang language) (*site, error) {
	to, err := newSite(s.config, s.time)
	if err != nil {
		return nil, err
	}
	err = s.files(lang.Directory, func(name string) error {
		data, err := s.load(name)
		if err != nil {
			return err
		}
		return to.write(name, data)
	})
	if err != nil {
		to.close()
		return nil, err
	}
	return to, nil
}

// quarto renders one source, without execution of code. names are all pages that the project knows.
func (s *site) quarto(lang language, rel string, names []string) error {
	set := s.config.Shell
	// The menu needs all stubs; the selected pages can be in any directory.
	settings, err := json.Marshal(map[string]any{
		"project": map[string]any{"render": append([]string{set.MenuPages}, names...)},
		"execute": map[string]any{"enabled": false},
	})
	if err != nil {
		return err
	}
	ending := path.Ext(set.Settings)
	file := strings.TrimSuffix(set.Settings, ending) + "-" + set.Profile + ending // the name that Quarto expects
	if err := s.write(path.Join(lang.Directory, file), settings); err != nil {
		return err
	}
	if err := s.command(lang.Directory, "", s.config.host.Programs.Quarto, "render", rel, "--profile", set.Profile, "--no-execute"); err != nil {
		return refuse("cannot render %s/%s: %v", lang.Directory, rel, err)
	}
	return nil
}

// reference returns the source of the clean page that belongs to a page: with its scope the look and the frame are the
// same.
func (s *site) reference(p *page) string {
	name := s.config.Shell.Reference
	if p.scope != nil {
		name += "-" + p.scope.name
	}
	return name + "." + formatQMD
}

// render first renders the clean pages in this site, and then each selected page in a copy of it. pictures are the
// selected files that a page may show.
func (s *site) render(pages []*page, pictures map[string][]byte) error {
	names, stubs := map[string][]string{}, map[string][]byte{}
	for _, p := range pages {
		lang, _ := s.config.languageOf(p.source)
		names[lang.Directory] = append(names[lang.Directory], strings.TrimPrefix(p.source, lang.Directory+"/"))
		stubs[p.source] = []byte(stub)
	}
	clean := map[string]bool{}
	for _, p := range pages {
		lang, _ := s.config.languageOf(p.source)
		rel := s.reference(p)
		if source := path.Join(lang.Directory, rel); !clean[source] {
			data := []byte(stub)
			if p.scope != nil {
				data = p.scope.rules.referencePage().quarto(p.scope.look)
			}
			if err := s.write(source, s.ownAddress(data)); err != nil {
				return err
			}
			if err := s.quarto(lang, rel, []string{rel}); err != nil {
				return err
			}
			clean[source] = true
		}
	}
	for _, p := range pages {
		lang, _ := s.config.languageOf(p.source)
		var err error
		if p.copy, err = s.copyFor(lang); err != nil {
			return err
		}
		for _, more := range []map[string][]byte{stubs, pictures} {
			for name, data := range more {
				if !strings.HasPrefix(name, lang.Directory+"/") {
					continue
				}
				if err := p.copy.write(name, data); err != nil {
					return err
				}
			}
		}
		data := p.data
		if p.scope != nil {
			data = p.report.quarto(p.scope.look)
		}
		if err := p.copy.write(p.source, s.ownAddress(data)); err != nil {
			return err
		}
		if err := p.copy.quarto(lang, strings.TrimPrefix(p.source, lang.Directory+"/"), names[lang.Directory]); err != nil {
			return err
		}
		if p.html, err = p.copy.output(p.source); err != nil {
			return err
		}
		if p.scope == nil {
			continue
		}
		source := path.Join(lang.Directory, s.reference(p))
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
	data, ok := s.result(s.config.Shell.Output + s.config.outputOf(source))
	if !ok {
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
	site    *site // the clean one
	page    *page
	lang    language
	files   map[string][]byte
	same    bool // every file is live and has the same bytes
	live    map[string]string
	brought []string // files that only the render of this page has
}

// find returns a shared file of the clean site. A file that the page brings itself must be the same; one that the clean
// site does not have at all is taken only for an ordinary page, which a person names.
func (b *bundle) find(rel string) (data []byte, own bool, err error) {
	if err := b.site.config.checkPath(rel); err != nil {
		return nil, false, err
	}
	output := b.site.config.Shell.Output + b.lang.Prefix + rel
	mine, brings := b.page.copy.result(output)
	for _, name := range []string{output, b.lang.Directory + "/" + rel} {
		if data, ok := b.site.result(name); ok {
			if brings && !bytes.Equal(data, mine) {
				return nil, false, refuse("the page brings another %s than the released website", rel)
			}
			return data, false, nil
		}
	}
	if !brings {
		return nil, false, refuse("a page needs %s, which does not exist", rel)
	}
	if b.page.scope != nil {
		return nil, false, refuse("the page brings %s, which the released website does not have", rel)
	}
	return mine, true, nil
}

// add takes a file and everything that the file itself loads.
func (b *bundle) add(rel string, module bool) error {
	if _, done := b.files[rel]; done {
		return nil
	}
	data, own, err := b.find(rel)
	if err != nil {
		return err
	}
	if own {
		b.brought = append(b.brought, rel)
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
		addresses, err := styleAddresses(string(data), true)
		if err != nil {
			return fmt.Errorf("%s: %w", rel, err)
		}
		for _, at := range addresses {
			if at[0] < at[1] {
				address := string(data[at[0]:at[1]])
				if err := errors.Join(checkEmbedded(address), follow(address, false)); err != nil {
					return fmt.Errorf("%s: %w", rel, err)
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
func (s *site) relocate(p *page, live map[string]string, selected func(string) bool) (files map[string][]byte, brought []string, err error) {
	lang, _ := s.config.languageOf(p.source)
	host, root := s.config.Site.Domain, lang.Prefix
	b := &bundle{site: s, page: p, lang: lang, files: map[string][]byte{}, same: true, live: live}
	tokens, err := tokenize(p.html, true)
	if err != nil {
		return nil, nil, err
	}
	modules := map[int]bool{}
	for _, t := range tokens {
		if kind, _ := t.attr("type"); t.name == "script" && kind == "module" {
			for _, a := range t.attrs {
				modules[a.start] = a.name == "src"
			}
		}
	}
	found, err := s.config.references(tokens, true)
	if err != nil {
		return nil, nil, err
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
			return nil, nil, err
		}
		if t.foreign {
			return nil, nil, refuse("the page loads %q from a foreign host", r.url)
		}
		if selected(t.path) {
			continue
		}
		rel, below := strings.CutPrefix(t.path, root)
		if _, _, err := b.find(rel); !below || err != nil {
			// Included HTML names its scripts relative to the language root, not to the page.
			if t, err = resolve(r.url, root, host); err != nil {
				return nil, nil, err
			}
			rel = strings.TrimPrefix(t.path, root)
		}
		if err := b.add(rel, modules[r.start]); err != nil {
			return nil, nil, err
		}
		if r.start < 0 {
			return nil, nil, refuse("a style attribute loads %q", r.url)
		}
		changes = append(changes, change{r, rel, t.suffix})
	}
	digests := map[string]string{}
	for rel, data := range b.files {
		digests[rel] = sha(data)
	}
	base := root
	files = map[string][]byte{}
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
	for _, rel := range b.brought {
		brought = append(brought, base+rel)
	}
	return files, brought, nil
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
