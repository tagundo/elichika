package serverstate

// Notice is written by the server owner on the admin page and shown in the game.
// Ids are never used again after a notice is deleted (AUTOINCREMENT).
type Notice struct {
	Id        int32  `xorm:"pk autoincr 'id'"`
	Title     string `xorm:"'title'"`
	Text      string `xorm:"'text'"`
	CreatedAt int64  `xorm:"'created_at'"`
}

func init() {
	addTable("s_notice", Notice{}, nil)
	// these are texts of the owner and not a state that can be bad
	keptTables["s_notice"] = true
}
