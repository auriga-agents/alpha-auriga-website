package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"os"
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
}

// timeRule is the one form in which both programs write a time.
var timeRule = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z$`)

// readJournal separates the lines that can be read from the damaged ones. A last line without its end was never written.
func readJournal(data []byte) (records []record, lines [][]byte, lost []int) {
	for i, line := range bytes.Split(wholeLines(data), []byte("\n")) {
		if len(bytes.Trim(line, " \t\r\v\f")) == 0 {
			continue
		}
		if r, ok := readLine(line); ok {
			records, lines = append(records, r), append(lines, line)
		} else {
			lost = append(lost, i+1)
		}
	}
	return records, lines, lost
}

// readLine reads one line. Both programs refuse the same ones, see TestSameLines: a line that only one of them can read
// would stop the other one.
func readLine(line []byte) (r record, ok bool) {
	var fields map[string]any
	if !utf8.Valid(line) || repeated(json.NewDecoder(bytes.NewReader(line))) != nil || json.Unmarshal(line, &fields) != nil || json.Unmarshal(line, &r) != nil {
		return r, false
	}
	form := reflect.TypeFor[record]()
	if text, isText := fields["time"].(string); isText && (!timeRule.MatchString(text) || r.Time.Year() == 0) { // Go would take more
		return r, false
	}
	for name, value := range fields {
		for i := range form.NumField() {
			known, _, _ := strings.Cut(form.Field(i).Tag.Get("json"), ",")
			if name != known && strings.EqualFold(name, known) { // Go would take it, and Python not
				return r, false
			}
		}
		if files, isMap := value.(map[string]any); isMap && (name == "files" || name == "sources") {
			for _, digest := range files {
				if _, isText := digest.(string); !isText {
					return r, false
				}
			}
		}
	}
	return r, r.Tool != "" && r.State != "" && r.known()
}

// damagedLines says which lines cannot be read.
func damagedLines(lost []int) string {
	if len(lost) == 1 {
		return fmt.Sprintf("line %d of the journal is damaged", lost[0])
	}
	return "lines " + strings.Trim(strings.ReplaceAll(fmt.Sprint(lost), " ", ", "), "[]") + " of the journal are damaged"
}

// beginDraft takes the journal into the memory, with the word of a person also without its damaged lines.
func (a *app) beginDraft(options word) error {
	data, err := a.readState(a.config.State.Journal)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	records, lines, lost := readJournal(data)
	if len(lost) > 0 && !options.mends {
		return damaged(lost)
	}
	if len(lost) == 0 && options.mends {
		fmt.Fprintln(a.out, "--mend-journal was not needed")
	}
	a.held = &draft{old: data, lines: lines, records: records, lost: lost}
	return nil
}

func damaged(lost []int) error {
	return refuse("%s; look at the site, then use resolve --live DEPLOY --mend-journal", damagedLines(lost))
}

// mends says that a person goes on without damaged lines in this run.
func (a *app) mends() bool { return a.held != nil && len(a.held.lost) > 0 }

// setAsideForMending puts the whole old journal and the states that no line names any more into the directory for what
// cannot be trusted. It returns the words for the new line. Nothing that was there is lost, whatever happens next.
func (a *app) setAsideForMending() (string, error) {
	place, err := a.config.keepAside(a.config.State.Journal, a.held.old)
	if err != nil {
		return "", err
	}
	words := damagedLines(a.held.lost) + "; the whole old journal is " + place
	fmt.Fprintln(a.out, words)
	names, err := a.unnamed()
	if err != nil {
		return "", err
	}
	for _, name := range names {
		data, _ := a.config.readOwn(a.config.State.Good, name) // if it can still be read
		if place, err = a.config.setAside(name); err != nil {
			return "", err
		}
		fmt.Fprintf(a.out, "No line of the journal names %s any more; the file is now %s\n", name, place)
		one, _ := decodeState(data)
		for _, function := range slices.Sorted(maps.Keys(one.Functions)) {
			if until := one.Functions[function].KeepUntil; until.After(time.Now()) {
				fmt.Fprintf(a.out, "In it, function %s had to stay until %s\n", function, until)
			}
		}
	}
	return words, nil
}

// unnamed returns the states that no line of the journal names. One that is not finished is none.
func (a *app) unnamed() ([]string, error) {
	named := map[string]bool{}
	for _, line := range goodLines(a.held.records) {
		named[a.config.goodFile(line.Deploy)] = true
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

// endDraft writes the lines of this run behind the others, or puts the new journal into the place of a damaged one, as a
// whole.
func (a *app) endDraft() error {
	one := a.held
	if a.mends() {
		if err := a.replaceFile(a.config.State.Journal, append(bytes.Join(one.lines, []byte("\n")), '\n')); err != nil {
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
