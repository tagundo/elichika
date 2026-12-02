package upgrades

import (
	"database/sql"
	"fmt"

	"elichika/assetdata"
)

// Replace only the reviewed stock memberships, after the stock selection has
// been applied. Installed JP catalogs and custom GL catalogs keep their routes.
func compactGlobalSongPreview(tx *sql.Tx) error {
	packs := assetdata.GLPreviewPacks()
	for _, pack := range packs {
		var count int
		err := tx.QueryRow(`SELECT COUNT(*) FROM m_asset_package_mapping AS m JOIN metapack AS p USING (metapack_name)
			WHERE m.package_key = 'main' AND m.pack_name = ? AND m.metapack_name = ?
			AND m.metapack_offset = ? AND m.file_size = ? AND p.file_size = ?`,
			pack.Original, pack.Metapack, pack.Offset, pack.Size, pack.MetapackSize).Scan(&count)
		if err != nil || count != 1 {
			return err
		}
	}
	for _, pack := range packs {
		if _, err := tx.Exec(`INSERT INTO metapack (metapack_name, file_size, category)
			SELECT ?, ?, category FROM metapack WHERE metapack_name = ?`, pack.Name, pack.Size, pack.Metapack); err != nil {
			return err
		}
		if _, err := tx.Exec(`UPDATE m_asset_package_mapping SET metapack_name = ?, metapack_offset = 0
			WHERE package_key = 'main' AND pack_name = ?`, pack.Name, pack.Original); err != nil {
			return err
		}
		if _, err := tx.Exec(`DELETE FROM metapack WHERE metapack_name = ? AND NOT EXISTS
			(SELECT 1 FROM m_asset_package_mapping WHERE metapack_name = ?)`, pack.Metapack, pack.Metapack); err != nil {
			return err
		}
	}
	columns, err := jpGlobalColumns(tx, "main", "m_asset_package_mapping")
	if err != nil {
		return err
	}
	var count int64
	if err = tx.QueryRow("SELECT count(*) FROM m_asset_package_mapping WHERE package_key = 'main'").Scan(&count); err != nil {
		return err
	}
	if count == 0 {
		return fmt.Errorf("missing main package mappings")
	}
	return writeJPGlobalPackage(tx, jpGlobalMappingColumns([]jpGlobalTable{{name: "m_asset_package_mapping", columns: columns}}), "main", count)
}
