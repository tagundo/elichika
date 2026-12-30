#pragma once
#include <cstddef>
#include <string>
#include <vector>

// Texts of SIFASFeatures.dylib, which has English ones only and no source
// here. "%@" stands for any value. Order: English, Korean, Japanese,
// Traditional Chinese.
#if defined(SIFAS_MV_JP)
#define ELICHIKA_MENU_BUILD(text)       // The library of the Japanese game shows no build number.
#else
#define ELICHIKA_MENU_BUILD(text) text
#endif
namespace elichika {
namespace clienttexts {
constexpr const char *texts[][4] = {
    {"Client settings", "클라이언트 설정", "クライアント設定", "用戶端設定"},
    {ELICHIKA_MENU_BUILD("Build %@\n") "FOV scale %@ to %@\nOrientation: %@\nFast intro: %@\n\nHide/Show settings button controls the overlay and is saved after restart. While hidden, %@ to open this menu. Server URL: Connection. Restore defaults shows the button.",
     ELICHIKA_MENU_BUILD("빌드 %@\n") "시야각(FOV) 배율 %@ ~ %@\n화면 방향: %@\n인트로 빠르게: %@\n\n설정 버튼 숨기기/표시는 게임 화면의 버튼에 적용되며 다시 시작한 뒤에도 유지됩니다. 숨긴 동안에는 %@ 이 메뉴가 열립니다. 서버 주소는 연결에서 바꿉니다. 기본값으로 되돌리면 버튼이 다시 표시됩니다.",
     ELICHIKA_MENU_BUILD("ビルド %@\n") "視野角(FOV)倍率 %@～%@\n画面の向き: %@\nイントロ高速: %@\n\n設定ボタンの表示/非表示はゲーム画面のボタンに適用され、再起動後も保存されます。非表示の間は、%@このメニューが開きます。サーバーURLは「接続」で変更します。初期設定に戻すとボタンが表示されます。",
     ELICHIKA_MENU_BUILD("版本 %@\n") "視野(FOV)倍率 %@ 至 %@\n畫面方向：%@\n快速開場：%@\n\n隱藏/顯示設定按鈕會套用到遊戲畫面上的按鈕，重新啟動後仍會保留。隱藏期間，%@即可開啟此選單。伺服器網址請在「連線」中變更。還原預設值後會再次顯示按鈕。"},
    {"hold the upper-right corner in game for %@ seconds", "게임 화면 오른쪽 위를 %@초 동안 길게 누르면", "ゲーム画面の右上を%@秒長押しすると", "在遊戲畫面右上角長按 %@ 秒"},
    {"hold the upper-right corner in game for %@ second", "게임 화면 오른쪽 위를 %@초 동안 길게 누르면", "ゲーム画面の右上を%@秒長押しすると", "在遊戲畫面右上角長按 %@ 秒"},
    {"hold the upper-right corner (%@) in game for %@ seconds", "게임 화면 오른쪽 위(%@)를 %@초 동안 길게 누르면", "ゲーム画面の右上（%@）を%@秒長押しすると", "在遊戲畫面右上角（%@）長按 %@ 秒"},
    {"hold the upper-right corner (%@) in game for %@ second", "게임 화면 오른쪽 위(%@)를 %@초 동안 길게 누르면", "ゲーム画面の右上（%@）を%@秒長押しすると", "在遊戲畫面右上角（%@）長按 %@ 秒"},
    {"This build has no verified feature configuration section.", "이 빌드에는 확인된 기능 설정 영역이 없습니다.", "このビルドには確認済みの機能設定領域がありません。", "此版本沒有經過驗證的功能設定區段。"},
    {"Portrait", "세로", "縦向き", "直向"},
    {"Landscape", "가로", "横向き", "橫向"},
    {"Auto", "자동", "自動", "自動"},
    {"On", "켜짐", "オン", "開"},
    {"Off", "꺼짐", "オフ", "關"},
    {"Connection", "연결", "接続", "連線"},
    {"Adjust FOV bounds", "시야각(FOV) 범위 조절", "視野角(FOV)の範囲を調整", "調整視野(FOV)範圍"},
    {"Orientation lock", "화면 방향 고정", "画面の向きを固定", "鎖定畫面方向"},
    {"Hide settings button", "설정 버튼 숨기기", "設定ボタンを隠す", "隱藏設定按鈕"},
    {"Show settings button", "설정 버튼 표시", "設定ボタンを表示", "顯示設定按鈕"},
    {"Disable fast intro", "인트로 빠르게 끄기", "イントロ高速をオフ", "關閉快速開場"},
    {"Enable fast intro", "인트로 빠르게 켜기", "イントロ高速をオン", "開啟快速開場"},
    {"Restore defaults", "기본값으로 되돌리기", "初期設定に戻す", "還原預設值"},
    {"Done", "닫기", "閉じる", "完成"},
    {"FOV bounds", "시야각(FOV) 범위", "視野角(FOV)の範囲", "視野(FOV)範圍"},
    {"Enter scales from 0.5 to 2.0. Minimum must be at most maximum. Original bounds: 0.75 to 1.0.",
     "0.5~2.0 사이의 배율을 입력하세요. 최솟값은 최댓값보다 클 수 없습니다. 원래 범위: 0.75~1.0.",
     "0.5～2.0の倍率を入力してください。最小値は最大値以下にしてください。元の範囲: 0.75～1.0。",
     "請輸入 0.5 至 2.0 的倍率。最小值不可大於最大值。原始範圍：0.75 至 1.0。"},
    {"Minimum scale", "최소 배율", "最小倍率", "最小倍率"},
    {"Maximum scale", "최대 배율", "最大倍率", "最大倍率"},
    {"Apply", "적용", "適用", "套用"},
    {"Use two numbers from 0.5 to 2.0, with minimum at most maximum.",
     "0.5~2.0 사이의 숫자 두 개를 입력하세요. 최솟값은 최댓값보다 클 수 없습니다.",
     "0.5～2.0の数値を2つ入力してください。最小値は最大値以下にしてください。",
     "請輸入兩個 0.5 至 2.0 的數字，且最小值不可大於最大值。"},
    {"Cancel", "취소", "キャンセル", "取消"},
    {"Choose portrait, landscape, or device rotation. On iPhone/iPad, rotate the device after applying if needed. On Mac, the game window may also need resizing.",
     "세로, 가로 또는 기기 회전을 선택하세요. iPhone/iPad에서는 적용한 뒤 필요하면 기기를 돌리세요. Mac에서는 게임 창 크기도 조절해야 할 수 있습니다.",
     "縦向き、横向き、またはデバイスの回転を選んでください。iPhone/iPadでは適用後に必要に応じてデバイスを回転してください。Macではゲームウインドウのサイズ変更も必要な場合があります。",
     "請選擇直向、橫向或跟隨裝置旋轉。在 iPhone/iPad 上，套用後如有需要請旋轉裝置。在 Mac 上可能還需要調整遊戲視窗大小。"},
    {"Current launch URL:\n%@\n\nSaved for next launch:\n%@\n\nPackaged URL:\n%@\n\nRestart the game after changes. 127.0.0.1 means this Mac/device. URL capacity: %@ UTF-16 characters. Local GL supports loopback; use the primary GL/JP build for longer LAN URLs.",
     "현재 실행 중인 주소:\n%@\n\n다음 실행에 저장된 주소:\n%@\n\n앱에 포함된 주소:\n%@\n\n바꾼 뒤에는 게임을 다시 시작하세요. 127.0.0.1은 이 Mac/기기입니다. 주소 길이 제한: UTF-16 %@자. Local GL은 루프백 주소를 지원하며, 더 긴 LAN 주소에는 기본 GL/JP 빌드를 사용하세요.",
     "現在の起動で使用中のURL:\n%@\n\n次回起動用に保存されたURL:\n%@\n\nアプリに含まれるURL:\n%@\n\n変更後はゲームを再起動してください。127.0.0.1はこのMac/デバイスです。URLの長さの上限: UTF-16で%@文字。Local GLはループバックに対応しています。長いLANのURLには通常のGL/JPビルドを使用してください。",
     "本次啟動使用的網址：\n%@\n\n下次啟動的網址：\n%@\n\nApp 內建網址：\n%@\n\n變更後請重新啟動遊戲。127.0.0.1 代表這台 Mac/裝置。網址長度上限：%@ 個 UTF-16 字元。Local GL 支援迴路位址；較長的區域網路網址請使用主要的 GL/JP 版本。"},
    {"Unavailable", "사용할 수 없음", "利用できません", "無法使用"},
    {"Change server URL", "서버 주소 변경", "サーバーURLを変更", "變更伺服器網址"},
    {"Use 127.0.0.1:8080", "127.0.0.1:8080 사용", "127.0.0.1:8080を使用", "使用 127.0.0.1:8080"},
    {"This build's server URL capacity could not be verified.", "이 빌드의 서버 주소 길이 제한을 확인하지 못했습니다.", "このビルドのサーバーURLの長さの上限を確認できませんでした。", "無法確認此版本的伺服器網址長度上限。"},
    {"Saved. Restart the game to use the server on this Mac/device.", "저장했습니다. 이 Mac/기기의 서버를 사용하려면 게임을 다시 시작하세요.", "保存しました。このMac/デバイスのサーバーを使用するにはゲームを再起動してください。", "已儲存。請重新啟動遊戲以使用這台 Mac/裝置上的伺服器。"},
    {"Public key", "공개 키", "公開鍵", "公開金鑰"},
    {"Use packaged URL", "앱에 포함된 주소 사용", "アプリに含まれるURLを使用", "使用 App 內建網址"},
    {"The packaged server URL will apply after restarting the game.", "게임을 다시 시작하면 앱에 포함된 서버 주소가 적용됩니다.", "ゲームを再起動すると、アプリに含まれるサーバーURLが適用されます。", "重新啟動遊戲後會套用 App 內建的伺服器網址。"},
    {"Server URL", "서버 주소", "サーバーURL", "伺服器網址"},
    {"Enter an http:// or https:// server URL, up to %@ UTF-16 characters. No username, password, query, or fragment. Restart to apply.",
     "http:// 또는 https:// 서버 주소를 UTF-16 %@자 이내로 입력하세요. 사용자 이름, 비밀번호, 쿼리, 프래그먼트는 넣을 수 없습니다. 다시 시작하면 적용됩니다.",
     "http://またはhttps://のサーバーURLをUTF-16で%@文字以内で入力してください。ユーザー名、パスワード、クエリ、フラグメントは使用できません。再起動後に適用されます。",
     "請輸入 http:// 或 https:// 伺服器網址，最多 %@ 個 UTF-16 字元。不可包含使用者名稱、密碼、查詢或片段。重新啟動後套用。"},
    {"Save", "저장", "保存", "儲存"},
    {"URL was not saved. This build accepts a valid http(s) URL of at most %@ UTF-16 characters, without spaces, credentials, query, or fragment. Local GL has a 21-character limit; use the primary GL/JP build for longer LAN URLs.",
     "주소를 저장하지 않았습니다. 이 빌드에는 UTF-16 %@자 이내의 올바른 http(s) 주소만 넣을 수 있으며 공백, 계정 정보, 쿼리, 프래그먼트는 사용할 수 없습니다. Local GL의 제한은 21자이므로 더 긴 LAN 주소에는 기본 GL/JP 빌드를 사용하세요.",
     "URLを保存しませんでした。このビルドではUTF-16で%@文字以内の有効なhttp(s) URLのみ使用でき、空白、認証情報、クエリ、フラグメントは使用できません。Local GLの上限は21文字です。長いLANのURLには通常のGL/JPビルドを使用してください。",
     "未儲存網址。此版本只接受最多 %@ 個 UTF-16 字元的有效 http(s) 網址，且不可包含空格、帳號資訊、查詢或片段。Local GL 上限為 21 個字元；較長的區域網路網址請使用主要的 GL/JP 版本。"},
    {"Saved. Restart the game to apply the server URL.", "저장했습니다. 서버 주소를 적용하려면 게임을 다시 시작하세요.", "保存しました。サーバーURLを適用するにはゲームを再起動してください。", "已儲存。請重新啟動遊戲以套用伺服器網址。"},
    {"Server public key", "서버 공개 키", "サーバー公開鍵", "伺服器公開金鑰"},
    {"Only change this when your server provides an RSAKeyValue XML public key. Maximum: %@ UTF-16 characters. Clear the field to restore the packaged key. Restart to apply.",
     "서버가 RSAKeyValue XML 공개 키를 제공하는 경우에만 바꾸세요. 최대 UTF-16 %@자입니다. 비워 두면 앱에 포함된 키로 되돌립니다. 다시 시작하면 적용됩니다.",
     "サーバーがRSAKeyValue XMLの公開鍵を提供している場合のみ変更してください。上限はUTF-16で%@文字です。空欄にするとアプリに含まれる鍵に戻ります。再起動後に適用されます。",
     "只有在伺服器提供 RSAKeyValue XML 公開金鑰時才需要變更。最多 %@ 個 UTF-16 字元。清空欄位可還原 App 內建金鑰。重新啟動後套用。"},
    {"Key was not saved. Paste compact RSAKeyValue XML with valid base64 Modulus and Exponent, within this build's length limit.",
     "키를 저장하지 않았습니다. 올바른 base64 Modulus와 Exponent가 있는 줄바꿈 없는 RSAKeyValue XML을 이 빌드의 길이 제한 안에서 붙여 넣으세요.",
     "鍵を保存しませんでした。有効なbase64のModulusとExponentを含む、改行のないRSAKeyValue XMLを、このビルドの長さの上限内で貼り付けてください。",
     "未儲存金鑰。請貼上精簡的 RSAKeyValue XML，其中需包含有效的 base64 Modulus 與 Exponent，且不超過此版本的長度上限。"},
    {"Saved. Restart the game to apply the public key.", "저장했습니다. 공개 키를 적용하려면 게임을 다시 시작하세요.", "保存しました。公開鍵を適用するにはゲームを再起動してください。", "已儲存。請重新啟動遊戲以套用公開金鑰。"},
};

inline std::vector<std::string> pieces(const std::string &format) {
    std::vector<std::string> result;
    size_t start = 0;
    for (size_t at; (at = format.find("%@", start)) != std::string::npos; start = at + 2) result.push_back(format.substr(start, at - start));
    result.push_back(format.substr(start));
    return result;
}
// The values that turn format into text.
inline bool match(const std::string &format, const std::string &text, std::vector<std::string> &values) {
    const auto parts = pieces(format);
    values.clear();
    if (parts.size() == 1) return format == text;
    if (text.compare(0, parts[0].size(), parts[0])) return false;
    size_t at = parts[0].size();
    for (size_t index = 1; index < parts.size(); ++index) {
        const std::string &part = parts[index];
        const bool last = index + 1 == parts.size();
        if (last && text.size() < at + part.size()) return false;
        const size_t next = last ? text.size() - part.size() : text.find(part, at);
        if (next == std::string::npos || text.compare(next, part.size(), part)) return false;
        values.push_back(text.substr(at, next - at));
        at = next + part.size();
    }
    return true;
}
// language: the column above. An unknown text is returned unchanged.
inline std::string translate(const std::string &text, size_t language) {
    if (!language || language > 3) return text;
    std::vector<std::string> values;
    for (const auto &row : texts) {
        if (!match(row[0], text, values)) continue;
        const auto parts = pieces(row[language]);
        std::string result = parts[0];
        for (size_t index = 0; index < values.size(); ++index) result += translate(values[index], language) + parts[index + 1];
        return result;
    }
    return text;
}
}
}
