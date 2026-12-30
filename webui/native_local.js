// Shared native-local WebUI language and clipboard helpers. No credentials are
// persisted in browser storage; reveal/copy always checks the server again.
const native_local_strings = {
    ko: {
        "User Id": "계정 ID",
        "Password": "비밀번호",
        "Stay logged-in": "로그인 유지",
        "Login": "로그인",
        "Rank": "랭크",
        "Create an account in the game first.": "계정이 없으면 게임에서 먼저 계정을 만드세요.",
        'Choose a local account': '이 기기의 계정 선택',
        'Select an account stored on this device. No password is needed in this app.': '이 기기에 저장된 계정을 선택하세요. 이 앱에서는 비밀번호 입력이 필요 없습니다.',
        'Filter accounts (optional)': '계정 검색 (선택)',
        'No accounts yet. Create an account in the game client first.': '저장된 계정이 없습니다. 먼저 게임을 실행해서 계정을 만드세요.',
        'Client login / migration': '다른 기기·앱에서 이어하기',
        'Use this account in another signed game client by entering the same server address, account ID and client login password.': '다른 기기나 다시 설치한 게임에서 이 계정을 쓰려면, 게임에 아래의 서버 주소, 계정 ID, 이어하기 비밀번호를 입력하세요.',
        "Reinstalling a differently signed client may remove that client's local files. Your progress remains on this server. Export a backup first; importing is not needed just to log in.": '게임 앱을 지우고 다시 설치하면 게임 앱 안의 파일은 지워질 수 있지만, 진행 상황은 이 서버에 남아 있습니다. 만일을 위해 먼저 백업을 내보내 두세요. 이어하기만 할 때는 계정을 가져올 필요가 없습니다.',
        'Export account backup (.db)': '계정 백업 내보내기 (.db)',
        'Choose another account': '다른 계정 선택',
        'Client server address': '게임에 입력할 서버 주소',
        'Account ID': '계정 ID',
        'Client login password': '이어하기 비밀번호',
        'Copy': '복사',
        'Reveal / hide': '표시 / 숨기기',
        'Copy password': '비밀번호 복사',
        'Set / generate client login password': '이어하기 비밀번호 새로 만들기',
        'Existing passwords are stored as bcrypt hashes and cannot be recovered. Only a password explicitly saved here can later be revealed or copied.': '예전에 정한 비밀번호는 다시 볼 수 없습니다. 여기서 새로 저장한 비밀번호만 나중에 보거나 복사할 수 있습니다.',
        'Changing this password replaces the old game login password. It preserves your account progress, authorization keys and current sessions.': '새 비밀번호를 저장하면 예전 비밀번호는 쓸 수 없게 됩니다. 계정의 진행 상황은 그대로이고, 지금 접속 중인 게임도 끊기지 않습니다.',
        'New password (optional; leave blank to generate)': '새 비밀번호 (선택, 비워 두면 자동 생성)',
        'Use 8–16 ASCII letters or digits. Generated passwords use 16 characters for compatibility with game clients.': '영문자와 숫자 8~16자만 사용하세요. 자동 생성 비밀번호는 게임 클라이언트와 호환되도록 16자입니다.',
        'Use 8–16 ASCII letters or digits.': '영문자와 숫자 8~16자만 사용하세요.',
        'I understand that the old client login password will stop working.': '예전 이어하기 비밀번호를 더 이상 쓸 수 없다는 것을 확인했습니다.',
        'Copy connection details': '접속 정보 복사',
        'Server public key (if required by your client)': '서버 공개 키 (클라이언트에서 요구하는 경우)',
        'Copy public key': '공개 키 복사',
        'Include public key in copied connection details': '접속 정보에 공개 키 포함',
        'A current managed password is saved. It stays masked until you reveal or copy it.': "비밀번호가 저장되어 있습니다. '표시 / 숨기기'나 '비밀번호 복사'를 누르기 전까지는 가려져 있습니다.",
        'No current managed password is available. Explicitly set or generate a new password below.': "아직 볼 수 있는 비밀번호가 없습니다. 아래 '이어하기 비밀번호 새로 만들기'에서 새로 만드세요.",
        'Copied.': '복사했습니다.',
        'Confirm the password change first.': '먼저 비밀번호 변경 확인란을 선택하세요.',
        'Password saved. Reveal or copy it when you are ready to log in.': '비밀번호를 저장했습니다. 로그인할 준비가 되면 표시하거나 복사하세요.',
        "Could not read local accounts.": "이 기기의 계정 목록을 불러오지 못했습니다.",
        "Try again": "다시 시도",
        "Choose a local account first.": "먼저 이 기기의 계정을 선택하세요.",
        "Could not save the password. Use 8\u201316 ASCII letters or digits and check write access to the private credential key.": "비밀번호를 저장하지 못했습니다. 영문자와 숫자 8~16자로 입력하고 비밀번호 관리용 키 파일에 쓰기 권한이 있는지 확인하세요.",
        "Check the game server address in Server Settings.": "서버 설정에서 게임 서버 주소를 확인하세요.",
        "Could not copy. Check clipboard access and try again.": "복사하지 못했습니다. 클립보드 접근 권한을 확인하고 다시 시도하세요.",
        "Cannot reach the server. Check the connection and try again.": "서버에 연결하지 못했습니다. 연결 상태를 확인하고 다시 시도하세요.",
        'Request failed.': '요청을 처리하지 못했습니다.',
        "0.0.0.0 / :: is a listening address, not a client destination. On this device use the address above. On another device use this server device's LAN address and the same port.": '0.0.0.0 / :: 은 게임에 입력하는 주소가 아닙니다. 같은 기기의 게임에는 위 주소를, 다른 기기의 게임에는 이 기기의 네트워크(Wi-Fi) 주소와 같은 포트 번호를 입력하세요.',
        "On another device, a loopback address points to that device itself. Use this server device's reachable LAN address and port.": '다른 기기의 게임에서는 이 주소로 연결할 수 없습니다. 이 기기의 네트워크(Wi-Fi) 주소와 포트 번호를 입력하세요.'
    },
    ja: {
        "User Id": "アカウントID",
        "Password": "パスワード",
        "Stay logged-in": "ログイン状態を保持",
        "Login": "ログイン",
        "Rank": "ランク",
        "Create an account in the game first.": "アカウントがない場合は、先にゲームで作成してください。",
        'Choose a local account': 'この端末のアカウントを選択',
        'Select an account stored on this device. No password is needed in this app.': 'この端末に保存されたアカウントを選択してください。このアプリ内ではパスワード入力は不要です。',
        'Filter accounts (optional)': 'アカウントを絞り込む（任意）',
        'No accounts yet. Create an account in the game client first.': 'アカウントがありません。先にゲームを起動してアカウントを作成してください。',
        'Client login / migration': '別の端末・アプリで引き継ぐ',
        'Use this account in another signed game client by entering the same server address, account ID and client login password.': '別の端末や入れ直したゲームでこのアカウントを使うには、ゲームに下のサーバーアドレス、アカウントID、引き継ぎパスワードを入力してください。',
        "Reinstalling a differently signed client may remove that client's local files. Your progress remains on this server. Export a backup first; importing is not needed just to log in.": 'ゲームアプリを消して入れ直すと、ゲームアプリ内のファイルは消えることがありますが、進行状況はこのサーバーに残ります。念のため先にバックアップを保存してください。引き継ぐだけならインポートは不要です。',
        'Export account backup (.db)': 'アカウントのバックアップを保存 (.db)',
        'Choose another account': '別のアカウントを選択',
        'Client server address': 'ゲームに入力するサーバーアドレス',
        'Account ID': 'アカウントID',
        'Client login password': '引き継ぎパスワード',
        'Copy': 'コピー',
        'Reveal / hide': '表示 / 非表示',
        'Copy password': 'パスワードをコピー',
        'Set / generate client login password': '引き継ぎパスワードを新しく作る',
        'Existing passwords are stored as bcrypt hashes and cannot be recovered. Only a password explicitly saved here can later be revealed or copied.': '以前に決めたパスワードは表示できません。ここで新しく保存したパスワードだけ、あとで表示・コピーできます。',
        'Changing this password replaces the old game login password. It preserves your account progress, authorization keys and current sessions.': '新しいパスワードを保存すると、以前のパスワードは使えなくなります。アカウントの進行状況はそのままで、今つながっているゲームも切れません。',
        'New password (optional; leave blank to generate)': '新しいパスワード（任意、空欄で自動生成）',
        'Use 8–16 ASCII letters or digits. Generated passwords use 16 characters for compatibility with game clients.': '半角英数字8～16文字で入力してください。自動生成ではゲームクライアントと互換性のある16文字を使用します。',
        'Use 8–16 ASCII letters or digits.': '半角英数字8～16文字で入力してください。',
        'I understand that the old client login password will stop working.': '以前の引き継ぎパスワードが使えなくなることを確認しました。',
        'Copy connection details': '接続情報をコピー',
        'Server public key (if required by your client)': 'サーバー公開鍵（クライアントで必要な場合）',
        'Copy public key': '公開鍵をコピー',
        'Include public key in copied connection details': '接続情報に公開鍵を含める',
        'A current managed password is saved. It stays masked until you reveal or copy it.': 'パスワードが保存されています。「表示 / 非表示」か「パスワードをコピー」を押すまで隠れています。',
        'No current managed password is available. Explicitly set or generate a new password below.': '表示できるパスワードがまだありません。下の「引き継ぎパスワードを新しく作る」で作ってください。',
        'Copied.': 'コピーしました。',
        'Confirm the password change first.': '先にパスワード変更の確認にチェックしてください。',
        'Password saved. Reveal or copy it when you are ready to log in.': 'パスワードを保存しました。ログイン時に表示・コピーしてください。',
        "Could not read local accounts.": "この端末のアカウント一覧を読み込めませんでした。",
        "Try again": "再試行",
        "Choose a local account first.": "先にこの端末のアカウントを選択してください。",
        "Could not save the password. Use 8\u201316 ASCII letters or digits and check write access to the private credential key.": "パスワードを保存できませんでした。半角英数字8～16文字で入力し、パスワード管理用の鍵ファイルへの書き込み権限を確認してください。",
        "Check the game server address in Server Settings.": "サーバー設定でゲームサーバーのアドレスを確認してください。",
        "Could not copy. Check clipboard access and try again.": "コピーできませんでした。クリップボードへのアクセス権を確認して再試行してください。",
        "Cannot reach the server. Check the connection and try again.": "サーバーに接続できませんでした。接続を確認して再試行してください。",
        'Request failed.': 'リクエストに失敗しました。',
        "0.0.0.0 / :: is a listening address, not a client destination. On this device use the address above. On another device use this server device's LAN address and the same port.": '0.0.0.0 / :: はゲームに入力するアドレスではありません。同じ端末のゲームには上のアドレスを、別の端末のゲームにはこの端末のネットワーク（Wi-Fi）アドレスと同じポート番号を入力してください。',
        "On another device, a loopback address points to that device itself. Use this server device's reachable LAN address and port.": '別の端末のゲームからは、このアドレスでは接続できません。この端末のネットワーク（Wi-Fi）アドレスとポート番号を入力してください。'
    }
}
function native_language(fallback = 'en') {
    // ?l= of the app, then what the user chose, then the language of the server
    const chosen = localStorage.getItem('user_locale_chosen') ? localStorage.getItem('user_locale') : null
    const lang = (new URLSearchParams(location.search).get('l') || chosen || document.documentElement.lang || localStorage.getItem('user_locale') || fallback).toLowerCase().split(/[-_]/)[0]
    return lang
}
function native_text(text) {
    const lang = native_language()
    return (native_local_strings[lang] && native_local_strings[lang][text]) || text
}
function apply_native_language() {
    document.querySelectorAll('[data-native-text]').forEach(function(node) { node.textContent = native_text(node.dataset.nativeText) })
}
async function native_copy_text(text) {
    try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(text)
            return
        }
    } catch (_) {}
    const field = document.createElement('textarea')
    try {
        field.value = text
        field.style.position = 'fixed'
        field.style.opacity = '0'
        document.body.appendChild(field)
        field.select()
        if (document.execCommand('copy')) return
    } catch (_) {
        // Some embedded browsers deny both clipboard APIs.
    } finally {
        field.value = ''
        field.remove()
    }
    throw new Error(native_text('Could not copy. Check clipboard access and try again.'))
}
