package i18n

// Strings of the SIFAC stages admin page (webui/admin/sifac_stages.go), merged into tables.
var sifacStageTables = map[string]map[string]string{
	"ko": {
		"SIFAC stages": "SIFAC 스테이지",
		"Choose the stage each installed SIFAC MV plays. Own stage is the stage the MV was installed with.":                                                             "설치한 SIFAC MV마다 어떤 스테이지에서 재생할지 고릅니다. '원래 스테이지'는 MV를 설치할 때의 스테이지입니다.",
		"Only stages with a build of the song that passed every check are offered. A choice applies when the server restarts; the game then downloads that stage once.": "그 곡으로 만든 빌드가 모든 검사를 통과한 스테이지만 보입니다. 고른 스테이지는 서버를 다시 시작하면 적용되고, 게임이 그 스테이지를 한 번 내려받습니다.",
		"No installed MV has another stage in this build.": "이 빌드에는 설치한 MV에 쓸 수 있는 다른 스테이지가 없습니다.",
		"MV":                                     "MV",
		"Now":                                    "지금",
		"Stage":                                  "스테이지",
		"Own stage":                              "원래 스테이지",
		"changes after a restart":                "다시 시작하면 바뀜",
		"Built for another version of this MV: ": "이 MV의 다른 버전용 빌드: ",
		"Save":                                   "저장",
		"Choose an MV.":                          "MV를 고르세요.",
		"The choice was not saved: ":             "저장하지 못했습니다: ",
		"This stage is not offered for this MV.": "이 MV에는 이 스테이지를 고를 수 없습니다.",
		"Saved. Restart the server to apply it.": "저장했습니다. 서버를 다시 시작하면 적용됩니다.",
	},
	"ja": {
		"SIFAC stages": "SIFAC ステージ",
		"Choose the stage each installed SIFAC MV plays. Own stage is the stage the MV was installed with.":                                                             "インストールした SIFAC MV ごとに再生するステージを選びます。「元のステージ」は MV をインストールしたときのステージです。",
		"Only stages with a build of the song that passed every check are offered. A choice applies when the server restarts; the game then downloads that stage once.": "その曲のビルドがすべての検査に合格したステージだけが表示されます。選んだステージはサーバーの再起動後に適用され、ゲームがそのステージを一度ダウンロードします。",
		"No installed MV has another stage in this build.": "このビルドには、インストールした MV で使える別のステージがありません。",
		"MV":                                     "MV",
		"Now":                                    "現在",
		"Stage":                                  "ステージ",
		"Own stage":                              "元のステージ",
		"changes after a restart":                "再起動後に変わります",
		"Built for another version of this MV: ": "この MV の別バージョン用のビルド: ",
		"Save":                                   "保存",
		"Choose an MV.":                          "MV を選んでください。",
		"The choice was not saved: ":             "保存できませんでした: ",
		"This stage is not offered for this MV.": "この MV ではこのステージを選べません。",
		"Saved. Restart the server to apply it.": "保存しました。サーバーを再起動すると適用されます。",
	},
}

func init() {
	for lang, entries := range sifacStageTables {
		for text, translated := range entries {
			if _, present := tables[lang][text]; !present {
				tables[lang][text] = translated
			}
		}
	}
}
