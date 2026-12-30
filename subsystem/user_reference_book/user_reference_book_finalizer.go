package user_reference_book

import (
	"elichika/userdata"
)

func userReferenceBookFinalizer(session *userdata.Session) {
	for _, userReferenceBook := range session.UserModel.UserReferenceBookById.Map {
		// a new account already owns the books that the tutorial gives, and the client can save a book again
		if !userdata.GenericDatabaseExist(session, "u_reference_book", *userReferenceBook) {
			userdata.GenericDatabaseInsert(session, "u_reference_book", *userReferenceBook)
		}
	}
}

func init() {
	userdata.AddFinalizer(userReferenceBookFinalizer)
}
