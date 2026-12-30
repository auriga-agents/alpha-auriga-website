package main

import (
	"archive/tar"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
	"time"
)

// Paths of the site have only these characters: no "..", no hidden files, no encodings.
var pathRule = regexp.MustCompile(`^[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*$`)

// Commits are named by their ID only.
var commitRule = regexp.MustCompile(`^[0-9a-f]{7,64}$`)

// checkPath refuses every unusual or special name. The path has no leading slash.
func (c *config) checkPath(p string) error {
	if len(p) > c.Limits.Path || !pathRule.MatchString(p) || c.Site.ForbiddenPaths.MatchString(p) {
		return refuse("unexpected path %q", p)
	}
	return nil
}

// checkSpelling refuses two paths that differ only in upper and lower case.
func checkSpelling(files map[string]string) error {
	seen := map[string]string{}
	for p := range files {
		lower := strings.ToLower(p)
		if other, ok := seen[lower]; ok {
			return refuse("%s and %s differ only in upper and lower case", min(p, other), max(p, other))
		}
		seen[lower] = p
	}
	return nil
}

// childEnv is the whole environment of a child process. Nothing of the caller's environment gets in by accident.
func childEnv(home string, extra ...string) []string {
	return append([]string{"PATH=" + os.Getenv("PATH"), "HOME=" + home, "LANG=en_US.UTF-8", "LC_ALL=en_US.UTF-8", "TZ=UTC"}, extra...)
}

// A runner starts child processes with a time limit.
type runner struct {
	limit, exit time.Duration
	input       string
	label       string // name for messages, if another program starts the child
	group       bool   // end everything that the child started; a process can leave the group, so nothing may count on it
}

func (r runner) run(dir string, env []string, name string, args ...string) ([]byte, error) {
	label := r.label
	if label == "" {
		label = filepath.Base(name)
	}
	ctx, cancel := context.WithTimeout(context.Background(), r.limit)
	defer cancel()
	cmd := exec.CommandContext(ctx, name, args...)
	cmd.Dir, cmd.Env, cmd.WaitDelay = dir, env, r.exit
	if r.group {
		cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
		end := func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
		cmd.Cancel = end
		defer func() {
			if cmd.Process != nil {
				end()
			}
		}()
	}
	if r.input != "" {
		cmd.Stdin = strings.NewReader(r.input)
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if ctx.Err() != nil {
		return nil, refuse("%s took longer than %s", label, r.limit)
	}
	if err != nil {
		return nil, refuse("%s failed: %v\n%s", label, err, strings.TrimSpace(stderr.String()))
	}
	return out, nil
}

type repository struct {
	dir string
	runner
}

func (r repository) git(args ...string) ([]byte, error) {
	home, _ := os.UserHomeDir()
	env := childEnv(home, "GIT_TERMINAL_PROMPT=0", "GIT_NO_REPLACE_OBJECTS=1", "GIT_OPTIONAL_LOCKS=0")
	return r.run(r.dir, env, "git", args...)
}

// resolve returns the full ID of a commit. Only hexadecimal IDs are accepted, no branch names.
func (r repository) resolve(commit string) (string, error) {
	if !commitRule.MatchString(commit) {
		return "", refuse("name the commit by its ID")
	}
	out, err := r.git("rev-parse", "--verify", "--quiet", "--end-of-options", commit+"^{commit}")
	if err != nil {
		return "", refuse("unknown commit %s", commit)
	}
	return strings.TrimSpace(string(out)), nil
}

// pushed fetches the branch and returns its head.
func (r repository) pushed(remote, branch string) (string, error) {
	if !pathRule.MatchString(remote) || !pathRule.MatchString(branch) {
		return "", refuse("invalid remote or branch in the configuration")
	}
	ref := "refs/remotes/" + remote + "/" + branch
	if _, err := r.git("fetch", "--quiet", "--no-tags", remote, "+refs/heads/"+branch+":"+ref); err != nil {
		return "", err
	}
	out, err := r.git("rev-parse", "--verify", ref+"^{commit}")
	return strings.TrimSpace(string(out)), err
}

// contains says whether a commit is in the history of another one. Its ID comes out of the journal: Git would take a value like
// --help for an option, and end well.
func (r repository) contains(head, commit string) (bool, error) {
	if !commitRule.MatchString(commit) {
		return false, refuse("the journal does not name a commit by its ID: %q", commit)
	}
	_, err := r.git("merge-base", "--is-ancestor", commit, head)
	var no refusal
	if errors.As(err, &no) && strings.HasPrefix(no.reason, "git failed: exit status 1\n") {
		return false, nil
	}
	return err == nil, err
}

// list returns the regular files below a path with their blob IDs. Links and submodules are refused.
func (r repository) list(commit, below string) (map[string]string, error) {
	args := []string{"--literal-pathspecs", "ls-tree", "-rz", commit}
	if below != "" {
		args = append(args, "--", below)
	}
	out, err := r.git(args...)
	if err != nil {
		return nil, err
	}
	files := map[string]string{}
	for _, entry := range strings.Split(strings.TrimSuffix(string(out), "\x00"), "\x00") {
		if entry == "" {
			continue
		}
		meta, name, _ := strings.Cut(entry, "\t")
		fields := strings.Fields(meta)
		if len(fields) != 3 || fields[1] != "blob" || fields[0] != "100644" && fields[0] != "100755" {
			return nil, refuse("not a regular file in Git: %q", name)
		}
		files[name] = fields[2]
	}
	return files, nil
}

func (r repository) blob(id string) ([]byte, error) { return r.git("cat-file", "blob", id) }

// blobs reads many files at once, by name.
func (r repository) blobs(files map[string]string) (map[string][]byte, error) {
	ids := slices.Compact(slices.Sorted(maps.Values(files)))
	r.input = strings.Join(ids, "\n") + "\n"
	out, err := r.git("cat-file", "--batch")
	if err != nil {
		return nil, err
	}
	byID := map[string][]byte{}
	for _, id := range ids {
		var name, kind string
		var size int
		head, rest, _ := bytes.Cut(out, []byte("\n"))
		if _, err := fmt.Sscan(string(head), &name, &kind, &size); err != nil || name != id || kind != "blob" || len(rest) <= size {
			return nil, refuse("Git returned something else than the file %s", id)
		}
		byID[id], out = rest[:size:size], rest[size+1:]
	}
	result := map[string][]byte{}
	for name, id := range files {
		result[name] = byID[id]
	}
	return result, nil
}

// tree returns the ID of a directory at a commit, or "" if it does not exist.
func (r repository) tree(commit, dir string) (string, error) {
	out, err := r.git("--literal-pathspecs", "ls-tree", "-z", commit, "--", dir)
	if fields := strings.Fields(string(out)); err == nil && len(fields) >= 3 {
		return fields[2], nil
	}
	return "", err
}

// export writes directories and files of a commit below dest, without the directories in except.
func (r repository) export(commit, dest string, paths, except []string) error {
	args := []string{"archive", "--format=tar", commit, "--"}
	for _, p := range paths {
		args = append(args, ":(literal)"+p)
	}
	for _, p := range except {
		args = append(args, ":(exclude,literal)"+strings.TrimSuffix(p, "/"))
	}
	data, err := r.git(args...)
	if err != nil {
		return err
	}
	for archive := tar.NewReader(bytes.NewReader(data)); ; {
		head, err := archive.Next()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		switch head.Typeflag {
		case tar.TypeDir, tar.TypeXGlobalHeader:
			continue
		case tar.TypeReg:
		default:
			return refuse("not a regular file in the website commit: %q", head.Name)
		}
		if !filepath.IsLocal(head.Name) {
			return refuse("unexpected path in the website commit: %q", head.Name)
		}
		content, err := io.ReadAll(archive)
		if err != nil {
			return err
		}
		if err := writeFile(filepath.Join(dest, head.Name), content, head.ModTime); err != nil {
			return err
		}
	}
}

func writeFile(name string, data []byte, modified time.Time) error {
	if err := os.MkdirAll(filepath.Dir(name), 0o700); err != nil {
		return err
	}
	if err := os.WriteFile(name, data, 0o600); err != nil {
		return err
	}
	return os.Chtimes(name, modified, modified)
}
