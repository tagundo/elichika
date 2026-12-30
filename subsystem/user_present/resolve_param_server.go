package user_present

import (
	"elichika/client"
	"elichika/generic"
	"elichika/userdata"

	"strings"
)

func resolveParamServer(session *userdata.Session, text generic.Nullable[client.LocalizedText]) generic.Nullable[client.LocalizedText] {
	resolved := session.Gamedata.Dictionary.ResolveServerLocalizedText(text)
	if resolved.Value.DotUnderText == strings.ReplaceAll(text.Value.DotUnderText, " ", "") {
		// there is no key in it, so it's a finished text like the title of a tower, and that must keep its spaces
		return text
	}
	return resolved
}
