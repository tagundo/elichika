package upgrades

import (
	"os"
)

const liveQualityTable = "m_live_quality_setting"

// LiveQuality60FPS gives the two highest 3D qualities and the 2D quality their 60 FPS switch back.
//
// The historical SQL cleared the switch in every row. The client then runs a live or an MV at 30 fps in
// every quality unless the player turns on the refresh rate mode, which is off by default. Only the exact
// state that SQL left behind is changed: a table with any 60 FPS row, or one the owner has edited in
// Elichika (editRecord is the first-edit record of that editor), stays as it is.
func LiveQuality60FPS(databasePath, editRecord string) (int, error) {
	if _, err := os.Stat(editRecord); err == nil {
		return 0, nil
	} else if !os.IsNotExist(err) {
		return 0, err
	}
	database, err := openExisting(databasePath)
	if err != nil {
		return 0, err
	}
	defer database.Close()

	var columns int
	if err = database.QueryRow("SELECT COUNT(*) FROM pragma_table_info(?) WHERE name IN ('quality_mode', 'frame_rate_60fps')", liveQualityTable).Scan(&columns); err != nil {
		return 0, err
	}
	if columns != 2 {
		return 0, nil
	}
	var enabled bool
	const anyEnabled = "SELECT EXISTS(SELECT 1 FROM " + liveQualityTable + " WHERE frame_rate_60fps IS NOT 0)"
	// Checking before the write transaction leaves read-only and finished databases untouched.
	if err = database.QueryRow(anyEnabled).Scan(&enabled); err != nil || enabled {
		return 0, err
	}
	tx, err := database.Begin()
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	if err = tx.QueryRow(anyEnabled).Scan(&enabled); err != nil || enabled {
		return 0, err
	}
	result, err := tx.Exec("UPDATE " + liveQualityTable + " SET frame_rate_60fps = 1 WHERE quality_mode IN (10, 20, 50)")
	if err != nil {
		return 0, err
	}
	changed, err := result.RowsAffected()
	if err != nil || changed == 0 {
		return 0, err
	}
	return int(changed), tx.Commit()
}
