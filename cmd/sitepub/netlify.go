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
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

var (
	deployRule = regexp.MustCompile(`^[a-f0-9]{24}$`)
	sha1Rule   = regexp.MustCompile(`^[a-f0-9]{40}$`)
	sha256Rule = regexp.MustCompile(`^[a-f0-9]{64}$`)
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
	if err != nil || strings.TrimSpace(token) == "" {
		return nil, refuse("cannot read the token")
	}
	return &netlify{c, token, webClient(c.Times.Request.Duration), write}, nil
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
	ID        string                       `json:"id"`
	Site      string                       `json:"site_id"`
	State     string                       `json:"state"`
	Context   string                       `json:"context"`
	Published *string                      `json:"published_at"`
	Region    string                       `json:"functions_region"`
	Overrides json.RawMessage              `json:"functions_region_overrides"`
	Schedules json.RawMessage              `json:"function_schedules"`
	Edge      bool                         `json:"edge_functions_present"`
	Config    json.RawMessage              `json:"functions_config"`
	Functions []map[string]json.RawMessage `json:"available_functions"`
	// Only in the answer to a new deploy
	Required          []string `json:"required"`
	RequiredFunctions []string `json:"required_functions"`
}

// An inventory is everything that a deploy serves.
type inventory struct {
	Files     map[string]string         `json:"files"`
	Functions map[string]string         `json:"functions"`
	Config    map[string]map[string]any `json:"functions_config"`
}

func (i inventory) digest() string { return digestOf([]any{i.Files, i.Functions}) }

func empty(raw json.RawMessage) bool {
	s := string(raw)
	return s == "" || s == "null" || s == "[]" || s == "{}"
}

// inventory reads all files and functions of a finished deploy and refuses settings that this program does not know.
func (n *netlify) inventory(id string) (inventory, error) {
	result := inventory{map[string]string{}, map[string]string{}, map[string]map[string]any{}}
	site, known := n.config.Site, n.config.Functions
	var info deploy
	if err := n.get("/deploys/"+id, &info); err != nil {
		return result, err
	}
	if info.ID != id || info.Site != n.config.Site.ID || info.State != "ready" || info.Region != site.DeployRegion || info.Edge ||
		!empty(info.Overrides) || !empty(info.Schedules) || !empty(info.Config) {
		return result, refuse("unsupported settings in deploy %s", id)
	}
	for _, fn := range info.Functions {
		field := func(key string) (value string) { json.Unmarshal(fn[key], &value); return }
		name := field("n")
		for key := range fn {
			if !slices.Contains(known.Fields, key) {
				return result, refuse("unknown setting %q of function %q; review required", key, name)
			}
		}
		memory := known.Memory
		if !empty(fn["m"]) && json.Unmarshal(fn["m"], &memory) != nil || memory != known.Memory ||
			!empty(fn["rg"]) && field("rg") != site.Region {
			return result, refuse("function %q has its own region or memory; review required", name)
		}
		if _, twice := result.Functions[name]; twice || !slices.Contains(known.Names, name) ||
			field("r") != known.Runtime || !sha256Rule.MatchString(field("d")) {
			return result, refuse("unexpected function %q", name)
		}
		result.Functions[name] = field("d")
		result.Config[name] = map[string]any{}
		for key, short := range map[string]string{"display_name": "dn", "generator": "g", "build_data": "bd"} {
			var value any
			if json.Unmarshal(fn[short], &value) == nil && value != nil {
				result.Config[name][key] = value
			}
		}
	}
	if len(result.Functions) != len(known.Names) {
		return result, refuse("a function is missing in deploy %s", id)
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
	return result, nil
}

// create starts a deploy with a complete list of files. A production deploy goes live after the last upload.
func (n *netlify) create(want inventory, draft bool, previous string) (deploy, error) {
	body, err := json.Marshal(map[string]any{
		"draft": draft, "async": false, "files": want.Files, "functions": want.Functions,
		"functions_config": want.Config, "function_schedules": []any{},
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
		return at + "/functions/" + name + "?runtime=" + url.QueryEscape(n.config.Functions.Runtime)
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
	if got.digest() != want.digest() {
		return refuse("deploy %s differs from the plan", id)
	}
	return nil
}

func (n *netlify) restore(id string) error {
	return n.request(http.MethodPost, "/sites/"+n.config.Site.ID+"/deploys/"+id+"/restore", nil, "", nil)
}

// approvedPackages reads the function packages. Each one must be exactly the published one.
func (c *config) approvedPackages(published map[string]string) (map[string][]byte, error) {
	packages := map[string][]byte{}
	for name, digest := range published {
		file := filepath.Join(c.host.Packages, strings.ReplaceAll(c.Functions.Package, "{name}", name))
		info, err := os.Lstat(file)
		if err != nil || !info.Mode().IsRegular() {
			return nil, refuse("no approved package for function %s", name)
		}
		data, err := os.ReadFile(file)
		if err != nil || sha(data) != digest {
			return nil, refuse("the package of function %s is not the published one", name)
		}
		packages[name] = data
	}
	return packages, nil
}
