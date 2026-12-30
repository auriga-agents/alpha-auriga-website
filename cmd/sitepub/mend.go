package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// The journal line by line: which ones can be read, the word of a person for one that cannot, and the time that counts.

// A draft has the journal while resolve works. Until the last step it is only here, and the old one stays as it is.
type draft struct {
	old     []byte
	lines   [][]byte // what can be read, and then what this run adds
	records []record
	lost    []int  // the numbers of the damaged lines
	what    string // the same in words
	added   int    // so many lines are of this run
	anew    bool   // a person wants a new journal, because this one is too large
	written time.Time
}

const percent = 100

// measure looks at the size of the journal, once at the start of a command. It returns whether a new one makes sense, if a
// person wants it. goesOn is for rollback: a release can itself take the journal over the limit, and the way back from a bad one
// may not depend on a person calling it good first.
func (a *app) measure(anew, goesOn bool) (bool, error) {
	file, err := a.config.openState(a.config.State.Journal, os.O_RDONLY)
	if errors.Is(err, os.ErrNotExist) {
		if anew {
			fmt.Fprintln(a.out, "--new-journal was not needed")
		}
		return false, nil
	}
	if err != nil {
		return false, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return false, err
	}
	size, limit := info.Size(), int64(a.config.Limits.Journal)
	early := size*percent < limit*int64(a.config.Limits.JournalShare)
	switch {
	case early && anew:
		fmt.Fprintln(a.out, "--new-journal was not needed")
	case early || anew:
	case size > limit && !goesOn:
		return false, concern{refuse("the journal has %d bytes, and %d are possible; look at the site, then use resolve --live DEPLOY --new-journal", size, limit)}
	default:
		fmt.Fprintf(a.out, "The journal has %d of %d bytes; look at the site, then use resolve --live DEPLOY --new-journal\n", size, limit)
	}
	return anew && !early, nil
}

// whatCounts returns the lines of a new journal: without drafts, and without a step whose next line says what became of it. It
// takes nothing else away, and says the same as the old one.
func whatCounts(records []record, lines [][]byte) [][]byte {
	var steps []record
	var all, left [][]byte
	for i, r := range records {
		if r.Action != actionDraft {
			steps, all = append(steps, r), append(all, lines[i])
		}
	}
	var counts []record
	for i, r := range steps {
		if i+1 < len(steps) && r.overtakenBy(steps[i+1]) {
			continue
		}
		counts, left = append(counts, r), append(left, all[i])
	}
	if !reflect.DeepEqual(operations(counts), operations(steps)) {
		return all
	}
	return left
}

func (r record) overtakenBy(next record) bool {
	return r.inDoubt() && next.Tool == r.Tool && next.Action == r.Action && next.State != started && next.Previous == r.Previous && (r.Deploy == "" || r.Deploy == next.Deploy)
}

// timeRule is the one form in which both programs write a time.
var timeRule = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z$`)

// A line carries a check of its own bytes, as the last field: the SHA-256 of everything before it. It is made and compared on
// the bytes, so it does not matter how a program writes JSON.
func sumOf(data []byte) string { return `,"sum":"` + sha(data) + `"}` }

// hasSum says whether a line ends with the check of the bytes before it.
func hasSum(line []byte) bool {
	at := len(line) - len(sumOf(nil))
	return at >= 0 && string(line[at:]) == sumOf(line[:at])
}

// wholeRule finds a whole line in what stands behind the last end of a line: an object that is closed, or the check at its end.
// A program that ended while it wrote leaves less, because the last bracket and the end of the line come last. tools/deploy.py
// has the same rule.
var wholeRule = regexp.MustCompile(`(?s)^[ \t\r]*\{(?:[^"{}]|"(?:[^"\\]|\\.)*"|\{(?:[^"{}]|"(?:[^"\\]|\\.)*")*\})*\}|,"sum":"[0-9a-f]{64}"\}`)

// sumRule finds out whether a damaged line had a check: its name is there, or the line still ends like one that has it.
var sumRule = regexp.MustCompile(`"sum"|:"[0-9a-f]{64}"\}[ \t\r]*$`)

// pairRule holds for a line without half of a surrogate pair (\ud800 to \udfff). The two languages would read such a half as
// different letters. It compares the bytes, so it comes before every question about names.
var pairRule = regexp.MustCompile(`(?s)^[^\\]*(?:\\(?:[^u]|u(?:[^dD]...|[dD][0-7]..|[dD][89abAB]..\\u[dD][c-fC-F]..))[^\\]*)*$`)

// line returns the bytes of a new line.
func (r record) line() ([]byte, error) {
	data, err := json.Marshal(r)
	if err != nil {
		return nil, err
	}
	data = data[:len(data)-1]
	return append(data, sumOf(data)...), nil
}

// readJournal separates the lines that can be read from the damaged ones. Lines without a check are from the time before the
// kept states: one behind a line that has a check, or had one before its damage, is damaged. The beginning of a last line was never written, but a whole one that
// only lacks its end is damaged: its request can be on its way.
func (c *config) readJournal(data []byte) (records []record, lines [][]byte, lost []int) {
	checked, whole := false, wholeLines(data)
	for i, line := range bytes.Split(whole, []byte("\n")) {
		if len(bytes.Trim(line, " \t\r\v\f")) == 0 {
			continue
		}
		if r, withSum, ok := c.readLine(line); ok && (withSum || !checked) {
			records, lines, checked = append(records, r), append(lines, line), withSum
		} else {
			lost, checked = append(lost, i+1), checked || sumRule.Match(line)
		}
	}
	if wholeRule.Match(data[len(whole):]) {
		lost = append(lost, bytes.Count(whole, []byte("\n"))+1)
	}
	return records, lines, lost
}

// readLine reads one line. Both programs refuse the same ones, see TestSameLines: a line that only one of them can read
// would stop the other one. checked says that the line has the right check of its bytes.
func (c *config) readLine(line []byte) (r record, checked, ok bool) {
	var fields map[string]any
	if !utf8.Valid(line) || !pairRule.Match(line) || repeated(json.NewDecoder(bytes.NewReader(line))) != nil || json.Unmarshal(line, &fields) != nil || json.Unmarshal(line, &r) != nil {
		return r, false, false
	}
	if _, checked = fields["sum"]; checked {
		if !hasSum(line) {
			return r, false, false
		}
		delete(fields, "sum")
	} else if r.Good != "" { // both programs write a check since they keep states
		return r, false, false
	}
	if text, _ := fields["time"].(string); !timeRule.MatchString(text) || r.Time.Year() == 0 { // Go would take more
		return r, false, false
	}
	for name, value := range fields {
		if !fieldNames[name] {
			return r, false, false
		}
		if files, isMap := value.(map[string]any); isMap && (name == "files" || name == "sources") {
			for _, digest := range files {
				if _, isText := digest.(string); !isText {
					return r, false, false
				}
			}
		}
	}
	mine := r.Tool == c.State.PageTool || r.Tool == c.State.OverlayTool
	return r, checked, mine && r.State != "" && r.known() && r.usable()
}

// fieldNames has every field of a line. Another one makes the line damaged: so a new field needs both programs at once.
var fieldNames = func() map[string]bool {
	names, form := map[string]bool{}, reflect.TypeFor[record]()
	for i := range form.NumField() {
		if name, _, _ := strings.Cut(form.Field(i).Tag.Get("json"), ","); name != "" {
			names[name] = true
		}
	}
	return names
}()

// usable says whether a line has the fields without which no later step can use it. A line from before the kept states has no
// digest of one.
func (r record) usable() bool {
	made := func(id string) bool { return deployRule.MatchString(id) }
	for _, id := range []string{r.Deploy, r.Previous} {
		if id != "" && !made(id) {
			return false
		}
	}
	switch {
	case r.Action == actionDraft:
		return true
	case r.Action == actionRollback && (!made(r.Deploy) || !made(r.Previous)),
		r.Action == actionPublish && r.open() && !made(r.Previous),
		(r.State == created || r.State == live || r.State == accepted) && !made(r.Deploy):
		return false
	case r.Good == "":
		return true
	}
	named := sha256Rule.MatchString(r.Good) && sha256Rule.MatchString(r.Manifest) && sha256Rule.MatchString(r.Settings)
	return named && (!r.inDoubt() || sha256Rule.MatchString(r.Print))
}

// damagedLines says which lines cannot be read.
func damagedLines(lost []int) string {
	if len(lost) == 1 {
		return fmt.Sprintf("line %d of the journal is damaged", lost[0])
	}
	return "lines " + strings.Trim(strings.ReplaceAll(fmt.Sprint(lost), " ", ", "), "[]") + " of the journal are damaged"
}

// behindDamage returns the number of the first line without a check behind a damaged one of which nobody can say that it had one,
// or 0. If that was the first new line, this one may not count: only a person can see that. Otherwise one damaged old line would
// take all old lines behind it along.
func (c *config) behindDamage(data []byte, lost []int) int {
	seen := false
	for i, line := range bytes.Split(wholeLines(data), []byte("\n")) {
		if slices.Contains(lost, i+1) {
			if seen = true; sumRule.Match(line) {
				return 0
			}
		} else if _, withSum, ok := c.readLine(line); withSum {
			return 0
		} else if ok && seen {
			return i + 1
		}
	}
	return 0
}

// damageIn says which lines cannot be read, and which one a person has to look at because of that.
func (c *config) damageIn(data []byte, lost []int) string {
	text := damagedLines(lost)
	if behind := c.behindDamage(data, lost); behind > 0 {
		text += fmt.Sprintf("; line %d behind it has no check of its bytes, so it counts as one of the older programs: look at whether it may stand there", behind)
	}
	return text
}

// beginDraft takes the journal into the memory, with the word of a person also without its damaged lines.
func (a *app) beginDraft(options word, anew bool) error {
	data, written, err := a.journalBytes()
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	records, lines, lost := a.config.readJournal(data)
	what := a.config.damageIn(data, lost)
	if len(lost) > 0 && !options.mends {
		return damaged(what)
	}
	if len(lost) == 0 && options.mends {
		fmt.Fprintln(a.out, "--mend-journal was not needed")
	}
	a.held = &draft{old: data, lines: lines, records: records, lost: lost, what: what, anew: anew, written: written}
	return nil
}

func damaged(what string) error {
	return concern{refuse("%s; look at the site, then use resolve --live DEPLOY --mend-journal", what)}
}

// mends says that a person goes on without damaged lines in this run.
func (a *app) mends() bool { return a.held != nil && len(a.held.lost) > 0 }

// A formerState is a state that no line of the journal names any more, with what a person has to know before it is moved: the
// functions in it that had to stay until a time that is still to come, and whether it cannot be read.
type formerState struct {
	name   string
	times  []string
	unread bool
}

// matters says whether such a state may not simply go.
func (s formerState) matters() bool { return s.unread || len(s.times) > 0 }

func (s formerState) say(out io.Writer) {
	for _, words := range s.times {
		fmt.Fprintf(out, "In it, %s\n", words)
	}
	if s.unread {
		fmt.Fprintln(out, "It cannot be read, so nobody knows its times")
	}
}

// moved has the words for the alarm of watch.
func (s formerState) moved() string {
	if s.unread {
		return s.name + " cannot be read"
	}
	return "in " + s.name + ", " + strings.Join(s.times, ", ")
}

// note has the times for the line of the journal.
func (s formerState) note() (text string) {
	for _, words := range s.times {
		text += "; in " + s.name + ", " + words
	}
	return text
}

// unfitName stands for a name that has not the form of one: the text of an old state could make two lines out of a warning.
const unfitName = "a function whose name is not shown, because it has not the form of one,"

func (c *config) lookAt(directory, name string) formerState {
	one := formerState{name: name}
	data, err := c.readOwn(directory, name)
	if errors.Is(err, os.ErrNotExist) {
		return one
	}
	state, damaged := decodeState(data)
	if one.unread = err != nil || damaged != nil; one.unread {
		return one
	}
	for _, function := range slices.Sorted(maps.Keys(state.Functions)) {
		if until := state.Functions[function].KeepUntil; until.After(time.Now()) {
			what := unfitName
			if c.Functions.Names.MatchString(function) {
				what = "function " + function
			}
			one.times = append(one.times, what+" had to stay until "+until.String())
		}
	}
	return one
}

// moveFormer moves such a state after its words: after the change, the times in it protect nothing.
func (a *app) moveFormer(one formerState) error {
	fmt.Fprintf(a.out, "No line of the journal names %s any more; it goes to %s\n", one.name, a.config.State.WrongStates)
	one.say(a.out)
	a.moved = append(a.moved, one.moved())
	place, err := a.config.setAside(one.name)
	if err == nil {
		fmt.Fprintf(a.out, "%s is now %s\n", one.name, place)
	}
	return err
}

// An aside is what goes to the directory for what cannot be trusted before a new journal takes its place: the whole old
// journal and, after a damage, the states that no line names any more. Nothing is changed while it is made.
type aside struct {
	words, note string
	copy        string // the name of the copy, if an earlier run has not made it already
	states      []formerState
	archived    []formerState // moved earlier, with times that are still to come
}

func (a *app) planAside() (one aside, err error) {
	place, err := a.earlierCopy()
	if err != nil {
		return one, err
	}
	if place == "" {
		if one.copy, err = a.config.freeName(a.config.State.Journal); err != nil {
			return one, err
		}
		place = filepath.Join(a.config.State.WrongStates, one.copy)
	}
	one.words = "the whole old journal is " + place
	if a.held.anew {
		one.words = "the journal begins anew with the lines that still count; " + one.words
	}
	if a.mends() {
		one.words = a.held.what + "; " + one.words
		names, err := a.unnamed(a.held.records)
		if err != nil {
			return one, err
		}
		for _, name := range names {
			one.states = append(one.states, a.config.lookAt(a.config.State.Good, name))
		}
		if one.archived, err = a.archived(names); err != nil {
			return one, err
		}
	}
	one.note = "; " + one.words
	for _, state := range slices.Concat(one.states, one.archived) {
		one.note += state.note()
	}
	return one, nil
}

func (a *app) putAside(one aside) error {
	if one.copy != "" {
		if err := a.config.writeOwn(a.config.State.WrongStates, one.copy, a.held.old); err != nil {
			return err
		}
	}
	fmt.Fprintln(a.out, one.words)
	for _, state := range one.archived {
		fmt.Fprintf(a.out, "%s was put there earlier\n", state.name)
		state.say(a.out)
	}
	for _, state := range one.states {
		if err := a.moveFormer(state); err != nil {
			return err
		}
	}
	return nil
}

// earlierCopy finds the copy of this same journal that an earlier run has put aside before it ended.
func (a *app) earlierCopy() (place string, err error) {
	if _, err := a.config.namesIn(a.config.State.WrongStates); err != nil { // it may not be the right directory
		return "", err
	}
	for number := 1; ; number++ {
		name := a.config.asideName(a.config.State.Journal, number)
		data, err := a.config.readOwnUpTo(len(a.held.old), a.config.State.WrongStates, name)
		if errors.Is(err, os.ErrNotExist) {
			return "", nil
		}
		if err == nil && bytes.Equal(data, a.held.old) {
			return filepath.Join(a.config.State.WrongStates, name), nil
		}
	}
}

// archived returns the states that were moved earlier, by whomever, and that a person still has to hear of: until their
// times are over, each damage of the journal says them again. A state that is back in its place, and stays there, protects
// its times itself.
func (a *app) archived(leaving []string) (all []formerState, err error) {
	there, err := a.config.namesIn(a.config.State.Good)
	if err != nil {
		return nil, err
	}
	names, err := a.config.namesIn(a.config.State.WrongStates)
	for _, name := range names {
		former := a.config.formerName(name)
		if former == "" || slices.Contains(there, former) && !slices.Contains(leaving, former) {
			continue
		}
		one := a.config.lookAt(a.config.State.WrongStates, name)
		if one.name = filepath.Join(a.config.State.WrongStates, name); one.matters() {
			all = append(all, one)
		}
	}
	return all, err
}

// formerName is the name that a file in the directory for wrong states had, if it was one of a state.
func (c *config) formerName(name string) string {
	parts := strings.Split(name, ".")
	for i := range parts {
		former := strings.Join(parts[:i], ".")
		if number, err := strconv.Atoi(parts[i]); err == nil && c.hasForm(former) && name == c.asideName(former, number) {
			return former
		}
	}
	return ""
}

// unnamed returns the states that no line of the journal names. One that is not finished is none. The same fingerprint alone names
// no pending state: a draft has it, too, and an earlier attempt of the same release had a state of its own. So the line of a
// release that is settled counts only for the state with its digest.
func (a *app) unnamed(journal []record) ([]string, error) {
	named := map[string]bool{}
	for _, line := range append(goodLines(journal), earlierLines(journal)...) {
		named[a.config.goodFile(line.Deploy, line.Good)] = true
	}
	for _, r := range pendingEntries(journal) {
		named[a.config.pendingFile(r.Print)] = true
	}
	settled := map[string]bool{} // names and digests
	for _, r := range journal {
		if r.Action == actionPublish && r.inDoubt() && r.Good != "" {
			settled[a.config.pendingFile(r.Print)+r.Good] = true
		}
	}
	names, err := a.config.namesIn(a.config.State.Good)
	unfinished := strings.ReplaceAll(a.config.State.Temporary, "{name}", "")
	return slices.DeleteFunc(names, func(name string) bool {
		if named[name] || !a.config.hasForm(name) || strings.HasSuffix(name, unfinished) {
			return true
		}
		data, err := a.config.readOwn(a.config.State.Good, name)
		return err == nil && settled[name+sha(data)]
	}), err
}

// namesIn lists one of the directories of the program.
func (c *config) namesIn(directory string) ([]string, error) {
	dir, err := c.ownDirectory(directory)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	list, err := dir.Open(".")
	if err != nil {
		return nil, err
	}
	defer list.Close()
	names, err := list.Readdirnames(-1)
	slices.Sort(names)
	return names, err
}

// replacement returns the bytes of the new journal.
func (d *draft) replacement() []byte {
	lines := d.lines
	if d.anew {
		lines = whatCounts(d.records, d.lines)
	}
	return append(bytes.Join(lines, []byte("\n")), '\n')
}

// fits looks at the size of a journal that begins anew, with the line of this run: otherwise the next command would refuse.
func (a *app) fits() error {
	if size, limit := len(a.held.replacement()), a.config.Limits.Journal; a.held.anew && size > limit {
		return refuse("the lines that still count have %d bytes, and %d are possible, so the old journal stays; raise limits.journal in the configuration", size, limit)
	}
	return nil
}

// tooEarlyToMend belongs to rule 1: a damaged line can be the one of a request that can still have an effect, and with it its
// time is lost. The journal was written last after it. A time in the future is from another clock, see checkClock.
func (a *app) tooEarlyToMend() error {
	if !a.mends() || wholeSeconds(a.held.written).After(time.Now()) {
		return nil
	}
	if rest := a.config.Times.UnclearWait.Duration - time.Since(a.held.written); rest > 0 {
		return refuse("a damaged line can be from a request that can still have an effect; the journal was written last at %s, so try again in %.0fs",
			a.held.written.UTC().Format(time.RFC3339), math.Ceil(rest.Seconds()))
	}
	return nil
}

// endDraft writes the lines of this run behind the others, or puts the new journal into the place of the old one, as a whole.
// current is live now. closes says that this run closes what is open or in doubt for both programs.
func (a *app) endDraft(current string, closes bool) error {
	one := a.held
	if a.mends() || one.anew {
		data := one.replacement()
		if err := a.readAgain(data, current, closes); err != nil {
			return refuse("the next run could not use the new journal (%v), so the old one stays", err)
		}
		if err := a.replaceFile(a.config.State.Journal, data); err != nil {
			return err
		}
		a.held = nil
		return nil
	}
	a.held = nil
	for _, line := range one.lines[len(one.lines)-one.added:] {
		if err := a.appendLine(line); err != nil {
			return err
		}
	}
	return nil
}

// readAgain reads a new journal as the next run would, with the states that it names.
func (a *app) readAgain(data []byte, current string, closes bool) error {
	records, _, lost := a.config.readJournal(data)
	if len(lost) > 0 {
		return damaged(damagedLines(lost))
	}
	service := *a.netlify
	next := &app{config: a.config, netlify: &service, out: io.Discard, held: &draft{records: records}}
	if err := next.know(); err != nil {
		return err
	}
	if err := next.sound(current); err != nil {
		return err
	}
	if _, found := service.kept[current]; !found {
		return refuse("no kept state of deploy %s", current)
	}
	if err := next.checkClock(records, time.Now()); err != nil {
		return err
	}
	if !closes { // the other program still has to close its entry
		return nil
	}
	return next.clear(records, current)
}

// latest returns the time that the clock may not be before, in whole seconds, because the two programs write their times
// differently. If a person has confirmed the clock, only that line and those after it count.
func latest(journal []record) (last time.Time) {
	for _, r := range slices.Backward(journal) {
		if r.Time.After(last) {
			last = r.Time
		}
		if r.ClockIsRight {
			break
		}
	}
	return wholeSeconds(last)
}

// latest also looks at the journal itself, if a line of it cannot be read any more.
func (a *app) latest(journal []record) time.Time {
	last := latest(journal)
	if a.mends() && wholeSeconds(a.held.written).After(last) {
		return wholeSeconds(a.held.written)
	}
	return last
}

func wholeSeconds(at time.Time) time.Time { return time.Unix(at.Unix(), 0) }

// checkClock belongs to rule 4: with a clock that went back, a time that is over would be still to come, or the reverse. And
// nobody would know whether a request can still have an effect.
func (a *app) checkClock(journal []record, now time.Time) error {
	if last := a.latest(journal); !a.clockIsRight && now.Before(last) {
		return concern{refuse("the clock is before the last line of the journal, %s; correct the clock. If it is right now, look at the site, then use resolve --live DEPLOY --clock-is-right", last.UTC().Format(time.RFC3339))}
	}
	return nil
}

// confirmClock takes the word of a person that the clock is right, if the hosting service says the same. It returns whether
// the word was needed.
func (a *app) confirmClock(journal []record) (bool, error) {
	if a.netlify.date.IsZero() {
		return false, refuse("Netlify does not say what time it is, so nobody can compare the clock of this computer")
	}
	if off := a.netlify.asked.Sub(a.netlify.date); off.Abs() > a.config.Times.ClockDifference.Duration {
		return false, refuse("the clock of this computer differs by %.0fs from the one of Netlify; correct the clock", off.Abs().Seconds())
	}
	if !time.Now().Before(a.latest(journal)) {
		fmt.Fprintln(a.out, "--clock-is-right was not needed")
		return false, nil
	}
	a.clockIsRight = true
	return true, nil
}
