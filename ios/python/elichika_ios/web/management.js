/* Unified app management. Shared editors keep their own pages and state. */
(function (global) {
  "use strict";
  var WORDS = {
    uiLabel:["Language","화면 언어","表示言語"], navigationLabel:["Management","관리 메뉴","管理メニュー"],
    temporaryFolderAccess:["This PlayCover installation grants access until macOS restarts. If access expires, choose the same asset library again; your files stay in place.","현재 PlayCover에서는 Mac을 재시동하면 폴더 접근 권한이 만료될 수 있습니다. 이때 같은 에셋 보관 폴더를 다시 선택하세요. 파일은 그대로 유지됩니다.","このPlayCoverではmacOSの再起動後にフォルダへのアクセスが失効する場合があります。同じ保管フォルダを再選択してください。ファイルはそのまま保持されます。"],
    activeFolder:["Currently in use","사용 중인 폴더","使用中のフォルダ"], pendingFolder:["After restarting the app","앱 재시작 후 사용할 폴더","アプリ再起動後のフォルダ"], libraryApplied:["This asset library is already in use.","현재 이 에셋 보관 폴더를 사용 중입니다.","このアセット保管フォルダを使用中です。"], libraryReplyInvalid:["The app did not confirm a valid asset folder. The active library has not changed.","앱에서 유효한 에셋 보관 폴더를 확인하지 못했습니다. 사용 중인 폴더는 변경되지 않았습니다.","有効なアセット保管フォルダを確認できませんでした。使用中のフォルダは変更されていません。"],
    home:["Server","서버","サーバー"], downloads:["Downloads","다운로드","ダウンロード"], appSettings:["App settings","앱 설정","アプリ設定"], serverSettings:["Server settings","서버 설정","サーバー設定"], legacyServerAdmin:["Open event selection, scheduling, game notices, unused-account cleanup and existing server administration","이벤트·예약·게임 공지·사용하지 않는 계정 정리 등 기존 서버 관리 열기","イベント選択・予約・ゲームのお知らせ・使われていないアカウントの整理など既存のサーバー管理を開く"], help:["Help","도움말","ヘルプ"], cancel:["Cancel","취소","キャンセル"], connecting:["Connecting…","연결 중…","接続中…"], restart:["Restart server","서버 다시 시작","サーバー再起動"], start:["Start server","서버 시작","サーバー開始"], stop:["Stop server","서버 중지","サーバー停止"], reload:["Reload state","상태 새로고침","状態を更新"],
    autoStop:["Automatic server stop (minutes)","서버 자동 종료 (분)","サーバー自動停止（分）"], autoStopInvalid:["Enter a whole number from 0 to 10080.","0~10080 사이의 정수를 입력하세요.","0〜10080の整数を入力してください。"], autoStopLeft:["Automatically stops in %d min.","%d분 뒤 자동 종료합니다.","%d分後に自動停止します。"], save:["Save","저장","保存"], shareLog:["Share log","기록 공유","ログを共有"],
    autoStopHelp:["0 disables the timer. Enter 1–10080 minutes. The countdown starts when the server starts, or when this setting changes while running. Costume installation pauses the timer; restarting starts a fresh countdown.","0은 자동 종료를 끕니다. 1~10080분을 입력하세요. 서버 시작 시 또는 실행 중 이 설정을 변경한 시점부터 셉니다. 의상 설치 중에는 일시 중지되며 재실행 후 다시 셉니다.","0で無効になります。1〜10080分を入力してください。サーバー起動時、または実行中に設定を変更した時から数えます。衣装のインストール中は一時停止し、再起動後に再び数えます。"],
    stopHelp:["Stopping the server does not close the game. Finish downloads and MV playback before maintenance.","서버를 중지해도 게임은 닫히지 않습니다. 점검 전에 게임 다운로드와 MV 재생을 마치세요.","サーバーを止めてもゲームは閉じません。メンテナンス前にダウンロードとMV再生を終了してください。"], console:["Console","콘솔","コンソール"], follow:["Follow new lines","새 줄 따라가기","新しい行を追跡"], clearView:["Clear view","화면 비우기","表示を消去"], logHelp:["Recent lines are kept in this view. Hidden pages stop polling.","최근 로그를 표시합니다. 화면이 숨겨지면 갱신을 멈춥니다.","最近のログを表示します。非表示の画面は更新を停止します。"],
    advanced:["Advanced maintenance","고급 작업","高度な作業"], advancedHelp:["These operations stop the server. Before resetting, make a backup with “Backup Database” in Server content and export your accounts with “Export account backup (.db)” in Accounts.","작업을 실행하면 서버가 멈춥니다. 초기화하기 전에 ‘서버 콘텐츠’의 ‘데이터베이스 백업’으로 백업을 만들고, ‘계정’ 화면의 ‘계정 백업 내보내기 (.db)’로 계정을 내보내세요.","作業を実行するとサーバーが停止します。初期化の前に「サーバーコンテンツ」の「データベースのバックアップ」でバックアップを作り、「アカウント」画面の「アカウントのバックアップを保存 (.db)」でアカウントを書き出してください。"], rebuild:["Rebuild master data","마스터 데이터 재빌드","マスターデータを再構築"], repairTraining:["Fix training trees","트레이닝 트리 복구","トレーニングツリーを修復"], reset:["Reset server and accounts","서버·계정 초기화","サーバーとアカウントを初期化"],
    filesUnit:["files","개 파일","ファイル"], gameData:["Game data","게임 데이터","ゲームデータ"], downloadHelp:["Only the selected region, platform and languages are downloaded. Existing matching files are reused; run again to resume missing files.","선택한 지역·플랫폼·언어의 자료만 받습니다. 기존 파일은 재사용하며, 다시 실행하면 누락분부터 이어 받습니다.","選択した地域・プラットフォーム・言語のデータだけを取得します。既存ファイルは再利用され、再実行すると不足分から再開します。"], region:["Region","지역","地域"], platform:["Game platform","게임 플랫폼","ゲームのプラットフォーム"], gameLanguage:["Game language","게임 언어","ゲーム言語"], bothRegions:["GL + JP","GL + JP","GL + JP"], bothPlatforms:["Android + iOS","Android + iOS","Android + iOS"], allLanguages:["All game languages","모든 게임 언어","すべてのゲーム言語"], source:["Download source","다운로드 출처","ダウンロード元"], downloadMissing:["Download missing game files","누락 게임 파일 받기","不足ゲームファイルを取得"], downloadAll:["Download selected data from archive.org","선택한 자료를 archive.org에서 받기","選択したデータをarchive.orgから取得"],
    archiveReady:["archive.org publication is available. Only missing files in the selected scope are transferred.","archive.org 자료를 사용할 수 있습니다. 선택 범위의 누락 파일만 받습니다.","archive.orgのデータを利用できます。選択範囲の不足ファイルだけを取得します。"], archivePending:["Archive publication is still being prepared. Use CDN or place existing packs in Elichika/packs.","Archive 게시 준비 중입니다. CDN을 이용하거나 기존 팩을 Elichika/packs에 넣으세요.","Archiveの公開は準備中です。CDNを使うか既存パックをElichika/packsに配置してください。"], cache:["CDN cache","CDN 캐시","CDNキャッシュ"], toggleCache:["Change cache setting","캐시 설정 변경","キャッシュ設定を変更"], cacheHelp:["The cache setting controls whether downloaded original files are saved locally. Installed mod files and existing local packs remain available.","CDN 캐시는 내려받은 원본 파일을 로컬에 보관할지 설정합니다. 설치한 모드와 기존 로컬 팩은 계속 사용할 수 있습니다.","CDNキャッシュは取得した元ファイルをローカルに保存するかを設定します。導入済みMODと既存ローカルパックは引き続き使えます。"], on:["On","켜짐","オン"], off:["Off","꺼짐","オフ"], unknown:["Not loaded","불러오지 않음","未読み込み"],
    loadSettings:["Load settings","설정 불러오기","設定を読み込む"], loadSettingsHelp:["Settings can be read while the server runs. Saving stops the server; start it again when ready.","설정은 서버 실행 중에도 읽을 수 있습니다. 저장하면 서버가 중지되므로 준비되면 다시 시작하세요.","設定はサーバーの実行中も読み込めます。保存するとサーバーが停止するので、準備ができたら再開してください。"], appLanguage:["Server interface language","서버 화면 언어","サーバー画面の言語"], systemLanguage:["System language","시스템 언어","システムの言語"], listen:["Server connections","서버 연결 범위","サーバーの接続範囲"], localOnly:["This device only","이 기기만","この端末のみ"], lan:["Allow devices on this Wi-Fi / LAN","같은 Wi-Fi·LAN의 다른 기기 허용","同じWi-Fi・LANの端末を許可"], lanHelp:["LAN sharing is off by default. Connect other clients to this device’s LAN address on port 8080. The integrated game continues to use 127.0.0.1.","LAN 공유의 기본값은 꺼짐입니다. 다른 클라이언트는 이 기기의 LAN 주소와 8080 포트로 연결하세요. 통합 게임은 계속 127.0.0.1을 사용합니다.","LAN共有は初期状態ではオフです。他のクライアントはこの端末のLANアドレスの8080番ポートに接続します。統合ゲームは引き続き127.0.0.1を使用します。"], cdnAddress:["Original game CDN address","원본 게임 CDN 주소","元ゲームのCDNアドレス"], cdnHelp:["Keep the original CDN here. Elichika provides installed mod files automatically and checks local packs before downloading missing originals.","여기에는 원본 CDN을 유지하세요. 설치한 모드는 Elichika에서 자동으로 제공하며, 누락 원본을 받기 전에 로컬 팩부터 확인합니다.","ここには元のCDNを設定します。導入済みMODはElichikaが自動配信し、不足した元データを取得する前にローカルパックを確認します。"], enableCache:["Save missing original files in the CDN cache","누락 원본 파일을 CDN 캐시에 저장","不足した元ファイルをCDNキャッシュに保存"], saveSettings:["Save settings","설정 저장","設定を保存"],
    assetFolder:["Asset library folder","에셋 보관 폴더","アセット保管フォルダ"], folderHelp:["Choose the asset library containing packs, extracted and modded, rather than packs itself. Close and reopen the app to apply a different library.","packs·extracted·modded가 들어 있는 에셋 보관 폴더를 선택하세요. packs 자체를 선택하지 마세요. 다른 보관 폴더를 적용하려면 앱을 완전히 종료하고 다시 여세요.","packs・extracted・moddedを含む保管フォルダを選択してください。packs自体は選択しないでください。別の保管先を適用するにはアプリを完全に終了して開き直してください。"], chooseLibrary:["Choose asset library folder","에셋 보관 폴더 선택","アセット保管フォルダを選択"], defaultLibrary:["Use app’s default asset folder","앱 기본 보관 폴더 사용","アプリの既定フォルダを使用"], folderLifetime:["Keep the external folder available. If access expires, select the same folder again; existing files are not moved or deleted.","외부 폴더를 계속 연결해 두세요. 접근 권한이 만료되면 같은 폴더를 다시 선택하세요. 기존 파일을 옮기거나 삭제하지 않습니다.","外部フォルダを利用できる状態にしてください。アクセス期限が切れたら同じフォルダを再選択します。既存ファイルは移動・削除しません。"],
    serverSettingsHelp:["The full server configuration is preserved. Change only the fields you need. Saving leaves the server stopped; start it again when ready.","전체 서버 설정을 유지합니다. 필요한 항목만 바꾸세요. 저장 후 서버는 중지 상태이므로 준비되면 다시 시작하세요.","すべてのサーバー設定を保持します。必要な項目だけを変更してください。保存後は停止したままなので、準備ができたら再開してください。"], settingsEmpty:["Load settings to edit the current server configuration.","설정을 불러오면 현재 서버 설정을 편집할 수 있습니다.","設定を読み込むと現在のサーバー設定を編集できます。"], discardChanges:["Discard unsaved changes","저장 전 변경 취소","未保存の変更を破棄"],
    appUISize:["UI size","UI 크기","UIサイズ"], uiSizeSmall:["Small","작음","小"],
    uiSizeSlightlySmall:["Slightly small","약간 작음","やや小"], uiSizeNormal:["Normal","보통","標準"],
    uiSizeSlightlyLarge:["Slightly large","약간 큼","やや大"], uiSizeLarge:["Large","큼","大"],
    quickGuide:["Guide","사용 안내","ガイド"], helpPanel:["The Elichika button starts visible. Hide it for MV playback; hold the upper-right corner for two seconds to reopen the combined server and game menu.","Elichika 버튼은 처음에 표시됩니다. MV 재생 중에는 숨길 수 있으며, 오른쪽 위를 2초 길게 누르면 서버·게임 통합 메뉴가 다시 열립니다.","Elichikaボタンは初回に表示されます。MV中は隠せます。右上を2秒間長押しするとサーバー・ゲーム統合メニューが再び開きます。"], helpFov:["Choose Game settings in the same menu to adjust FOV, orientation and intro speed.","같은 메뉴의 ‘게임 설정’에서 FOV·화면 방향·인트로 속도를 조절하세요.","同じメニューの「ゲーム設定」でFOV・画面の向き・イントロ速度を調整できます。"], helpFiles:["Place existing packs in this app’s Elichika/packs folder through Files or Finder. Large libraries can use the external-folder option.","파일 앱이나 Finder에서 이 앱의 Elichika/packs 폴더에 기존 팩을 넣으세요. 큰 보관 폴더는 외부 폴더 옵션으로 연결할 수 있습니다.","ファイルアプリやFinderで既存パックをこのアプリのElichika/packsに配置します。大きなライブラリには外部フォルダ設定を利用できます。"], helpEdits:["Finish game downloads and MV playback before installing mods or changing databases. Restart the game to load edited assets.","모드 설치나 데이터베이스 변경 전에 게임 다운로드·MV 재생을 마치세요. 편집한 에셋을 불러오려면 게임을 다시 시작하세요.","MOD導入やデータベース変更の前にダウンロード・MV再生を終了してください。編集したアセットの反映にはゲームの再起動が必要です。"], helpBackground:["iOS can suspend an app in the background. Keep this app open while downloading or serving other devices.","iOS는 백그라운드 앱을 일시 중단할 수 있습니다. 다운로드하거나 다른 기기에 서버를 제공하는 동안 이 앱을 열어 두세요.","iOSはバックグラウンドのアプリを一時停止する場合があります。ダウンロードや他の端末への配信中はこのアプリを開いておいてください。"], helpAccounts:["The integrated app’s local database is separate from the Mac server. Export and import accounts to move them.","통합 앱의 데이터베이스는 Mac 서버와 별개입니다. 계정을 옮길 때는 내보내기·가져오기를 사용하세요.","統合アプリのデータベースはMacサーバーとは別です。アカウントの移行にはエクスポート・インポートを使います。"], modPages:["Mod pages","모드 페이지","MODページ"], about:["About","정보","情報"], helpSigning:["SideStore installations require your own signature for the app and embedded frameworks.","SideStore로 설치할 때는 앱과 포함된 프레임워크를 본인의 서명으로 다시 서명해야 합니다.","SideStoreで導入する場合は、アプリと組み込みフレームワークを自分の署名で再署名してください。"],
    resetProgress:["Reset all account progress","모든 계정의 진행 상황 초기화","全アカウントの進行状況を初期化"],
    progressWarning:["The server stops and every account loses its progress. Logins and installed mods stay. Export accounts first.","서버를 중지하고 모든 계정의 진행 상황을 초기화합니다. 로그인 정보와 설치한 모드는 유지합니다. 먼저 계정을 내보내세요.","サーバーを停止し、全アカウントの進行状況を初期化します。ログインと導入済みMODは残ります。先にアカウントを保存してください。"],
    typeProgress:["Type RESET to erase progress for every account","모든 계정의 진행 상황을 지우려면 RESET을 입력하세요","全アカウントの進行状況を消去するにはRESETと入力してください"],
    typeReset:["Type RESET to erase the server data and accounts","서버 데이터와 계정을 초기화하려면 RESET을 입력하세요","サーバーデータとアカウントの初期化にはRESETと入力してください"], continue:["Continue","계속","続ける"], next:["Next","다음","次へ"], resetFinal:["Reset everything","전부 초기화","すべて初期化"], resetMatch:["Enter RESET exactly.","RESET을 정확히 입력하세요.","RESETと正確に入力してください。"], resetWarning:["This removes installed mods and restores the original server data, then resets account progress. Login credentials are retained. First make a backup with “Backup Database” in Server content and export your accounts with “Export account backup (.db)” in Accounts.","설치한 모드를 삭제하고 원래 서버 데이터로 되돌린 뒤 계정 진행도를 초기화합니다. 로그인 정보는 유지됩니다. 먼저 ‘서버 콘텐츠’의 ‘데이터베이스 백업’으로 백업을 만들고, ‘계정’ 화면의 ‘계정 백업 내보내기 (.db)’로 계정을 내보내세요.","導入済みMODを削除して元のサーバーデータに戻し、アカウントの進行状況を初期化します。ログイン情報は保持されます。先に「サーバーコンテンツ」の「データベースのバックアップ」でバックアップを作り、「アカウント」画面の「アカウントのバックアップを保存 (.db)」でアカウントを書き出してください。"], maintenanceConfirm:["The server will stop for this operation and remain stopped afterward. Finish game downloads and MV playback first.","이 작업을 위해 서버를 중지하며 완료 후에도 중지 상태로 유지됩니다. 먼저 게임 다운로드와 MV 재생을 마치세요.","この作業のためサーバーを停止し、完了後も停止したままになります。先にゲームのダウンロードとMV再生を終了してください。"],
    restarted:["Server restarted.","서버를 다시 시작했습니다.","サーバーを再起動しました。"],
    serverReady:["Server running","서버 실행 중","サーバー実行中"], serverStopped:["Server stopped","서버 중지됨","サーバー停止中"], serverStarting:["Server starting…","서버 시작 중…","サーバー起動中…"], serverFailed:["Server error","서버 오류","サーバーエラー"], queued:["Queued","대기 중","待機中"], running:["Running","실행 중","実行中"], done:["Complete","완료","完了"], error:["Failed","실패","失敗"], cancelled:["Cancelled","취소됨","キャンセル済み"], readSettings:["Reading settings","설정 읽는 중","設定の読み込み中"], saved:["Settings saved. Start the server when ready.","설정을 저장했습니다. 준비되면 서버를 시작하세요.","設定を保存しました。準備ができたらサーバーを開始してください。"], loaded:["Settings loaded.","설정을 불러왔습니다.","設定を読み込みました。"], restartLibrary:["The selected folder is saved for the next launch. The current session still uses the folder shown under Currently in use. Close and reopen the app to apply it.","다음 실행에 사용할 폴더를 저장했습니다. 현재는 ‘사용 중인 폴더’를 계속 사용합니다. 앱을 완전히 종료한 뒤 다시 열면 적용됩니다.","次回起動時のフォルダを保存しました。現在のセッションは「使用中のフォルダ」を使います。アプリを完全に終了して開き直すと適用されます。"], nativeUnavailable:["Open this page inside the integrated Elichika app to choose an external folder.","외부 폴더를 선택하려면 통합 Elichika 앱에서 이 화면을 여세요.","外部フォルダを選択するには統合Elichikaアプリでこの画面を開いてください。"], lostConnection:["Could not read the server state. Trying again automatically. If this stays, close the app completely and open it again.","서버 상태를 읽지 못했습니다. 자동으로 다시 시도하는 중입니다. 계속되면 앱을 완전히 종료한 뒤 다시 여세요.","サーバーの状態を読み取れませんでした。自動的に再試行しています。続く場合はアプリを完全に終了して開き直してください。"], truncatedLogs:["Earlier log lines are no longer in the server buffer.","이전 로그 일부는 서버 보관 범위를 벗어났습니다.","古いログの一部はサーバーの保持範囲外です。"], invalidConfig:["Enter a valid value for","올바른 값을 입력하세요:","正しい値を入力してください："], noConfig:["Load settings before saving.","저장 전에 설정을 불러오세요.","保存前に設定を読み込んでください。"], badResponse:["The server returned an invalid response.","서버 응답 형식이 올바르지 않습니다.","サーバーの応答形式が正しくありません。"], busy:["Finish or cancel the current operation first.","현재 작업을 마치거나 취소한 뒤 실행하세요.","現在の作業を完了またはキャンセルしてから実行してください。"],
    doneStartServer:["Finished. The server is stopped — press Start server before returning to the game.","작업을 마쳤습니다. 서버가 멈춰 있으니 게임으로 돌아가기 전에 ‘서버 시작’을 누르세요.","作業が完了しました。サーバーは停止中です。ゲームに戻る前に「サーバー開始」を押してください。"], statusUnknown:["Status unknown","상태 확인 안 됨","状態不明"], serverErrorHelp:["The server could not start. Press Start server again. If it keeps failing, close the app completely and open it again, or send the log with Share log.","서버를 시작하지 못했습니다. ‘서버 시작’을 다시 눌러 보세요. 계속 실패하면 앱을 완전히 종료한 뒤 다시 열거나, ‘기록 공유’로 기록을 보내 문의하세요.","サーバーを起動できませんでした。「サーバー開始」をもう一度押してください。続く場合はアプリを完全に終了して開き直すか、「ログを共有」でログを送ってください。"], defaultLibraryConfirm:["Switch back to the app’s own asset folder? Files in the current folder are not moved or deleted, but they will not be used after you reopen the app. You can choose the folder again later.","앱 기본 보관 폴더로 되돌릴까요? 지금 폴더의 파일은 옮기거나 지우지 않지만, 앱을 다시 연 뒤에는 사용하지 않습니다. 나중에 같은 폴더를 다시 선택할 수 있습니다.","アプリの既定フォルダに戻しますか？現在のフォルダのファイルは移動も削除もされませんが、アプリを開き直した後は使われません。後で同じフォルダを選び直せます。"],
    diagnose:["Find connection problems","연결 문제 찾기","接続の問題を確認"],setupDone:["Done","확인","完了"],
    viewReleases:["View releases","배포 목록 보기","リリース一覧"],
    firstSteps:["First-time setup steps","처음 설치 순서","はじめての設定手順"], step1:["Open Server. When it says “Server running”, the server is ready. If it is stopped, press Start server.","‘서버’ 화면에 ‘서버 실행 중’이 보이면 준비가 끝난 것입니다. 멈춰 있으면 ‘서버 시작’을 누르세요.","「サーバー」画面に「サーバー実行中」と出ていれば準備完了です。停止中なら「サーバー開始」を押してください。"], step2:["If you have no game files yet, get them in Downloads, or put your existing packs in this app’s Elichika/packs folder with the Files app.","게임 파일이 아직 없으면 ‘다운로드’에서 받거나, 파일 앱으로 이 앱의 Elichika/packs 폴더에 기존 팩을 넣으세요.","ゲームファイルがまだない場合は「ダウンロード」で取得するか、ファイルアプリでこのアプリのElichika/packsに既存パックを入れてください。"], step3:["Press Game at the top right. The game connects to this app’s server by itself.","오른쪽 위 ‘게임으로’를 누르면 게임이 열립니다. 게임은 이 앱 안의 서버에 자동으로 연결됩니다.","右上の「ゲームへ」を押すとゲームが開きます。ゲームはこのアプリ内のサーバーに自動で接続します。"], step4:["To come back here while playing, press the Elichika button. If you hid it, hold the upper-right corner.","게임 중에 이 화면으로 돌아오려면 ‘Elichika’ 버튼을 누르세요. 버튼을 숨겼다면 오른쪽 위를 길게 누르세요.","プレイ中にこの画面へ戻るには「Elichika」ボタンを押します。隠した場合は右上を長押ししてください。"],
    errBusy:["Another task is still running. Wait for it to finish, then try again.","다른 작업이 아직 진행 중입니다. 끝난 뒤 다시 시도하세요.","別の作業が実行中です。終わってからもう一度お試しください。"], errNotCancellable:["This task cannot be stopped midway. Please wait until it finishes.","이 작업은 중간에 멈출 수 없습니다. 끝날 때까지 기다려 주세요.","この作業は途中で止められません。完了までお待ちください。"], errNoActiveJob:["That task has already finished.","그 작업은 이미 끝났습니다.","その作業はすでに終了しています。"], errClosed:["The app is closing this screen. Open it again.","앱이 이 화면을 닫는 중입니다. 다시 열어 주세요.","アプリがこの画面を閉じています。開き直してください。"], errConfirm:["This task stops the server. Press the button again and confirm once more.","서버가 멈추는 작업입니다. 버튼을 다시 눌러 한 번 더 확인해 주세요.","サーバーが停止する作業です。もう一度ボタンを押して確認してください。"],
    jobWaiting:["Waiting for the server to stop…","서버가 멈추기를 기다리는 중…","サーバーの停止を待っています…"], jobRunning:["Working…","작업 중…","実行中…"], jobDoneStopped:["Finished. The server is stopped.","작업을 마쳤습니다. 서버는 멈춘 상태입니다.","作業が完了しました。サーバーは停止中です。"], jobDone:["Finished.","작업을 마쳤습니다.","作業が完了しました。"], jobFailed:["The task failed. Check the error below.","작업에 실패했습니다. 아래 오류를 확인하세요.","作業に失敗しました。下のエラーを確認してください。"], jobPageLoaded:["Page loaded.","페이지를 불러왔습니다.","ページを読み込みました。"], jobCancelled:["Cancelled. Files already downloaded are kept; run it again to continue.","취소했습니다. 이미 받은 파일은 남아 있어 다시 실행하면 이어서 받습니다.","キャンセルしました。取得済みのファイルは残り、再実行すると続きから取得します。"], jobCancelRequested:["Cancelling… waiting for the current step to finish safely.","취소하는 중… 진행 중인 단계가 안전하게 끝나기를 기다립니다.","キャンセル中… 実行中の処理が安全に終わるのを待っています。"], jobCancelFailed:["Could not cancel. Waiting for the download to finish safely.","취소하지 못했습니다. 다운로드가 안전하게 끝나기를 기다립니다.","キャンセルできませんでした。ダウンロードが安全に終わるのを待っています。"], jobFailedStopped:["The task failed. The server is stopped. Check the error below, then press Start server.","작업에 실패했습니다. 서버는 멈춘 상태입니다. 아래 오류를 확인한 뒤 ‘서버 시작’을 누르세요.","作業に失敗しました。サーバーは停止したままです。下のエラーを確認してから「サーバー開始」を押してください。"], jobRestartFailed:["The task finished, but the server could not start again. Press Start server.","작업은 끝났지만 서버를 다시 시작하지 못했습니다. ‘서버 시작’을 눌러 주세요.","作業は完了しましたが、サーバーを再起動できませんでした。「サーバー開始」を押してください。"], jobReadNoRestart:["Loaded. The server was not started again because another start or stop was requested meanwhile.","불러왔습니다. 그 사이에 다른 시작·중지 요청이 있어 서버를 다시 시작하지 않았습니다.","読み込みました。その間に別の開始・停止の操作があったため、サーバーは再開していません。"], jobArchive:["Downloading files from archive.org. Finished files are kept, so you can continue later.","archive.org에서 파일을 받는 중입니다. 받은 파일은 남아 있어 이어서 받을 수 있습니다.","archive.orgからファイルを取得中です。取得済みのファイルは残り、再開できます。"], jobReset:["Restoring the original game data, then resetting account progress. Logins are kept.","원래 게임 데이터로 되돌린 뒤 계정 진행도를 초기화하는 중입니다. 로그인 정보는 유지됩니다.","元のゲームデータに戻し、アカウントの進行状況を初期化しています。ログイン情報は保持されます。"],
    cacheAction:["Change CDN cache setting","CDN 캐시 설정 변경","CDNキャッシュ設定を変更"], downloadAction:["Download selected files","선택한 파일 다운로드","選択したファイルを取得"], saveAction:["Save server and app settings","서버·앱 설정 저장","サーバー・アプリ設定を保存"], configCdn:["Original game CDN address","원본 게임 CDN 주소","元ゲームのCDNアドレス"], configCache:["Save downloaded original files","내려받은 원본 파일 보관","取得した元ファイルを保存"], configCacheDir:["CDN cache folder","CDN 캐시 폴더","CDNキャッシュフォルダ"], configLanguage:["Server language","서버 언어","サーバーの言語"], configUnknown:["Server configuration field","서버 설정 항목","サーバーの設定項目"], jsonHelp:["JSON value; keep the same structure unless you need to change it.","JSON 값입니다. 변경이 필요한 경우가 아니라면 구조를 유지하세요.","JSON値です。変更が必要な場合以外は構造を保持してください。"]
  };
  var LANGS = { en:0, ko:1, ja:2 }, ACTION_TITLES = { download_archive:"downloadAction",download_packs:"downloadAction",cdn_cache_toggle:"cacheAction",rebuild_assets:"rebuild",fix_training_trees:"repairTraining",reset_accounts:"reset",reset_progress:"resetProgress",save_settings:"saveAction",read_settings:"readSettings" };
  var CONFIG_META = {
    server_address:{label:["Server address","서버 주소","サーバーアドレス"],choices:[["127.0.0.1:8080","This device only","이 기기만","この端末のみ"],["0.0.0.0:8080","Allow devices on this Wi-Fi / LAN","같은 Wi-Fi·LAN의 다른 기기 허용","同じWi-Fi・LANの端末を許可"]],help:["The integrated game uses local port 8080. Set LAN access in App settings.","통합 게임은 로컬 8080 포트를 사용합니다. LAN 허용은 앱 설정에서 변경하세요.","統合ゲームはローカル8080番ポートを使います。LAN許可はアプリ設定で変更します。"]},
    cdn_partial_file_capability:{label:["CDN partial-file support","CDN 부분 파일 지원 방식","CDNの部分ファイル対応"],choices:[["static_file","Static partial files","정적 부분 파일","静的部分ファイル"],["mapped_file","Mapped partial files","부분 파일 매핑","部分ファイルマッピング"],["has_range_api","Range API","범위 API","範囲API"],["nothing","None","없음","なし"]]},
    archive_connections:{label:["archive.org connections","archive.org 동시 연결 수","archive.orgの同時接続数"],min:1,max:32,help:["Parallel connections, 1–32. The downloader reduces concurrency when throttled.","동시 연결 1~32개. 제한이 걸리면 다운로드 도구가 연결 수를 줄입니다.","同時接続は1～32です。制限を受けるとダウンローダーが接続数を減らします。"]},
    admin_password:{label:["Admin password","관리자 비밀번호","管理者パスワード"]},
    tap_bond_gain:{label:["Bond gained from partner taps","파트너 터치 시 인연 보상","パートナータップ時の絆報酬"],min:0,max:20000000},
    auto_judge_type:{label:["Autoplay judgment","자동 플레이 판정","オートプレイ判定"],choices:[[1,"None","없음","なし"],[10,"Miss","Miss","Miss"],[12,"Bad","Bad","Bad"],[14,"Good","Good","Good"],[20,"Great","Great","Great"],[30,"Perfect","Perfect","Perfect"]]},
    tutorial:{label:["Enable tutorials","튜토리얼 사용","チュートリアルを有効にする"],help:["Off completes the main tutorial and first-use guides at login.","끄면 로그인 시 메인 튜토리얼과 첫 사용 안내를 완료 처리합니다.","オフにするとログイン時にメインチュートリアルと初回ガイドを完了扱いにします。"]},
    login_bonus_second:{label:["Login bonus reset time (seconds after midnight)","로그인 보너스 초기화 시각(자정 이후 초)","ログインボーナス更新時刻（午前0時からの秒数）"],min:0,max:86399,help:["For example, 14400 means 04:00 in the configured time zone.","예: 14400은 설정한 시간대의 오전 4시입니다.","例：14400は設定したタイムゾーンの午前4時です。"]},
    timezone:{label:["Time zone","시간대","タイムゾーン"],help:["Use an IANA time zone, for example Asia/Seoul or Asia/Tokyo.","Asia/Seoul, Asia/Tokyo 같은 IANA 시간대 이름을 입력하세요.","Asia/Seoul、Asia/TokyoなどIANAのタイムゾーン名を入力します。"]},
    default_content_amount:{label:["Default item amount","기본 아이템 수량","既定のアイテム数"],min:0,max:1073741823,help:["Initial amount granted when an account does not have an item.","계정에 해당 아이템이 없을 때 처음 지급할 수량입니다.","アカウントにそのアイテムがない場合の初期付与数です。"]},
    mission_multiplier:{label:["Mission progress multiplier","미션 진행 배율","ミッション進行倍率"],min:0,max:10000,help:["Applies to count-based missions, not collection or level goals.","횟수형 미션에 적용하며 수집 종류나 레벨 목표에는 적용하지 않습니다.","回数型ミッションに適用します。収集種類やレベル目標には適用しません。"]},
    resource_config_type:{label:["Resource rules","재화 규칙","リソース設定"],choices:[["original","Original","원본","オリジナル"],["comfortable","Comfortable","편의 설정","快適"],["free","Free","자유","自由"]]},
    event_auto_scheduler_period:{label:["Automatic event frequency","자동 이벤트 주기","自動イベントの頻度"],choices:[["disabled","Disabled","사용 안 함","無効"],["1_day","Daily","매일","毎日"],["7_days","Weekly","매주","毎週"]]},
    maintenance_url:{label:["Maintenance URL","점검 안내 URL","メンテナンスURL"]},
    local_trust_loopback:{label:["Allow trusted local management","기기 내부 관리 연결 신뢰","端末内の管理接続を信頼"],help:["Only local connections qualify. This does not grant unauthenticated LAN access.","기기 내부 연결에만 적용합니다. LAN 접속의 인증을 해제하지 않습니다.","端末内の接続だけに適用します。LAN接続の認証を無効にはしません。"]},
    webui_language:{label:["Default account/server page language","계정·서버 페이지 기본 언어","アカウント・サーバーページの既定言語"],choices:[["en","English","English","English"],["ko","한국어","한국어","한국어"],["ja","日本語","日本語","日本語"]]},
    locales:{label:["Game-data languages loaded at startup","서버 시작 시 불러올 게임 데이터 언어","起動時に読み込むゲームデータの言語"],choices:[["ja,en,zh,ko","All languages","모든 언어","すべての言語"],["ja","Japanese","일본어","日本語"],["en","English","영어","英語"],["ko","Korean","한국어","韓国語"],["zh","Chinese","중국어","中国語"]],help:["Loading fewer languages can shorten server startup.","필요한 언어만 불러오면 서버 시작 시간을 줄일 수 있습니다.","必要な言語だけを読み込むと起動時間を短縮できます。"]}
  };
  // Sentences and refusal codes sent by management.py, shown in the page language.
  var JOB_MESSAGES = { "Restarting server.":"serverStarting","Server restarted.":"restarted","Restart cancelled.":"cancelled","Settings loaded.":"loaded","Account/admin page loaded.":"jobPageLoaded","Completed; the local server remains stopped.":"jobDoneStopped","Waiting for the local server to drain.":"jobWaiting","Cancellation requested; waiting for owned work to close safely.":"jobCancelRequested","Cancellation failed; waiting for the owned download to close safely.":"jobCancelFailed","Cancelled safely; completed downloads remain available for resume.":"jobCancelled","The operation failed; the local server remains stopped.":"jobFailedStopped","The operation completed, but the local server could not restart.":"jobRestartFailed","Read completed; server restart was suppressed by a later lifecycle action.":"jobReadNoRestart","Downloading verified Archive files; completed files are kept for resume.":"jobArchive","Restoring vanilla game data, then resetting account progress; logins are retained.":"jobReset" };
  var ERROR_CODES = { BUSY:"errBusy",NOT_CANCELLABLE:"errNotCancellable",NO_ACTIVE_JOB:"errNoActiveJob",CLOSED:"errClosed",CONFIRMATION_REQUIRED:"errConfirm" };
  var MAX_LOG_LINES = 400, MAX_LOG_CHARS = 8192;
  function languageCode(value) { value=String(value||"").toLowerCase().split(/[-_]/)[0];return Object.prototype.hasOwnProperty.call(LANGS,value)?value:"en"; }
  function text(key,language) { return WORDS[key] ? WORDS[key][LANGS[languageCode(language)]] : String(key); }
  function errorText(error) { if (!error) return ""; if(typeof error==="string")return error;return (error.code?String(error.code)+": ":"")+String(error.message||error.error||JSON.stringify(error)); }
  function own(table,key) { return typeof key==="string"&&Object.prototype.hasOwnProperty.call(table,key)?table[key]:null; }
  function jobMessageText(message,language) { if(typeof message!=="string"||!message)return "";var key=own(JOB_MESSAGES,message);if(key)return text(key,language);return /^Running .+…$/.test(message)?text("jobRunning",language):message; }
  function errorCodeText(code,language) { var key=own(ERROR_CODES,code);return key?text(key,language):null; }
  function scopeLabel(payload,language) {
    var region=payload.region==="both"?text("bothRegions",language):String(payload.region).toUpperCase(),platform={ios:"iOS",android:"Android",both:text("bothPlatforms",language)}[payload.platform]||String(payload.platform),names={all:text("allLanguages",language),en:"English",ko:"한국어",zh:"中文",ja:"日本語"};
    return [region,platform,names[payload.language]||String(payload.language)].join(" · ");
  }
  function languageChoices(region) { return region==="gl"?["all","en","ko","zh"]:region==="jp"?["ja"]:["all"]; }
  function downloadPayload(source,region,platform,language,all) {
    if(["cdn","archive"].indexOf(source)<0 || ["gl","jp","both"].indexOf(region)<0 || ["ios","android","both"].indexOf(platform)<0 || languageChoices(region).indexOf(language)<0)throw new Error("Invalid download scope.");
    var result = { action:all||source==="archive"?"download_archive":"download_packs",region:region,platform:platform,language:language };
    if (source==="archive" && !all) result.missing_only = true;
    return result;
  }
  function logPage(value,after) {
    var cursor=Number.isSafeInteger(after)&&after>=0?after:0;
    var rows=Array.isArray(value.logs)?value.logs:[];
    var output=[];
    rows.forEach(function(row){if(row && Number.isSafeInteger(row.cursor) && row.cursor>cursor && typeof row.line==="string"){output.push({cursor:row.cursor,line:row.line.slice(0,MAX_LOG_CHARS)});cursor=row.cursor;}});
    var next=value.next_cursor;
    if(Number.isSafeInteger(next)&&next>=cursor)cursor=next;
    return {rows:output,next:cursor,truncated:value.logs_truncated===true};
  }
  function appendLogRows(container,rows,document,maximum) {
    maximum=maximum||MAX_LOG_LINES;
    var fragment=document.createDocumentFragment();
    rows.slice(-maximum).forEach(function(row){var node=document.createElement("div");node.textContent=row.line;fragment.appendChild(node);});
    container.appendChild(fragment);
    while(container.childNodes.length>maximum)container.removeChild(container.firstChild);
  }
  function clone(value) { return JSON.parse(JSON.stringify(value)); }
  function configValue(original,raw,key) {
    if(typeof original==="boolean")return raw===true;
    if(typeof original==="string")return String(raw);
    if(typeof original==="number") { var value=Number(raw);if(String(raw).trim()===""||!Number.isFinite(value))throw new Error("Invalid number: "+key);return value; }
    try{return JSON.parse(String(raw));}catch(error){throw new Error("Invalid JSON: "+key);}
  }
  function autoStopMinutes(value) { value=String(value).trim();return /^\d{1,5}$/.test(value)&&Number(value)<=10080?Number(value):null; }
  function validCounter(value) { return typeof value==="number"&&Number.isFinite(value)&&value>=0; }
  function counterRatio(done,total) { return validCounter(done)&&validCounter(total)&&total>0?Math.max(0,Math.min(1,done/total)):null; }
  function progressValue(job) {
    var p=job&&job.progress,ratio;
    if(typeof p==="number")return Number.isFinite(p)?Math.max(0,Math.min(1,p)):null;
    if(!p||typeof p!=="object")return null;
    // Downloaders report completed bytes separately from network-transferred
    // bytes; reused local files must not be counted twice or added to this.
    ratio=counterRatio(p.completed_bytes,p.total_bytes);if(ratio!==null)return ratio;
    ratio=counterRatio(p.completed_files,p.total_files);if(ratio!==null)return ratio;
    return counterRatio(p.completed!==undefined?p.completed:p.done,p.total);
  }
  function byteLabel(value) {
    if(!validCounter(value))return "?";
    var units=["B","KiB","MiB","GiB","TiB"],index=0;
    while(value>=1024&&index<units.length-1){value/=1024;index++;}
    return (index?value.toFixed(1):String(value))+" "+units[index];
  }
  function progressDetails(job,language) {
    var p=job&&job.progress,parts=[];
    if(!p||typeof p!=="object")return "";
    if(validCounter(p.completed_files))parts.push(String(p.completed_files)+" / "+(validCounter(p.total_files)?String(p.total_files):"?")+" "+text("filesUnit",language));
    if(validCounter(p.completed_bytes))parts.push(byteLabel(p.completed_bytes)+" / "+byteLabel(p.total_bytes));
    return parts.join(" · ");
  }
  var exports = {CONFIG_META:CONFIG_META,languageCode:languageCode,text:text,languageChoices:languageChoices,downloadPayload:downloadPayload,logPage:logPage,appendLogRows:appendLogRows,configValue:configValue,autoStopMinutes:autoStopMinutes,progressValue:progressValue,progressDetails:progressDetails,byteLabel:byteLabel,MAX_LOG_LINES:MAX_LOG_LINES,WORDS:WORDS,JOB_MESSAGES:JOB_MESSAGES,ERROR_CODES:ERROR_CODES,jobMessageText:jobMessageText,errorCodeText:errorCodeText,scopeLabel:scopeLabel};
  if(typeof module!=="undefined"&&module.exports)module.exports=exports;
  if(!global||!global.document)return;
  var document=global.document,$=function(id){return document.getElementById(id);},state=null,settings=null,configInputs={},after=0,timer=0,polling=false,exiting=false,page="home",language="en",requestBusy=false,dialogAction=null,resetStep=0,lastResult=null,pollError=false,stateFetches=0,pendingLibrary=false,languageInitialized=false,uiLanguageChanged=false,downloadScopeChosen=false,noticeKey=null;
  try{language=languageCode(global.ElichikaIOSLanguage||global.localStorage.getItem("elichika.ios.management.language")||global.navigator.language);}catch(error){}
  function setText(node,value){value=String(value===undefined||value===null?"":value);if(node.textContent!==value)node.textContent=value;}
  function report(error){pollError=false;$("error").hidden=false;setText($("error"),errorText(error));}
  function notice(message,key){noticeKey=["loaded","saved","restartLibrary","libraryApplied","doneStartServer"].indexOf(key)>=0?key:null;$("notice").hidden=!message;setText($("notice"),message);}
  function clearError(){$("error").hidden=true;setText($("error"),"");}
  function translate(next){language=languageCode(next);document.documentElement.lang=language;
    $("ui-language").setAttribute("aria-label",t("uiLabel"));
    $("management-navigation").setAttribute("aria-label",t("navigationLabel"));
    $("ui-language").value=language;try{global.localStorage.setItem("elichika.ios.management.language",language);}catch(error){}document.querySelectorAll("[data-t]").forEach(function(node){setText(node,text(node.dataset.t,language));});["library-active-access","library-next-access"].forEach(function(id){if($(id).dataset.lifetime==="until_reboot")setText($(id),t("temporaryFolderAccess"));});$("legacy-server-admin").href="/ios/server/webui/admin/?l="+language;updateHeading();renderLanguages();if(noticeKey)setText($("notice"),t(noticeKey));if(settings)renderConfig();if(state)render(state);}
  global.ElichikaManagementSetLanguage=function(next){
    if (Object.prototype.hasOwnProperty.call(LANGS,next) && next!==language) translate(next);
  };
  async function selectLanguage(next){
    uiLanguageChanged=true;
    var previous=language;
    translate(next);
    if (!global.ElichikaIOSLanguage || !global.ElichikaIOS) return;
    var select=$("ui-language"); select.disabled=true;
    try {
      var response=await global.ElichikaIOS.request("setUILanguage",{language:next});
      if (!response || response.language!==next) throw new Error(t("nativeUnavailable"));
      global.ElichikaIOSLanguage=next;
    } catch (error) {
      translate(previous); report(error);
    } finally {
      select.disabled=false;
    }
  }
  function t(key){return text(key,language);}
  async function api(path,body){var response=await global.fetch("/ios/api/"+path,{method:body===undefined?"GET":"POST",headers:body===undefined?{}:{"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body),credentials:"same-origin",cache:"no-store"});var result;try{result=await response.json();}catch(error){throw new Error(t("badResponse")+" (HTTP "+response.status+")");}if(!response.ok){var e=result&&result.error,known=result&&errorCodeText(result.code,language);if(known)throw new Error(known);throw new Error((result&&result.code?result.code+": ":"")+errorText(e||"HTTP "+response.status));}if(!result||typeof result!=="object")throw new Error(t("badResponse"));return result;}
  function busy(){return requestBusy||!!(state&&state.job&&state.job.running);}
  function renderLanguages(){var select=$("download-language"),previous=select.value,values=languageChoices($("download-region").value);select.replaceChildren();values.forEach(function(code){var option=document.createElement("option");option.value=code;option.textContent=code==="all"?t("allLanguages"):code==="en"?"English":code==="ko"?"한국어":code==="zh"?"中文":"日本語";select.appendChild(option);});select.value=values.indexOf(previous)>=0?previous:values[0];select.disabled=values.length===1;}
  function updateProof(ready){global.ElichikaManagementReady=ready===true;global.ElichikaManagementProof=Object.freeze({schema:1,ready:ready===true,state_fetches:stateFetches,page:page,server_ready:!!(state&&state.server&&state.server.ready),server_state:state&&state.server&&(state.server.state||state.server.phase)||"unknown",job_running:!!(state&&state.job&&state.job.running)});}
  global.ElichikaManagementProbe=async function(){
    var value=await api("state?after="+after),native=global.ElichikaIOS&&await global.ElichikaIOS.request("status",{});
    var controls=["manage-home-tab","manage-downloads-tab","manage-app-tab","manage-server-tab","manage-help-tab","server-start","server-stop","server-restart","logs","download-form","app-settings-form","server-settings-form"];
    var server=value.server||{};
    return {schema:1,javascript_ready:global.ElichikaManagementReady===true,state_fetch:value.schema===1&&!!value.server,controls_present:controls.every(function(id){return !!document.getElementById(id);}),native_binding:!!native&&typeof native==="object",server_ready:server.ready===true,server_state:server.state||server.phase||"unknown",server_generation:Number.isSafeInteger(server.generation)?server.generation:0,state_fetches:stateFetches,error:false};
  };
  function updateHeading(){setText($("management-title"),t({home:"home",downloads:"downloads",app:"appSettings",server:"serverSettings",help:"help"}[page]||"home"));}
  function selectPage(next){if(["home","downloads","app","server","help"].indexOf(next)<0)return;page=next;updateHeading();document.querySelectorAll("[data-view]").forEach(function(node){node.hidden=node.dataset.view!==page;});document.querySelectorAll("[data-page]").forEach(function(node){var active=node.dataset.page===page;node.classList.toggle("active",active);if(active)node.setAttribute("aria-current","page");else node.removeAttribute("aria-current");});if(global.ElichikaManagementReady)updateProof(true);}
  // Native destinations reuse this document, preserving unsaved forms and logs.
  global.ElichikaManagementNavigate=function(destination){var routes={server:"home",server_settings:"server",app_settings:"app",home:"home",app:"app",downloads:"downloads",help:"help"};if(!Object.prototype.hasOwnProperty.call(routes,destination))return false;selectPage(routes[destination]);if(page==="app")libraryStatus();return true;};
  if(global.ElichikaUnifiedNavigation===true){$("management-navigation").hidden=true;$("version").hidden=true;}
  var guidePresented=false;
  function renderHelp(value,server){
    var guide=$("initial-guide"),tip=server.connection_help||{},button=$("connection-action");
    guide.hidden=value.show_setup!==true;
    if(!guide.hidden&&!guidePresented){guide.open=true;guidePresented=true;}
    var target=tip.kind==="files"||tip.kind==="network"?"downloads":tip.kind==="region"?"app":tip.kind==="stopped"?"start":"reload";
    var urls=server.ready&&!pollError&&Array.isArray(server.lan_urls)?server.lan_urls:[];
    $("lan-urls").hidden=!urls.length;setText($("lan-urls"),"LAN  "+urls.join(" · "));
    setText($("connection-tip"),pollError?t("statusUnknown"):tip[language]||tip.en||t("statusUnknown"));
    setText(button,t(target==="app"?"appSettings":target));
    button.disabled=target==="start"&&$("server-start").disabled;
    button.onclick=function(){
      if(target==="downloads"||target==="app")global.ElichikaManagementNavigate(target);
      else if(target==="start")$("server-start").click();
      else poll();
    };
  }
  function render(value){state=value;var server=value.server||{},ready=server.ready===true,phase=server.state||server.phase||"stopped",job=value.job||null,isBusy=busy();
    // A failed state read leaves only the last known state: do not show it as current.
    setText($("server-status"),pollError?t("statusUnknown"):ready?t("serverReady"):phase==="starting"?t("serverStarting"):server.error?t("serverFailed"):t("serverStopped"));$("server-dot").classList.toggle("ready",ready&&!pollError);
    $("server-error").hidden=!server.error;setText($("server-error"),errorText(server.error));$("server-error-help").hidden=!server.error;
    var endpoint=server.endpoint;setText($("server-address"),typeof endpoint==="string"?endpoint:endpoint&&endpoint.url||"");
    $("server-restart").disabled=isBusy||!ready||!!pollError;$("server-start").disabled=isBusy||ready||phase==="starting";$("server-stop").disabled=requestBusy||(!ready&&phase!=="starting");
    renderHelp(value,server);
    document.querySelectorAll("[data-maintenance],.load-settings,#cache-toggle,#download-missing,#app-settings-save,#server-settings-save").forEach(function(button){button.disabled=isBusy||(button.id==="app-settings-save"&&!settings);});
    var archive=value.archive||{available:false},reason=archive.available?t("archiveReady"):(archive.error||t("archivePending"));setText($("archive-state"),reason);$("download-all").disabled=isBusy||archive.available!==true;
    if($("download-source").value==="archive"&&!archive.available)$("download-missing").disabled=true;
    var cache=typeof value.cache_enabled==="boolean"?value.cache_enabled:settings&&settings.config?settings.config.cdn_cache:null;setText($("cache-value"),typeof cache==="boolean"?(cache?t("on"):t("off")):t("unknown"));
    $("job-card").hidden=!job;if(job){setText($("job-title"),t(ACTION_TITLES[job.action]||job.action));setText($("job-status"),t(job.status||"running"));var p=progressValue(job);$("job-progress").hidden=p===null&&!job.running;if(p===null)$("job-progress").removeAttribute("value");else $("job-progress").value=p;var counts=progressDetails(job,language);$("job-counts").hidden=!counts;setText($("job-counts"),counts);var said=jobMessageText(job.message,language),up=(ready||phase==="starting")&&!pollError;/* The backend sentence was true when the job ended; do not repeat "stopped" once the server runs again. */if(up&&job.message==="Completed; the local server remains stopped.")said=t("jobDone");else if(up&&job.message==="The operation failed; the local server remains stopped.")said=t("jobFailed");setText($("job-message"),job.error?(said?said+"\n":"")+errorText(job.error):said);$("job-cancel").hidden=!job.running;$("job-start").hidden=job.running||ready||phase==="starting"||pollError;$("job-start").disabled=isBusy;$("job-cancel").disabled=requestBusy||job.cancellable!==true;consumeResult(job);}
    if((ready||phase==="starting")&&noticeKey==="doneStartServer")notice("");
    renderAutoStop(value.auto_stop);$("log-share").hidden=!value.log_file||!global.ElichikaIOS;
    $("logs-error").hidden=!value.logs_error;setText($("logs-error"),value.logs_error||"");if(value.library&&value.library.path)setText($("library-current"),value.library.path);
    if(value.version){setText($("version"),value.version);setText($("about-version"),"Elichika + SIFAS "+value.version);}setText($("about-channel"),archive.available?"":reason);
    if(server.error&&!job?.error)$("server-status").title=errorText(server.error);else $("server-status").removeAttribute("title");
  }
  function renderAutoStop(timer){
    var field=$("auto-stop-minutes"),known=!!timer&&validCounter(timer.minutes),left=known&&timer.minutes_left;
    $("auto-stop-form").hidden=!known;if(!known)return;
    // Keep what is being typed; the form shows the saved value otherwise.
    if(document.activeElement!==field&&field.dataset.saved!==String(timer.minutes))field.value=field.dataset.saved=String(timer.minutes);
    $("auto-stop-save").disabled=requestBusy;$("auto-stop-left").hidden=!validCounter(left);setText($("auto-stop-left"),validCounter(left)?t("autoStopLeft").replace("%d",String(left)):"");
  }
  function saveAutoStop(){
    var minutes=autoStopMinutes($("auto-stop-minutes").value);
    if(minutes===null){report(t("autoStopInvalid"));return;}
    return submit("action",{action:"auto_stop",minutes:minutes}).catch(report);
  }
  async function shareLog(){try{clearError();await global.ElichikaIOS.request("export",{path:state.log_file});}catch(error){report(error);}}
  function consumeResult(job){var key=String(job.id)+":"+job.status;if(key===lastResult||job.running)return;lastResult=key;if(job.status==="done"&&job.action==="cdn_cache_toggle"&&job.result&&typeof job.result.enabled==="boolean"&&settings){settings.config.cdn_cache=job.result.enabled;$("cache-enabled").checked=job.result.enabled;if(configInputs.cdn_cache)configInputs.cdn_cache.checked=job.result.enabled;}if(job.status==="done"&&job.result&&job.result.config){configInputs={};settings={config:clone(job.result.config),preferences:clone(job.result.preferences||state.preferences||{})};fillSettings();notice(job.action==="save_settings"?t("saved"):t("loaded"),job.action==="save_settings"?"saved":"loaded");}else if(job.status==="error")report(job.error||job.message||t("error"));else if(job.status==="done"&&["read_settings","proxy_get"].indexOf(job.action)<0&&!(state&&state.server&&(state.server.ready===true||(state.server.state||state.server.phase)==="starting")))notice(t("doneStartServer"),"doneStartServer");}
  function fillSettings(){var prefs=settings.preferences||{};$("app-language").value=["auto","en","ko","ja"].indexOf(prefs.language)>=0?prefs.language:"auto";$("listen-address").value=prefs.listen_address==="0.0.0.0:8080"?prefs.listen_address:"127.0.0.1:8080";var config=settings.config||{};$("cdn-address").value=typeof config.cdn_server==="string"?config.cdn_server:"";$("cache-enabled").checked=config.cdn_cache===true;renderConfig();}
  function labelFor(key){var meta=CONFIG_META[key];return meta?meta.label[LANGS[language]]:key==="cdn_server"?t("configCdn"):key==="cdn_cache"?t("configCache"):key==="cdn_cache_dir"?t("configCacheDir"):key;}
  function renderConfig(){
    var holder=$("config-fields");if(!settings||!settings.config)return;
    $("settings-empty").hidden=true;$("server-settings-form").hidden=false;
    var previous={};Object.keys(configInputs).forEach(function(key){previous[key]=configInputs[key].type==="checkbox"?configInputs[key].checked:configInputs[key].value;});
    holder.replaceChildren();configInputs={};
    Object.keys(settings.config).sort().forEach(function(key){
      var original=settings.config[key],meta=CONFIG_META[key]||{},isJson=typeof original==="object",wrap=document.createElement("label"),title=document.createElement("span"),input=document.createElement(meta.choices?"select":isJson?"textarea":"input"),hint=document.createElement("span");
      wrap.className="config-field";title.textContent=labelFor(key);wrap.appendChild(title);hint.className="key mono";hint.textContent=key;wrap.appendChild(hint);
      if(meta.choices){
        var choices=meta.choices.slice();if(!choices.some(function(choice){return String(choice[0])===String(original);}))choices.unshift([original,String(original),String(original),String(original)]);
        choices.forEach(function(choice){var option=document.createElement("option");option.value=String(choice[0]);option.textContent=choice[LANGS[language]+1];input.appendChild(option);});
      }
      if(typeof original==="boolean"){input.type="checkbox";input.checked=Object.prototype.hasOwnProperty.call(previous,key)?previous[key]:original;}
      else{
        if(input.tagName==="INPUT"){input.type=typeof original==="number"?"number":/password|secret|token|private_key/i.test(key)?"password":"text";if(typeof original==="number"){input.step=Number.isInteger(original)?"1":"any";input.inputMode="decimal";if(meta.min!==undefined)input.min=String(meta.min);if(meta.max!==undefined)input.max=String(meta.max);}}
        else if(isJson){wrap.classList.add("wide");input.spellcheck=false;}
        input.value=Object.prototype.hasOwnProperty.call(previous,key)?previous[key]:isJson?JSON.stringify(original,null,2):String(original);input.autocomplete="off";
      }
      input.setAttribute("aria-label",labelFor(key));configInputs[key]=input;if(key==="cdn_server")input.addEventListener("input",function(){$("cdn-address").value=input.value;});if(key==="cdn_cache")input.addEventListener("change",function(){$("cache-enabled").checked=input.checked;});if(key==="server_address")input.addEventListener("change",function(){$("listen-address").value=input.value;});wrap.appendChild(input);
      if(meta.help||isJson){var help=document.createElement("span");help.className="small muted";help.textContent=meta.help?meta.help[LANGS[language]]:t("jsonHelp");wrap.appendChild(help);}
      holder.appendChild(wrap);
    });
  }
  function settingsBody(fromApp){
    if(!settings)throw new Error(t("noConfig"));var config=clone(settings.config);
    Object.keys(configInputs).forEach(function(key){try{config[key]=configValue(settings.config[key],configInputs[key].type==="checkbox"?configInputs[key].checked:configInputs[key].value,key);}catch(error){throw new Error(t("invalidConfig")+" "+key+" — "+error.message);}});
    if(fromApp){if(Object.prototype.hasOwnProperty.call(config,"cdn_server"))config.cdn_server=$("cdn-address").value.trim();if(Object.prototype.hasOwnProperty.call(config,"cdn_cache"))config.cdn_cache=$("cache-enabled").checked;}
    // Both controls edit the same fixed-port listener. The server-form field
    // wins on a server-form save; the App selector wins on an App-form save.
    var listen=!fromApp&&Object.prototype.hasOwnProperty.call(config,"server_address")?config.server_address:$("listen-address").value;
    if(["127.0.0.1:8080","0.0.0.0:8080"].indexOf(listen)<0)throw new Error(t("invalidConfig")+" server_address");
    config.server_address=listen;
    return {config:config,preferences:{language:$("app-language").value,listen_address:listen}};
  }
  async function poll(){if(exiting||document.hidden||polling)return;polling=true;try{var value=await api("state?after="+after),logs=logPage(value,after),node=$("logs"),follow=$("log-follow").checked&&node.scrollHeight-node.scrollTop-node.clientHeight<48;if(logs.truncated&&logs.rows.length)appendLogRows(node,[{line:t("truncatedLogs")}],document);appendLogRows(node,logs.rows,document);after=logs.next;if(follow)node.scrollTop=node.scrollHeight;if(!languageInitialized){languageInitialized=true;var chosen=value.preferences&&value.preferences.language;if(!global.ElichikaIOSLanguage&&!uiLanguageChanged&&["en","ko","ja"].indexOf(chosen)>=0)translate(chosen);if(!downloadScopeChosen){$("download-region").value=value.region||(language==="ja"?"jp":"gl");renderLanguages();}}if(pollError){clearError();pollError=false;}render(value);stateFetches++;updateProof(true);}catch(error){updateProof(false);pollError=true;$("error").hidden=false;setText($("error"),t("lostConnection")+" "+errorText(error));if(state)render(state);}finally{polling=false;schedule();}}
  function schedule(){global.clearTimeout(timer);if(!exiting&&!document.hidden)timer=global.setTimeout(poll,state&&state.job&&state.job.running?1000:2000);}
  async function submit(path,payload){if(requestBusy)throw new Error(t("busy"));requestBusy=true;clearError();try{var result=await api(path,payload);if(result&&result.job&&state)render(Object.assign({},state,{job:result.job}));await poll();return result;}finally{requestBusy=false;if(state)render(state);}}
  function showDialog(){var dialog=$("confirm-dialog");if(typeof dialog.showModal==="function")dialog.showModal();else dialog.setAttribute("open","");}
  function hideDialog(){var dialog=$("confirm-dialog");if(typeof dialog.close==="function")dialog.close();else{dialog.removeAttribute("open");dialogAction=null;}}
  function resetsProgress(action){return action==="reset_progress"||action==="reset_accounts";}
  function openConfirm(action,payload){if(busy()){report(t("busy"));return;}if(state&&state.archive&&!state.archive.available&&action==="download_archive"){report(state.archive.error||t("archivePending"));return;}dialogAction={action:action,payload:payload||{action:action}};resetStep=0;$("reset-prompt").dataset.t=action==="reset_progress"?"typeProgress":"typeReset";$("reset-prompt").textContent=t($("reset-prompt").dataset.t);$("confirm-title").textContent=t(ACTION_TITLES[action]||action);$("confirm-message").textContent=action==="reset_progress"?t("progressWarning"):action==="reset_accounts"?t("resetWarning"):t("maintenanceConfirm");$("confirm-scope").textContent=payload&&payload.region?scopeLabel(payload,language):"";$("reset-label").hidden=true;$("reset-value").value="";$("confirm-error").hidden=true;$("confirm-continue").textContent=t(resetsProgress(action)?"next":"continue");showDialog();}
  // Asks before a native action that takes effect at the next launch; the action itself is unchanged.
  function openNativeConfirm(action,title,message){dialogAction={native:action};resetStep=0;$("confirm-title").textContent=t(title);$("confirm-message").textContent=t(message);$("confirm-scope").textContent="";$("reset-label").hidden=true;$("reset-value").value="";$("confirm-error").hidden=true;$("confirm-continue").textContent=t("continue");showDialog();}
  async function confirmAction(){var item=dialogAction;if(!item)return;if(item.native){hideDialog();dialogAction=null;return chooseLibrary(item.native);}if(resetsProgress(item.action)&&resetStep===0){resetStep=1;$("reset-label").hidden=false;$("confirm-continue").textContent=t(item.action==="reset_progress"?"resetProgress":"resetFinal");$("reset-value").focus();return;}if(resetsProgress(item.action)&&$("reset-value").value!=="RESET"){$("confirm-error").hidden=false;setText($("confirm-error"),t("resetMatch"));return;}var payload=Object.assign({},item.payload,{confirmation:"STOP_SERVER",confirmation_token:state&&state.confirmations&&state.confirmations[item.action]});if(item.action==="reset_progress")payload.reset_confirmation="RESET_PROGRESS_ONLY";if(item.action==="reset_accounts")payload.reset_confirmation="RESET_SERVER_AND_ACCOUNTS";hideDialog();dialogAction=null;try{await submit(item.action==="save_settings"?"settings":"action",payload);}catch(error){report(error);}}
  function libraryPath(value){return typeof value==="string"&&value[0]==="/"&&value.indexOf("\0")<0?value:null;}
  function showLibrary(active,next,restart){if(active)setText($("library-current"),active);pendingLibrary=restart===true&&!!next;$("library-pending").hidden=!pendingLibrary;setText($("library-next"),pendingLibrary?next:"");if(!pendingLibrary)showLibraryAccess("library-next-access",null);}
  function showLibraryAccess(id,value){var node=$(id),temporary=value&&value.access_lifetime==="until_reboot",warning=temporary?t("temporaryFolderAccess"):value&&typeof value.persistence_warning==="string"?value.persistence_warning:"";node.dataset.lifetime=temporary?"until_reboot":"";node.hidden=!warning;setText(node,warning);}
  async function chooseLibrary(action){try{clearError();notice("");if(!global.ElichikaIOS||typeof global.ElichikaIOS.request!=="function")throw new Error(t("nativeUnavailable"));var result=await global.ElichikaIOS.request(action,{});if(result&&result.cancelled)return;var next=result&&libraryPath(result.path),active=result&&libraryPath(result.active_path);if(!next||!active||typeof result.requires_restart!=="boolean"||result.requires_restart!==(active!==next)||result.applied!==!result.requires_restart)throw new Error(t("libraryReplyInvalid"));showLibrary(active,next,result.requires_restart);showLibraryAccess(result.requires_restart?"library-next-access":"library-active-access",result);notice(t(result.requires_restart?"restartLibrary":"libraryApplied"),result.requires_restart?"restartLibrary":"libraryApplied");}catch(error){report(error);}}
  var currentUISize = "normal";
  async function syncAppUISize(size) {
    var field = $("app-ui-size-field"), select = $("app-ui-size");
    if (!global.ElichikaIOS || typeof global.ElichikaIOS.request !== "function") return;
    select.disabled = true;
    try {
      var result = await global.ElichikaIOS.request("appUISize", size ? {size: size} : {});
      if (!result || ["small", "slightlySmall", "normal", "slightlyLarge", "large"].indexOf(result.size) < 0)
        throw new Error(t("nativeUnavailable"));
      currentUISize = result.size;
      field.hidden = false;
    } catch (error) {
      if (size) report(error);
    } finally {
      select.value = currentUISize;
      select.disabled = false;
    }
  }
  async function libraryStatus(){if(!global.ElichikaIOS||typeof global.ElichikaIOS.request!=="function")return;try{var value=await global.ElichikaIOS.request("status",{}),active=value&&libraryPath(value.asset_directory),next=value&&libraryPath(value.next_asset_directory);if(active){showLibrary(active,next,value.restart_required);showLibraryAccess("library-active-access",value);if(pendingLibrary)showLibraryAccess("library-next-access",{access_lifetime:value.next_access_lifetime,persistence_warning:value.next_persistence_warning});}if(pendingLibrary)notice(t("restartLibrary"),"restartLibrary");}catch(error){/* Native status is supplementary; HTTP errors remain visible. */}}
  document.querySelectorAll("[data-page]").forEach(function(node){node.addEventListener("click",function(){selectPage(node.dataset.page);if(page==="app")libraryStatus();});});
  $("app-ui-size").addEventListener("change",function(){syncAppUISize(this.value);});
  $("ui-language").addEventListener("change",function(){return selectLanguage(this.value);});$("download-region").addEventListener("change",function(){downloadScopeChosen=true;renderLanguages();});$("download-source").addEventListener("change",function(){if(state)render(state);});
  $("server-reload").addEventListener("click",poll);["start","stop","restart"].forEach(function(action){$("server-"+action).addEventListener("click",function(){submit("action",{action:action}).catch(report);});});
  $("job-start").addEventListener("click",function(){return submit("action",{action:"start"}).catch(report);});
  $("job-cancel").addEventListener("click",function(){if(state&&state.job)submit("action",{action:"cancel",job_id:state.job.id}).catch(report);});
  $("setup-seen").addEventListener("click",function(){return submit("action",{action:"setup_seen"}).catch(report);});
  $("auto-stop-form").addEventListener("submit",function(event){event.preventDefault();return saveAutoStop();});$("log-share").addEventListener("click",shareLog);
  $("log-clear").addEventListener("click",function(){$("logs").replaceChildren();});
  document.querySelectorAll("[data-maintenance]").forEach(function(node){node.addEventListener("click",function(){openConfirm(node.dataset.maintenance);});});
  function startDownload(all){try{var request=downloadPayload($("download-source").value,$("download-region").value,$("download-platform").value,$("download-language").value,all);openConfirm(request.action,request);}catch(error){report(error);}}
  $("download-form").addEventListener("submit",function(event){event.preventDefault();startDownload(false);});$("download-all").addEventListener("click",function(){startDownload(true);});$("cache-toggle").addEventListener("click",function(){openConfirm("cdn_cache_toggle");});
  document.querySelectorAll(".load-settings").forEach(function(node){node.addEventListener("click",function(){submit("settings").catch(report);});});
  $("app-settings-form").addEventListener("submit",function(event){event.preventDefault();try{openConfirm("save_settings",settingsBody(true));}catch(error){report(error);}});$("server-settings-form").addEventListener("submit",function(event){event.preventDefault();try{openConfirm("save_settings",settingsBody(false));}catch(error){report(error);}});
  $("listen-address").addEventListener("change",function(){if(configInputs.server_address)configInputs.server_address.value=this.value;});
  $("cdn-address").addEventListener("input",function(){if(configInputs.cdn_server)configInputs.cdn_server.value=this.value;});$("cache-enabled").addEventListener("change",function(){if(configInputs.cdn_cache)configInputs.cdn_cache.checked=this.checked;});
  $("config-reset").addEventListener("click",function(){configInputs={};fillSettings();});$("choose-library").addEventListener("click",function(){chooseLibrary("chooseAssetDirectory");});$("default-library").addEventListener("click",function(){openNativeConfirm("restoreDefaultAssetDirectory","defaultLibrary","defaultLibraryConfirm");});$("confirm-cancel").addEventListener("click",function(event){event.preventDefault();hideDialog();});$("confirm-continue").addEventListener("click",confirmAction);$("confirm-dialog").addEventListener("close",function(){dialogAction=null;});
  document.addEventListener("visibilitychange",function(){global.clearTimeout(timer);if(!document.hidden)poll();});global.addEventListener("pagehide",function(){exiting=true;global.clearTimeout(timer);});global.addEventListener("pageshow",function(){exiting=false;poll();});
  translate(language);selectPage("home");poll();libraryStatus();syncAppUISize();
})(typeof window!=="undefined"?window:null);
