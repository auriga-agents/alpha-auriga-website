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
	other    bool              // a person accepted it with other files than the planned ones: see publishedSources
	planned  map[string]string // the files of its first line. Nothing replaces them: they say which scopes it was about

	ClockIsRight bool `json:"clockIsRight,omitempty"` // a person has confirmed the clock: times before this line do not count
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
	all, _ := fold(journal)
	return all
}

// fold also says which lines are a decision about what is live: every word of a person and every rollback, whatever it was about.
// The result of a release can be missing, and a later one is built on it. The missing line can have been the word of a person, and
// that is about the whole site. So the first line of the later release counts as one.
func fold(journal []record) (all []record, decided []bool) {
	decided = make([]bool, len(journal))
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
	for line, r := range journal {
		decided[line] = r.State == accepted || r.Action == actionRollback
		// Nobody releases on top of a deploy in doubt. So if one stands here, the line with its good result is lost. That is all
		// that is known: a person may have accepted other files than the planned ones. So the content counts as unknown, and
		// the files of this release have no digests.
		for i := range all {
			if o := &all[i]; r.Action == actionPublish && o.Action == actionPublish && o.inDoubt() && o.Deploy != "" && o.Deploy == r.Previous {
				o.State, o.inferred, o.Good, o.Manifest, o.Settings, o.Files = live, true, "", "", "", maps.Clone(o.Files)
				decided[line] = true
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
	return slices.DeleteFunc(all, func(r record) bool { return r.State == abandoned || r.State == failed }), decided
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

// waits says whether the next release of a scope is one of a person: a person has decided what is live, and no release of this
// scope has followed, see fold. What was taken away on purpose must not come back by itself. The order of the lines is enough: a
// release that is accepted or taken back has a decision behind it, and so has every new journal.
func waits(journal []record, tool, scope string) (yes bool) {
	_, decided := fold(journal)
	for i, r := range journal {
		yes = (yes || decided[i]) && !(r.Tool == tool && r.Action == actionPublish && r.State == live && r.Scope == scope)
	}
	return yes
}

// baseline returns the deploy that was live at the last decision: its kept state says what must be live from then on. since has the lines
// from that decision on. Only the lines of the journal say which deploy it is, so tidying up can keep its state, and no other state
// ever takes its place. tools/deploy.py has the same rule. Without a decision there is none. Behind a missing result it is the first
// release that is live; as long as there is none, there is no baseline, and every scope waits anyway.
func baseline(journal []record) (deploy string, since []record) {
	_, decided := fold(journal)
	since, wanted := journal, false
	for i, r := range journal {
		if decided[i] {
			since, deploy, wanted = journal[i:], r.Deploy, false // a rollback without an effect leaves its deploy live
			if r.State == rolledBack {
				deploy = r.Previous
			} else if r.Action == actionPublish {
				deploy, wanted = "", true
			}
		}
		if wanted && r.Action == actionPublish && r.State == live {
			deploy, wanted = r.Deploy, false
		}
	}
	return deploy, since
}

// demanded returns the files below a prefix that must be live now: those of the baseline, and those that this program has published since.
func demanded(before map[string]string, since []record, tool, prefix string) map[string]string {
	files := map[string]string{}
	take := func(from map[string]string) {
		for file, digest := range from {
			if strings.HasPrefix(file, prefix) {
				files[file] = digest
			}
		}
	}
	take(before)
	for _, r := range since {
		if r.Tool == tool && r.Action == actionPublish && r.State == live {
			take(r.Files)
		}
	}
	return files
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
