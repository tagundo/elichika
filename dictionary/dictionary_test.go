package dictionary_test

import (
	"elichika/config"
	"elichika/dictionary"
	"elichika/tests/gametest"

	"sync"
	"testing"
)

// Requests resolve texts at the same time. If the cache isn't protected, the Go
// runtime stops the whole process here, there is nothing that could be recovered.
func TestResolveFromSeveralRequests(t *testing.T) {
	gametest.RequireRuntime(t)
	texts := dictionary.Dictionary{}
	texts.Init(config.GlMasterdataPath, "en")
	t.Cleanup(func() {
		for _, engine := range texts.Dictionaries {
			engine.Close()
		}
	})
	// the runtime only notices some of the unprotected accesses, so there have to be a lot of them
	const textCount = 40000
	type row struct{ Id, Message string }
	rows := []row{}
	if err := texts.Dictionaries["k"].Table("m_dictionary").Cols("id", "message").Limit(textCount).Find(&rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != textCount {
		t.Fatalf("only %d texts to test with", len(rows))
	}

	cached := rows[0]
	texts.Resolve("k." + cached.Id)
	done := make(chan struct{})
	readers, writers := sync.WaitGroup{}, sync.WaitGroup{}
	for i := 0; i < 4; i++ {
		readers.Add(1)
		go func() {
			defer readers.Done()
			for {
				select {
				case <-done:
					return
				default:
				}
				for n := 0; n < 1000; n++ {
					if texts.Resolve("k."+cached.Id) != cached.Message {
						t.Error("wrong text for ", cached.Id)
						return
					}
				}
			}
		}()
	}
	for i := 0; i < 4; i++ {
		writers.Add(1)
		go func(part []row) {
			defer writers.Done()
			for _, text := range part {
				if got := texts.Resolve("k." + text.Id); got != text.Message {
					t.Errorf("%s is %q, want %q", text.Id, got, text.Message)
				}
			}
		}(rows[i*textCount/4 : (i+1)*textCount/4])
	}
	writers.Wait()
	close(done)
	readers.Wait()
}
