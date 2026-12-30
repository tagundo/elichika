//go:build elichika_inprocess

package iosbridge

import "elichika/handler/sifac_runtime"

// Pin the active data root until the SQLite transaction completes. This is
// called off the UIKit thread and never queues behind server initialization.
func FormationJSON(jp bool, live, slot, stage, expected int) string {
	if !service.operation.TryLock() {
		return `{"error":"busy"}`
	}
	defer service.operation.Unlock()
	if service.status().State != "ready" {
		return `{"error":"not_ready"}`
	}
	return encode(sifac_runtime.EmbeddedFormation(jp, live, slot, stage, expected))
}
