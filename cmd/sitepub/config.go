package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// A refusal stops the run before anything was sent.
type refusal struct{ reason string }

func (r refusal) Error() string { return r.reason }

func refuse(format string, args ...any) error { return refusal{fmt.Sprintf(format, args...)} }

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
	}
	Service struct {
		API, Agent, PublicAddress, DraftAddress string
	}
	Functions struct {
		Names   []string
		Runtime string
		Memory  int
		Fields  []string
		Package string
	}
	Repository struct{ Remote, Branch, ShellCommit string }
	State      struct{ Lock, Journal, Stop, PageTool, OverlayTool string }
	Languages  []language
	// Links between the languages
	LanguageMenu   struct{ HomeMark, Link, Replacement string }
	Sources        []source
	PrivateNames   pattern
	PartialSources pattern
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
	}
	Limits struct{ File, ListPage, Path, Message int }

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
		File  string
		Field []string
	}
	Programs struct{ Quarto, Npm string }
	NpmCache string
}

func peek(file string, into any) error {
	data, err := os.ReadFile(file)
	if err != nil {
		return refuse("cannot read the configuration: %v", err)
	}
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
	if err := peek(file, &head); err != nil {
		return c, err
	}
	if err := loadChecked(file, filepath.Join(dir, head.Schema), &c); err != nil {
		return c, err
	}
	if err := loadChecked(hostFile, filepath.Join(dir, c.HostSchema), &c.host); err != nil {
		return c, err
	}
	// Packages, journal and token must never end up in the public repository.
	h := c.host
	for _, private := range []string{h.State, h.Packages, h.Secret.File} {
		if rel, err := filepath.Rel(h.Repository, private); err != nil || filepath.IsLocal(rel) {
			return c, refuse("state, packages and secret must be outside the repository")
		}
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
	}
	for name, r := range c.Rules {
		if err := r.compile(); err != nil {
			return c, refuse("rules %s: %v", name, err)
		}
	}
	return c, nil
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

// isShared says whether a path is in a directory of shared files.
func (c *config) isShared(p string) bool { return strings.HasPrefix(p, c.Shared.Prefix) }

// served returns the file that answers a path. A directory answers with its index page.
func (c *config) served(p string) string {
	if strings.HasSuffix(p, "/") {
		return p + c.Site.IndexFile
	}
	return p
}
