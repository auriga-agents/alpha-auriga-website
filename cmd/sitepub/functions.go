package main

import (
	"archive/zip"
	"bytes"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"maps"
	"net/url"
	"os"
	"slices"
	"strings"
	"syscall"
)

// The forms of a function package that the program can read.
const (
	formPacked = "packed" // written by tools/pack_functions.py, in one form only
	formBinary = "binary" // one program, as tools/deploy.py packs the functions in Go
)

// A function is one approved package with all settings that Netlify gets for it. The digest of the package covers only
// its code, so package and settings are always compared together. An empty value is not sent.
type function struct {
	Package          string   `json:"package"` // SHA-256 of the zip
	Runtime          string   `json:"runtime"`
	InvocationMode   string   `json:"invocationMode"`
	BootstrapVersion string   `json:"bootstrapVersion"`
	APIVersion       int      `json:"apiVersion"`
	Priority         int      `json:"priority"`
	Routes           []string `json:"routes"`
	Limit            []struct {
		WindowLimit int      `json:"windowLimit"`
		WindowSize  int      `json:"windowSize"`
		AggregateBy []string `json:"aggregateBy"`
	} `json:"limit"`
	Schedule  string   `json:"schedule"`
	KeepUntil deadline `json:"keepUntil"` // until then the function and its schedule must stay
	Probe     []probe  `json:"probe"`
}

// same says whether two entries have the same package and the same settings. keepUntil and probe are none: Netlify does not
// get them.
func (f function) same(other function) bool { return digestOf(f.shown()) == digestOf(other.shown()) }

func (f function) buildData() any {
	if f.BootstrapVersion == "" {
		return nil
	}
	return map[string]any{"bootstrapVersion": f.BootstrapVersion, "runtimeAPIVersion": f.APIVersion}
}

func (f function) trafficRules() any {
	for _, limit := range f.Limit {
		keys := []any{}
		for _, kind := range limit.AggregateBy {
			keys = append(keys, map[string]any{"type": kind})
		}
		return map[string]any{"action": map[string]any{"type": "rate_limit", "config": map[string]any{
			"rate_limit_config": map[string]any{"algorithm": "sliding_window", "window_size": limit.WindowSize, "window_limit": limit.WindowLimit},
			"aggregate":         map[string]any{"keys": keys},
		}}}
	}
	return nil
}

// sent returns the settings for functions_config of a new deploy. The schedule goes into a list of its own, runtime and
// invocation mode into the address of the upload. No methods are sent: Netlify would answer the others with its 404 page.
func (f function) sent() map[string]any {
	routes := []any{}
	for _, route := range f.Routes {
		routes = append(routes, map[string]any{"pattern": route, "literal": route, "prefer_static": false})
	}
	all := map[string]any{"build_data": f.buildData(), "traffic_rules": f.trafficRules()}
	if len(routes) > 0 {
		all["routes"] = routes
	}
	if f.Priority != 0 {
		all["priority"] = f.Priority
	}
	maps.DeleteFunc(all, func(_ string, value any) bool { return value == nil })
	return all
}

func (f function) query() string {
	all := url.Values{"runtime": {f.Runtime}}
	if f.InvocationMode != "" {
		all.Set("invocation_mode", f.InvocationMode)
	}
	return all.Encode()
}

// shown returns what a finished deploy lists for this function, by the names in the answer of Netlify, and its schedule.
// What was not sent must be missing or null there.
func (f function) shown() map[string]any {
	all := map[string]any{"d": f.Package, "r": f.Runtime, "im": nil, "p": nil, "bd": f.buildData(), "ro": nil, "tr": f.trafficRules(), "dn": nil, "g": nil, "schedule": nil}
	if f.InvocationMode != "" {
		all["im"] = f.InvocationMode
	}
	if f.Priority != 0 {
		all["p"] = f.Priority
	}
	if f.Schedule != "" {
		all["schedule"] = f.Schedule
	}
	routes := []any{}
	for _, route := range f.Routes {
		routes = append(routes, map[string]any{"p": route, "l": route, "ps": false, "e": nil, "m": nil})
	}
	if len(routes) > 0 {
		all["ro"] = routes
	}
	return all
}

// matching finds the entry that a listed function has, with the package and every setting.
func matching(name string, entries []function, listed map[string]json.RawMessage, schedule any) (function, error) {
	reason := "its package is not approved"
	for _, f := range entries {
		var differ []string
		for key, want := range f.shown() {
			var got any
			if key == "schedule" {
				got = schedule
			} else if raw := listed[key]; raw != nil && json.Unmarshal(raw, &got) != nil {
				return f, refuse("function %q: unreadable answer", name)
			}
			if digestOf(got) != digestOf(want) {
				differ = append(differ, key)
			}
		}
		if len(differ) == 0 {
			return f, nil
		}
		if slices.Sort(differ); !slices.Contains(differ, "d") {
			reason = "its settings are not the approved ones: " + strings.Join(differ, ", ")
		}
	}
	return function{}, disapprove(name, "function %q: %s; review required", name, reason)
}

// schedules returns the list for a new deploy.
func schedules(entries map[string]function) []any {
	list := []any{}
	for _, name := range slices.Sorted(maps.Keys(entries)) {
		if cron := entries[name].Schedule; cron != "" {
			list = append(list, map[string]string{"name": name, "cron": cron})
		}
	}
	return list
}

// checkFunctions applies the rules that need only the configuration.
func (c *config) checkFunctions() error {
	for runtime, kind := range c.Functions.Kinds {
		if kind.Form != formPacked && (kind.Form != formBinary || len(kind.Files) != 1) {
			return refuse("runtime %s has an unknown form of packages", runtime)
		}
	}
	for name, entries := range c.Functions.Approved {
		for i, f := range entries {
			if _, known := c.Functions.Kinds[f.Runtime]; !known {
				return refuse("function %s has an unknown runtime", name)
			}
			if slices.ContainsFunc(entries[:i], f.same) {
				return refuse("function %s has the same entry twice", name)
			}
			if err := c.checkSchedule(name, f); err != nil {
				return err
			}
			if err := c.checkLimit(name, f); err != nil {
				return err
			}
		}
	}
	return c.checkNames()
}

// packages reads the packages of these functions. A person hears of each one in the approved directory that cannot be used.
func (a *app) packages(entries map[string]function) (map[string][]byte, error) {
	found, broken, err := a.config.packages(entries)
	for _, text := range broken {
		if !a.told[text] {
			fmt.Fprintln(a.out, text)
		}
		if a.told == nil {
			a.told = map[string]bool{}
		}
		a.told[text] = true
	}
	return found, err
}

// approvedPackage reads a package from the directory of a person. Nobody else can change this directory, and no link counts.
func (c *config) approvedPackage(digest string) ([]byte, error) {
	info, err := os.Lstat(c.host.Packages)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() || info.Mode().Perm()&0o022 != 0 {
		return nil, refuse("its directory must be one that only its owner can change")
	}
	dir, err := os.OpenRoot(c.host.Packages)
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	if opened, err := dir.Stat("."); err != nil || !os.SameFile(info, opened) {
		return nil, refuse("its directory has changed")
	}
	name := c.packageFile(digest)
	if info, err = dir.Lstat(name); err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, refuse("it is no regular file")
	}
	file, err := dir.OpenFile(name, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if opened, err := file.Stat(); err != nil || !os.SameFile(info, opened) {
		return nil, refuse("it has changed")
	}
	data, err := c.limited(file, name)
	if err == nil && sha(data) != digest {
		err = refuse("it is not the published one")
	}
	return data, err
}

// packages reads the packages of these functions, by their digest, and only in the form of their runtime: from the approved
// directory, and what is not there any more or broken from the one of the program. broken has a line for each broken one.
func (c *config) packages(entries map[string]function) (found map[string][]byte, broken []string, err error) {
	found = map[string][]byte{}
	for _, name := range slices.Sorted(maps.Keys(entries)) {
		f := entries[name]
		data, err := c.approvedPackage(f.Package)
		if err != nil {
			reason := err
			if data, err = c.readOwn(c.State.Packages, c.packageFile(f.Package)); err != nil || sha(data) != f.Package {
				if errors.Is(reason, os.ErrNotExist) {
					return nil, broken, refuse("no approved package for function %s", name)
				}
				return nil, broken, refuse("no approved package for function %s: %v", name, reason)
			}
			if !errors.Is(reason, os.ErrNotExist) {
				broken = append(broken, fmt.Sprintf("The approved package of function %s cannot be used: %v. The copy of this program counts", name, reason))
			}
		}
		kind, known := c.Functions.Kinds[f.Runtime]
		if !known { // possible for a kept state
			return nil, broken, refuse("function %s has an unknown runtime", name)
		}
		if kind.Form == formPacked {
			names := []string{}
			for _, file := range kind.Files {
				names = append(names, strings.ReplaceAll(file, "{name}", name))
			}
			err = readPacked(data, names)
		} else {
			err = readBinary(data, kind.Files[0], c.Limits.File)
		}
		if err != nil {
			return nil, broken, refuse("the package of function %s: %v", name, err)
		}
		found[name] = data
	}
	return found, broken, nil
}

// archive writes a zip in the only form of tools/pack_functions.py: sorted names, no compression, 1980-01-01, mode 0644.
func archive(files map[string][]byte) []byte {
	var out, central []byte
	u16, u32 := binary.LittleEndian.AppendUint16, binary.LittleEndian.AppendUint32
	for _, name := range slices.Sorted(maps.Keys(files)) {
		data, at := files[name], len(out)
		var both []byte                     // the part that stands in both headers
		both = u16(both, 20)                // version 2.0
		both = u16(u16(u16(both, 0), 0), 0) // flags, method, time
		both = u16(both, 0x21)              // the first of January 1980
		both = u32(both, crc32.ChecksumIEEE(data))
		both = u32(u32(both, uint32(len(data))), uint32(len(data)))
		both = u16(u16(both, uint16(len(name))), 0)
		out = append(append(append(append(out, "PK\x03\x04"...), both...), name...), data...)
		central = append(u16(append(central, "PK\x01\x02"...), 0x0314), both...) // written on Unix
		central = u16(u16(u16(central, 0), 0), 0)
		central = u32(u32(central, 0o100644<<16), uint32(at))
		central = append(central, name...)
	}
	size, at := len(central), len(out)
	out = append(append(out, central...), "PK\x05\x06\x00\x00\x00\x00"...)
	out = u16(u16(out, uint16(len(files))), uint16(len(files)))
	return u16(u32(u32(out, uint32(size)), uint32(at)), 0)
}

// readPacked accepts a zip only if its files, written again, give the same bytes. So there is no second way to read it:
// no second entry of one name, no link, no other header and nothing at the end. Nothing is ever unpacked.
func readPacked(data []byte, names []string) error {
	files := map[string][]byte{}
	for rest := data; bytes.HasPrefix(rest, []byte("PK\x03\x04")); {
		if len(rest) < 30 {
			return refuse("a damaged zip")
		}
		size, name := int(binary.LittleEndian.Uint32(rest[18:])), int(binary.LittleEndian.Uint16(rest[26:]))
		if len(rest)-30 < name || len(rest)-30-name < size {
			return refuse("a damaged zip")
		}
		files[string(rest[30:30+name])] = rest[30+name : 30+name+size]
		rest = rest[30+name+size:]
	}
	if want := slices.Sorted(slices.Values(names)); !slices.Equal(slices.Sorted(maps.Keys(files)), want) {
		return refuse("other files than expected")
	}
	if !bytes.Equal(archive(files), data) {
		return refuse("another form than the one of the packer")
	}
	return nil
}

// readBinary accepts a zip with one program, no other entry, and nothing before or behind it. It does not see bytes between
// the program and the central directory; they are part of the approved digest. It goes with the last function in Go.
func readBinary(data []byte, name string, limit int) error {
	end := len(data) - 22
	if end < 0 || !bytes.HasPrefix(data, []byte("PK\x03\x04")) || !bytes.HasPrefix(data[end:], []byte("PK\x05\x06")) {
		return refuse("something before or behind the zip")
	}
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(z.File) != 1 || z.File[0].Name != name {
		return refuse("other files than expected")
	}
	if z.File[0].Mode() != 0o755 {
		return refuse("the program is no executable file")
	}
	file, err := z.File[0].Open()
	if err != nil {
		return refuse("a damaged zip")
	}
	defer file.Close()
	if n, err := io.Copy(io.Discard, io.LimitReader(file, int64(limit)+1)); err != nil || n > int64(limit) {
		return refuse("a damaged or too large program")
	}
	return nil
}
