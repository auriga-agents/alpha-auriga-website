package main

import (
	"regexp"
	"strings"
)

// The metadata of an ordinary page is read by this small part of YAML: plain keys, one value per line, lists with "- "
// and text blocks with "|". Quotes, anchors, tags, comments and flow collections have no special meaning here. They can
// only be part of a value, and the configuration has a pattern for the values of every key.

var metadataEntry = regexp.MustCompile(`^( *)(- )?(?:([a-z][a-z0-9-]*):(?: (\S.*))?|(\S.*))$`)

// A level is one mapping or list of the block. Its path names the keys above it; a list adds "[]".
type level struct {
	indent int
	path   string
	list   bool
	seen   map[string]bool
}

func indentOf(line string) int { return len(line) - len(strings.TrimLeft(line, " ")) }

// checkMetadata refuses every key and every form of a value that the configuration does not name.
func (c *config) checkMetadata(block string) error {
	accept := func(path, value string) error {
		if rule, known := c.PageMetadata[path]; !known || !rule.MatchString(value) {
			return refuse("metadata %s: %q is not allowed", path, value)
		}
		return nil
	}
	lines := strings.Split(block, "\n")
	levels := []level{{seen: map[string]bool{}}}
	open := "" // a key without a value: the next line must be below it
	below := 0
	for i := 0; i < len(lines); i++ {
		m := metadataEntry.FindStringSubmatch(lines[i])
		if m == nil {
			return refuse("unexpected metadata line %q", lines[i])
		}
		indent, dash, key, value, item := len(m[1]), m[2] != "", m[3], m[4], m[5]
		if open != "" {
			if indent <= below {
				return refuse("metadata %s has no value", open)
			}
			levels = append(levels, level{indent, open, dash, map[string]bool{}})
			open = ""
		}
		for len(levels) > 1 && levels[len(levels)-1].indent > indent {
			levels = levels[:len(levels)-1]
		}
		at := levels[len(levels)-1]
		if at.indent != indent || at.list != dash {
			return refuse("unexpected metadata line %q", lines[i])
		}
		if dash {
			at = level{indent + len(m[2]), at.path + "[]", false, map[string]bool{}}
			if key == "" {
				if err := accept(at.path, item); err != nil {
					return err
				}
				continue
			}
			levels = append(levels, at)
		}
		if key == "" || at.seen[key] {
			return refuse("unexpected or repeated metadata line %q", lines[i])
		}
		at.seen[key] = true
		path := strings.TrimPrefix(at.path+"."+key, ".")
		if value == "" {
			open, below = path, at.indent
			continue
		}
		if value == "|" {
			for first := i + 1; i+1 < len(lines) && indentOf(lines[i+1]) > at.indent; i++ {
				if indentOf(lines[i+1]) < indentOf(lines[first]) {
					return refuse("unexpected metadata line %q", lines[i+1])
				}
				value += "\n" + lines[i+1][indentOf(lines[first]):]
			}
		}
		if err := accept(path, value); err != nil {
			return err
		}
	}
	if open != "" {
		return refuse("metadata %s has no value", open)
	}
	return nil
}
