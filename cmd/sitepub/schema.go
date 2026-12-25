package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"regexp"
	"slices"
)

// A schema has the part of JSON Schema that tools/settings.py understands, too. An unknown keyword is refused, so no
// rule of a schema is skipped silently.
type schema struct {
	Dialect     string             `json:"$schema"`
	Title       string             `json:"title"`
	Description string             `json:"description"`
	Type        string             `json:"type"`
	Properties  map[string]*schema `json:"properties"`
	Required    []string           `json:"required"`
	Additional  json.RawMessage    `json:"additionalProperties"`
	Items       *schema            `json:"items"`
	MinItems    int                `json:"minItems"`
	Minimum     float64            `json:"minimum"`
	Pattern     string             `json:"pattern"`
}

func strict(data []byte, into any) error {
	if err := repeated(json.NewDecoder(bytes.NewReader(data))); err != nil {
		return err
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	return decoder.Decode(into)
}

// repeated refuses a key that stands twice in one object: a reader and a program could take different ones.
func repeated(decoder *json.Decoder) error {
	open, err := decoder.Token()
	if err != nil {
		return err
	}
	seen := map[json.Token]bool{}
	for decoder.More() && (open == json.Delim('{') || open == json.Delim('[')) {
		if open == json.Delim('{') {
			key, err := decoder.Token()
			if err != nil {
				return err
			}
			if seen[key] {
				return refuse("Repeated key: %v", key)
			}
			seen[key] = true
		}
		if err := repeated(decoder); err != nil {
			return err
		}
	}
	if len(seen) > 0 || open == json.Delim('{') || open == json.Delim('[') {
		_, err = decoder.Token()
	}
	return err
}

// loadChecked reads a JSON file into a value, after a check against a schema file.
func loadChecked(file, schemaFile string, into any) error {
	rules, err := os.ReadFile(schemaFile)
	if err != nil {
		return refuse("cannot read the schema: %v", err)
	}
	var root schema
	if err := strict(rules, &root); err != nil {
		return refuse("invalid schema %s: %v", schemaFile, err)
	}
	data, err := os.ReadFile(file)
	if err != nil {
		return refuse("cannot read the configuration: %v", err)
	}
	var value any
	if err := json.Unmarshal(data, &value); err != nil {
		return refuse("invalid configuration %s: %v", file, err)
	}
	if err := root.check(value, "configuration"); err != nil {
		return err
	}
	if err := strict(data, into); err != nil {
		return refuse("invalid configuration %s: %v", file, err)
	}
	return nil
}

func (s *schema) check(value any, at string) error {
	wrong := refuse("%s must be of type %s", at, s.Type)
	switch s.Type {
	case "string":
		text, ok := value.(string)
		if !ok {
			return wrong
		}
		if rule, err := regexp.Compile("(?s)" + s.Pattern); err != nil || s.Pattern == "" || !rule.MatchString(text) {
			return refuse("Unexpected value: %s is %q", at, text)
		}
	case "integer":
		number, ok := value.(float64)
		if !ok || number != float64(int(number)) {
			return wrong
		}
		if number < s.Minimum {
			return refuse("Too small: %s", at)
		}
	case "array":
		list, ok := value.([]any)
		if !ok {
			return wrong
		}
		if len(list) < s.MinItems {
			return refuse("Too few entries: %s", at)
		}
		for i, item := range list {
			if err := s.Items.check(item, fmt.Sprintf("%s[%d]", at, i)); err != nil {
				return err
			}
		}
	case "object":
		fields, ok := value.(map[string]any)
		if !ok {
			return wrong
		}
		for _, name := range s.Required {
			if _, ok := fields[name]; !ok {
				return refuse("Missing key: %s.%s", at, name)
			}
		}
		for _, name := range slices.Sorted(maps.Keys(fields)) {
			rule := s.Properties[name]
			if rule == nil {
				if string(s.Additional) == "false" {
					return refuse("Unknown key: %s.%s", at, name)
				}
				rule = &schema{}
				if err := strict(s.Additional, rule); err != nil {
					return refuse("invalid schema for %s: %v", at, err)
				}
			}
			if err := rule.check(fields[name], at+"."+name); err != nil {
				return err
			}
		}
	default:
		return refuse("the schema has the unknown type %q for %s", s.Type, at)
	}
	return nil
}
