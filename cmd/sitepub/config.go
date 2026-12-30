package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
	"time"
)

// A refusal stops the run before anything was sent.
type refusal struct{ reason string }

func (r refusal) Error() string { return r.reason }

func refuse(format string, args ...any) error { return refusal{fmt.Sprintf(format, args...)} }

// An unapproved error is the refusal of a deploy that is ready and has other functions, or other settings of them, than
// the approved ones. The reading ends at the first difference. An answer that cannot be read is a plain refusal.
type unapproved struct {
	refusal
	function string // whose package or settings are the reason, or empty
}

func disapprove(function, format string, args ...any) error {
	return unapproved{refusal{fmt.Sprintf(format, args...)}, function}
}

// A contradiction says that the branch has something else than a published report. A scope never changes one, so only a person
// can go on.
type contradiction struct{ refusal }

func contradicts(format string, args ...any) error {
	return contradiction{refusal{fmt.Sprintf(format, args...)}}
}

// An alarm means: this run already sent something, and a person has to look at it.
type alarm struct{ reason string }

func (a alarm) Error() string { return a.reason }

func alarmed(format string, args ...any) error { return alarm{fmt.Sprintf(format, args...)} }

var errBusy = errors.New("another release holds the site lock")

// A duration is written as "90s" or "5m" in the configuration.
type duration struct{ time.Duration }

func (d *duration) UnmarshalJSON(data []byte) (err error) {
	var s string
	if err = json.Unmarshal(data, &s); err == nil {
		d.Duration, err = time.ParseDuration(s)
	}
	return err
}

type pattern struct{ *regexp.Regexp }

func (p *pattern) UnmarshalJSON(data []byte) (err error) {
	var s string
	if err = json.Unmarshal(data, &s); err == nil {
		p.Regexp, err = regexp.Compile(s)
	}
	return err
}

// chatOpen is the state of the chat in which rendered pages have it.
const chatOpen = "open"

// The formats that the program knows. A finished page is published byte for byte.
const (
	formatQMD  = "qmd"
	formatHTML = "html"
	formatFile = "file"
)

// config is the committed file; configuration/publisher.schema.json describes each field. No field has a default.
type config struct {
	Schema     string `json:"$schema"`
	HostSchema string
	Site       struct {
		ID, Name, Domain, Address string
		FormerAddresses           []string
		Region, DeployRegion      string
		IndexFile                 string
		RequiredFiles             []string
		ForbiddenPaths            pattern
		OldestDeploy              time.Time
	}
	Service struct {
		API, Agent, PublicAddress, DraftAddress string
	}
	Functions struct {
		Memory  int
		Package string
		Kinds   map[string]struct { // by runtime
			Form  string
			Files []string
		}
		Names  pattern
		Closed struct { // the address of a function with a schedule
			Address string
			Status  int
		}
		Hiding struct { // the files that a route would hide
			Endings   []string
			Directory string
		}
		Limits struct {
			Rules, Window int
			AggregateBy   []string
		}
		Approved map[string][]function // the first entry of a function is the wanted one, the others may be live
		Removed  map[string][]string   // packages that the next function release takes away
	}
	Repository struct{ Remote, Branch, ShellCommit string }
	State      struct {
		Lock, Journal, Stop, PageTool, OverlayTool       string
		Good, GoodFile, PendingFile, Packages, Temporary string
		WrongStates, WrongStateFile                      string
		GoodStates                                       int
	}
	Languages []language
	// Links between the languages
	LanguageMenu   struct{ HomeMark, Link, Replacement string }
	Sources        []source
	PrivateNames   pattern
	PartialSources pattern
	PageMetadata   map[string]pattern // by the names of the keys on the way
	Shell          struct {
		Files, Install    []string
		Compiler          string
		CompilerArguments []string
		Copies            []struct{ From, To string }
		Output, Settings  string
		Profile           string
		MenuPages         string
		BuildOnly         string
		Reference         string
		AddressFiles      []string
		SelectedFiles     pattern
		LinkKinds         []string // values of rel in <link>
	}
	Chat struct {
		State string
		File  string
	}
	Scripts map[string]scriptLoad
	Shared  struct {
		Prefix     string
		NameLength int
		Companions []struct {
			Files pattern
			Add   string
		}
	}
	Scopes map[string]*scope
	Rules  map[string]*rules
	Styles map[string]*style
	Times  struct {
		Request, Git, Render, ChildExit duration
		DeployWait, DeployPause         duration
		ReadBackWait, ReadBackPause     duration
		UnclearWait                     duration
		ClockDifference                 duration
	}
	Limits struct{ File, Journal, JournalShare, ListPage, Path, Message int }

	host hostConfig
	dir  string // of the committed file
}

type language struct{ Code, Directory, Prefix string }

type source struct {
	Directory, Prefix string
	Formats           []string
}

type scriptLoad struct {
	Replace []struct{ From, To string }
	Files   []string
	Site    []string
}

type scope struct {
	Branch         string // has the commits of the scope
	Source, Prefix string
	Formats        []string
	Landing        string
	Pages          pattern
	Dates          string
	Attachments    pattern
	New, Change    []pattern
	Omit           []pattern
	WithoutMarkers []string
	FullOwnLinks   []string
	Rules, Style   string
	name           string
	rules          *rules
	look           *style
	landingPage    string // address
	language       language
}

type allowed struct {
	Elements   []string
	Classes    []string
	Attributes map[string]pattern
}

type style struct {
	Options           []string // lines of YAML
	Files             []string
	FigureClass       string
	Introduction      string
	Article, Contents struct{ Start, End string }
}

// hostConfig is the private file of the computer. It cannot override anything of the committed one.
type hostConfig struct {
	Schema                      string `json:"$schema"`
	Repository, State, Packages string
	Secret                      struct {
		File, Address string
		Field         []string
	}
	Programs struct{ Quarto, Npm string }
	Sandbox  struct {
		Program string
		Read    []string
		Sysctl  []string // names of system values
	}
	NpmCache string
}

// realPath follows every link of a path. A part that does not exist yet stays as it is; a link
// to something that does not exist is an error.
func realPath(p string) (string, error) {
	full, err := filepath.Abs(p)
	if err != nil {
		return "", err
	}
	real, err := filepath.EvalSymlinks(full)
	if _, missing := os.Lstat(full); errors.Is(err, os.ErrNotExist) && errors.Is(missing, os.ErrNotExist) && filepath.Dir(full) != full {
		parent, err := realPath(filepath.Dir(full))
		return filepath.Join(parent, filepath.Base(full)), err
	}
	return real, err
}

// within says whether p is dir or below it.
func within(dir, p string) bool {
	rel, err := filepath.Rel(dir, p)
	return err != nil || filepath.IsLocal(rel)
}

// readPrivate reads a file that only its owner may read. It follows no link.
func readPrivate(name string) ([]byte, error) {
	file, err := os.OpenFile(name, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0) // a pipe must not block
	if err != nil {
		return nil, refuse("cannot open the private file %s", filepath.Base(name))
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0o077 != 0 {
		return nil, refuse("%s must be a regular file that only its owner can read", filepath.Base(name))
	}
	return io.ReadAll(file)
}

func peek(data []byte, file string, into any) error {
	if err := json.Unmarshal(data, into); err != nil {
		return refuse("invalid configuration %s: %v", file, err)
	}
	return nil
}

func loadConfig(file, hostFile string) (config, error) {
	var c config
	var head struct {
		Schema string `json:"$schema"`
	}
	dir := filepath.Dir(file)
	data, err := os.ReadFile(file)
	if err != nil {
		return c, refuse("cannot read the configuration: %v", err)
	}
	if err := peek(data, file, &head); err != nil {
		return c, err
	}
	if !filepath.IsLocal(head.Schema) {
		return c, refuse("the schema must be next to the configuration")
	}
	if err := loadChecked(data, file, filepath.Join(dir, head.Schema), &c); err != nil {
		return c, err
	}
	if !filepath.IsLocal(c.HostSchema) {
		return c, refuse("the schema must be next to the configuration")
	}
	if data, err = readPrivate(hostFile); err != nil {
		return c, err
	}
	if err := loadChecked(data, hostFile, filepath.Join(dir, c.HostSchema), &c.host); err != nil {
		return c, err
	}
	if err := c.host.check(hostFile); err != nil {
		return c, err
	}
	if c.Limits.Journal <= c.Limits.File || c.Limits.JournalShare >= percent {
		return c, refuse("limits.journal must be larger than limits.file, and limits.journalShare less than %d", percent)
	}
	if err := c.checkFunctions(); err != nil {
		return c, err
	}
	// Tidying up takes files away, so it may never meet the approved packages of a person.
	own, err := realPath(filepath.Join(c.host.State, c.State.Packages))
	if err != nil {
		return c, err
	}
	approved, err := realPath(c.host.Packages)
	if err != nil {
		return c, err
	}
	if within(own, approved) || within(approved, own) {
		return c, refuse("the approved packages need a directory of their own, not the one of the program in the state directory")
	}
	c.dir = dir
	for name, s := range c.Scopes {
		s.name, s.rules, s.look = name, c.Rules[s.Rules], c.Styles[s.Style]
		if s.rules == nil || s.look == nil {
			return c, refuse("scope %s names unknown rules or an unknown style", name)
		}
		var ok bool
		if s.language, ok = c.languageOf(s.Source); !ok {
			return c, refuse("scope %s is not in the directory of a language", name)
		}
		s.landingPage = s.Prefix + s.Landing + "." + formatHTML
		// The order of a map is random: a file in two scopes could get the branch of one and the rules of the other.
		for other, x := range c.Scopes {
			if other != name && (strings.HasPrefix(s.Source, x.Source) || strings.HasPrefix(s.Prefix, x.Prefix)) {
				return c, refuse("scopes %s and %s overlap: one lies in the source or the address of the other", min(name, other), max(name, other))
			}
		}
	}
	for name, r := range c.Rules {
		if err := r.compile(); err != nil {
			return c, refuse("rules %s: %v", name, err)
		}
	}
	return c, nil
}

// check keeps private files out of the public repository, and out of the reach of the sandbox.
func (h *hostConfig) check(hostFile string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	private := []string{h.State, h.Packages, h.Secret.File, hostFile}
	for _, list := range [][]string{private, {h.Repository, home}} {
		for i := range list {
			if list[i], err = realPath(list[i]); err != nil {
				return err
			}
		}
		if len(list) == len(private) {
			continue
		}
		for _, p := range private {
			if within(list[0], p) {
				return refuse("state, packages, secret and host file must be outside the repository")
			}
		}
		for _, dir := range append(slices.Clone(h.Sandbox.Read), h.NpmCache) {
			dir, err := realPath(dir)
			if err != nil {
				return err
			}
			if slices.ContainsFunc(append(list, private...), func(p string) bool { return within(dir, p) }) {
				return refuse("the sandbox may not read %s: private files are below it", dir)
			}
			for _, p := range []string{private[0], private[1], list[0]} { // state, packages, repository
				if within(p, dir) {
					return refuse("the sandbox may not read %s: it is a part of %s", dir, p)
				}
			}
		}
	}
	return nil
}

func (c *config) languageOf(source string) (language, bool) {
	for _, l := range c.Languages {
		if strings.HasPrefix(source, l.Directory+"/") {
			return l, true
		}
	}
	return language{}, false
}

// languageAt returns the language of a path on the site: the one with the longest prefix.
func (c *config) languageAt(p string) (found language) {
	for _, l := range c.Languages {
		if strings.HasPrefix(p, l.Prefix) && len(l.Prefix) > len(found.Prefix) {
			found = l
		}
	}
	return found
}

// scopeOf returns the scope of a path on the site, or nil.
func (c *config) scopeOf(p string) *scope {
	for _, s := range c.Scopes {
		if strings.HasPrefix(p, s.Prefix) {
			return s
		}
	}
	return nil
}

// outputOf returns the address of a rendered page.
func (c *config) outputOf(source string) string {
	l, _ := c.languageOf(source)
	return l.Prefix + strings.TrimSuffix(strings.TrimPrefix(source, l.Directory+"/"), "."+formatQMD) + "." + formatHTML
}

// scopeOfSource returns the scope that a source belongs to, or nil.
func (c *config) scopeOfSource(name string) *scope {
	for _, s := range c.Scopes {
		if strings.HasPrefix(name, s.Source) {
			return s
		}
	}
	return nil
}

// branches returns the branches that must have the commit of a selection. A scope can have its own branch. Its commits
// bring no other page, and a commit of another branch brings no page of the scope.
func (c *config) branches(s selection) (list []string) {
	scopes := []*scope{c.Scopes[s.scope]}
	if len(s.pages) > 0 {
		scopes = nil
		for _, name := range s.pages {
			scopes = append(scopes, c.scopeOfSource(name))
		}
	}
	for _, s := range scopes {
		branch := c.Repository.Branch
		if s != nil {
			branch = s.Branch
		}
		if !slices.Contains(list, branch) {
			list = append(list, branch)
		}
	}
	return list
}

// isShared says whether a path is in a directory of shared files.
func (c *config) isShared(p string) bool { return strings.HasPrefix(p, c.Shared.Prefix) }

// served returns the file that answers a path. A directory answers with its index page.
func (c *config) served(p string) string {
	if strings.HasSuffix(p, "/") {
		return p + c.Site.IndexFile
	}
	return p
}
