package config

import (
	"elichika/log"

	"context"
	"os"
	"os/exec"
	"runtime"
	"strings"
	"time"
)

// the timezone that Go found for this device when the program was started
var startLocation = time.Local

var androidGetpropPath = "/system/bin/getprop"

// The timezone setting is used for everything that changes with the day. Empty means the timezone of the
// device. This can be done more than once, so it must not depend on the timezone that was used before.
func setTimeZone(name string) error {
	location := startLocation
	if name == "" {
		location = deviceLocation()
	} else if name != "Local" {
		var err error
		location, err = time.LoadLocation(name)
		if err != nil {
			return err
		}
	}
	time.Local = location
	return nil
}

// Go doesn't look for the timezone on Android and iOS, there it's always UTC. A Linux build in Termux
// doesn't find it either, because it looks for /etc/localtime.
func deviceLocation() *time.Location {
	if !isAndroid() && runtime.GOOS != "ios" {
		return startLocation
	}
	names := []string{strings.TrimPrefix(os.Getenv("TZ"), ":")}
	if names[0] == "" && isAndroid() {
		names = append(names, androidTimeZone())
	}
	for _, name := range names {
		if name == "" {
			continue
		}
		location, err := time.LoadLocation(name)
		if err == nil {
			return location
		}
		log.Println("The timezone of the device is unknown:", name)
	}
	if runtime.GOOS == "ios" {
		// this is where the C library of iOS reads it
		data, err := os.ReadFile("/var/db/timezone/localtime")
		if err == nil {
			location, err := time.LoadLocationFromTZData("Local", data)
			if err == nil {
				return location
			}
		}
	}
	return startLocation
}

func androidTimeZone() string {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	command := exec.CommandContext(ctx, androidGetpropPath, "persist.sys.timezone")
	command.WaitDelay = time.Second
	output, err := command.Output()
	if err != nil {
		log.Println("Can't read the timezone of the device:", err)
		return ""
	}
	return strings.TrimSpace(string(output))
}
