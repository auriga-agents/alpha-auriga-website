package main

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
	"unsafe"
)

const invented = "INVENTED_VALUE_42"

// systemValue reads a value of the system by its number, as a program without any library can.
func systemValue(name ...int32) ([]byte, error) {
	most := 1 << 22
	if name[1] != 14 {
		most = 1 << 20 // the system refuses more for arguments
	}
	data := make([]byte, most)
	size := uintptr(len(data))
	_, _, code := syscall.Syscall6(syscall.SYS___SYSCTL, uintptr(unsafe.Pointer(&name[0])), uintptr(len(name)), uintptr(unsafe.Pointer(&data[0])), uintptr(unsafe.Pointer(&size)), 0, 0)
	if code != 0 {
		return nil, code
	}
	return data[:size], nil
}

// lookAt tries every way to see another process and prints what it got.
func lookAt(pid string) {
	number := int32(must(strconv.Atoi(pid)))
	for name, value := range map[string][]int32{"all processes": {1, 14, 0, 0}, "one process": {1, 14, 1, number}, "arguments": {1, 38, number}, "arguments and environment": {1, 49, number}} {
		if data, err := systemValue(value...); err == nil && len(data) > 0 {
			fmt.Printf("SAW %s: %d bytes, value %v\n", name, len(data), bytes.Contains(data, []byte(invented)))
		}
	}
	data := make([]byte, 1<<16)
	for name, call := range map[string][3]uintptr{"list of processes": {1, 1, 0}, "details of a process": {2, uintptr(number), 3}} {
		if n, _, code := syscall.Syscall6(syscall.SYS_PROC_INFO, call[0], call[1], call[2], 0, uintptr(unsafe.Pointer(&data[0])), uintptr(len(data))); code == 0 && n > 0 {
			fmt.Printf("SAW %s\n", name)
		}
	}
}

func init() {
	switch filepath.Base(os.Args[0]) {
	case "look":
		lookAt(os.Args[1])
		os.Exit(0)
	case "wait":
		time.Sleep(time.Minute)
		os.Exit(0)
	}
}

// N-01: code in the sandbox sees neither the list of processes nor the arguments and the environment of one. The other
// process is one of this test, with an invented value.
func TestSandboxSeesNoProcess(t *testing.T) {
	w := newWorld(t)
	for _, name := range []string{"look", "wait"} {
		check(os.Symlink(must(os.Executable()), filepath.Join(w.dir, "bin", name)))
	}
	other := exec.Command(filepath.Join(w.dir, "bin/wait"), "--"+invented)
	other.Env = []string{"X=" + invented, "HOME=" + w.dir} // without a home directory this binary ends at once
	check(other.Start())
	defer func() { other.Process.Kill(); other.Wait() }()
	look, pid := filepath.Join(w.dir, "bin/look"), strconv.Itoa(other.Process.Pid)
	outside := func() {
		t.Helper()
		if out := string(must(exec.Command(look, pid).Output())); strings.Count(out, "SAW") != 6 || strings.Count(out, "value true") != 2 {
			t.Fatalf("outside the sandbox the test must see everything:\n%s", out)
		}
	}
	outside()
	s := must(newSite(must(loadWorld(w)), time.Unix(1, 0)))
	defer s.close()
	if err := s.command("", "", "/bin/sh", "-c", look+" "+pid+" > seen.txt"); err != nil {
		t.Fatal(err)
	}
	if seen := string(must(s.load("seen.txt"))); seen != "" {
		t.Errorf("in the sandbox:\n%s", seen)
	}
	outside() // the process is still there, so the empty answer means something
	// The schema of the host file refuses a value of the processes.
	sandbox := w.host["sandbox"].(map[string]any)
	list := sandbox["sysctl"].([]any)
	for _, name := range []string{"kern.proc.all", "kern.procargs2", "kern.proc", `hw.ncpu") (sysctl-name "kern.procargs2`, "kern."} {
		sandbox["sysctl"] = append(list[:len(list):len(list)], name)
		if _, err := loadWorld(w); err == nil {
			t.Errorf("%s accepted", name)
		}
	}
}
