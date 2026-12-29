package main

import (
	"errors"
	"fmt"
	"maps"
	"os"
	"path"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode"
)

// A selection names what may change. Everything else on the site stays byte for byte.
type selection struct {
	commit string
	pages  []string // repository paths
	scope  string   // name in the configuration, or ""
}

type change struct {
	Path string `json:"path"`
	Old  string `json:"old,omitempty"`
	New  string `json:"new"`
}

type plan struct {
	Site      string            `json:"site"`
	Commit    string            `json:"commit"`
	Shell     string            `json:"shell"`
	Scope     string            `json:"scope,omitempty"`
	Pages     []string          `json:"pages,omitempty"`
	Previous  string            `json:"previous"` // live deploy that the plan was made from
	Changes   []change          `json:"changes"`
	Functions []entryChange     `json:"functions,omitempty"` // only in a function release
	Sources   map[string]string `json:"sources"`             // digest of the source of each page
	Tree      string            `json:"tree,omitempty"`
	Despite   string            `json:"despite,omitempty"` // the function that --back-despite names
	Want      inventory         `json:"-"`
	Print     string            `json:"fingerprint"`

	brought  []string          // shared files that no released page has, with the page that brings them
	unproven []string          // pages that are live, and nobody knows whether from the source on record
	files    map[string][]byte // new bytes by site path
	packages map[string][]byte
}

func (p *plan) counts() (added, replaced, unchanged int) {
	for _, c := range p.Changes {
		if c.Old == "" {
			added++
		} else {
			replaced++
		}
	}
	return added, replaced, len(p.Want.Files) - added - replaced
}

func (p *plan) fingerprint() string {
	return digestOf([]any{p.Site, p.Commit, p.Shell, p.Scope, p.Pages, p.Previous, p.Sources, p.Want, p.Functions, p.Despite})
}

// A planner collects the selected sources and the resulting files.
type planner struct {
	config   config
	repo     repository
	journal  []record
	live     inventory
	commit   string
	pages    []*page           // to render
	files    map[string][]byte // finished files by site path
	sources  map[string]string
	landings map[*scope]bool   // the landing page is selected
	bindings map[string]string // page of a scope: its digest, or ""
	brought  []string          // shared files that only a selected page has
	unproven []string
}

// pushed returns the full ID of a commit that all these branches have.
func (a *app) pushed(repo repository, commit string, branches []string) (id string, err error) {
	for _, branch := range branches {
		head, err := repo.pushed(a.config.Repository.Remote, branch)
		if err != nil {
			return "", err
		}
		if id, err = repo.resolve(commit); err != nil {
			return "", err
		}
		if ok, err := repo.contains(head, id); err != nil || !ok {
			return "", errors.Join(refuse("commit %s is not pushed to %s", id, branch), err)
		}
	}
	return id, nil
}

// base reads what every plan starts from: the live deploy with its kept state and the journal, when both are certain.
func (a *app) base() (previous string, live inventory, journal []record, err error) {
	if err = a.know(); err != nil {
		return
	}
	if previous, err = a.netlify.published(); err != nil {
		return
	}
	if journal, err = a.journal(); err != nil {
		return
	}
	if err = a.clear(journal, previous); err != nil {
		return
	}
	if live, err = a.known(previous); err == nil {
		a.nameUnknown(journal, previous)
	}
	return
}

func (a *app) plan(s selection) (*plan, error) {
	repo := a.repository()
	commit, err := a.pushed(repo, s.commit, a.config.branches(s))
	if err != nil {
		return nil, err
	}
	shell, err := a.pushed(repo, a.config.Repository.ShellCommit, []string{a.config.Repository.Branch})
	if err != nil {
		return nil, err
	}
	previous, live, journal, err := a.base()
	if err != nil {
		return nil, err
	}
	p := &planner{config: a.config, repo: repo, journal: journal, live: live, commit: commit, files: map[string][]byte{},
		sources: map[string]string{}, landings: map[*scope]bool{}, bindings: map[string]string{}}
	result := &plan{Site: a.config.Site.ID, Commit: commit, Shell: shell, Scope: s.scope, Pages: s.pages, Previous: previous, Despite: a.excused()}
	scope := a.config.Scopes[s.scope]
	switch {
	case scope != nil && len(s.pages) == 0:
		if err := p.selectScope(scope); err != nil {
			return nil, err
		}
		if result.Tree, err = repo.tree(p.commit, strings.TrimSuffix(scope.Source, "/")); err != nil {
			return nil, err
		}
	case s.scope == "" && len(s.pages) > 0:
		for _, name := range s.pages {
			if err := p.selectPage(name); err != nil {
				return nil, fmt.Errorf("%s: %w", name, err)
			}
		}
	default:
		return nil, refuse("name pages or a scope of the configuration")
	}
	if err := p.build(shell); err != nil {
		return nil, err
	}
	result.files, result.Sources, result.brought, result.unproven = p.files, p.sources, p.brought, p.unproven
	result.Want = inventory{maps.Clone(live.Files), live.Functions, live.Entries}
	for name, data := range p.files {
		digest := fileDigest(data)
		if old := live.Files[name]; old != digest {
			result.Changes = append(result.Changes, change{name, old, digest})
			result.Want.Files[name] = digest
		}
	}
	slices.SortFunc(result.Changes, func(x, y change) int { return strings.Compare(x.Path, y.Path) })
	if err := p.check(result, scope); err != nil {
		return nil, err
	}
	if err := a.checkFunctionRules(result, journal); err != nil {
		return nil, concern{err}
	}
	if result.packages, err = a.packages(live.Entries); err != nil {
		return nil, concern{err}
	}
	result.Print = result.fingerprint()
	return result, nil
}

// target finds the address of a source: the scopes first, then the first match in the list of the configuration.
func (p *planner) target(name string) (output, format string, s *scope, err error) {
	format = strings.TrimPrefix(path.Ext(name), ".")
	if format != formatQMD && format != formatHTML {
		format = formatFile
	}
	address := func(directory, prefix string) string {
		output := prefix + strings.TrimPrefix(name, directory)
		if format == formatQMD {
			output = strings.TrimSuffix(output, "."+formatQMD) + "." + formatHTML
		}
		return output
	}
	if s := p.config.scopeOfSource(name); s != nil {
		if format != formatFile && !slices.Contains(s.Formats, format) {
			return "", "", nil, refuse("scope %s does not take the format %s", s.name, format)
		}
		return address(s.Source, s.Prefix), format, s, nil
	}
	for _, x := range p.config.Sources {
		depth := strings.Count(x.Directory, "/")
		parts := strings.SplitAfterN(name, "/", depth+1)
		if len(parts) <= depth {
			continue
		}
		directory := strings.Join(parts[:depth], "")
		if ok, err := path.Match(x.Directory, directory); err != nil || !ok || !slices.Contains(x.Formats, format) {
			continue
		}
		if output = address(directory, x.Prefix); p.config.scopeOf(output) != nil || p.config.isShared(output) {
			return "", "", nil, refuse("%s is not a place for this file", output)
		}
		if !p.config.PrivateNames.MatchString(strings.TrimPrefix(name, directory)) {
			return output, format, nil, nil
		}
	}
	return "", "", nil, refuse("not a public file: no source of the configuration takes it")
}

// selectPage takes one named source: a page to render, or a finished file that stays byte for byte.
func (p *planner) selectPage(name string) error {
	if err := p.config.checkPath(name); err != nil {
		return err
	}
	tree, err := p.repo.list(p.commit, name)
	if err != nil {
		return err
	}
	blob, ok := tree[name]
	if !ok || len(tree) != 1 {
		return refuse("not a file in the commit")
	}
	output, format, scope, err := p.target(name)
	if err != nil {
		return err
	}
	if p.sources[output] != "" {
		return refuse("two sources for %s", output)
	}
	if scope != nil {
		if tree, err = p.repo.list(p.commit, path.Dir(name)); err != nil {
			return err
		}
		return p.selectInScope(scope, name, tree)
	}
	data, err := p.repo.blob(blob)
	if err != nil {
		return err
	}
	if format == formatQMD {
		if err := p.config.checkPlainPage(data); err != nil {
			return err
		}
		p.pages = append(p.pages, &page{source: name, output: output, data: data})
	} else {
		p.files[output] = data
	}
	p.sources[output] = sha(data)
	return nil
}

var (
	fence      = regexp.MustCompile("(?m)(?:`{3,}|~{3,})[ \t]*([^\\s`~].*)$")
	fenceKind  = regexp.MustCompile(`^\{(?:=html|\.[a-z]+)\}[ \t]*$`)
	inlineCode = regexp.MustCompile("(?m)(?:^|[^`])`{1,2}(?:\\{|r[ \t])")
	separator  = regexp.MustCompile(metadataLine)
)

// checkPlainPage applies to the other pages of the website. A person names them, and their HTML is reviewed in the
// project. Still, no code runs, and the only metadata block has only what the configuration names.
func (c *config) checkPlainPage(data []byte) error {
	page := string(data)
	if m := c.PartialSources.FindString(page); m != "" {
		return refuse("%s: this source is only a part of its page; publish the finished file", m)
	}
	if strings.ContainsFunc(page, func(r rune) bool {
		return unicode.IsControl(r) && r != '\n' && r != '\t' || r == '\u2028' || r == '\u2029'
	}) {
		return refuse("a control character or an unusual line end")
	}
	parts := frontRule.FindStringSubmatch(page)
	if parts == nil {
		return refuse("no metadata block at the start")
	}
	if err := c.checkMetadata(parts[1]); err != nil {
		return err
	}
	body := parts[2]
	for _, at := range separator.FindAllStringIndex(body, -1) {
		// Before an empty line, --- is a rule or a new slide and not the start of metadata.
		if after := body[at[1]:]; body[at[0]:at[1]] != "---" || !strings.HasSuffix(body[:at[0]], "\n") && at[0] > 0 || after != "" && after != "\n" && !strings.HasPrefix(after, "\n\n") {
			return refuse("a second metadata block")
		}
	}
	for _, m := range fence.FindAllStringSubmatch(body, -1) {
		if !fenceKind.MatchString(m[1]) {
			return refuse("a code block with options or executable code: %q", m[0])
		}
	}
	if m := inlineCode.FindString(body); m != "" {
		return refuse("executable code: %q", m)
	}
	if shortcode(page) {
		return refuse("a shortcode or include")
	}
	return nil
}

// stem returns the name of a page below the scope, without its ending, or "" for another file.
func (s *scope) stem(name string) string {
	rel := strings.TrimPrefix(name, s.Source)
	ending := path.Ext(rel)
	stem := strings.TrimSuffix(rel, ending)
	if ending != "."+formatQMD && ending != "."+formatHTML || stem != s.Landing && !s.Pages.MatchString(stem) {
		return ""
	}
	return stem
}

func (s *scope) output(stem string) string { return s.Prefix + stem + "." + formatHTML }

// sourceDigest covers a page and its figures.
func (s *scope) sourceDigest(name string, tree map[string]string) string {
	files := map[string]string{name: tree[name]}
	for file, blob := range tree {
		if s.isFigure(file, path.Dir(name)) {
			files[file] = blob
		}
	}
	return digestOf(files)
}

func (s *scope) isFigure(file, dir string) bool {
	rel, below := strings.CutPrefix(file, dir+"/")
	return below && s.rules.figureFile.MatchString(rel)
}

// read checks the source of a page.
func (p *planner) read(s *scope, name string, data []byte) (report, error) {
	stem := s.stem(name)
	landing := stem == s.Landing
	var r report
	var err error
	if path.Ext(name) == "."+formatQMD {
		r, err = s.rules.parse(data, landing)
	} else {
		address := strings.TrimSuffix(p.config.Site.Address+s.output(stem), p.config.Site.IndexFile)
		if r, err = s.rules.readFinished(data, address, !slices.Contains(s.WithoutMarkers, stem)); err == nil {
			err = p.config.checkOwnLinks(string(data), formatHTML, s)
		}
	}
	if err != nil {
		return r, fmt.Errorf("%s: %w", name, err)
	}
	r.home = strings.Repeat("../", strings.Count(stem, "/"))
	if file := s.Landing + "." + formatHTML; file != p.config.Site.IndexFile {
		r.home += file
	}
	if !landing {
		p.bindings[s.output(stem)] = r.assembly
	}
	return r, nil
}

// selectInScope takes a page with its figures, in one of the two formats, or another file of the scope. tree has the
// files of its directory.
func (p *planner) selectInScope(s *scope, name string, tree map[string]string) error {
	data, err := p.repo.blob(tree[name])
	if err != nil {
		return err
	}
	stem := s.stem(name)
	if s.omits(stem) {
		return refuse("the configuration leaves this page out")
	}
	if path.Ext(name) == "."+formatHTML {
		if data, err = p.withoutOmitted(s, name, data); err != nil {
			return err
		}
	}
	if stem == "" {
		if !s.Attachments.MatchString(strings.TrimPrefix(name, s.Source)) {
			return refuse("unexpected file in scope %s: name the page of a report", s.name)
		}
		output := s.Prefix + strings.TrimPrefix(name, s.Source)
		p.files[output], p.sources[output] = data, sha(data)
		return nil
	}
	r, err := p.read(s, name, data)
	if err != nil {
		return err
	}
	output, dir := s.output(stem), path.Dir(name)
	if day := strings.ReplaceAll(r.date, "-", "/"); r.date != "" && !strings.HasPrefix(stem, s.Dates+day+"/") {
		return refuse("%s: date and directory do not match", name)
	}
	used := map[string]bool{}
	for _, f := range r.figures {
		blob, ok := tree[dir+"/"+f.path]
		if !ok {
			return refuse("%s: %s is missing", name, f.path)
		}
		data, err := p.repo.blob(blob)
		if err != nil {
			return err
		}
		if "sha256:"+sha(data) != f.digest {
			return refuse("%s: %s does not match its digest", name, f.path)
		}
		if len(data) > s.rules.FigureLimit {
			return refuse("%s: %s has %d bytes, limit %d", name, f.path, len(data), s.rules.FigureLimit)
		}
		if err := s.rules.checkFigure(data); err != nil {
			return fmt.Errorf("%s: %s: %w", name, f.path, err)
		}
		used[dir+"/"+f.path] = true
		p.files[path.Dir(output)+"/"+f.path] = data
	}
	for file := range tree {
		if s.isFigure(file, dir) && !used[file] {
			return refuse("%s is not used by its report", file)
		}
	}
	p.sources[output] = s.sourceDigest(name, tree)
	p.landings[s] = p.landings[s] || stem == s.Landing
	if path.Ext(name) == "."+formatQMD {
		p.pages = append(p.pages, &page{source: name, output: output, data: data, report: &r, scope: s})
	} else {
		p.files[output] = data
	}
	return nil
}

// selectScope takes the landing page and everything that is not published yet. A published file must be unchanged in
// the commit, otherwise the whole run stops.
func (p *planner) selectScope(s *scope) error {
	tree, err := p.repo.list(p.commit, s.Source)
	if err != nil {
		return err
	}
	names := slices.Sorted(maps.Keys(tree))
	pages := map[string]string{} // directory of a page: its source
	for _, name := range names {
		if s.stem(name) == "" {
			continue
		}
		if _, _, _, err := p.target(name); err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		if other := pages[path.Dir(name)]; other != "" {
			return refuse("two sources for one page: %s and %s", other, name)
		}
		pages[path.Dir(name)] = name
	}
	if err := p.omit(s, tree, pages); err != nil {
		return err
	}
	names = slices.Sorted(maps.Keys(tree))
	figures := map[string]bool{}
	finished := map[string]string{} // files that are published as they are
	for _, name := range names {
		rel := strings.TrimPrefix(name, s.Source)
		if err := p.config.checkPath(rel); err != nil {
			return err
		}
		if s.stem(name) == "" {
			owner := ""
			for dir := path.Dir(name); owner == "" && strings.HasPrefix(dir+"/", s.Source); dir = path.Dir(dir) {
				if owner = pages[dir]; owner != "" && s.stem(owner) == s.Landing {
					owner = ""
					break
				}
				if owner != "" && !s.isFigure(name, dir) && !s.Attachments.MatchString(rel) {
					return refuse("unexpected file in scope %s: %q", s.name, name)
				}
			}
			if owner == "" {
				return refuse("a file without a report in scope %s: %q", s.name, name)
			}
			figures[name] = s.isFigure(name, path.Dir(owner))
			if output := s.output(s.stem(owner)); p.live.Files[output] != "" && p.live.Files[s.Prefix+rel] == "" {
				return contradicts("the published report %s would get a new file: %s", output, name)
			}
		}
		if path.Ext(name) != "."+formatQMD {
			finished[name] = tree[name]
		}
	}
	for output := range p.live.Files {
		rel, below := strings.CutPrefix(output, s.Prefix)
		source := pages[path.Dir(s.Source+rel)]
		if below && tree[s.Source+rel] == "" && (source == "" || output != s.output(s.stem(source))) {
			return contradicts("the source of the published file %s is gone", output)
		}
	}
	data, err := p.repo.blobs(finished)
	if err != nil {
		return err
	}
	known, unproven := publishedSources(p.journal, p.config.State.PageTool)
	added := false
	for _, name := range names {
		stem, output := s.stem(name), s.Prefix+strings.TrimPrefix(name, s.Source)
		if path.Ext(name) == "."+formatQMD {
			output = s.output(stem)
		}
		old := p.live.Files[output]
		if stem == s.Landing || old == "" {
			if figures[name] {
				continue // comes with its page
			}
			added = added || stem != s.Landing
			if err := p.selectInScope(s, name, inDirectory(tree, path.Dir(name))); err != nil {
				return err
			}
			continue
		}
		content := data[name]
		if path.Ext(name) == "."+formatQMD {
			if digest := unproven[output]; digest != "" { // with the word of a person, this release puts it on record again
				p.unproven, p.sources[output], known[output] = append(p.unproven, output), digest, digest
			}
			if known[output] != s.sourceDigest(name, tree) {
				return contradicts("the published report %s has another source than the one on record", output)
			}
			if content, err = p.repo.blob(tree[name]); err != nil {
				return err
			}
		} else if content, err = p.withoutOmitted(s, name, content); err != nil {
			return err
		} else if fileDigest(content) != old {
			return contradicts("the published file %s has another source than the live one", output)
		}
		if stem != "" {
			if _, err := p.read(s, name, content); err != nil {
				return err
			}
		}
	}
	if added && !p.landings[s] {
		return refuse("new reports need the landing page %s%s", s.Source, s.Landing)
	}
	return nil
}

func (s *scope) omits(stem string) bool {
	return slices.ContainsFunc(s.Omit, func(x pattern) bool { return stem != "" && x.MatchString(stem) })
}

// omit takes the pages out that the configuration leaves out, with their own files. pages has the source of each
// directory; a page in a directory below stays.
func (p *planner) omit(s *scope, tree, pages map[string]string) error {
	for _, rule := range s.Omit {
		if !slices.ContainsFunc(slices.Collect(maps.Values(pages)), func(name string) bool { return rule.MatchString(s.stem(name)) }) {
			return refuse("scope %s leaves out %s, which does not exist", s.name, rule)
		}
	}
	for _, name := range slices.Collect(maps.Keys(tree)) {
		dir := path.Dir(name)
		for pages[dir] == "" && strings.HasPrefix(dir+"/", s.Source) {
			dir = path.Dir(dir)
		}
		stem := s.stem(pages[dir])
		if !s.omits(stem) {
			continue
		}
		if stem == s.Landing || p.live.Files[s.output(stem)] != "" {
			return refuse("%s cannot be left out: it is the landing page or already published", s.output(stem))
		}
		delete(tree, name)
	}
	maps.DeleteFunc(pages, func(_, name string) bool { return s.omits(s.stem(name)) })
	return nil
}

// withoutOmitted takes the links to pages that are left out from a finished page: the whole entry on the landing page,
// only the link and not its text on another page. Without such a link the page stays byte for byte.
func (p *planner) withoutOmitted(s *scope, name string, data []byte) ([]byte, error) {
	if len(s.Omit) == 0 || path.Ext(name) != "."+formatHTML {
		return data, nil
	}
	tokens, err := tokenize(string(data), true)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", name, err)
	}
	stem, page := s.stem(name), string(data)
	// From the end to the start, so that the positions before a cut stay right. removed is where the last cut starts.
	removed := len(page)
	for i := len(tokens) - 1; i >= 0; i-- {
		if tokens[i].start >= removed {
			continue // went with its entry
		}
		href, _ := tokens[i].attr("href")
		to, err := resolve(href, s.output(stem), p.config.Site.Domain)
		if tokens[i].name != "a" || href == "" || err != nil || to.foreign {
			continue
		}
		target, below := strings.CutPrefix(strings.TrimSuffix(p.config.served(to.path), "."+formatHTML), s.Prefix)
		if !below || !s.omits(target) {
			continue
		}
		if stem == s.Landing {
			first, last := i, i
			for first > 0 && !(tokens[first].kind == startTag && tokens[first].name == "li") {
				first--
			}
			for last < len(tokens)-1 && !(tokens[last].kind == endTag && tokens[last].name == "li") {
				last++
			}
			if tokens[first].name != "li" || tokens[last].name != "li" {
				return nil, refuse("%s: the link to %s is not in a list entry", name, target)
			}
			removed = tokens[first].start
			page = strings.TrimSuffix(page[:removed], "\n") + page[tokens[last].end:]
			continue
		}
		last := i
		for last < len(tokens)-1 && !(tokens[last].kind == endTag && tokens[last].name == "a") {
			last++
		}
		if tokens[last].kind != endTag || tokens[last].name != "a" {
			return nil, refuse("%s: the link to %s has no end", name, target)
		}
		page = page[:tokens[i].start] + page[tokens[i].end:tokens[last].start] + page[tokens[last].end:]
	}
	return []byte(page), nil
}

func inDirectory(tree map[string]string, dir string) map[string]string {
	files := map[string]string{}
	for name, blob := range tree {
		if strings.HasPrefix(name, dir+"/") {
			files[name] = blob
		}
	}
	return files
}

// build renders the selected pages and adds the shared files that they need.
func (p *planner) build(shell string) error {
	if len(p.pages) == 0 {
		return nil
	}
	stamp, err := p.repo.git("show", "-s", "--format=%cI", p.commit)
	if err != nil {
		return err
	}
	at, err := time.Parse(time.RFC3339, strings.TrimSpace(string(stamp)))
	if err != nil {
		return err
	}
	s, err := newSite(p.config, at)
	if err != nil {
		return err
	}
	defer s.close()
	defer func() {
		for _, one := range p.pages {
			if one.copy != nil {
				one.copy.close()
			}
		}
	}()
	if err := s.prepare(p.repo, shell); err != nil {
		return err
	}
	if err := s.render(p.pages, p.pictures(s)); err != nil {
		return err
	}
	outputs := map[string]bool{}
	for _, one := range p.pages {
		outputs[one.output] = true
	}
	selected := func(name string) bool { return p.files[name] != nil || outputs[name] }
	exists := func(name string) bool { return p.live.Files[name] != "" || selected(name) }
	shared := map[string][]byte{}
	for _, one := range p.pages {
		if err := s.linkLanguages(one, exists); err != nil {
			return err
		}
		files, brought, err := s.relocate(one, p.live.Files, selected)
		if err != nil {
			return fmt.Errorf("%s: %w", one.source, err)
		}
		maps.Copy(shared, files)
		for _, name := range brought {
			p.brought = append(p.brought, name+" comes from "+one.source)
		}
	}
	for _, one := range p.pages {
		p.files[one.output] = []byte(one.html)
	}
	maps.Copy(p.files, shared)
	return nil
}

// pictures returns the selected finished files that a render may see, by their name in the project. None of them
// replaces a file of the released commit.
func (p *planner) pictures(s *site) map[string][]byte {
	found := map[string][]byte{}
	for name, data := range p.files {
		for _, lang := range p.config.Languages {
			rel, below := strings.CutPrefix(name, lang.Prefix)
			file := lang.Directory + "/" + rel
			if _, err := s.root.Lstat(file); below && p.config.Shell.SelectedFiles.MatchString(rel) && errors.Is(err, os.ErrNotExist) {
				found[file] = data
			}
		}
	}
	return found
}

// check reads the finished file list once more, without trust in the steps before.
func (p *planner) check(result *plan, selected *scope) error {
	want := result.Want
	matches := func(rules []pattern, rel string) bool {
		return slices.ContainsFunc(rules, func(x pattern) bool { return x.MatchString(rel) })
	}
	permitted := func(c change) bool {
		if p.config.isShared(c.Path) {
			return c.Old == ""
		}
		if selected == nil {
			return p.files[c.Path] != nil
		}
		rel, below := strings.CutPrefix(c.Path, selected.Prefix)
		return below && (matches(selected.Change, rel) || c.Old == "" && matches(selected.New, rel))
	}
	if err := guard(p.live, want, permitted); err != nil {
		return err
	}
	if err := checkSpelling(want.Files); err != nil {
		return err
	}
	for name, data := range p.files {
		if err := p.config.checkPath(name[1:]); err != nil {
			return err
		}
		s := p.config.scopeOf(name)
		if len(data) > p.config.Limits.File {
			return refuse("%s has %d bytes, limit %d", name, len(data), p.config.Limits.File)
		}
		if path.Ext(name) != "."+formatHTML {
			if s != nil && len(data) > s.rules.AttachmentLimit {
				return refuse("%s has %d bytes, limit %d", name, len(data), s.rules.AttachmentLimit)
			}
			continue
		}
		if s != nil && len(data) > s.rules.PageLimit {
			return refuse("%s has %d bytes, limit %d", name, len(data), s.rules.PageLimit)
		}
		rendered := slices.ContainsFunc(p.pages, func(x *page) bool { return x.output == name })
		if err := p.config.checkLinks(string(data), name, want, s != nil || rendered); err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
	}
	// The landing page links every report. IDAO checks the digest of its own reports there.
	for s := range p.landings {
		for name := range want.Files {
			stem, ok := strings.CutSuffix(strings.TrimPrefix(name, s.Prefix), "."+formatHTML)
			if !ok || !strings.HasPrefix(name, s.Prefix) || stem == s.Landing || !p.landings[s] {
				continue
			}
			link := strings.TrimSuffix(strings.TrimPrefix(name, s.Prefix), p.config.Site.IndexFile)
			if err := s.rules.checkLanding(string(p.files[s.landingPage]), link, p.bindings[name]); err != nil {
				return err
			}
		}
	}
	return nil
}

// guard compares the wanted deploy with the live one: nothing disappears, the functions stay, and only allowed
// paths change.
func guard(live, want inventory, permitted func(change) bool) error {
	if !maps.Equal(live.Functions, want.Functions) || digestOf(live.Entries) != digestOf(want.Entries) {
		return refuse("the functions of the site would change")
	}
	for name, old := range live.Files {
		if want.Files[name] == "" {
			return refuse("%s would disappear", name)
		}
		if want.Files[name] != old && !permitted(change{name, old, want.Files[name]}) {
			return refuse("%s would change and is not selected", name)
		}
	}
	for name, digest := range want.Files {
		// Netlify stores the names of new files in lower case, so the finished deploy would differ from the plan.
		if live.Files[name] == "" && name != strings.ToLower(name) {
			return refuse("%s has capital letters, which Netlify does not keep", name)
		}
		if live.Files[name] == "" && !permitted(change{name, "", digest}) {
			return refuse("%s would be added and is not selected", name)
		}
	}
	return nil
}

// checkLinks wants a file on the site for every local address of a page and no load from a foreign host. A link, but
// nothing that the page loads, may also lead to the route of a function. exact is false for a finished page outside the
// scopes, which a person has reviewed.
func (c *config) checkLinks(html, name string, all inventory, exact bool) error {
	tokens, err := tokenize(html, exact)
	if err != nil {
		return err
	}
	found, err := c.references(tokens, exact)
	if err != nil {
		return err
	}
	for _, r := range found {
		t, err := resolve(r.url, name, c.Site.Domain)
		if err != nil && !exact {
			continue // for example javascript: in a reviewed page
		}
		if err != nil {
			return err
		}
		if t.foreign && r.load {
			return refuse("the page loads %q from a foreign host", r.url)
		}
		if t.path == "" {
			continue
		}
		if all.Files[c.served(t.path)] == "" && (r.load || !all.hasRoute(t.path)) {
			return refuse("%q is neither live nor selected", r.url)
		}
	}
	return nil
}

// checkOwnLinks wants relative links to the own site in a text of a scope, except for the formats that may use the
// full address.
func (c *config) checkOwnLinks(text, format string, s *scope) error {
	if slices.Contains(s.FullOwnLinks, format) {
		return nil
	}
	tokens, err := tokenize(text, true)
	if err != nil {
		return err
	}
	for _, t := range tokens {
		href, _ := t.attr("href")
		if to, err := resolve(href, "/", c.Site.Domain); t.name == "a" && (strings.HasPrefix(strings.ToLower(href), "http") || strings.HasPrefix(href, "//")) && err == nil && !to.foreign {
			return refuse("use a relative address for %q", href)
		}
	}
	return nil
}
