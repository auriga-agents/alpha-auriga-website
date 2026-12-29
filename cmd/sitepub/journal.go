package main

import (
	"maps"
	"slices"
	"strings"
	"time"
)

// States of a release or rollback in the journal. DEPLOYER-DESIGN.md has the table with all of them; tools/deploy.py
// follows the same one.
const (
	started    = "started" // on the disk before the first request that writes
	created    = "created" // the ID of the new deploy is known
	live       = "live"    // complete and read back
	rolledBack = "rolled-back"
	abandoned  = "abandoned" // had no effect
	failed     = "failed"    // ended before the first request that writes
	unclear    = "unclear"   // a person has to look
	accepted   = "accepted"  // a person looked and named the live deploy
)

const (
	actionDraft    = "draft"
	actionPublish  = "publish"
	actionRollback = "rollback"
	actionResolve  = "resolve"
)

// A record is one line of the journal. Deploy is the deploy that a release made or that a rollback takes away; Previous
// is the one that was live before, or that comes back.
type record struct {
	Time     time.Time         `json:"time"`
	Tool     string            `json:"tool"`
	Action   string            `json:"action"`
	State    string            `json:"state"`
	Deploy   string            `json:"deploy,omitempty"`
	Previous string            `json:"previous,omitempty"`
	Commit   string            `json:"commit,omitempty"`
	Print    string            `json:"fingerprint,omitempty"`
	Manifest string            `json:"manifest,omitempty"` // digest of the complete file and function list
	Settings string            `json:"settings,omitempty"` // digest of the settings of all functions
	Good     string            `json:"good,omitempty"`     // digest of the kept state: of the pending one as long as there is no result
	Scope    string            `json:"scope,omitempty"`
	Tree     string            `json:"tree,omitempty"`
	Sources  map[string]string `json:"sources,omitempty"`
	Files    map[string]string `json:"files,omitzero"`    // new and replaced files; an empty list says that there are none
	Despite  string            `json:"despite,omitempty"` // the function that --back-despite names
	Also     string            `json:"also,omitempty"`    // the other program, if a person closed its entries with the same word
	Note     string            `json:"note,omitempty"`

	inferred bool              // see operations: nobody knows the content of this release
	other    bool              // a person accepted it with other files than the planned ones: see watch
	planned  map[string]string // the files of its first line. Nothing replaces them: they say which scopes it was about

	ClockIsRight bool `json:"clockIsRight,omitempty"` // a person has confirmed the clock: times before this line do not count
	Mended       bool `json:"mended,omitempty"`       // lines are lost since then: see lostSince
}

// known says whether a line has a state of the table. Drafts do not change the live site and are not part of it.
func (r record) known() bool {
	states := map[string][]string{
		actionPublish:  {started, created, live, abandoned, failed, unclear},
		actionRollback: {started, rolledBack, abandoned, failed, unclear},
		actionResolve:  {accepted},
	}
	return r.Action == actionDraft || slices.Contains(states[r.Action], r.State)
}

func (r record) open() bool    { return r.State == started || r.State == created }
func (r record) inDoubt() bool { return r.open() || r.State == unclear }

// operations folds the journal: one record for each release and each rollback of both programs, in the state that counts
// now, oldest first. Everything that reads "the last entry" reads it here.
func operations(journal []record) []record {
	var all []record
	add := func(r record) {
		if len(r.Files) > 0 {
			r.planned = r.Files
		}
		all = append(all, r)
	}
	takeBack := func(back record) {
		for i := range all {
			if o := &all[i]; o.Deploy == back.Deploy && (o.Action == actionPublish || o.State == unclear) {
				o.State = rolledBack // also a rollback of it that was in doubt
			} else if o.Action == actionPublish && o.Deploy == back.Previous && o.State == rolledBack {
				o.State = live // it is back
			}
		}
	}
	for _, r := range journal {
		// Nobody releases on top of a deploy in doubt. So if one stands here, the line with its good result is lost. That is all
		// that is known: a person may have accepted other files than the planned ones. So the content counts as unknown, and
		// the files of this release have no digests.
		for i := range all {
			if o := &all[i]; r.Action == actionPublish && o.Action == actionPublish && o.inDoubt() && o.Deploy != "" && o.Deploy == r.Previous {
				o.State, o.inferred, o.Good, o.Manifest, o.Settings, o.Files = live, true, "", "", "", maps.Clone(o.Files)
				for name := range o.Files {
					o.Files[name] = ""
				}
			}
		}
		switch {
		case r.Action == actionDraft:
		case r.State == started:
			add(r)
		case r.State == accepted:
			for i := range all {
				o := &all[i]
				if o.Tool != r.Tool && o.Tool != r.Also || !o.inDoubt() {
					continue
				}
				switch {
				case o.Action == actionPublish && o.Deploy == r.Deploy:
					o.State = live
				case o.Action == actionRollback && o.Previous == r.Deploy:
					o.State = rolledBack
					takeBack(*o)
				default:
					o.State = abandoned
				}
			}
			if r.Good == "" { // from before the kept states
				continue
			}
			at := len(all) - 1
			for at >= 0 && (all[at].Deploy != r.Deploy || all[at].Action == actionRollback || all[at].State == abandoned || all[at].State == failed) {
				at--
			}
			if at < 0 { // live, but no release: a rollback never takes it back
				at, all = len(all), append(all, record{Time: r.Time, Tool: r.Tool, Action: actionResolve, State: live, Deploy: r.Deploy})
			}
			if !all[at].inDoubt() { // otherwise it names the pending state, until its own program closes it
				o := &all[at]
				o.other = o.other || (o.inferred || r.Files != nil) && !maps.Equal(r.Files, o.planned)
				o.Good, o.Manifest, o.Settings, o.inferred = r.Good, r.Manifest, r.Settings, false
				if r.Files != nil { // accepted as it is served
					o.Files = r.Files
				}
				if all[at].State == rolledBack {
					all[at].State = live
				}
				for i := at + 1; i < len(all); i++ { // a person went back behind these releases
					if all[i].Action == actionPublish && all[i].State == live {
						all[i].State = rolledBack
					}
				}
			}
		default:
			at := len(all) - 1
			for at >= 0 && !(all[at].Tool == r.Tool && all[at].Action == r.Action && all[at].inDoubt() && (all[at].Deploy == "" || all[at].Deploy == r.Deploy)) {
				at--
			}
			if at >= 0 {
				r.planned = all[at].planned
				all[at] = r
			} else {
				add(r)
			}
			if r.State == rolledBack {
				takeBack(r)
			}
		}
	}
	return slices.DeleteFunc(all, func(r record) bool { return r.State == abandoned || r.State == failed })
}

// openEntry returns the last release or rollback of a program that has no result yet, or nil.
func openEntry(journal []record, tool string) *record {
	for _, r := range slices.Backward(operations(journal)) {
		if r.Tool == tool && r.open() {
			return &r
		}
	}
	return nil
}

// doubtful returns the last release or rollback that a person still has to look at, or nil. Without a name of a program
// it looks at both. What is live does not matter: only a person can say that the site is good again.
func doubtful(journal []record, tool string) *record {
	for _, r := range slices.Backward(operations(journal)) {
		if r.State == unclear && (tool == "" || r.Tool == tool) {
			return &r
		}
	}
	return nil
}

// releases returns the live releases of a program that were not rolled back, oldest first.
func releases(journal []record, tool string) []record {
	return slices.DeleteFunc(operations(journal), func(r record) bool {
		return r.Tool != tool || r.Action != actionPublish || r.State != live
	})
}

// maker returns the program that made a deploy, or "".
func maker(journal []record, deploy string) string {
	for _, action := range []string{actionPublish, actionResolve} {
		for _, r := range journal {
			if r.Action == action && r.Deploy == deploy {
				return r.Tool
			}
		}
	}
	return ""
}

// touches says whether a release was about a scope: it names it, or one of the files that it planned, or that a person accepted,
// lies in it. What is live now does not matter.
func (r record) touches(name, prefix string) bool {
	for _, files := range []map[string]string{r.planned, r.Files} {
		for file := range files {
			if strings.HasPrefix(file, prefix) {
				return true
			}
		}
	}
	return r.Scope == name
}

// lostSince says whether a line was lost, and no release of the scope that is live now has followed. The lost line can have been
// about a release that a person took away again, so the next one of each scope is one of a person. A new journal says the same,
// because the line with the word mended always counts.
func lostSince(journal []record, tool, scope string) (lost bool) {
	followed := map[string]bool{}
	for _, r := range releases(journal, tool) {
		followed[r.Deploy] = r.Scope == scope
	}
	for _, r := range journal {
		if r.Mended {
			lost = true
		} else if r.Action == actionPublish && followed[r.Deploy] {
			lost = false
		}
	}
	return lost
}

// asPlanned says whether a release is live with the files that it planned, as far as anybody knows.
func (r record) asPlanned() bool { return !r.inferred && !r.other }

// publishedSources returns the source digest of every published page. The one of a release that is not as planned is no proof
// that its page is live, so it stands in unproven.
func publishedSources(journal []record, tool string) (sources, unproven map[string]string) {
	sources, unproven = map[string]string{}, map[string]string{}
	for _, r := range releases(journal, tool) {
		in, out := sources, unproven
		if !r.asPlanned() {
			in, out = unproven, sources
		}
		for name, digest := range r.Sources {
			in[name] = digest
			delete(out, name)
		}
	}
	return sources, unproven
}
