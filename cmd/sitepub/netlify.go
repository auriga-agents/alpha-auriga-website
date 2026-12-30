package main

import (
	"bytes"
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"time"
)

var (
	deployRule = regexp.MustCompile(`^[a-f0-9]{24}$`)
	sha1Rule   = regexp.MustCompile(`^[a-f0-9]{40}$`)
	sha256Rule = regexp.MustCompile(`^[a-f0-9]{64}$`)
	tokenRule  = regexp.MustCompile(`^[!-~]+$`) // what a header can have
)

// Netlify names static files by SHA-1 and function packages by SHA-256.
func fileDigest(data []byte) string { s := sha1.Sum(data); return hex.EncodeToString(s[:]) }
func sha(data []byte) string        { s := sha256.Sum256(data); return hex.EncodeToString(s[:]) }

// digestOf is the SHA-256 of the canonical JSON form: maps are sorted by key.
func digestOf(value any) string {
	data, err := json.Marshal(value)
	if err != nil {
		panic(err) // only plain maps and strings get here
	}
	return sha(data)
}

// netlify is the only part of the program that knows the token.
type netlify struct {
	config config
	token  string
	client *http.Client
	write  bool // false: only GET

	date, asked time.Time // what the last answer says about the time, and when it came

	kept    map[string]kept       // the states of good releases by deploy
	leaving map[string][]function // entries that may be live and are not approved any more
}

// webClient follows no redirects and uses no proxy.
func webClient(limit time.Duration) *http.Client {
	return &http.Client{
		Timeout:       limit,
		Transport:     &http.Transport{Proxy: nil, ForceAttemptHTTP2: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

func connect(c config, write bool) (*netlify, error) {
	// The private file of the host names the address that may receive the token. A change of the public configuration
	// alone cannot send it anywhere else.
	if c.host.Secret.Address != c.Service.API {
		return nil, refuse("the host file does not allow the token for this service address")
	}
	data, err := readPrivate(c.host.Secret.File)
	var value any
	if err == nil {
		err = json.Unmarshal(data, &value)
	}
	for _, name := range c.host.Secret.Field {
		fields, _ := value.(map[string]any)
		value = fields[name]
	}
	token, _ := value.(string)
	// No detail of the file in the error.
	var known refusal
	if errors.As(err, &known) {
		return nil, err
	}
	if err != nil || !tokenRule.MatchString(token) {
		return nil, refuse("cannot read the token")
	}
	return &netlify{config: c, token: token, client: webClient(c.Times.Request.Duration), write: write}, nil
}

// request sends one request, once. Errors name the operation, never the token or the answer.
func (n *netlify) request(method, path string, body []byte, kind string, answer any) error {
	if method != http.MethodGet && !n.write {
		return refuse("this command may not change anything")
	}
	operation := method + " " + strings.SplitN(path, "?", 2)[0]
	req, err := http.NewRequest(method, n.config.Service.API+path, bytes.NewReader(body))
	if err != nil {
		return refuse("invalid request: %s", operation)
	}
	req.Header.Set("Authorization", "Bearer "+n.token)
	req.Header.Set("User-Agent", n.config.Service.Agent)
	if kind != "" {
		req.Header.Set("Content-Type", kind)
	}
	// Go repeats some requests on its own when an old connection breaks. Not for a write.
	req.GetBody = nil
	req.Close = method != http.MethodGet
	res, err := n.client.Do(req)
	if err != nil {
		return refuse("no answer from Netlify: %s", operation)
	}
	defer res.Body.Close()
	n.asked = time.Now()
	n.date, _ = http.ParseTime(res.Header.Get("Date"))
	data, err := io.ReadAll(io.LimitReader(res.Body, int64(n.config.Limits.File)+1))
	if res.StatusCode/100 != 2 {
		return refuse("Netlify answered HTTP %d: %s", res.StatusCode, operation)
	}
	if err != nil || len(data) > n.config.Limits.File {
		return refuse("incomplete answer from Netlify: %s", operation)
	}
	if answer != nil && json.Unmarshal(data, answer) != nil {
		return refuse("unexpected answer from Netlify: %s", operation)
	}
	return nil
}

func (n *netlify) get(path string, answer any) error {
	return n.request(http.MethodGet, path, nil, "", answer)
}

// published checks the site and returns the ID of the live deploy.
func (n *netlify) published() (string, error) {
	var site struct {
		ID, Name   string
		Domain     string `json:"custom_domain"`
		Region     string `json:"functions_region"`
		Functions  bool   `json:"use_functions"`
		Processing struct {
			HTML struct {
				Pretty *bool `json:"pretty_urls"`
			} `json:"html"`
		} `json:"processing_settings"`
		Deploy struct{ ID string } `json:"published_deploy"`
	}
	if err := n.get("/sites/"+n.config.Site.ID, &site); err != nil {
		return "", err
	}
	pretty := site.Processing.HTML.Pretty
	want := n.config.Site
	if site.ID != want.ID || site.Name != want.Name || site.Domain != want.Domain || site.Region != want.Region ||
		!site.Functions || pretty == nil || *pretty || !deployRule.MatchString(site.Deploy.ID) {
		return "", refuse("the site or its settings changed; review required")
	}
	return site.Deploy.ID, nil
}

type deploy struct {
	ID        string                        `json:"id"`
	Site      string                        `json:"site_id"`
	State     string                        `json:"state"`
	Context   string                        `json:"context"`
	Published *string                       `json:"published_at"`
	Created   time.Time                     `json:"created_at"`
	Region    string                        `json:"functions_region"`
	Overrides json.RawMessage               `json:"functions_region_overrides"`
	Schedules []struct{ Name, Cron string } `json:"function_schedules"`
	Edge      bool                          `json:"edge_functions_present"`
	Config    json.RawMessage               `json:"functions_config"`
	Functions []map[string]json.RawMessage  `json:"available_functions"`
	// Only in the answer to a new deploy
	Required          []string `json:"required"`
	RequiredFunctions []string `json:"required_functions"`
}

// recent refuses a deploy from before site.oldestDeploy: it can have the answers of single people. No option lifts this.
func (c *config) recent(d deploy) error {
	if d.Created.Before(c.Site.OldestDeploy) { // also without a time
		return concern{refuse("deploy %s is from before %s and can have the answers of single people; put another deploy live", d.ID, c.Site.OldestDeploy.Format(time.RFC3339))}
	}
	return nil
}

// An inventory is everything that a deploy serves.
type inventory struct {
	Files     map[string]string   `json:"files"`
	Functions map[string]string   `json:"functions"` // digests of the packages
	Entries   map[string]function `json:"entries"`   // the approved entry of each function, with its settings
}

// digest covers files and packages and not the settings of the functions, as every line of the journal has it.
func (i inventory) digest() string { return digestOf([]any{i.Files, i.Functions}) }

// hasRoute says whether a function answers at this address.
func (i inventory) hasRoute(address string) bool {
	for _, f := range i.Entries {
		if slices.Contains(f.Routes, address) {
			return true
		}
	}
	return false
}

func empty(raw json.RawMessage) bool {
	s := string(raw)
	return s == "" || s == "null" || s == "[]" || s == "{}"
}

// inventory reads all files and functions of a finished deploy and refuses settings that this program does not know.
func (n *netlify) inventory(id string) (inventory, error) {
	result := inventory{map[string]string{}, map[string]string{}, map[string]function{}}
	site, known := n.config.Site, n.config.Functions
	var info deploy
	if err := n.get("/deploys/"+id, &info); err != nil {
		return result, err
	}
	if info.ID != id || info.Site != n.config.Site.ID {
		return result, refuse("the answer to deploy %s shows another one", id)
	}
	if info.State != "ready" {
		return result, refuse("deploy %s is not ready: state %q", id, info.State)
	}
	if err := n.config.recent(info); err != nil {
		return result, err
	}
	if info.Region != site.DeployRegion || info.Edge || !empty(info.Overrides) || !empty(info.Config) {
		return result, disapprove("", "unsupported settings in deploy %s", id)
	}
	last, kept := n.kept[id]
	crons := map[string]any{}
	for _, s := range info.Schedules {
		if _, twice := crons[s.Name]; twice {
			return result, disapprove("", "function %q has two schedules", s.Name)
		}
		crons[s.Name] = s.Cron
	}
	for _, fn := range info.Functions {
		name, memory, region := "", known.Memory, site.Region
		for key, value := range map[string]any{"n": &name, "m": &memory, "rg": &region} {
			if !empty(fn[key]) && json.Unmarshal(fn[key], value) != nil {
				return result, refuse("a function of deploy %s: unreadable answer", id)
			}
		}
		if memory != known.Memory || region != site.Region {
			return result, disapprove("", "function %q has its own region or memory; review required", name)
		}
		entries := append(slices.Clone(known.Approved[name]), n.leaving[name]...)
		if _, twice := result.Functions[name]; twice || len(entries) == 0 {
			if f := last.Functions[name]; kept && !twice && n.config.isRemoved(name, f) {
				return result, disapprove(name, "function %q stands in removed, but its keepUntil is not over", name)
			}
			return result, disapprove(name, "unexpected function %q", name)
		}
		entry, err := matching(name, entries, fn, crons[name])
		if err != nil {
			return result, err
		}
		if kept { // rule 8, and the state also knows keepUntil and probe
			sent, there := last.Functions[name]
			if !there || !sent.same(entry) {
				return result, disapprove("", "function %q is not the one that was sent last; review required", name)
			}
			entry = sent
		}
		delete(crons, name)
		result.Functions[name], result.Entries[name] = entry.Package, entry
	}
	if kept && len(result.Functions) != len(last.Functions) { // a new deploy is compared with its plan
		return result, disapprove("", "a function is missing in deploy %s", id)
	}
	if len(crons) > 0 {
		return result, disapprove("", "deploy %s has a schedule without a function", id)
	}
	for page := 1; ; page++ {
		var batch []struct {
			ID, Path, Sha string
			Deploy        string `json:"deploy_id"`
			Site          string `json:"site_id"`
		}
		if err := n.get(fmt.Sprintf("/deploys/%s/files?page=%d&per_page=%d", id, page, n.config.Limits.ListPage), &batch); err != nil {
			return result, err
		}
		if len(batch) == 0 { // a short page is not proof of the end
			break
		}
		for _, f := range batch {
			_, twice := result.Files[f.Path]
			if twice || f.ID != f.Path || !strings.HasPrefix(f.Path, "/") || f.Deploy != id || f.Site != n.config.Site.ID || !sha1Rule.MatchString(f.Sha) {
				return result, refuse("invalid or repeated file in deploy %s", id)
			}
			result.Files[f.Path] = f.Sha
		}
	}
	for _, core := range site.RequiredFiles {
		if result.Files[core] == "" {
			return result, refuse("incomplete inventory of deploy %s: no %s", id, core)
		}
	}
	if kept && !maps.Equal(result.Files, last.Files) {
		return result, disapprove("", "deploy %s has other files than its kept state", id)
	}
	return result, nil
}

// create starts a deploy with a complete list of files. A production deploy goes live after the last upload.
func (n *netlify) create(want inventory, draft bool, previous string) (deploy, error) {
	settings := map[string]any{}
	for name, f := range want.Entries {
		settings[name] = f.sent()
	}
	body, err := json.Marshal(map[string]any{
		"draft": draft, "async": false, "files": want.Files, "functions": want.Functions,
		"functions_config": settings, "function_schedules": schedules(want.Entries),
	})
	if err != nil {
		return deploy{}, err
	}
	var made deploy
	if err := n.request(http.MethodPost, "/sites/"+n.config.Site.ID+"/deploys", body, "application/json", &made); err != nil {
		return deploy{}, err
	}
	kind := "production"
	if draft {
		kind = "deploy-preview" // the answer has no draft field
	}
	if !deployRule.MatchString(made.ID) {
		return deploy{}, refuse("Netlify did not name the new deploy")
	}
	if made.ID == previous || made.Site != n.config.Site.ID || made.Context != kind || made.Published != nil && *made.Published != "" {
		return deploy{}, refuse("Netlify did not confirm the requested kind of deploy")
	}
	return made, nil
}

// upload sends the bytes that Netlify asks for, each one once.
func (n *netlify) upload(made deploy, want inventory, files, packages map[string][]byte) error {
	send := func(required []string, digests map[string]string, data map[string][]byte, address func(string) string) error {
		byDigest := map[string]string{}
		for name := range data {
			byDigest[digests[name]] = name
		}
		slices.Sort(required)
		for _, digest := range slices.Compact(required) {
			if _, ok := byDigest[digest]; !ok {
				return refuse("Netlify asks for bytes that this run does not have")
			}
		}
		for _, digest := range slices.Compact(required) {
			name := byDigest[digest]
			if err := n.request(http.MethodPut, address(name), data[name], "application/octet-stream", nil); err != nil {
				return err
			}
		}
		return nil
	}
	at := "/deploys/" + made.ID
	if err := send(made.Required, want.Files, files, func(p string) string { return at + "/files" + p }); err != nil {
		return err
	}
	return send(made.RequiredFunctions, want.Functions, packages, func(name string) string {
		return at + "/functions/" + url.PathEscape(name) + "?" + want.Entries[name].query()
	})
}

// finished waits until a deploy is ready and compares everything it serves with the plan.
func (n *netlify) finished(id string, want inventory, wait, pause time.Duration) error {
	for end := time.Now().Add(wait); ; time.Sleep(pause) {
		var info deploy
		if err := n.get("/deploys/"+id, &info); err != nil {
			return err
		}
		if info.State == "ready" {
			break
		}
		if info.State == "error" || time.Now().After(end) {
			return refuse("deploy %s is not ready: state %q", id, info.State)
		}
	}
	got, err := n.inventory(id)
	if err != nil {
		return err
	}
	if got.digest() != want.digest() || !maps.EqualFunc(got.Entries, want.Entries, function.same) {
		return refuse("deploy %s differs from the plan", id)
	}
	return nil
}

func (n *netlify) restore(id string) error {
	return n.request(http.MethodPost, "/sites/"+n.config.Site.ID+"/deploys/"+id+"/restore", nil, "", nil)
}
