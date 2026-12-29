// Command sitepub publishes selected pages of the website and leaves every other file as it is.
// See DEPLOYER-DESIGN.md for the rules.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"slices"
	"strings"
)

const usage = `Usage: sitepub COMMAND [options]

  plan     --commit SHA (--page FILE ... | --scope NAME)                  show what would change
  plan     --functions                                                  the same for the approved functions, without pages
  draft    (as plan) --confirm PRINT                                    send exactly that plan as a draft; nothing goes live
  publish  (as plan) --confirm PRINT                                    send exactly that plan
  check    [--all]                                                      open the published files
  rollback                                                              restore the deploy before the last release
  resolve  --live DEPLOY [--as-served] [--back-despite FUNCTION ...]     accept the live deploy after a person looked at it
           [--mend-journal] [--new-journal] [--clock-is-right]
  adopt    --live DEPLOY                                                the same for one that no program has kept a state of
  watch    --scope NAME [--publish]                                     one automatic pass, a dry run by default

plan, draft, publish and rollback take --back-despite FUNCTION: this run may take or keep a way back that is not allowed
for this function. The journal names it. resolve --as-served accepts the live deploy also if it is not what was planned, and
its --back-despite a function that is live and not approved any more, or missing before its time. --mend-journal goes on
without the damaged lines of the journal, --new-journal with a new one that has only the lines that still count, and
--clock-is-right despite a line with a time in the future.

Every command needs --config FILE (the committed settings) and --host FILE (the private file of this computer).
`

// Exit codes. Everything except 0 and exitBusy needs attention.
const (
	exitRefused = 1 // nothing was sent
	exitUsage   = 2
	exitAlarm   = 3  // something was sent, and a person has to look; watch is stopped, except after a draft by hand
	exitBusy    = 75 // another release is running
)

type list []string

func (l *list) String() string     { return strings.Join(*l, " ") }
func (l *list) Set(s string) error { *l = append(*l, s); return nil }

func main() { os.Exit(command(os.Args[1:], os.Stdout, os.Stderr)) }

func command(args []string, out, errs io.Writer) int {
	err := dispatch(args, out, errs)
	var known alarm
	switch {
	case err == nil:
		return 0
	case errors.Is(err, flag.ErrHelp):
		fmt.Fprint(errs, usage)
		return exitUsage
	case errors.Is(err, errBusy):
		fmt.Fprintf(errs, "Busy: %v\n", err)
		return exitBusy
	case errors.As(err, &known):
		fmt.Fprintf(errs, "ALARM: %v\n", err)
		return exitAlarm
	}
	fmt.Fprintf(errs, "Refused: %v\n", err)
	return exitRefused
}

// shorten cuts a long message, for example one with the output of a child process. An alarm stays an alarm.
func shorten(err error, limit int) error {
	var known alarm
	if err == nil || len(err.Error()) <= limit || errors.Is(err, errBusy) {
		return err
	}
	text := strings.ToValidUTF8(err.Error()[:limit], "") + " …"
	if errors.As(err, &known) {
		return alarm{text}
	}
	return refusal{text}
}

func dispatch(args []string, out, errs io.Writer) (err error) {
	if len(args) == 0 {
		return flag.ErrHelp
	}
	name := args[0]
	flags := flag.NewFlagSet(name, flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	file := flags.String("config", "", "")
	host := flags.String("host", "", "")
	var s selection
	var confirm, named string
	var all, send, functions bool
	var word word
	var despite list
	if slices.Contains([]string{"plan", "draft", "publish", "rollback", "resolve"}, name) {
		flags.Var(&despite, "back-despite", "")
	}
	switch name {
	case "plan", "draft", "publish":
		flags.BoolVar(&functions, "functions", false, "")
		flags.StringVar(&s.commit, "commit", "", "")
		flags.Var((*list)(&s.pages), "page", "")
		flags.StringVar(&s.scope, "scope", "", "")
		if name != "plan" {
			flags.StringVar(&confirm, "confirm", "", "")
		}
	case "check":
		flags.BoolVar(&all, "all", false, "")
	case "watch":
		flags.StringVar(&s.scope, "scope", "", "")
		flags.BoolVar(&send, "publish", false, "")
	case "rollback":
	case "resolve", "adopt":
		flags.StringVar(&named, "live", "", "")
		if name == "resolve" {
			flags.BoolVar(&word.asServed, "as-served", false, "")
			flags.BoolVar(&word.mends, "mend-journal", false, "")
			flags.BoolVar(&word.anew, "new-journal", false, "")
			flags.BoolVar(&word.clock, "clock-is-right", false, "")
		}
	default:
		return flag.ErrHelp
	}
	if err := flags.Parse(args[1:]); err != nil || flags.NArg() > 0 {
		return errors.Join(flag.ErrHelp, err)
	}
	if len(despite) > 1 && name != "resolve" || *file == "" || *host == "" || name == "watch" && s.scope == "" || (name == "publish" || name == "draft") && !sha256Rule.MatchString(confirm) ||
		functions && (s.commit != "" || len(s.pages) > 0 || s.scope != "") ||
		(name == "resolve" || name == "adopt") && !deployRule.MatchString(named) {
		return flag.ErrHelp
	}
	c, err := loadConfig(*file, *host)
	if err != nil {
		return err
	}
	defer func() { err = shorten(err, c.Limits.Message) }()
	writes := name == "publish" || name == "draft" || name == "rollback" || send
	a := &app{config: c, web: webClient(c.Times.Request.Duration), out: out, despite: despite}
	// A stopped watch does nothing at all, not even read the token.
	if name != "watch" {
		if a.netlify, err = connect(c, writes); err != nil {
			return err
		}
	}
	if writes || name == "resolve" || name == "adopt" {
		release, err := a.lock()
		if err != nil {
			return err
		}
		defer release()
	}
	anew := false
	if name != "watch" {
		if anew, err = a.measure(word.anew, name == "rollback"); err != nil {
			return err
		}
	}
	if name == "resolve" {
		if err := a.beginDraft(word, anew); err != nil {
			return err
		}
	}
	if name != "watch" {
		if err := a.know(); err != nil {
			return err
		}
	}
	planned := func() (*plan, error) {
		if functions {
			return a.planFunctions()
		}
		return a.plan(s)
	}
	switch name {
	case "plan":
		p, err := planned()
		if err != nil {
			return err
		}
		a.show(p)
		return nil
	case "draft", "publish":
		if name == "publish" { // a draft closes no release
			if err := a.settle(); err != nil {
				return err
			}
		}
		p, err := planned()
		if err != nil {
			return err
		}
		if p.Print != confirm {
			return refuse("the plan is now %s, not the confirmed one; run plan again", p.Print)
		}
		if name == "draft" {
			_, err := a.draft(p)
			return err
		}
		return a.publish(p)
	case "check":
		return a.checkPublic(all)
	case "rollback":
		return a.rollback()
	case "resolve":
		return a.resolve(named, word)
	case "adopt":
		return a.adopt(named)
	}
	return a.watch(s.scope, send)
}
