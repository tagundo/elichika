package clientdb

import (
	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/log"
)

// applySIFACStageLinks makes each installed SIFAC MV play the library stage chosen in the admin page
// (SIFAC stages), or its own stage (clientdb/upgrades/sifac_stage_links.go). It runs after every
// other catalog upgrade and before the client catalogs are published. Nothing is written while no
// song has a choice or a swapped stage.
func applySIFACStageLinks() {
	if err := assetdata.LoadPrivateSIFACStages(config.RootPath); err != nil {
		log.Println("WARNING: local SIFAC stages unavailable: ", err)
	}
	library := assetdata.ActiveSIFACStageLibrary()
	if _, problems := library.SongLinks(); len(problems) != 0 {
		for _, problem := range problems {
			log.Println("SIFAC stage library: ", problem)
		}
	}
	report, err := upgrades.SIFACStageLinks(config.AssetPath+"db/gl/", config.DataPath(upgrades.SIFACStageChoicesFile), library)
	if err != nil {
		// The transaction was rolled back: every MV keeps the stage it had, and a later start retries.
		log.Println("WARNING: SIFAC stage choices were not applied: ", err)
		return
	}
	for _, note := range report.Notes {
		log.Println("SIFAC stage: ", note)
	}
	if report.Applied+report.Restored != 0 {
		log.Printf("SIFAC stages: %d MVs set to a chosen stage, %d set back to their own stage\n", report.Applied, report.Restored)
	}
}
