//go:build elichika_inprocess

package sifac_runtime

import (
	"context"
	"errors"
	"time"
)

// The embedded game uses its own server instance, even when another
// installation is listening on the same machine. Never accept a client path.
func EmbeddedFormation(jp bool, live, slot, stage, expected int) any {
	r := region("")
	if jp {
		r = "jp"
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	a, err := change(ctx, r.master(), selection{live, slot, stage, expected})
	if err == nil {
		return a
	}
	if errors.Is(err, stale) {
		return struct {
			assignment
			Conflict bool `json:"conflict"`
		}{a, true}
	}
	code := "database"
	if errors.Is(err, invalid) {
		code = "assignment"
	}
	if errors.Is(err, context.DeadlineExceeded) {
		code = "busy"
	}
	result := map[string]any{"error": code}
	var sqlErr interface{ Code() int }
	if errors.As(err, &sqlErr) {
		result["sqlite"] = sqlErr.Code()
	}
	return result
}
