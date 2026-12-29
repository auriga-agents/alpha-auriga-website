package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"slices"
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
	lost    []int // the numbers of the damaged lines
	added   int   // so many lines are of this run
	anew    bool  // a person wants a new journal, because this one is too large
}

const percent = 100

// measure looks at the size of the journal, once at the start of a command. It returns whether a new one makes sense, if a
// person wants it.
func (a *app) measure(anew bool) (bool, error) {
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
	case size > limit:
		return false, refuse("the journal has %d bytes, and %d are possible; look at the site, then use resolve --live DEPLOY --new-journal", size, limit)
	default:
		fmt.Fprintf(a.out, "The journal has %d of %d bytes; before it is full, look at the site and use resolve --live DEPLOY --new-journal\n", size, limit)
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
// the bytes, so it does not matter how a program writes JSON. overRule finds a whole line with something else than an end.
var (
	sumRule  = regexp.MustCompile(`(?s)^(.*),"sum":"([0-9a-f]{64})"\}$`)
	overRule = regexp.MustCompile(`(?s)^.*,"sum":"[0-9a-f]{64}"\}.`)
)

// line returns the bytes of a new line.
func (r record) line() ([]byte, error) {
	data, err := json.Marshal(r)
	if err != nil {
		return nil, err
	}
	data = data[:len(data)-1]
	return fmt.Appendf(data, `,"sum":"%s"}`, sha(data)), nil
}

// readJournal separates the lines that can be read from the damaged ones. Lines without a check are from the time before the
// kept states: one behind a line with a check is damaged. A last line without its end was never written.
func (c *config) readJournal(data []byte) (records []record, lines [][]byte, lost []int) {
	checked, whole := false, wholeLines(data)
	for i, line := range bytes.Split(whole, []byte("\n")) {
		if len(bytes.Trim(line, " \t\r\v\f")) == 0 {
			continue
		}
		if r, withSum, ok := c.readLine(line); ok && (withSum || !checked) {
			records, lines, checked = append(records, r), append(lines, line), withSum
		} else {
			lost = append(lost, i+1)
		}
	}
	if overRule.Match(data[len(whole):]) {
		lost = append(lost, bytes.Count(whole, []byte("\n"))+1)
	}
	return records, lines, lost
}

// readLine reads one line. Both programs refuse the same ones, see TestSameLines: a line that only one of them can read
// would stop the other one. checked says that the line has the right check of its bytes.
func (c *config) readLine(line []byte) (r record, checked, ok bool) {
	var fields map[string]any
	if !utf8.Valid(line) || repeated(json.NewDecoder(bytes.NewReader(line))) != nil || json.Unmarshal(line, &fields) != nil || json.Unmarshal(line, &r) != nil {
		return r, false, false
	}
	if _, checked = fields["sum"]; checked {
		if parts := sumRule.FindSubmatch(line); parts == nil || sha(parts[1]) != string(parts[2]) {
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

// beginDraft takes the journal into the memory, with the word of a person also without its damaged lines.
func (a *app) beginDraft(options word, anew bool) error {
	data, err := a.journalBytes()
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	records, lines, lost := a.config.readJournal(data)
	if len(lost) > 0 && !options.mends {
		return damaged(lost)
	}
	if len(lost) == 0 && options.mends {
		fmt.Fprintln(a.out, "--mend-journal was not needed")
	}
	a.held = &draft{old: data, lines: lines, records: records, lost: lost, anew: anew}
	return nil
}

func damaged(lost []int) error {
	return refuse("%s; look at the site, then use resolve --live DEPLOY --mend-journal", damagedLines(lost))
}

// mends says that a person goes on without damaged lines in this run.
func (a *app) mends() bool { return a.held != nil && len(a.held.lost) > 0 }

// A movedState is a state that no line of the journal names any more, and one function in it that had to stay until a time
// that is still to come. Without such a function, the last two are empty. Both programs write and read this form.
type movedState [3]string

func (m movedState) words() string {
	return "function " + m[1] + " had to stay until " + m[2]
}

// setAsideJournal puts the whole old journal and, after a damage, the states that no line names any more into the directory for what
// cannot be trusted. It returns the words for the new line. Before a state is moved, a person hears its name and its times,
// and a list beside the old journal has them: so a repetition after an end says them again.
func (a *app) setAsideJournal() (string, error) {
	if a.held.anew {
		size, limit := len(bytes.Join(whatCounts(a.held.records, a.held.lines), []byte("\n"))), a.config.Limits.Journal
		if size > limit {
			return "", refuse("the lines that still count have %d bytes, and %d are possible, so the old journal stays; raise limits.journal in the configuration", size, limit)
		}
	}
	place, earlier, err := a.earlierCopy()
	if err != nil {
		return "", err
	}
	if place == "" {
		if place, err = a.config.keepAside(a.config.State.Journal, a.held.old); err != nil {
			return "", err
		}
	}
	words := "the whole old journal is " + place
	if a.held.anew {
		words = "the journal begins anew with the lines that still count; " + words
	}
	var names []string
	if a.mends() {
		words = damagedLines(a.held.lost) + "; " + words
		if names, err = a.unnamed(); err != nil {
			return "", err
		}
	}
	fmt.Fprintln(a.out, words)
	moved := earlier
	for _, name := range names {
		found := []movedState{{name}}
		if times := a.config.timesOf(name); len(times) > 0 {
			found = times
		}
		moved = append(slices.DeleteFunc(moved, func(m movedState) bool { return m[0] == name }), found...)
	}
	if len(moved) > 0 {
		data, err := json.Marshal(moved)
		if err != nil {
			return "", err
		}
		if err := a.config.writeOwn(a.config.State.WrongStates, a.config.besides(place), data); err != nil {
			return "", err
		}
	}
	said := ""
	for _, m := range moved {
		if m[0] != said {
			fmt.Fprintf(a.out, "No line of the journal names %s any more; it goes to %s\n", m[0], a.config.State.WrongStates)
			said = m[0]
		}
		if m[1] != "" {
			fmt.Fprintf(a.out, "In it, %s\n", m.words())
			words += "; in " + m[0] + ", " + m.words()
		}
	}
	for _, name := range names {
		if place, err = a.config.setAside(name); err != nil {
			return "", err
		}
		fmt.Fprintf(a.out, "%s is now %s\n", name, place)
	}
	return words, nil
}

// earlierCopy finds the copy of this same journal that an earlier run has put aside before it ended, and its list.
func (a *app) earlierCopy() (place string, moved []movedState, err error) {
	for number := 1; ; number++ {
		name := a.config.asideName(a.config.State.Journal, number)
		data, err := a.config.readOwnUpTo(len(a.held.old), a.config.State.WrongStates, name)
		if errors.Is(err, os.ErrNotExist) {
			return "", nil, nil
		}
		if err != nil || !bytes.Equal(data, a.held.old) {
			continue
		}
		place = filepath.Join(a.config.State.WrongStates, name)
		if data, err = a.config.readOwn(a.config.State.WrongStates, a.config.besides(place)); err == nil {
			err = json.Unmarshal(data, &moved)
		}
		if errors.Is(err, os.ErrNotExist) {
			err = nil
		}
		return place, moved, err
	}
}

// besides is the name of the list that belongs to a copy of the journal.
func (c *config) besides(place string) string {
	return strings.Replace(filepath.Base(place), c.State.Journal, c.State.MovedStates, 1)
}

// timesOf returns the functions of a state that had to stay until a time that is still to come, if it can still be read.
func (c *config) timesOf(name string) (times []movedState) {
	data, err := c.readOwn(c.State.Good, name)
	if err != nil {
		return nil
	}
	one, _ := decodeState(data)
	for _, function := range slices.Sorted(maps.Keys(one.Functions)) {
		if until := one.Functions[function].KeepUntil; until.After(time.Now()) {
			times = append(times, movedState{name, function, until.String()})
		}
	}
	return times
}

// unnamed returns the states that no line of the journal names. One that is not finished is none.
func (a *app) unnamed() ([]string, error) {
	named := map[string]bool{}
	for _, line := range append(goodLines(a.held.records), earlierLines(a.held.records)...) {
		named[a.config.goodFile(line.Deploy, line.Good)] = true
	}
	for _, r := range a.held.records {
		named[a.config.pendingFile(r.Print)] = true
	}
	dir, err := a.config.ownDirectory(a.config.State.Good)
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
	unfinished := strings.ReplaceAll(a.config.State.Temporary, "{name}", "")
	names = slices.DeleteFunc(names, func(name string) bool {
		return named[name] || !a.config.hasForm(name) || strings.HasSuffix(name, unfinished)
	})
	slices.Sort(names)
	return names, err
}

// endDraft writes the lines of this run behind the others, or puts the new journal into the place of the old one, as a whole.
// current is live now. closes says that this run closes what is open or in doubt for both programs.
func (a *app) endDraft(current string, closes bool) error {
	one := a.held
	if a.mends() || one.anew {
		lines := one.lines
		if one.anew {
			lines = whatCounts(one.records, one.lines)
		}
		data := append(bytes.Join(lines, []byte("\n")), '\n')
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
		return damaged(lost)
	}
	service := *a.netlify
	next := &app{config: a.config, netlify: &service, out: io.Discard, held: &draft{records: records}}
	if err := next.know(); err != nil {
		return err
	}
	if err := next.sound(); err != nil {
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

func wholeSeconds(at time.Time) time.Time { return time.Unix(at.Unix(), 0) }

// checkClock belongs to rule 4: with a clock that went back, a time that is over would be still to come, or the reverse. And
// nobody would know whether a request can still have an effect.
func (a *app) checkClock(journal []record, now time.Time) error {
	if last := latest(journal); !a.clockIsRight && now.Before(last) {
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
	if !time.Now().Before(latest(journal)) {
		fmt.Fprintln(a.out, "--clock-is-right was not needed")
		return false, nil
	}
	a.clockIsRight = true
	return true, nil
}
