package log

import (
	"io"
	goLog "log"
	"regexp"
	"runtime/debug"
)

func Println(v ...any) {
	goLog.Println(v...)
}

func Printf(v ...any) {
	goLog.Printf(v[0].(string), v[1:]...)
}

func SetOutput(w io.Writer) {
	goLog.SetOutput(w)
}

var callArguments = regexp.MustCompile(`(?m)^([^\t\n].*)\([^()\n]*\)$`)

// withoutArguments removes the raw call arguments from a stack trace. They are only
// numbers and addresses, but one of the numbers is often the player's account.
func withoutArguments(stack string) string {
	return callArguments.ReplaceAllString(stack, "$1(...)")
}

// capturing panic is annoying, so we will just replace panic with our own
func Panic(errAny any) {
	Println(errAny)
	Println(withoutArguments(string(debug.Stack())))
	panic(errAny)
}
