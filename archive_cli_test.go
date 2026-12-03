//go:build !embedded

package main

import (
	"reflect"
	"testing"

	"elichika/assetdata"
)

func TestArchiveCLIScopes(t *testing.T) {
	for _, item := range []struct {
		args    []string
		scope   string
		missing bool
	}{
		{nil, "both/both/all", false},
		{[]string{"gl"}, "gl/both/all", false},
		{[]string{"jp", "ios", "ja", "--missing"}, "jp/ios/ja", true},
		{[]string{"gl", "android", "ko", "--missing"}, "gl/android/ko", true},
	} {
		selection, missing, err := archiveScope(item.args)
		got := string(selection.Region) + "/" + string(selection.Platform) + "/" + string(selection.Language)
		if err != nil || got != item.scope || missing != item.missing {
			t.Fatalf("%v: got %s, missing=%t, error=%v", item.args, selection, missing, err)
		}
	}
	for _, args := range [][]string{{"other"}, {"both", "ios", "ja"}, {"--missing", "jp"}, {"gl", "", "all"}} {
		if _, _, err := archiveScope(args); err == nil {
			t.Fatalf("invalid Archive arguments accepted: %v", args)
		}
	}
}

func TestArchiveRequiredPlanUsesExactPreviewPinsAndKeepsIndependentParents(t *testing.T) {
	packs := assetdata.GLPreviewPacks()
	input := map[string]struct{}{"stock": {}, packs[0].Name: {}, packs[1].Name: {}, packs[0].Metapack: {}}
	plan := planArchiveRequirement(input)
	if want := []string{packs[0].Metapack, "stock"}; !reflect.DeepEqual(plan.Names, want) {
		t.Fatalf("whole names = %v, want %v", plan.Names, want)
	}
	if want := []string{packs[0].Metapack, packs[1].Metapack, "stock"}; !reflect.DeepEqual(plan.legacyNames(), want) {
		t.Fatalf("legacy names = %v, want %v", plan.legacyNames(), want)
	}
	for _, pin := range plan.Compact {
		p, found := assetdata.FindGLPreviewPack(pin.Name)
		if !found || p.Metapack != pin.Metapack || p.Size != pin.Size || p.Offset != pin.Offset ||
			p.MetapackSize != pin.MetapackSize || p.SHA256 != pin.SHA256 {
			t.Fatalf("plan pin does not match %q: %+v", pin.Name, pin)
		}
	}
	if len(plan.Compact) != len(packs) || len(input) != 4 {
		t.Fatalf("unexpected plan or mutated input: %+v, %v", plan, input)
	}
}
