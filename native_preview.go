//go:build !embedded

package main

import (
	"context"
	"elichika/config"
	"elichika/locale"
	"elichika/managementmode"
	"elichika/nativepreview"
	"elichika/router"
	"elichika/subsystem/user_account"
	"elichika/userdata"
	"elichika/userdata/database"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
)

func previewAccount(userID int32) (database.UserAuthentication, error) {
	auth := database.UserAuthentication{}
	exists, err := userdata.Engine.Table("u_authentication").Where("user_id = ?", userID).Get(&auth)
	if err != nil {
		return auth, err
	}
	if !exists {
		// Account creation commits the status row first and the game data and
		// credentials together afterwards. Discard only an interrupted status
		// row for the reserved ID in this private account database.
		if _, err := userdata.Engine.Exec("DELETE FROM u_status WHERE user_id = ?", userID); err != nil {
			return auth, err
		}
		ctx, _ := gin.CreateTestContext(nil)
		ctx.Set("gamedata", locale.Locales["en"].Gamedata)
		ctx.Set("dictionary", locale.Locales["en"].Dictionary)
		user_account.CreateNewAccount(ctx, userID, "")
		exists, err = userdata.Engine.Table("u_authentication").Where("user_id = ?", userID).Get(&auth)
		if err != nil {
			return auth, err
		}
	}
	if !exists || len(auth.AuthorizationKey) != 32 || auth.AuthorizationCount < 0 {
		return auth, errors.New("native MV preview account is incomplete")
	}
	return auth, nil
}

func serveNativePreview() error {
	defer managementmode.Release()
	runtime := config.NativePreview
	parentGone := runtime.FinishStartup()
	select {
	case <-parentGone:
		return nil
	default:
	}
	if err := locale.Locales["en"].Gamedata.ValidateNativeMvPreviewLineup(runtime.Lineup); err != nil {
		return err
	}
	userdata.Init()
	gin.SetMode(gin.ReleaseMode)
	auth, err := previewAccount(runtime.UserID)
	defer clear(auth.AuthorizationKey)
	defer clear(auth.SessionKey)
	if err != nil {
		return err
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	defer listener.Close()
	*config.Conf.ServerAddress = listener.Addr().String()
	handoff := filepath.Join(runtime.Root, nativepreview.HandoffFile)
	defer os.Remove(handoff)
	err = runtime.WriteHandoff(listener.Addr().(*net.TCPAddr).Port, auth.AuthorizationCount, auth.AuthorizationKey)
	clear(auth.AuthorizationKey)
	clear(auth.SessionKey)
	if err != nil {
		return err
	}

	r := gin.New()
	userID := strconv.FormatInt(int64(runtime.UserID), 10)
	r.Use(gin.RecoveryWithWriter(io.Discard), func(ctx *gin.Context) {
		if ctx.Request.Host != listener.Addr().String() || ctx.GetHeader("Origin") != "" {
			ctx.AbortWithStatus(http.StatusForbidden)
			return
		}
		// The original account is provisioned internally. Game API calls
		// still pass the preexisting authorization or session HMAC check.
		if ctx.Request.Method == http.MethodPost && ctx.Query("u") != userID {
			ctx.AbortWithStatus(http.StatusForbidden)
			return
		}
		ctx.Next()
	})
	router.NativePreviewRouter(r)
	server := &http.Server{Handler: r, ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 30 * time.Second}
	finished := make(chan error, 1)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	defer signal.Stop(stop)
	go func() { finished <- server.Serve(listener) }()
	select {
	case err := <-finished:
		if err != http.ErrServerClosed {
			return err
		}
	case <-stop:
	case <-parentGone:
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	return server.Shutdown(ctx)
}
