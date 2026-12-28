package main

import (
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"slices"
	"strings"
	"time"
)

// A deadline is a time in UTC, or empty.
type deadline struct{ time.Time }

func (d deadline) String() string { return d.UTC().Format(time.RFC3339) }

func (d deadline) MarshalJSON() ([]byte, error) {
	if d.IsZero() {
		return []byte(`""`), nil
	}
	return json.Marshal(d.String())
}

func (d *deadline) UnmarshalJSON(data []byte) (err error) {
	var s string
	if err = json.Unmarshal(data, &s); err != nil || s == "" {
		d.Time = time.Time{}
		return err
	}
	d.Time, err = time.Parse(time.RFC3339, s)
	return err
}

// A probe is one GET request to a function, with the answer that it must get.
type probe struct {
	Address string
	Status  int
	Headers map[string]string
	Body    string
}

// A kept state is what this computer still knows of a good release. Netlify does not know keepUntil and probe.
type kept struct {
	Deploy    string
	Functions map[string]function // complete entries
}

// keptStates returns the kept states of this site, or nil if the program keeps none. That is so before part D: what needs
// a state is refused, and page releases go on without one.
var keptStates = func(*app, []record) ([]kept, error) { return nil, nil }

var errNoStates = refuse("this program keeps no states of good releases yet, so it can neither release functions nor decide about a way back")

// know reads the kept states. With them, a function may be live that is not approved any more: one with its package in
// `removed` whose time is over, and the one that --back-despite names.
func (a *app) know() error {
	journal, err := a.journal()
	if err != nil {
		return err
	}
	if a.states, err = keptStates(a, journal); err != nil {
		return err
	}
	if a.states == nil {
		if a.despite != "" {
			return errNoStates
		}
		return nil
	}
	n, now := a.netlify, time.Now()
	n.kept, n.leaving = map[string]kept{}, map[string][]function{}
	for _, s := range a.states {
		n.kept[s.Deploy] = s
		for name, f := range s.Functions {
			if name == a.despite || a.config.isRemoved(name, f) && !guarded(a.states, name, now) {
				n.leaving[name] = append(n.leaving[name], f)
			}
		}
	}
	return nil
}

func (c *config) isRemoved(name string, f function) bool {
	return slices.Contains(c.Functions.Removed[name], f.Package)
}

// allows says whether a function may be sent or be live: approved with its settings, or in `removed` with its time over.
func (c *config) allows(states []kept, name string, f function, now time.Time) bool {
	return slices.ContainsFunc(c.Functions.Approved[name], f.same) || c.isRemoved(name, f) && !guarded(states, name, now)
}

// guarded says whether keepUntil of a function is still to come in any kept state.
func guarded(states []kept, name string, now time.Time) bool {
	return slices.ContainsFunc(states, func(s kept) bool { return s.Functions[name].KeepUntil.After(now) })
}

// checkNames is rule 9, with the names in `removed`, too.
func (c *config) checkNames() error {
	known, packages := map[string]string{}, map[string]string{}
	all := maps.Clone(c.Functions.Removed)
	for name := range c.Functions.Approved {
		all[name] = nil
	}
	for _, name := range slices.Sorted(maps.Keys(all)) {
		if !c.Functions.Names.MatchString(name) {
			return refuse("unexpected name of a function: %q", name)
		}
		plain := strings.ReplaceAll(name, "_", "") // the rule allows no capitals and no other sign
		if twin := known[plain]; twin != "" {
			return refuse("functions %s and %s have almost the same name", twin, name)
		}
		known[plain] = name
		for _, f := range c.Functions.Approved[name] {
			if owner := packages[f.Package]; owner != "" && owner != name {
				return refuse("functions %s and %s have the same package", owner, name)
			}
			if packages[f.Package] = name; c.isRemoved(name, f) {
				return refuse("a package of function %s is approved and removed", name)
			}
		}
	}
	return nil
}

// checkSchedule is rule 6: the address of a function with a schedule is closed, and every release looks at that.
func (c *config) checkSchedule(name string, f function) error {
	if f.Schedule == "" {
		if len(f.Limit) > 0 && len(f.Routes) == 0 {
			return refuse("function %s has a limit without a route", name)
		}
		return nil
	}
	if len(f.Routes) > 0 || len(f.Limit) > 0 {
		return refuse("function %s has a schedule together with a route or a limit", name)
	}
	closed := c.Functions.Closed
	if address := strings.ReplaceAll(closed.Address, "{name}", name); len(f.Probe) != 1 || f.Probe[0].Address != address || f.Probe[0].Status != closed.Status {
		return refuse("function %s has a schedule and needs exactly one probe: %d at %s", name, closed.Status, address)
	}
	return nil
}

// checkLimits is rule 7. Netlify drops a limit beyond these values without an error.
func (c *config) checkLimits(entries map[string]function) error {
	routes := 0
	for _, name := range slices.Sorted(maps.Keys(entries)) {
		if err := c.checkLimit(name, entries[name]); err != nil {
			return err
		}
		if len(entries[name].Limit) > 0 {
			routes += len(entries[name].Routes)
		}
	}
	if possible := c.Functions.Limits.Rules; routes > possible {
		return refuse("%d routes have a limit, and %d are possible", routes, possible)
	}
	return nil
}

func (c *config) checkLimit(name string, f function) error {
	if len(f.Limit) > 1 {
		return refuse("function %s has more than one limit", name)
	}
	possible := c.Functions.Limits
	for _, limit := range f.Limit {
		keys := slices.Compact(slices.Sorted(slices.Values(limit.AggregateBy)))
		if limit.WindowSize < 1 || limit.WindowSize > possible.Window || limit.WindowLimit < 1 || len(keys) == 0 || len(keys) != len(limit.AggregateBy) ||
			slices.ContainsFunc(keys, func(key string) bool { return !slices.Contains(possible.AggregateBy, key) }) {
			return refuse("function %s has a limit that would be dropped", name)
		}
	}
	return nil
}

// checkRoutes is rule 5: a route belongs to one function and hides no file. Netlify does not care about capitals there.
func (c *config) checkRoutes(all inventory) error {
	files, owners := map[string]string{}, map[string]string{}
	for file := range all.Files {
		files[strings.ToLower(file)] = file
	}
	for _, name := range slices.Sorted(maps.Keys(all.Entries)) {
		for _, route := range all.Entries[name].Routes {
			if owner, twice := owners[route]; twice {
				return refuse("functions %s and %s have the same route %s", owner, name, route)
			}
			owners[route] = name
			for _, address := range []string{route, strings.TrimSuffix(route, c.Functions.Hiding.Directory)} {
				for _, ending := range c.Functions.Hiding.Endings {
					if file := files[address+ending]; file != "" {
						return refuse("the route %s of function %s hides the file %s", route, name, file)
					}
				}
			}
		}
	}
	return nil
}

// checkGuarded is rule 4: until keepUntil of any kept state, the function stays, with its schedule and at least this time.
// The configuration never decides whether the rule holds.
func checkGuarded(states []kept, next map[string]function, now time.Time) error {
	for _, s := range states {
		for _, name := range slices.Sorted(maps.Keys(s.Functions)) {
			old := s.Functions[name]
			if !old.KeepUntil.After(now) {
				continue
			}
			f, there := next[name]
			switch {
			case !there:
				return refuse("function %s may not disappear before %s", name, old.KeepUntil)
			case f.Schedule != old.Schedule:
				return refuse("the schedule of function %s may not change before %s", name, old.KeepUntil)
			case f.KeepUntil.Before(old.KeepUntil.Time):
				return refuse("keepUntil of function %s may not end before %s", name, old.KeepUntil)
			}
		}
	}
	return nil
}

// checkClock belongs to rule 4: with a clock that went back, a time that is over would be still to come, or the reverse.
func checkClock(journal []record, now time.Time) error {
	if n := len(journal); n > 0 && now.Before(journal[n-1].Time) {
		return refuse("the clock is before the last line of the journal")
	}
	return nil
}

// checkFunctionRules applies the rules to a plan before anything is sent. Without kept states only those hold that need
// none; the live functions are approved then, because the inventory takes no others.
func (a *app) checkFunctionRules(p *plan, journal []record) error {
	if err := a.config.checkRoutes(p.Want); err != nil {
		return err
	}
	if err := a.config.checkLimits(p.Want.Entries); err != nil {
		return err
	}
	if a.states == nil {
		return nil
	}
	now := time.Now()
	if err := checkClock(journal, now); err != nil {
		return err
	}
	for _, name := range slices.Sorted(maps.Keys(p.Want.Entries)) {
		if !a.config.allows(a.states, name, p.Want.Entries[name], now) { // rule 1
			return refuse("function %s: package and settings are not approved", name)
		}
	}
	if err := checkGuarded(a.states, p.Want.Entries, now); err != nil {
		return err
	}
	return a.wayBack(p.Previous, p.Want.Entries)
}

// wayBack says whether a deploy may be live again: rules 1, 2, 4 and 7 on its kept state. Rule 8 is a part of every
// inventory. next has the functions of a release that is not live yet; a rollback by hand has none, because the states
// know the live ones. --back-despite lifts rules 1, 2 and 4 for one function, and never the time of a kept state.
func (a *app) wayBack(id string, next map[string]function) error {
	back, found := a.netlify.kept[id]
	if !found {
		return refuse("no kept state of deploy %s, so there is no way back to it", id)
	}
	wrong := func(err error) error { return fmt.Errorf("no way back to %s: %w", id, err) }
	now, lifted := time.Now(), false
	if err := a.config.checkLimits(back.Functions); err != nil {
		return wrong(err)
	}
	if err := checkGuarded(a.states, back.Functions, now); err != nil {
		return wrong(err)
	}
	for _, name := range slices.Sorted(maps.Keys(back.Functions)) {
		if a.config.allows(a.states, name, back.Functions[name], now) {
			continue
		}
		if name != a.despite {
			return wrong(refuse("function %s is not approved any more", name))
		}
		lifted = true
	}
	for _, name := range slices.Sorted(maps.Keys(next)) {
		f, old := next[name], back.Functions[name]
		// An old entry with a time that is still to come goes on, also if the new time is later. It has the same schedule:
		// checkGuarded has compared the new one with it.
		if !f.KeepUntil.After(now) || old.KeepUntil.After(now) {
			continue
		}
		if name != a.despite {
			return wrong(refuse("it would stop function %s before %s; --back-despite %s releases without this way back", name, f.KeepUntil, name))
		}
		lifted = true
	}
	if a.despite != "" && !lifted {
		return refuse("--back-despite %s lifts nothing", a.despite)
	}
	return nil
}

// An entryChange is one function in the plan of a function release.
type entryChange struct {
	Name     string
	Old, New *function
}

// planFunctions makes the plan of a function release: the first approved entry of each function, and the live files.
func (a *app) planFunctions() (*plan, error) {
	previous, live, journal, err := a.base()
	if err != nil {
		return nil, err
	}
	if a.states == nil {
		return nil, errNoStates
	}
	p := &plan{Site: a.config.Site.ID, Previous: previous, Despite: a.despite, Want: inventory{live.Files, map[string]string{}, map[string]function{}}}
	names := map[string]bool{}
	for name, entries := range a.config.Functions.Approved {
		p.Want.Functions[name], p.Want.Entries[name], names[name] = entries[0].Package, entries[0], true
	}
	for name, f := range live.Entries {
		if names[name] = true; len(a.config.Functions.Approved[name]) == 0 && !a.config.isRemoved(name, f) { // rule 3
			return nil, refuse("function %s would disappear, and its live package is not in removed", name)
		}
	}
	for _, name := range slices.Sorted(maps.Keys(names)) {
		change := entryChange{Name: name}
		if f, there := live.Entries[name]; there {
			change.Old = &f
		}
		if f, there := p.Want.Entries[name]; there {
			change.New = &f
		}
		if digestOf(change.Old) != digestOf(change.New) {
			p.Functions = append(p.Functions, change)
		}
	}
	if err := a.checkFunctionRules(p, journal); err != nil {
		return nil, err
	}
	if p.packages, err = a.config.packages(p.Want.Entries); err != nil {
		return nil, err
	}
	p.Print = p.fingerprint()
	return p, nil
}

// verify reads the changed files of a deploy and asks its functions.
func (a *app) verify(base string, files map[string]string, all inventory) error {
	if err := a.readBack(base, files, all); err != nil {
		return err
	}
	end := time.Now().Add(a.config.Times.ReadBackWait.Duration)
	for _, name := range slices.Sorted(maps.Keys(all.Entries)) {
		for _, one := range all.Entries[name].Probe {
			for err := a.ask(base, one); err != nil; err = a.ask(base, one) {
				if time.Now().After(end) {
					return fmt.Errorf("function %s: %s: %w", name, one.Address, err)
				}
				time.Sleep(a.config.Times.ReadBackPause.Duration)
			}
		}
	}
	return nil
}

// ask sends one probe, without the token, and compares the answer.
func (a *app) ask(base string, one probe) error {
	res, err := a.web.Get(strings.TrimSuffix(base, "/") + one.Address)
	if err != nil {
		return refuse("no answer")
	}
	defer res.Body.Close()
	if res.StatusCode != one.Status {
		return refuse("HTTP %d", res.StatusCode)
	}
	for name, value := range one.Headers {
		if got := res.Header.Get(name); got != value {
			return refuse("header %s is %q", name, got)
		}
	}
	if data, err := io.ReadAll(io.LimitReader(res.Body, int64(a.config.Limits.File))); err != nil || string(data) != one.Body {
		return refuse("another body")
	}
	return nil
}
