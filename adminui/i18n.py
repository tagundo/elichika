"""Admin-panel interface translations (self-contained).

The admin WebUI works in English by default and can switch to Korean ("ko") or
Japanese ("ja"). English source strings are the keys and the fallback, so any
untranslated string is served as-is. The app sets the SIFAS_LANG environment
variable to the user's chosen UI language; the server reads it (see server.py)
so the dev tools match the rest of the app.

This mirrors webtools/i18n.py so both web UIs behave the same way.
"""

DEFAULT_LANGUAGE = "en"

_ORDER = ("en", "ko", "ja")
LANGUAGE_NAMES = {"en": "English", "ko": "한국어", "ja": "日本語"}


def normalize(code):
    """Return a supported code ("en"/"ko"/"ja") or None if unrecognised."""
    if not code:
        return None
    c = str(code).strip().lower().replace("-", "_").split("_")[0].split(".")[0]
    if c in ("en", "eng"):
        return "en"
    if c in ("ko", "kr", "kor"):
        return "ko"
    if c in ("ja", "jp", "jpn"):
        return "ja"
    return None


def language_options():
    return [(c, LANGUAGE_NAMES[c]) for c in _ORDER]


def tr(text, lang=None):
    """Translate *text* into *lang* (English is the key and the fallback)."""
    code = normalize(lang) or DEFAULT_LANGUAGE
    if code != DEFAULT_LANGUAGE:
        return _TABLES.get(code, {}).get(text, text)
    return text


def all_strings(lang):
    return dict(_TABLES.get(normalize(lang) or DEFAULT_LANGUAGE, {}))


# _TABLES[lang] maps an English source string -> its translation.
_TABLES = {
    "ko": {
        "Cancelled before anything was installed.": "설치하기 전에 취소했습니다.",
        "Nothing new was installed. If the server was running, start it again.": "새로 설치한 것은 없습니다. 서버가 실행 중이었다면 다시 시작해 주세요.",
        "{key}: installed {done}/{total} file(s) — {tail}": "파일 {done}/{total}개 설치 완료 — {tail}",
        "restart the server to apply.": "서버를 다시 시작한 뒤 게임을 다시 실행하면 적용됩니다.",
        "server restart requested.": "서버를 다시 시작합니다.",
        "server restarted.": "서버를 다시 시작했습니다. 게임을 다시 실행하면 적용됩니다.",
        "server remains stopped.": "서버는 중지된 상태입니다. 게임을 하려면 서버를 다시 시작해 주세요.",
        "Costume added to the game.": "의상을 게임에 추가했습니다.",
        "Make Installed Costumes Work in Both Games": "설치된 의상을 양쪽 게임용으로 만들기",
        "Costumes that were installed for the Android or the iOS game (iPhone, iPad, Mac) only get the version for the other one, too. Their numbers, names and owners stay. The ZIP is not needed.": "Android 또는 iOS(iPhone, iPad, Mac) 게임용으로만 설치된 의상에 나머지 게임용도 추가합니다. 의상 번호와 이름, 보유 상태는 그대로이고 ZIP은 필요 없습니다.",
        "Make them work in both": "양쪽 게임용으로 만들기",
        "Costumes that work in only one game": "한쪽 게임에서만 쓸 수 있는 의상",
        "Choose some of them, or none to complete all.": "일부만 고를 수 있습니다. 고르지 않으면 모두 추가합니다.",
        "Installed costumes that work in only one game: {n}.": "설치된 의상 {n}개는 한쪽 게임에서만 쓸 수 있습니다.",
        "Installed costumes completed: {done} of {total} — {tail}": "의상 {total}개 중 {done}개에 추가했습니다 — {tail}",
        "costume installer only installed {installed}/{planned} addons from {name}; check the log. {refused}": "{name}의 의상 {planned}개 중 {installed}개만 설치했습니다. 자세한 내용은 로그를 확인해 주세요. {refused}",
        "costume installer did not install {name}; check the log": "{name}을(를) 설치하지 못했습니다. 로그를 확인해 주세요.",
        "Select up to 100 installations. Review first, then confirm removal. Older installations without a receipt appear in the unclassified legacy group.": "설치 항목을 최대 100개 선택하세요. 먼저 검토한 뒤 삭제를 확정합니다. 설치 기록이 없는 이전 항목은 유형 미확인 이전 설치 항목 그룹에 표시됩니다.",
        "Select up to 100 clones. Review first, then confirm removal. Only verified clones are listed; unclassified legacy installations are available under Remove Costume.": "복제 의상을 최대 100개 선택하세요. 먼저 검토한 뒤 삭제를 확정합니다. 확인된 복제 의상만 표시하며, 유형 미확인 이전 설치 항목은 의상 삭제에서 찾을 수 있습니다.",
        "Unclassified legacy installations": "유형 미확인 이전 설치 항목",
        "Unclassified legacy installation: ": "유형 미확인 이전 설치 항목: ",
        "Without an installation receipt, its costume or clone type cannot be verified. Review and a recovery backup are still required; unowned assets remain cached.": "설치 기록이 없어 의상인지 복제 의상인지 확인할 수 없습니다. 삭제 전 검토와 복구용 백업은 필수이며, 소유 관계가 확인되지 않은 에셋은 캐시에 남습니다.",
        "Selected installations: ": "선택한 설치 항목: ",
        "Back up and remove selected installations": "백업 후 선택한 설치 항목 삭제",
        "Removed installations: ": "삭제한 설치 항목: ",
        "This selection includes built-in costumes. Remove all selected installations? A backup will be kept. This affects every account.": "선택 항목에 기본 제공 의상이 포함되어 있습니다. 선택한 설치 항목을 모두 삭제할까요? 복구용 백업을 남기며 모든 계정에 적용됩니다.",
        "Remove all selected installations": "선택한 설치 항목 모두 삭제",
        "Remove Costume": "의상 삭제",
        "Remove Clone": "복제 의상 삭제",
        "Review and remove installed costumes. Original game costumes and costumes currently in use are protected. A recovery backup is always kept.": "설치한 의상을 확인한 뒤 삭제합니다. 원본 의상과 사용 중인 의상은 보호되며, 복구용 백업을 반드시 남깁니다.",
        "Review and remove installed clones. Costumes and original game assets are protected. A recovery backup is always kept.": "설치한 복제 의상을 확인한 뒤 삭제합니다. 의상과 게임 원본 에셋은 보호되며, 복구용 백업을 반드시 남깁니다.",
        "Installed costumes": "설치된 의상",
        "Installed clones": "설치된 복제 의상",
        "Select up to 100 clones. Review first, then confirm removal.": "복제 의상을 최대 100개 선택하세요. 먼저 검토한 뒤 삭제를 확정합니다.",
        "Select up to 100 clones per removal.": "한 번에 삭제할 복제 의상은 최대 100개까지 선택하세요.",
        "Select clones, review their use, then confirm removal.": "복제 의상을 선택해 사용 내역을 검토한 뒤 삭제를 확정하세요.",
        "Search clones": "복제 의상 검색",
        "Selected clones: ": "선택한 복제 의상: ",
        "Reviewing selected clones…": "선택한 복제 의상 검토 중…",
        "Removing selected clones…": "선택한 복제 의상 삭제 중…",
        "Back up and remove selected costumes": "백업 후 선택한 의상 삭제",
        "Back up and remove selected clones": "백업 후 선택한 복제 의상 삭제",
        "Removed clones: ": "삭제한 복제 의상: ",
        "Remove these dependent installations first, then review again. They are not included in this removal.": "아래의 종속 설치 항목을 먼저 삭제한 뒤 다시 검토하세요. 이번 삭제에는 포함되지 않습니다.",
        "Clone: ": "복제 의상: ",
        "Costume / scene: ": "의상 / 장면: ",
        "Game Graphics Quality": "게임 화질 설정",
        "SIFAS MV shadows": "SIFAS MV 그림자",
        "Choose performer shadows for regular songs on this server. Reopen the MV to apply to playback and MP4 export. SIFAC songs keep their own shadows. Requires a compatible client.": "이 서버의 일반 곡에 사용할 인물 그림자를 선택합니다. MV를 다시 열면 재생과 MP4 내보내기에 적용됩니다. SIFAC 곡은 그대로 유지됩니다. 지원하는 클라이언트가 필요합니다.",
        "Shadow style": "그림자 방식",
        "SIFAS · Original (default)": "SIFAS · 기존 그림자 (기본값)",
        "SIFAC · Projected silhouette": "SIFAC · 인물 실루엣 그림자",
        "Save shadow settings": "그림자 설정 저장",
        "Shadow settings saved. Reopen the MV.": "그림자 설정을 저장했습니다. MV를 다시 열어 주세요.",
        "Edit the game’s live and MV graphics profiles. Changes are saved to the game database and apply after reconnecting the game.":
            "게임의 라이브·MV 화질 프로필을 편집합니다. 변경 내용은 게임 데이터베이스에 저장되며 게임을 다시 연결하면 적용됩니다.",
        "Remove Costume / Clone": "의상/복제 의상 삭제",
        "Review and remove installed costumes or clones. Original game costumes and costumes currently in use are protected. A recovery backup is always kept.":
            "설치한 의상이나 복제 의상을 확인한 뒤 삭제합니다. 원본 의상과 사용 중인 의상은 보호되며, 복구용 백업을 반드시 남깁니다.",
        "Installed costume or clone": "설치된 의상 또는 복제 의상",
        "Show and allow removal of built-in costumes (advanced)": "기본 제공 의상 표시 및 삭제 허용 (고급)",
        "Built-in costumes require an additional confirmation popup. Game-required references stay protected.":
            "기본 제공 의상은 별도 확인 팝업에 동의해야 삭제됩니다. 게임에서 필수로 참조하는 의상은 계속 보호합니다.",
        "Built-in costume: ": "기본 제공 의상: ",
        "Remove a built-in costume?": "기본 제공 의상을 삭제할까요?",
        "Remove built-in costume": "기본 제공 의상 삭제",
        "Remove this built-in costume? A backup will be kept. This affects every account. Continue?":
            "이 기본 제공 의상을 삭제할까요? 복구용 백업을 남기며, 모든 계정에 적용됩니다. 삭제를 진행하시겠습니까?",
        "Change used costumes to the character's default before removing": "사용 중인 의상을 캐릭터의 기본 의상으로 변경 후 삭제",
        "Review the HOME and MV slots that will change before confirming removal.": "삭제를 확정하기 전에 변경될 홈·MV 편성 항목을 확인합니다.",
        "Used costumes will change to each character's default: ": "기본 의상으로 변경할 사용 항목: ",
        "Copy a costume to several characters at once (adds a separate clone for each selected character).":
            "선택한 여러 캐릭터에게 의상을 한 번에 복제합니다. 대상마다 독립된 모델을 만듭니다.",
        "Target characters": "대상 캐릭터 (여러 명 선택)",
        "Select every character to receive a clone. Each receives independent model assets.":
            "복제할 대상 캐릭터를 모두 체크하세요. 대상마다 독립된 모델 에셋을 사용합니다.",
        "Review removal": "삭제 내용 확인",
        "Removal review": "삭제 전 확인",
        "Costume IDs: ": "의상 ID: ",
        "Database rows: ": "데이터베이스 항목: ",
        "Owned files: ": "전용 파일: ",
        "The server will stop. A recovery backup is kept; user progress and shared assets are preserved.":
            "서버를 중지하고 복구용 백업을 만든 뒤 삭제합니다. 사용자 진행 상황과 공유 에셋은 유지됩니다.",
        "Assets without proven ownership remain cached.": "소유 관계가 확인되지 않은 에셋은 캐시에 남겨 둡니다.",
        "Back up and remove this costume / clone": "백업 후 이 의상/복제 의상 삭제",
        "Removal blocked. Change outfits or MV teams that use this costume, then review again.":
            "삭제할 수 없습니다. 이 의상을 사용하는 홈 의상·MV 편성 등을 변경한 뒤 다시 확인하세요.",
        "Installed costumes or clones": "설치된 의상 또는 복제 의상 (여러 개 선택)",
        "Select up to 100 costumes. Review first, then confirm removal.": "의상을 최대 100개 선택하세요. 먼저 검토한 뒤 삭제를 확정합니다.",
        "Select up to 100 costumes per removal.": "한 번에 삭제할 의상은 최대 100개까지 선택하세요.",
        "Select one or several costumes. Review first, then confirm removal.": "한 개 또는 여러 의상을 선택하세요. 먼저 검토한 뒤 삭제를 확정합니다.",
        "Select costumes, review their use, then confirm removal.": "의상을 선택해 사용 내역을 검토한 뒤 삭제를 확정하세요.",
        "Search costumes": "의상 검색",
        "Selected costumes: ": "선택한 의상: ",
        "Reviewing selected costumes…": "선택한 의상 검토 중…",
        "Removing selected costumes…": "선택한 의상 삭제 중…",
        "Review complete — not deleted yet": "검토 완료 — 아직 삭제되지 않았습니다",
        "Review complete — removal blocked": "검토 완료 — 삭제가 차단되었습니다",
        "Review result unavailable — review again": "검토 결과를 확인하지 못했습니다 — 다시 검토하세요",
        "Review cancelled — nothing was removed": "검토 취소 — 삭제되지 않았습니다",
        "Review failed — nothing was removed": "검토 실패 — 삭제되지 않았습니다",
        "Removal complete": "삭제 완료",
        "Removal complete — check the log": "삭제 완료 — 로그를 확인하세요",
        "Removal was not confirmed — check the log": "삭제 결과를 확인하지 못했습니다 — 로그를 확인하세요",
        "Removal cancelled — check the log": "삭제 취소 — 로그를 확인하세요",
        "Removal failed — check the log": "삭제 실패 — 로그를 확인하세요",
        "Selection changed — review again": "선택 항목이 변경되었습니다 — 다시 검토하세요",
        "Back up and remove selected costumes / clones": "백업 후 선택한 의상/복제 의상 삭제",
        "Remove selected built-in costumes?": "선택한 기본 제공 의상을 삭제할까요?",
        "This selection includes built-in costumes. Remove all selected costumes? A backup will be kept. This affects every account.": "선택 항목에 기본 제공 의상이 포함되어 있습니다. 선택한 의상을 모두 삭제할까요? 복구용 백업을 남기며 모든 계정에 적용됩니다.",
        "Remove all selected costumes": "선택한 의상 모두 삭제",
        "Removed costumes: ": "삭제한 의상: ",
        "Restart the server and game to apply the removal.": "삭제 내용을 적용하려면 서버와 게임을 다시 시작하세요.",
        "Recovery backup: ": "복구용 백업: ",
        "Removal finished, but the job reported an error or cancellation. Check the log.": "삭제는 완료됐지만 작업에서 오류 또는 취소가 보고됐습니다. 로그를 확인하세요.",
        "Show log": "로그 보기",
        "No job was started.": "작업이 시작되지 않았습니다.",
        # static UI chrome (client-side, app.js / index.html)
        "elichika · Database Admin": "elichika · 서버 콘텐츠",
        "Pick a tool on the left.": "왼쪽에서 도구를 선택하세요.",
        "Running…": "실행 중…",
        "running…": "실행 중…",
        "Cancel": "취소",
        "Run": "실행",
        "Failed to load tools: ": "도구를 불러오지 못했습니다: ",
        "Please fill in: ": "먼저 입력하거나 골라 주세요: ",
        "— (press ↻ to load) —": "— (↻를 눌러 불러오기) —",
        "Load options": "목록 새로 고침",
        "loading…": "불러오는 중…",
        "— none —": "— 없음 —",
        "done ✓": "완료 ✓",
        "cancelled": "취소됨",
        "error ✗": "오류 ✗",
        "Job": "작업",
        "[cancelling…]": "[취소하는 중…]",
        "ERROR: ": "오류: ",
        # tool labels
        "Backup Database": "데이터베이스 백업",
        "Clear Pack Cache": "받아 둔 게임 파일 지우기",
        "Delete downloaded game packs (sukusta/packs) to free storage. Installed mods are kept. Missing packs re-download when you play.":
            "받아 둔 게임 파일(sukusta/packs)을 지워 저장 공간을 확보합니다. 설치한 모드는 지우지 않습니다. 없는 파일은 게임을 할 때 다시 받습니다.",
        "Restore Database": "데이터베이스 복원",
        "Costume Clone": "의상 복제",
        "Extract / Decrypt Assets": "게임에서 의상 모델 꺼내기",
        "Decrypt a character's costume model out of the game packs into the shared extracted/ folder, ready for the Asset editing tools. Missing packs are pulled from the CDN when enabled.":
            "캐릭터의 의상 모델을 게임 파일에서 꺼내 공유 extracted/ 폴더에 저장합니다(에셋 편집 도구에서 바로 사용). 없는 게임 파일은 ‘인터넷에서 받기’가 켜져 있으면 자동으로 받아옵니다.",
        "Character": "캐릭터",
        "Costume to extract": "추출할 의상",
        "Costumes to extract": "추출할 의상 (여러 개 선택)",
        "Hold Ctrl/Cmd (or drag) to pick several costumes to extract at once.":
            "Ctrl/Cmd를 누른 채(또는 드래그) 여러 의상을 한 번에 추출하도록 선택합니다.",
        "Download missing packs from CDN": "없는 게임 파일은 인터넷에서 받기",
        "Also output colour variants (irochi)": "색상 변형(이로치)도 함께 출력",
        "When a costume has an irochi (alternate-colour) version, decrypt its recolour textures and composite them onto the model automatically, so a ready-to-use recoloured model comes out alongside the base.":
            "의상에 이로치(다른 색상) 버전이 있으면, 그 색상 텍스처를 자동으로 꺼내 모델에 합성합니다. 기본 모델과 함께 바로 쓸 수 있는 다른 색상 모델이 나옵니다.",
        "Off = only use packs already downloaded locally.": "끄면 이미 받아 둔 게임 파일만 사용합니다.",
        "Install Costume (zip)": "의상 설치 (zip)",
        "Install Live / Song (zip)": "라이브 / 곡 설치 (zip)",
        "Card": "카드",
        "Live": "라이브",
        "Remove a card or live add-on": "카드·라이브 애드온 제거",
        "Recover a JP card ZIP installation record": "JP 카드 ZIP 설치 기록 복구",
        "Recover an ordinary song ZIP installation record": "일반 곡 ZIP 설치 기록 복구",
        "Compare the original ZIP with the backup made immediately before installation. A match saves only the record. Later removal keeps pack and chart files.": "설치 직전 백업과 원본 ZIP으로 현재 설치 내용을 확인합니다. 일치하면 기록만 저장합니다. 나중에 제거해도 팩과 채보 파일은 남습니다.",
        "Database backup made just before installation": "설치 직전 DB 백업",
        "No database backups found. Unrecorded installations will be kept.": "DB 백업이 없습니다. 기록이 없는 설치 항목은 그대로 유지됩니다.",
        "Original add-on ZIP": "설치에 사용한 원본 ZIP",
        "Select the original ZIP or choose “Add files”. Allow space for a copy of the ZIP and uncompressed databases.": "원본 ZIP을 선택하세요. 없으면 ‘파일 추가’를 누르세요. ZIP 사본과 압축을 푼 DB를 담을 여유 공간이 필요합니다.",
        "Choose the original ZIP and the database backup made immediately before installation.": "설치 직전 DB 백업과 원본 ZIP을 선택하세요.",
        "Could not verify this installation against the backup and ZIP. No record was added.": "백업과 ZIP으로 설치 내용을 확인하지 못했습니다. 기록은 추가되지 않았습니다.",
        "This add-on already has an installation record.": "이미 설치 기록이 있는 애드온입니다.",
        "Installation record recovered. You can now remove the database entries separately. Pack and chart files are kept.": "설치 기록을 복구했습니다. ‘카드·라이브 애드온 제거’에서 DB 항목만 제거할 수 있습니다. 팩과 채보 파일은 보존됩니다.",
        "Keep files": "파일 보존",
        "Recover a missing record first. Entries marked “Keep files” remove database entries only.": "설치 기록이 없다면 먼저 복구하세요. ‘파일 보존’ 항목은 DB에서만 제거합니다.",
        "This stops the server and removes the selected data. “Keep files” entries retain packs and charts. Other entries also remove their files. Keep the original ZIP for reinstallation.": "서버를 멈추고 선택한 데이터를 제거합니다. ‘파일 보존’ 항목은 팩과 채보 파일을 남깁니다. 나머지는 파일도 제거합니다. 다시 설치할 때 쓸 원본 ZIP을 보관하세요.",
        "Recover a copied song’s installation record": "복제 곡 설치 기록 복구",
        "Compare an older copied song with its original ZIP and automatic backup. Only a matching installation record is saved. This does not remove the song or restore a database.": "예전에 복제한 곡을 원본 ZIP 및 복제 직전 자동 백업과 대조해 일치할 때만 설치 기록을 만듭니다. 곡을 제거하거나 DB를 복원하지 않습니다.",
        "Check and recover record": "확인 후 기록 복구",
        "Backup made before copying the song": "복제 직전 자동 백업",
        "No automatic backups of copied songs were found. Keep unrecorded data in place.": "복제 직전 자동 백업을 찾을 수 없습니다. 기록이 없는 항목은 그대로 유지됩니다.",
        "Original Live Addon ZIP": "복제에 사용한 원본 ZIP",
        "Choose the ZIP used when copying the song. Use “Add files” if it is missing.": "복제할 때 쓴 ZIP을 고르세요. 목록에 없으면 ‘파일 추가’로 가져오세요.",
        "Select the original clone ZIP and its pre-installation backup. Nothing was recovered.": "복제에 사용한 원본 ZIP과 복제 직전 자동 백업을 고르세요. 복구한 기록이 없습니다.",
        "The backup, ZIP and installed copy do not match. No installation record was added.": "백업·ZIP·설치된 곡의 일치를 확인하지 못했습니다. 설치 기록을 추가하지 않았습니다.",
        "This song already has an installation record.": "이 곡은 이미 설치 기록이 있습니다.",
        "Record recovery cancelled.": "설치 기록 복구를 취소했습니다.",
        "Recovered the installation record. You can now review the copy in Remove a card or live add-on.": "설치 기록을 복구했습니다. ‘카드·라이브 애드온 제거’에서 복제 곡을 확인할 수 있습니다.",
        "Remove the selected add-on?": "선택한 애드온을 제거할까요?",
        "Installed add-on": "설치한 애드온",
        "No recorded card or live installations.": "설치 기록이 있는 카드나 라이브가 없습니다.",
        "Choose a recorded installation.": "설치 기록에서 항목을 선택하세요.",
        "The installation has changed. Check the game data and the latest backup.": "설치 이후 내용이 바뀌었습니다. 게임 데이터와 최근 백업을 확인하세요.",
        "An account or another installation still uses this add-on.": "계정이나 다른 설치 항목이 이 애드온을 사용 중입니다.",
        "Removal cancelled.": "제거를 취소했습니다.",
        "Add-on removed. Start the server and reconnect the game.": "애드온을 제거했습니다. 서버를 시작하고 게임에 다시 접속하세요.",
        "Install Card (zip)": "카드 설치 (zip)",
        "Install Tower / DLP (zip)": "타워 / DLP 설치 (zip)",
        "Import DB SQL (.sql)": "SQL 파일 적용 (.sql, 고급)",
        "Swap JP Client Dictionary": "일본판 게임 글자를 다른 언어로 바꾸기",
        # tool descriptions
        "Copy all game / server / user databases into a timestamped backup folder.":
            "게임·서버·계정 데이터베이스 전체를 날짜와 시간이 붙은 백업 폴더에 복사합니다.",
        "Restore databases from a previous backup (your current state is backed up first.)":
            "이전 백업에서 데이터베이스를 복원합니다(현재 상태는 먼저 백업됩니다).",
        "Restore databases from a previous backup (your current state is backed up first).":
            "이전 백업에서 데이터베이스를 복원합니다(현재 상태는 먼저 백업됩니다).",
        "Copy a costume from one character to another (adds a cloned suit for every user).":
            "한 캐릭터의 의상을 다른 캐릭터로 복사합니다(모든 사용자에게 복제 의상 추가).",
        "Install a costume add-on zip into the server database. Drop the zip into sukusta/suit (or use the file picker), then pick it.":
            "의상 ZIP 파일을 서버에 설치합니다. ‘파일 추가’로 고르거나 sukusta/suit 폴더에 넣어 둔 뒤 목록에서 고르세요.",
        "Install a live (song) add-on zip into the server database. Drop the zip into sukusta/live.":
            "곡(라이브) ZIP 파일을 서버에 설치합니다. zip을 sukusta/live 에 넣으세요.",
        "Install a card add-on zip into the server database. The card is added to the Japanese game only, on Android and iOS. Drop the zip into sukusta/card.":
            "카드 ZIP 파일을 서버에 설치합니다. 카드는 일본판 게임(Android, iOS)에만 추가됩니다. zip을 sukusta/card 에 넣으세요.",
        "Install a tower / DLP add-on zip. Drop the zip into sukusta/tower.":
            "타워 / DLP ZIP 파일을 설치합니다. zip을 sukusta/tower 에 넣으세요.",
        "Import a .sql patch into the master / user databases (advanced). Drop the file into sukusta/sql.":
            "게임·계정 데이터에 .sql 파일의 내용을 적용합니다(고급). 잘 아는 경우에만 쓰세요. 파일을 sukusta/sql 에 넣으세요.",
        "Swap the JP client's text for another language's dictionary. To revert, swap back to ja.":
            "일본판 게임에 나오는 글자를 다른 언어로 바꿉니다. 되돌리려면 다시 ja(일본어)로 바꾸세요.",
        # field labels
        "File to install": "설치할 파일",
        "Files to install": "설치할 파일 (여러 개 선택)",
        "Base live ID (optional)": "원본 곡 ID (선택)",
        "Use this song as the base and apply the overrides in the ZIP. Leave blank to use the ZIP setting or install the song normally.":
            "이 곡을 바탕으로 ZIP에 지정된 항목을 적용합니다. 비워 두면 ZIP의 설정을 사용하거나 곡을 일반 방식으로 설치합니다.",
        "Enter a positive base live ID.": "원본 곡 ID를 양의 정수로 입력하세요.",
        "Back up the database first": "시작하기 전에 지금 상태를 백업해 두기 (권장)",
        "Stop the elichika server first": "작업하는 동안 서버 중지 (권장)",
        "Automatically restart the server after installation": "설치가 끝나면 서버를 자동으로 다시 시작",
        "In the app: stop a running server before installing and restart it after all files succeed. A stopped server stays off. Failed or cancelled installs stay stopped.":
            "앱에서는 실행 중인 서버를 먼저 중지하고, 모든 파일 설치가 성공하면 다시 시작합니다. 중지되어 있던 서버는 시작하지 않습니다. 실패하거나 취소하면 서버는 중지된 채로 둡니다.",
        "Backup to restore": "복원할 백업",
        "Source character": "원본 캐릭터",
        "Costume to clone": "복제할 의상",
        "Rina board / bare face": "리나 보드·맨얼굴",
        "Target character": "대상 캐릭터",
        "Back up databases first": "시작하기 전에 지금 상태를 백업해 두기 (권장)",
        "Language to use": "사용할 언어",
        # help text
        "Recommended: these tools modify the server's database files.":
            "서버를 실행한 채로 하면 데이터가 깨질 수 있습니다. 서버가 중지된 동안에는 게임에 접속할 수 없습니다.",
        "Pick a character, then press ↻ to list their costumes.":
            "캐릭터를 고른 뒤 ↻를 눌러 의상 목록을 불러오세요.",
        "Pick a character to list their costumes — or use search below.":
            "캐릭터를 고르면 의상 목록이 나옵니다 — 또는 아래 검색을 사용하세요.",
        "Or search costumes": "또는 의상 검색",
        "Type part of a costume or character name to search across everyone.":
            "의상 또는 캐릭터 이름 일부를 입력하면 전체에서 검색합니다.",
        "Extract all matches": "일치 항목 모두 추출",
        "Extract every costume in the list above (the character's costumes, or all search matches) instead of just the one picked.":
            "고른 하나가 아니라 위 목록의 모든 의상(캐릭터의 의상 또는 검색 결과 전체)을 추출합니다.",
        "Recommended: a full DB backup is taken before the clone.":
            "권장: 복제하기 전에 데이터베이스 전체를 백업합니다.",
        "Files in sukusta/{folder} and …/addons appear here.":
            "sukusta/{folder} 와 …/addons 의 파일이 여기에 표시됩니다.",
        "Files in sukusta/{folder} and …/addons appear here. Hold Ctrl/Cmd (or drag) to select several — they install one after another.":
            "sukusta/{folder} 와 …/addons 의 파일이 여기에 표시됩니다. Ctrl/Cmd를 누른 채(또는 드래그) 여러 개를 선택하면 차례로 설치됩니다.",
    },
    "ja": {
        "Cancelled before anything was installed.": "インストール前にキャンセルしました。",
        "Nothing new was installed. If the server was running, start it again.": "新しくインストールしたものはありません。サーバーが動いていた場合は、もう一度起動してください。",
        "{key}: installed {done}/{total} file(s) — {tail}": "{done}/{total}個のファイルをインストールしました — {tail}",
        "restart the server to apply.": "サーバーを再起動してからゲームを起動し直すと反映されます。",
        "server restart requested.": "サーバーを再起動します。",
        "server restarted.": "サーバーを再起動しました。ゲームを起動し直すと反映されます。",
        "server remains stopped.": "サーバーは停止したままです。ゲームをするにはサーバーをもう一度開始してください。",
        "Costume added to the game.": "衣装をゲームに追加しました。",
        "Make Installed Costumes Work in Both Games": "インストール済みの衣装を両方のゲーム用にする",
        "Costumes that were installed for the Android or the iOS game (iPhone, iPad, Mac) only get the version for the other one, too. Their numbers, names and owners stay. The ZIP is not needed.": "Android用またはiOS用（iPhone、iPad、Mac）だけでインストールされた衣装に、もう一方のゲーム用も追加します。衣装の番号、名前、所持状態はそのままで、ZIPは必要ありません。",
        "Make them work in both": "両方のゲーム用にする",
        "Costumes that work in only one game": "片方のゲームでしか使えない衣装",
        "Choose some of them, or none to complete all.": "一部だけ選べます。選ばなければすべてに追加します。",
        "Installed costumes that work in only one game: {n}.": "インストール済みの衣装{n}着は片方のゲームでしか使えません。",
        "Installed costumes completed: {done} of {total} — {tail}": "衣装{total}着のうち{done}着に追加しました — {tail}",
        "costume installer only installed {installed}/{planned} addons from {name}; check the log. {refused}": "{name}の衣装{planned}着のうち{installed}着だけインストールしました。詳しくはログを確認してください。{refused}",
        "costume installer did not install {name}; check the log": "{name}をインストールできませんでした。ログを確認してください。",
        "Select up to 100 installations. Review first, then confirm removal. Older installations without a receipt appear in the unclassified legacy group.": "インストールを最大100件選択してください。内容を確認してから削除を確定します。記録のない古いインストールは、種類不明の旧インストールとして表示されます。",
        "Select up to 100 clones. Review first, then confirm removal. Only verified clones are listed; unclassified legacy installations are available under Remove Costume.": "クローンを最大100件選択してください。内容を確認してから削除を確定します。確認済みのクローンだけを表示します。種類不明の旧インストールは「衣装の削除」で確認できます。",
        "Unclassified legacy installations": "種類不明の旧インストール",
        "Unclassified legacy installation: ": "種類不明の旧インストール: ",
        "Without an installation receipt, its costume or clone type cannot be verified. Review and a recovery backup are still required; unowned assets remain cached.": "インストール記録がないため、衣装かクローンかを確認できません。削除前の確認と復元用バックアップは必須で、所有関係が不明なアセットはキャッシュに残ります。",
        "Selected installations: ": "選択したインストール: ",
        "Back up and remove selected installations": "バックアップして選択したインストールを削除",
        "Removed installations: ": "削除したインストール: ",
        "This selection includes built-in costumes. Remove all selected installations? A backup will be kept. This affects every account.": "選択内容にゲーム標準の衣装が含まれます。選択したインストールをすべて削除しますか？バックアップが保存され、すべてのアカウントに影響します。",
        "Remove all selected installations": "選択したインストールをすべて削除",
        "Remove Costume": "衣装の削除",
        "Remove Clone": "クローンの削除",
        "Review and remove installed costumes. Original game costumes and costumes currently in use are protected. A recovery backup is always kept.": "インストール済みの衣装を確認して削除します。ゲーム本来の衣装と使用中の衣装は保護され、復元用バックアップが必ず保存されます。",
        "Review and remove installed clones. Costumes and original game assets are protected. A recovery backup is always kept.": "インストール済みのクローンを確認して削除します。衣装とゲーム本来のアセットは保護され、復元用バックアップが必ず保存されます。",
        "Installed costumes": "インストール済み衣装",
        "Installed clones": "インストール済みクローン",
        "Select up to 100 clones. Review first, then confirm removal.": "クローンを最大100件選択してください。内容を確認してから削除を確定します。",
        "Select up to 100 clones per removal.": "一度に削除できるクローンは最大100件です。",
        "Select clones, review their use, then confirm removal.": "クローンを選び、使用状況を確認してから削除を確定してください。",
        "Search clones": "クローンを検索",
        "Selected clones: ": "選択したクローン: ",
        "Reviewing selected clones…": "選択したクローンを確認中…",
        "Removing selected clones…": "選択したクローンを削除中…",
        "Back up and remove selected costumes": "バックアップして選択した衣装を削除",
        "Back up and remove selected clones": "バックアップして選択したクローンを削除",
        "Removed clones: ": "削除したクローン: ",
        "Remove these dependent installations first, then review again. They are not included in this removal.": "以下の依存するインストールを先に削除してから、もう一度確認してください。今回の削除には含まれません。",
        "Clone: ": "クローン: ",
        "Costume / scene: ": "衣装・シーン: ",
        "Game Graphics Quality": "ゲーム画質設定",
        "SIFAS MV shadows": "SIFAS MVの影",
        "Choose performer shadows for regular songs on this server. Reopen the MV to apply to playback and MP4 export. SIFAC songs keep their own shadows. Requires a compatible client.": "このサーバーの通常曲で使う人物の影を選びます。MVを開き直すと再生とMP4出力に反映されます。SIFAC曲はそのままです。対応クライアントが必要です。",
        "Shadow style": "影の種類",
        "SIFAS · Original (default)": "SIFAS · 元の影（既定）",
        "SIFAC · Projected silhouette": "SIFAC · 人物のシルエット",
        "Save shadow settings": "影の設定を保存",
        "Shadow settings saved. Reopen the MV.": "影の設定を保存しました。MVを開き直してください。",
        "Edit the game’s live and MV graphics profiles. Changes are saved to the game database and apply after reconnecting the game.":
            "ゲームのライブ・MV画質プロファイルを編集します。変更はゲームデータベースに保存され、ゲームの再接続後に適用されます。",
        "Remove Costume / Clone": "衣装・クローンの削除",
        "Review and remove installed costumes or clones. Original game costumes and costumes currently in use are protected. A recovery backup is always kept.":
            "追加した衣装やクローンを確認して削除します。元の衣装と使用中の衣装は保護され、復旧用バックアップを必ず保存します。",
        "Installed costume or clone": "追加済みの衣装・クローン",
        "Show and allow removal of built-in costumes (advanced)": "初期収録衣装の表示・削除を許可（上級）",
        "Built-in costumes require an additional confirmation popup. Game-required references stay protected.":
            "初期収録衣装は追加の確認ダイアログへの同意が必要です。ゲームで必須の参照がある衣装は保護されます。",
        "Built-in costume: ": "初期収録衣装: ",
        "Remove a built-in costume?": "初期収録衣装を削除しますか？",
        "Remove built-in costume": "初期収録衣装を削除",
        "Remove this built-in costume? A backup will be kept. This affects every account. Continue?":
            "この初期収録衣装を削除しますか？復旧用バックアップを保存します。全アカウントに適用されます。続行しますか？",
        "Change used costumes to the character's default before removing": "使用中の衣装を各キャラクターの初期衣装に変更して削除",
        "Review the HOME and MV slots that will change before confirming removal.": "削除を確定する前に、変更されるホーム・MV編成を確認します。",
        "Used costumes will change to each character's default: ": "初期衣装に変更する使用箇所: ",
        "Copy a costume to several characters at once (adds a separate clone for each selected character).":
            "選択した複数のキャラクターに衣装を一括複製します。それぞれ独立したモデルを作成します。",
        "Target characters": "対象キャラクター（複数選択）",
        "Select every character to receive a clone. Each receives independent model assets.":
            "複製先をすべて選択してください。各対象に独立したモデルアセットを作成します。",
        "Review removal": "削除内容を確認",
        "Removal review": "削除前の確認",
        "Costume IDs: ": "衣装ID: ",
        "Database rows: ": "データベース項目: ",
        "Owned files: ": "専用ファイル: ",
        "The server will stop. A recovery backup is kept; user progress and shared assets are preserved.":
            "サーバーを停止して復旧用バックアップを保存します。進行状況と共有アセットは維持されます。",
        "Assets without proven ownership remain cached.": "所有関係を確認できないアセットはキャッシュに残します。",
        "Back up and remove this costume / clone": "バックアップしてこの衣装・クローンを削除",
        "Removal blocked. Change outfits or MV teams that use this costume, then review again.":
            "削除できません。この衣装を使用するホーム衣装・MV編成などを変更し、再度確認してください。",
        "Installed costumes or clones": "インストール済み衣装・クローン（複数選択）",
        "Select up to 100 costumes. Review first, then confirm removal.": "衣装は最大100件選択できます。内容を確認してから削除を確定してください。",
        "Select up to 100 costumes per removal.": "一度に削除する衣装は最大100件まで選択してください。",
        "Select one or several costumes. Review first, then confirm removal.": "衣装を一つ以上選び、内容を確認してから削除を確定してください。",
        "Select costumes, review their use, then confirm removal.": "衣装を選び、使用箇所を確認してから削除を確定してください。",
        "Search costumes": "衣装を検索",
        "Selected costumes: ": "選択した衣装: ",
        "Reviewing selected costumes…": "選択した衣装を確認中…",
        "Removing selected costumes…": "選択した衣装を削除中…",
        "Review complete — not deleted yet": "確認完了 — まだ削除されていません",
        "Review complete — removal blocked": "確認完了 — 削除できません",
        "Review result unavailable — review again": "確認結果がありません — 再度確認してください",
        "Review cancelled — nothing was removed": "確認を中止 — 削除されていません",
        "Review failed — nothing was removed": "確認失敗 — 削除されていません",
        "Removal complete": "削除完了",
        "Removal complete — check the log": "削除完了 — ログを確認してください",
        "Removal was not confirmed — check the log": "削除結果を確認できません — ログを確認してください",
        "Removal cancelled — check the log": "削除中止 — ログを確認してください",
        "Removal failed — check the log": "削除失敗 — ログを確認してください",
        "Selection changed — review again": "選択が変更されました — 再度確認してください",
        "Back up and remove selected costumes / clones": "バックアップして選択した衣装・クローンを削除",
        "Remove selected built-in costumes?": "選択した初期収録衣装を削除しますか？",
        "This selection includes built-in costumes. Remove all selected costumes? A backup will be kept. This affects every account.": "選択内容には初期収録衣装が含まれます。選択した衣装をすべて削除しますか？復旧用バックアップを保存します。全アカウントに適用されます。",
        "Remove all selected costumes": "選択した衣装をすべて削除",
        "Removed costumes: ": "削除した衣装: ",
        "Restart the server and game to apply the removal.": "削除内容を適用するにはサーバーとゲームを再起動してください。",
        "Recovery backup: ": "復旧用バックアップ: ",
        "Removal finished, but the job reported an error or cancellation. Check the log.": "削除は完了しましたが、作業でエラーまたは中止が報告されました。ログを確認してください。",
        "Show log": "ログを表示",
        "No job was started.": "作業が開始されませんでした。",
        # static UI chrome (client-side, app.js / index.html)
        "elichika · Database Admin": "elichika · サーバーコンテンツ",
        "Pick a tool on the left.": "左からツールを選んでください。",
        "Running…": "実行中…",
        "running…": "実行中…",
        "Cancel": "キャンセル",
        "Run": "実行",
        "Failed to load tools: ": "ツールの読み込みに失敗しました: ",
        "Please fill in: ": "先に入力するか選んでください: ",
        "— (press ↻ to load) —": "— (↻を押して読み込み) —",
        "Load options": "リストを更新",
        "loading…": "読み込み中…",
        "— none —": "— なし —",
        "done ✓": "完了 ✓",
        "cancelled": "キャンセル済み",
        "error ✗": "エラー ✗",
        "Job": "ジョブ",
        "[cancelling…]": "[キャンセル中…]",
        "ERROR: ": "エラー: ",
        # tool labels
        "Backup Database": "データベースのバックアップ",
        "Clear Pack Cache": "ダウンロード済みのゲームファイルを削除",
        "Delete downloaded game packs (sukusta/packs) to free storage. Installed mods are kept. Missing packs re-download when you play.":
            "ダウンロード済みのゲームファイル（sukusta/packs）を削除して空き容量を確保します。インストールしたMODは消しません。足りないファイルはプレイ時にもう一度取得されます。",
        "Restore Database": "データベースの復元",
        "Costume Clone": "衣装クローン",
        "Extract / Decrypt Assets": "ゲームから衣装モデルを取り出す",
        "Decrypt a character's costume model out of the game packs into the shared extracted/ folder, ready for the Asset editing tools. Missing packs are pulled from the CDN when enabled.":
            "キャラクターの衣装モデルをゲームファイルから取り出し、共有のextracted/フォルダーに保存します（アセット編集ツールでそのまま使えます）。足りないゲームファイルは「インターネットから取得」がオンなら自動で取得します。",
        "Character": "キャラ",
        "Costume to extract": "抽出する衣装",
        "Costumes to extract": "抽出する衣装（複数選択）",
        "Hold Ctrl/Cmd (or drag) to pick several costumes to extract at once.":
            "Ctrl/Cmdを押しながら（またはドラッグで）複数の衣装を一度に抽出できます。",
        "Download missing packs from CDN": "足りないゲームファイルをインターネットから取得",
        "Also output colour variants (irochi)": "色違い（色変え）も一緒に出力",
        "When a costume has an irochi (alternate-colour) version, decrypt its recolour textures and composite them onto the model automatically, so a ready-to-use recoloured model comes out alongside the base.":
            "衣装に色違い（別色）バージョンがある場合、その色変えテクスチャを自動で取り出してモデルに合成します。ベースモデルと一緒に、そのまま使える色変えモデルが出力されます。",
        "Off = only use packs already downloaded locally.": "オフ＝すでに取得済みのゲームファイルだけを使います。",
        "Install Costume (zip)": "衣装をインストール (zip)",
        "Install Live / Song (zip)": "ライブ / 楽曲をインストール (zip)",
        "Card": "カード",
        "Live": "ライブ",
        "Remove a card or live add-on": "カード・ライブのアドオンを削除",
        "Recover a JP card ZIP installation record": "JPカードのZIPのインストール記録を復元",
        "Recover an ordinary song ZIP installation record": "通常楽曲のZIPのインストール記録を復元",
        "Compare the original ZIP with the backup made immediately before installation. A match saves only the record. Later removal keeps pack and chart files.": "インストール直前のバックアップと元のZIPを照合し、一致した場合だけ記録を保存します。後で削除してもパックと譜面のファイルは残ります。",
        "Database backup made just before installation": "インストール直前のデータベースのバックアップ",
        "No database backups found. Unrecorded installations will be kept.": "データベースのバックアップがありません。記録のない項目は保持されます。",
        "Original add-on ZIP": "インストールに使用した元のZIP",
        "Select the original ZIP or choose “Add files”. Allow space for a copy of the ZIP and uncompressed databases.": "元のZIPを選択してください。一覧にない場合は「ファイルを追加」を押してください。ZIPのコピーと展開後のデータベースを保存する空き容量が必要です。",
        "Choose the original ZIP and the database backup made immediately before installation.": "インストール直前のバックアップと元のZIPを選択してください。",
        "Could not verify this installation against the backup and ZIP. No record was added.": "バックアップとZIPからインストール内容を確認できませんでした。記録は追加していません。",
        "This add-on already has an installation record.": "このアドオンの記録は既にあります。",
        "Installation record recovered. You can now remove the database entries separately. Pack and chart files are kept.": "記録を復元しました。「カード・ライブのアドオンを削除」でデータベースの項目だけを削除できます。パックと譜面のファイルは残ります。",
        "Keep files": "ファイル保持",
        "Recover a missing record first. Entries marked “Keep files” remove database entries only.": "記録がない場合は先に復元してください。「ファイル保持」の項目はデータベースからのみ削除します。",
        "This stops the server and removes the selected data. “Keep files” entries retain packs and charts. Other entries also remove their files. Keep the original ZIP for reinstallation.": "サーバーを停止して選択したデータを削除します。「ファイル保持」の項目はパックと譜面を残し、それ以外の項目はファイルも削除します。再インストール用に元のZIPを保管してください。",
        "Recover a copied song’s installation record": "複製曲のインストール記録を復元",
        "Compare an older copied song with its original ZIP and automatic backup. Only a matching installation record is saved. This does not remove the song or restore a database.": "以前の複製曲を元のZIPと複製直前の自動バックアップと照合し、一致した場合だけインストール記録を作ります。曲の削除やデータベースの復元は行いません。",
        "Check and recover record": "照合して記録を復元",
        "Backup made before copying the song": "複製直前の自動バックアップ",
        "No automatic backups of copied songs were found. Keep unrecorded data in place.": "複製直前の自動バックアップがありません。記録のないデータはそのまま残ります。",
        "Original Live Addon ZIP": "複製に使った元のZIP",
        "Choose the ZIP used when copying the song. Use “Add files” if it is missing.": "複製に使ったZIPを選んでください。一覧にない場合は「ファイルを追加」で取り込みます。",
        "Select the original clone ZIP and its pre-installation backup. Nothing was recovered.": "複製に使った元のZIPと複製直前の自動バックアップを選んでください。記録は復元されていません。",
        "The backup, ZIP and installed copy do not match. No installation record was added.": "バックアップとZIP、インストール済みの曲の一致を確認できません。記録は追加していません。",
        "This song already has an installation record.": "この曲にはすでにインストール記録があります。",
        "Record recovery cancelled.": "記録の復元をキャンセルしました。",
        "Recovered the installation record. You can now review the copy in Remove a card or live add-on.": "記録を復元しました。「カード・ライブのアドオンを削除」で複製曲を確認できます。",
        "Remove the selected add-on?": "選択したアドオンを削除しますか？",
        "Installed add-on": "インストール済みアドオン",
        "No recorded card or live installations.": "インストール記録のあるカードやライブはありません。",
        "Choose a recorded installation.": "インストール記録から項目を選んでください。",
        "The installation has changed. Check the game data and the latest backup.": "インストール後に内容が変わりました。ゲームデータと最新のバックアップを確認してください。",
        "An account or another installation still uses this add-on.": "アカウントまたは別のインストール項目がこのアドオンを使用中です。",
        "Removal cancelled.": "削除をキャンセルしました。",
        "Add-on removed. Start the server and reconnect the game.": "アドオンを削除しました。サーバーを起動してゲームに再接続してください。",
        "Install Card (zip)": "カードをインストール (zip)",
        "Install Tower / DLP (zip)": "タワー / DLP をインストール (zip)",
        "Import DB SQL (.sql)": "SQLファイルを適用（.sql、上級者向け）",
        "Swap JP Client Dictionary": "日本版ゲームの文字を別の言語にする",
        "Copy all game / server / user databases into a timestamped backup folder.":
            "すべてのゲーム / サーバー / ユーザーデータベースを日時付きフォルダにコピーします。",
        "Restore databases from a previous backup (your current state is backed up first.)":
            "以前のバックアップからデータベースを復元します（現在の状態は先にバックアップされます）。",
        "Restore databases from a previous backup (your current state is backed up first).":
            "以前のバックアップからデータベースを復元します（現在の状態は先にバックアップされます）。",
        "Copy a costume from one character to another (adds a cloned suit for every user).":
            "ある衣装を別のキャラにコピーします（全ユーザーにクローン衣装を追加）。",
        "Install a costume add-on zip into the server database. Drop the zip into sukusta/suit (or use the file picker), then pick it.":
            "衣装のZIPファイルをサーバーにインストールします。「ファイル追加」で選ぶか、sukusta/suit フォルダーに入れてから一覧で選んでください。",
        "Install a live (song) add-on zip into the server database. Drop the zip into sukusta/live.":
            "楽曲（ライブ）のZIPファイルをサーバーにインストールします。zipをsukusta/liveに置いてください。",
        "Install a card add-on zip into the server database. The card is added to the Japanese game only, on Android and iOS. Drop the zip into sukusta/card.":
            "カードのZIPファイルをサーバーにインストールします。カードは日本版のゲーム（Android・iOS）にのみ追加されます。zipをsukusta/cardに置いてください。",
        "Install a tower / DLP add-on zip. Drop the zip into sukusta/tower.":
            "タワー / DLP のZIPファイルをインストールします。zipをsukusta/towerに置いてください。",
        "Import a .sql patch into the master / user databases (advanced). Drop the file into sukusta/sql.":
            "ゲームとアカウントのデータに.sqlファイルの内容を適用します（上級者向け）。よく分かっている場合だけ使ってください。ファイルをsukusta/sqlに置いてください。",
        "Swap the JP client's text for another language's dictionary. To revert, swap back to ja.":
            "日本版ゲームに表示される文字を別の言語にします。戻すにはもう一度 ja（日本語）にしてください。",
        "File to install": "インストールするファイル",
        "Files to install": "インストールするファイル（複数選択）",
        "Base live ID (optional)": "元のライブID（任意）",
        "Use this song as the base and apply the overrides in the ZIP. Leave blank to use the ZIP setting or install the song normally.":
            "この楽曲を元にして、ZIPで指定した内容を適用します。空欄の場合はZIP内の設定を使うか、通常どおり楽曲をインストールします。",
        "Enter a positive base live ID.": "元のライブIDを正の整数で入力してください。",
        "Back up the database first": "始める前に今の状態をバックアップする（推奨）",
        "Stop the elichika server first": "作業中はサーバーを停止する（推奨）",
        "Automatically restart the server after installation": "インストールが終わったらサーバーを自動で再起動",
        "In the app: stop a running server before installing and restart it after all files succeed. A stopped server stays off. Failed or cancelled installs stay stopped.":
            "アプリ: 実行中のサーバーを停止し、全ファイルのインストール成功後に再起動します。停止中のサーバーは起動しません。失敗やキャンセル時は停止したままにします。",
        "Backup to restore": "復元するバックアップ",
        "Source character": "元キャラ",
        "Costume to clone": "クローンする衣装",
        "Rina board / bare face": "璃奈ボード・素顔",
        "Target character": "対象キャラ",
        "Back up databases first": "始める前に今の状態をバックアップする（推奨）",
        "Language to use": "使用する言語",
        "Recommended: these tools modify the server's database files.":
            "サーバーを動かしたままだとデータが壊れることがあります。サーバーが停止している間はゲームに接続できません。",
        "Pick a character, then press ↻ to list their costumes.":
            "キャラを選び、↻を押して衣装一覧を読み込んでください。",
        "Pick a character to list their costumes — or use search below.":
            "キャラを選ぶと衣装一覧が表示されます — または下の検索を使ってください。",
        "Or search costumes": "または衣装を検索",
        "Type part of a costume or character name to search across everyone.":
            "衣装名またはキャラ名の一部を入力すると全員から検索します。",
        "Extract all matches": "一致するものをすべて抽出",
        "Extract every costume in the list above (the character's costumes, or all search matches) instead of just the one picked.":
            "選んだ1つではなく、上の一覧のすべての衣装（キャラの衣装、または検索結果すべて）を抽出します。",
        "Recommended: a full DB backup is taken before the clone.":
            "推奨: クローンの前にデータベース全体をバックアップします。",
        "Files in sukusta/{folder} and …/addons appear here.":
            "sukusta/{folder} と …/addons のファイルがここに表示されます。",
        "Files in sukusta/{folder} and …/addons appear here. Hold Ctrl/Cmd (or drag) to select several — they install one after another.":
            "sukusta/{folder} と …/addons のファイルがここに表示されます。Ctrl/Cmdを押しながら（またはドラッグで）複数選択すると順番にインストールされます。",
    },
}

_COSTUME_CDN_STRINGS = {
    "Downloads are checked first. In the app, replacement briefly stops a running server and restarts it on success. Failed or cancelled replacement stays stopped with a recovery backup. Standalone servers need a manual restart.": ["먼저 다운로드를 검증합니다. 앱에서는 팩 교체 시 잠시 중지하며 성공하면 이전에 실행 중이던 서버를 다시 시작합니다. 교체 실패·취소 시 서버는 중지 상태로 두고 복구용 백업을 보존합니다. 별도로 실행한 서버는 직접 다시 시작하세요.", "最初にダウンロードを検証します。アプリではサーバーを一時停止し、置換が成功すれば元々実行中だったサーバーを再起動します。失敗・キャンセルの場合は停止したまま復旧用バックアップを保持します。単独起動したサーバーは手動で再起動してください。"],
    "The original CDN download failed. Check your connection and retry: ": ["공식 원본을 내려받지 못했습니다. 연결 상태를 확인한 뒤 다시 시도하세요: ", "公式の元データを取得できませんでした。接続を確認して再試行してください: "],
    "The downloaded original model could not be verified: ": ["다운로드한 원본 모델을 검증하지 못했습니다: ", "取得した元モデルを検証できませんでした: "],
    "Restore Costume from CDN": ["원본 의상 다시 받기", "公式衣装を再ダウンロード"],
    "Download the selected original costume again, verify it, and replace its local model packs. A recovery backup is kept; shared faces, custom costumes and extracted models are preserved.": ["선택한 원본 의상을 다시 받아 검증한 뒤 서버에 있는 모델 파일을 복구합니다. 복구용 백업을 남기며 공유 얼굴·사용자 의상·추출한 모델은 보존합니다.", "選んだ元の衣装を再取得・検証してローカルモデルパックを復元します。復旧用バックアップを残し、共有顔・カスタム衣装・抽出済みモデルは保持します。"],
    "Original costume to restore": ["원본을 다시 받을 의상", "再取得する元の衣装"],
    "Only official costumes are listed. Custom costumes and clones have no original CDN package.": ["공식 원본 의상만 표시합니다. 사용자 의상과 복제 의상에는 내려받을 공식 원본이 없습니다.", "公式の元衣装のみ表示します。カスタム衣装やクローンには、取得できる公式の元データがありません。"],
    "Game region": ["게임 지역", "ゲーム地域"],
    "Asset platform": ["에셋 플랫폼", "アセットのプラットフォーム"],
    "Both Android and iOS": ["Android와 iOS 모두", "AndroidとiOSの両方"],
    "Global (GL)": ["글로벌 (GL)", "グローバル (GL)"],
    "Japan (JP)": ["일본 (JP)", "日本 (JP)"],
    "After restoring, load the costume again through 3D Model → Game assets. Reimporting an already extracted file only reopens that copy. Restart the game/server to refresh its cache.": ["복구 후 3D 모델 → 게임 에셋에서 의상을 다시 불러오세요. 이미 추출한 파일을 다시 불러오면 그 사본만 다시 엽니다. 게임·서버의 캐시 갱신을 위해 다시 시작하세요.", "復元後は3Dモデル → ゲームアセットから衣装を読み直してください。抽出済みのファイルを読み込み直しても、そのコピーを開き直すだけです。ゲーム・サーバーも再起動してキャッシュを更新してください。"],
    "Choose an original costume to restore.": ["원본을 복구할 의상을 선택하세요.", "元データを復元する衣装を選んでください。"],
    "Downloading the original costume pack: ": ["의상 원본 팩 다운로드 중: ", "元の衣装パックをダウンロード中: "],
    "Original costume restored. Load it again through Game assets; already-open models and unsaved edits were preserved.": ["의상 원본을 복구했습니다. 게임 에셋에서 다시 불러오세요. 현재 열어 둔 모델과 저장하지 않은 편집은 보존했습니다.", "衣装の元データを復元しました。ゲームアセットから読み直してください。開いているモデルと未保存の編集は保持しました。"],
    "This is not an original CDN costume. Custom costumes and clones cannot be restored from the official CDN.": ["공식 원본 의상이 아닙니다. 사용자 의상과 복제 의상은 공식 원본으로 복구할 수 없습니다.", "公式の元衣装ではありません。カスタム衣装やクローンは公式の元データから復元できません。"],
    "This costume's database mapping differs from the official original. Restore its original database mapping or remove the replacing mod before downloading its original packs.": ["이 의상의 데이터베이스 연결이 공식 원본과 다릅니다. 원본 데이터베이스 연결을 복구하거나 이를 대체한 모드를 삭제한 뒤 원본 팩을 다시 받으세요.", "この衣装のデータベース参照が公式の元データと異なります。元のデータベース参照を復元するか置き換えたModを削除してから再取得してください。"],
    "This costume's model metadata differs from the official original. Restore the original database mapping or remove the replacing mod first; no packs were changed.": ["이 의상의 모델 메타데이터가 공식 원본과 다릅니다. 원본 데이터베이스 연결을 복구하거나 대체 모드를 먼저 삭제하세요. 팩은 변경하지 않았습니다.", "衣装モデルの情報が公式の元データと異なります。元のデータベース参照を復元するか置換Modを先に削除してください。パックは変更していません。"],
    "This costume's package mapping differs from the official original. Restore its original database mapping first; no packs were changed.": ["이 의상의 팩 연결이 공식 원본과 다릅니다. 원본 데이터베이스 연결을 먼저 복구하세요. 팩은 변경하지 않았습니다.", "衣装パックの参照が公式の元データと異なります。先に元のデータベース参照を復元してください。パックは変更していません。"],
    "A custom costume shares this original model. Give that costume independent assets before restoring the shared source.": ["사용자 의상이 이 원본 모델을 공유하고 있습니다. 해당 의상을 독립 에셋으로 분리한 뒤 공유 원본을 복구하세요.", "カスタム衣装がこの元モデルを共有しています。独立したアセットに分離してから共有元データを復元してください。"],
    "Costume download cancelled; existing files were preserved.": ["의상 다운로드를 취소했습니다. 기존 파일을 보존했습니다.", "衣装のダウンロードをキャンセルしました。既存ファイルは保持しました。"],
    "The original CDN package is incomplete. Retry the download.": ["원본 파일을 끝까지 받지 못했습니다. 다시 시도하세요.", "元のファイルを最後まで取得できませんでした。再試行してください。"],
    "The downloaded original model could not be verified.": ["다운로드한 원본 모델을 검증하지 못했습니다.", "取得した元モデルを検証できませんでした。"],
    "The original CDN could not provide package ": ["다음 원본 파일을 받지 못했습니다: ", "次の元のファイルを取得できませんでした: "],
    "Downloading the original costume took too long. Retry when the connection is stable.": ["원본 의상 다운로드 시간이 초과되었습니다. 연결 상태를 확인한 뒤 다시 시도하세요.", "元衣装のダウンロードがタイムアウトしました。接続を確認して再試行してください。"],
    "The original CDN package exceeds its verified size.": ["받은 파일의 크기가 검증된 범위를 넘었습니다. 기존 파일은 보존합니다.", "取得したファイルが検証済みのサイズを超えています。既存ファイルは保持します。"],
    "The costume catalogue changed during its download. Retry the operation.": ["다운로드 중 의상 카탈로그가 바뀌었습니다. 다시 시도하세요.", "取得中に衣装カタログが変更されました。再試行してください。"],
    "A costume pack changed during the download. Retry the operation.": ["다운로드 중 로컬 의상 팩이 변경되었습니다. 다시 시도하세요.", "取得中にローカル衣装パックが変更されました。再試行してください。"],
    "The restored costume pack did not match its verified download.": ["복구된 팩이 검증한 다운로드와 일치하지 않아 되돌렸습니다.", "復元したパックが検証済みダウンロードと一致しないため元に戻しました。"],
}
for _source, _values in _COSTUME_CDN_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

_INSTALL_THUMBNAIL_STRINGS = {
    "Generate high-quality 3D thumbnail": ["고품질 3D 썸네일 자동 설정", "高品質3Dサムネイルを自動設定"],
    "Render the costume's head, hair and upper body with its member color and SDK frame. Off keeps the thumbnail supplied in the ZIP. Rendering failure stops installation instead of using a texture.": ["의상의 얼굴·머리카락·상반신을 멤버 색상 및 SDK 프레임으로 렌더링합니다. 끄면 ZIP에 포함된 썸네일을 유지합니다. 렌더링 실패 시 텍스처로 대체하지 않고 설치를 중단합니다.", "衣装の顔・髪・上半身をメンバーカラーとSDKフレームで描画します。オフの場合はZIPの既存サムネイルを保持します。描画に失敗した場合はテクスチャで代用せず、インストールを中止します。"],
    "Fit full character in thumbnail": ["썸네일에 캐릭터 전체 맞추기", "サムネイルにキャラクター全体を収める"],
    "Optional: fit the full character instead of the usual head and upper-body framing.": ["선택 사항: 기본 얼굴·상반신 구도 대신 캐릭터 전체를 담습니다.", "任意：通常の顔・上半身の構図の代わりにキャラクター全体を収めます。"],
    "Rendering costume thumbnail…": ["의상 썸네일 렌더링 중…", "衣装サムネイルを描画中…"],
    "Costume thumbnail": ["의상 썸네일", "衣装サムネイル"],
    "The automatic 3D thumbnail renderer is unavailable.": ["자동 3D 썸네일 렌더러를 사용할 수 없습니다.", "自動3Dサムネイルのレンダラーを利用できません。"],
    "The automatic 3D thumbnail could not be prepared.": ["자동 3D 썸네일을 준비하지 못했습니다.", "自動3Dサムネイルを準備できませんでした。"],
    "The costume selection or thumbnail settings changed. Run again.": ["의상 선택 또는 썸네일 설정이 변경됐습니다. 다시 실행하세요.", "衣装の選択またはサムネイル設定が変更されました。もう一度実行してください。"],
    "Thumbnail rendering cancelled.": ["썸네일 렌더링을 취소했습니다.", "サムネイルの描画をキャンセルしました。"],
}
for _source, _values in _INSTALL_THUMBNAIL_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

_ADDON_FILE_STRINGS = {
    "Add files": ["파일 추가", "ファイル追加"],
    "Remove": ["삭제", "削除"],
    "No files selected.": ["선택한 파일이 없습니다.", "ファイルが選択されていません。"],
    "Use existing selection": ["기존 선택 사용", "元の選択を使用"],
    "Using the existing selection shown above.": ["위에 표시된 기존 선택을 사용합니다.", "上に表示されている元の選択を使用します。"],
    "Using only the {count} added files.": ["선택한 {count}개 파일만 사용합니다.", "選択した{count}件のファイルのみ使用します。"],
    "Choose files or use the existing selection.": ["파일을 추가하거나 기존 선택을 사용하세요.", "ファイルを追加するか、元の選択を使用してください。"],
    "Adding files…": ["파일을 추가하는 중…", "ファイルを追加中…"],
    "Adding files was cancelled.": ["파일 추가를 취소했습니다.", "ファイル追加をキャンセルしました。"],
    "Choose up to 128 files at once.": ["한 번에 최대 128개 파일을 선택하세요.", "一度に最大128件のファイルを選択してください。"],
    "Choose files supported by this installer.": ["이 설치 도구에서 지원하는 파일을 선택하세요.", "このインストーラーで対応しているファイルを選択してください。"],
    "Each file must be nonempty and at most 512 MiB.": ["각 파일은 비어 있지 않은 512MB 이하 파일이어야 합니다.", "各ファイルは空ではない512MB以下のファイルにしてください。"],
    "Added files must total at most 8 GiB.": ["추가한 파일의 전체 크기는 8 GiB 이하여야 합니다.", "追加したファイルの合計サイズは8 GiB以下にしてください。"],
    "The files could not be added.": ["파일을 추가하지 못했습니다.", "ファイルを追加できませんでした。"],
    "The file selection response is invalid.": ["파일 선택 응답이 올바르지 않습니다.", "ファイル選択の応答が正しくありません。"],
}
for _source, _values in _ADDON_FILE_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# Clear Pack Cache and the check for costumes without files (adminui.tools.reset).
_PACK_CACHE_STRINGS = {
    "Find Costumes Without Files": ["파일이 없는 의상 찾기", "ファイルのない衣装を探す"],
    ("List installed costumes whose files are gone, for example because an earlier version deleted them with the pack "
     "cache. Nothing is changed."): [
        "설치한 의상 중 파일이 없어진 것을 찾습니다. 예전 버전은 받아 둔 게임 파일을 지울 때 이 파일도 지웠습니다. 아무것도 바꾸지 않습니다.",
        "インストールした衣装のうち、ファイルがなくなったものを探します。以前のバージョンは、ダウンロード済みのゲームファイルを削除するときにこのファイルも削除していました。何も変更しません。"],
    "Check": ["확인", "確認"],
    "config.json cannot be read, so nothing was deleted.": [
        "config.json을 읽을 수 없어 아무것도 지우지 않았습니다.", "config.jsonを読み取れないため、何も削除していません。"],
    "This server has no download source for game files (cdn_server), so nothing was deleted.": [
        "이 서버에는 게임 파일을 다시 받을 곳(cdn_server)이 없어 아무것도 지우지 않았습니다.",
        "このサーバーにはゲームファイルの取得元（cdn_server）がないため、何も削除していません。"],
    "{file} cannot be read, so nothing was deleted: mods and game files cannot be told apart.": [
        "{file}을(를) 읽을 수 없어 모드와 게임 파일을 구별하지 못합니다. 아무것도 지우지 않았습니다.",
        "{file} を読み取れず、MODとゲームファイルを区別できないため、何も削除していません。"],
    "{file} cannot be read, so the installed costumes cannot be checked.": [
        "{file}을(를) 읽을 수 없어 설치한 의상을 확인하지 못했습니다.",
        "{file} を読み取れないため、インストールした衣装を確認できません。"],
    "There are no downloaded game files to delete. Mod files kept: {kept}.": [
        "지울 게임 파일이 없습니다. 그대로 둔 모드 파일: {kept}개", "削除するゲームファイルはありません。残したMODのファイル：{kept}件"],
    ("Downloaded game files deleted: {deleted} ({size} MB freed). Mod files kept: {kept}. The game downloads what it "
     "needs again."): [
        "받아둔 게임 파일 {deleted}개를 지워 {size}MB를 비웠습니다. 모드 파일 {kept}개는 그대로 뒀습니다. 필요한 파일은 게임이 다시 받습니다.",
        "ダウンロード済みのゲームファイル{deleted}件を削除し、{size}MB空けました。MODのファイル{kept}件は残しました。必要なファイルはゲームが再取得します。"],
    ("Game files of the wrong size, damaged or replaced by hand: {count} ({size} MB). Tick “Also delete damaged game "
     "files” to delete them."): [
        "크기가 맞지 않는 게임 파일이 {count}개({size}MB) 있습니다. 손상됐거나 직접 바꾼 파일입니다. 지우려면 ‘손상된 게임 파일도 지우기’를 선택하세요.",
        "サイズが合わないゲームファイルが{count}件（{size}MB）あります。壊れているか、自分で置き換えたファイルです。削除するには「壊れたゲームファイルも削除」を選んでください。"],
    ("Files that belong to nothing installed: {count} ({size} MB). Tick “Also delete files of removed mods” to delete "
     "them."): [
        "설치된 어디에도 쓰이지 않는 파일이 {count}개({size}MB) 있습니다. 지우려면 ‘삭제한 모드의 파일도 지우기’를 선택하세요.",
        "どこにも使われていないファイルが{count}件（{size}MB）あります。削除するには「削除したMODのファイルも削除」を選んでください。"],
    "Linked folders were left out: {names}": ["링크된 폴더는 건너뛰었습니다: {names}", "リンクされたフォルダーは対象外です：{names}"],
    "Also delete files of removed mods": ["삭제한 모드의 파일도 지우기", "削除したMODのファイルも削除"],
    "And packs of older game versions. A database backup from before the removal still needs them.": [
        "예전 게임 버전의 파일도 함께 지웁니다. 모드를 삭제하기 전의 데이터베이스 백업을 복원하려면 이 파일이 필요합니다.",
        "古いゲームバージョンのファイルも削除します。MODを削除する前のデータベースのバックアップを復元するには、これらのファイルが必要です。"],
    "Also delete damaged game files": ["손상된 게임 파일도 지우기", "壊れたゲームファイルも削除"],
    ("The download source ({source}) does not offer these files right now, so nothing was deleted. Check the network "
     "connection and try again."): [
        "지금은 게임 파일을 다시 받을 곳({source})에서 파일을 받을 수 없어 아무것도 지우지 않았습니다. 네트워크 연결을 확인하고 다시 시도하세요.",
        "現在、取得元（{source}）からファイルを取得できないため、何も削除していません。ネットワーク接続を確認して、もう一度お試しください。"],
    "All installed costumes have their files.": [
        "설치한 의상의 파일이 모두 있습니다.", "インストールした衣装のファイルはすべてそろっています。"],
    "Costumes whose files are gone: {count}. Install them again from their ZIP, or clone them again: {names}": [
        "파일이 없어진 의상이 {count}개 있습니다. ZIP으로 다시 설치하거나 다시 복제하세요: {names}",
        "ファイルがなくなった衣装が{count}着あります。ZIPからもう一度インストールするか、もう一度クローンしてください：{names}"],
}
for _source, _values in _PACK_CACHE_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# Both games: extraction takes the file of the game that has one.
_GAMES_STRINGS = {
    "Automatic": ["자동", "自動"],
    "The asset editing tools take the files of either game. Automatic uses those that are on this device already.": [
        "에셋 편집 도구는 어느 게임의 파일이든 쓸 수 있습니다. 자동을 고르면 이 기기에 이미 있는 쪽을 씁니다.",
        "アセット編集ツールはどちらのゲームのファイルも使えます。自動では、この端末にある方を使います。"],
    ("“{name}” has no file for the {game} game. Choose “{other}” as the asset platform, or use “Make Installed Costumes "
     "Work in Both Games” first."): [
        "“{name}”에는 {game} 게임용 파일이 없습니다. 에셋 플랫폼을 “{other}”로 고르거나, 먼저 “설치된 의상을 양쪽 게임용으로 만들기”를 실행하세요.",
        "「{name}」には{game}のゲーム用のファイルがありません。アセットのプラットフォームで「{other}」を選ぶか、先に「インストール済みの衣装を両方のゲーム用にする」を実行してください。"],
    "“{name}”: the game data names no model file for it.": [
        "“{name}”: 게임 데이터에 이 의상의 모델 파일이 없습니다.", "「{name}」：ゲームデータにこの衣装のモデルファイルがありません。"],
}
for _source, _values in _GAMES_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# The refusals of addon_zip, which reads the ZIPs of the costume, live, card and tower installers.
_ADDON_ZIP_STRINGS = {
    "{file}, line {line}: “{code}” cannot be read. Only text, numbers and lists can be used there.": [
        "{file} {line}번째 줄 “{code}”: 읽을 수 없습니다. 글자, 숫자, 목록만 쓸 수 있습니다.",
        "{file} の{line}行目「{code}」を読み取れません。使えるのは文字、数字、リストだけです。"],
    "{file} is not saved as UTF-8 text.": [
        "{file}: UTF-8 텍스트로 저장되어 있지 않습니다.", "{file} がUTF-8のテキストとして保存されていません。"],
    "{file} is too long for a settings text.": [
        "{file}: 설정 파일이라고 하기에는 너무 깁니다.", "{file} は設定のテキストとしては長すぎます。"],
    "No .txt in this ZIP sets {field}.": [
        "이 ZIP의 .txt에 {field} 설정이 없습니다.", "このZIPの.txtに{field}の設定がありません。"],
    "{field}: the ZIP has no file named “{name}”.": [
        "{field}: ZIP에 “{name}” 파일이 없습니다.", "{field}：ZIPに「{name}」というファイルがありません。"],
    "This ZIP cannot be opened. It is damaged, has a password or uses an unknown compression.": [
        "ZIP을 열 수 없습니다. 손상됐거나, 암호가 걸려 있거나, 지원하지 않는 방식으로 압축됐습니다.",
        "このZIPを開けません。壊れているか、パスワード付きか、未対応の圧縮方式です。"],
    "This ZIP cannot be unpacked: {reason}": ["ZIP을 풀 수 없습니다: {reason}", "このZIPを展開できません：{reason}"],
    "This ZIP needs {need} MB, but only {free} MB are free.": [
        "이 ZIP에는 {need}MB가 필요한데 {free}MB만 남아 있습니다.",
        "このZIPには{need}MB必要ですが、空き容量は{free}MBです。"],
    "Two files of this ZIP are named “{name}”. Give every file its own name.": [
        "이 ZIP에 이름이 “{name}”인 파일이 두 개 있습니다. 파일마다 다른 이름을 쓰세요.",
        "このZIPには「{name}」という名前のファイルが2つあります。ファイルごとに別の名前を付けてください。"],
    "{first} and {second} name the same file, “{name}”.": [
        "{first}와(과) {second}에 같은 파일 “{name}”이(가) 적혀 있습니다.",
        "{first}と{second}に同じファイル「{name}」が指定されています。"],
    "“{name}” is not a sound file (ACB) the game can use.": [
        "“{name}”: 게임에서 쓸 수 있는 소리 파일(ACB)이 아닙니다.", "「{name}」はゲームで使える音声ファイル（ACB）ではありません。"],
    "{field} must be a text, not {value}.": ["{field}에는 글자를 써야 합니다. 지금 값: {value}", "{field}には文字を指定してください。今の値：{value}"],
    "{field} must be a whole number from {low} to {high}, not {value}.": [
        "{field}에는 {low}~{high} 사이의 정수를 써야 합니다. 지금 값: {value}", "{field}には{low}～{high}の整数を指定してください。今の値：{value}"],
    "{field} must be a number from {low} to {high}, not {value}.": [
        "{field}에는 {low}~{high} 사이의 숫자를 써야 합니다. 지금 값: {value}", "{field}には{low}～{high}の数値を指定してください。今の値：{value}"],
    "{field} must be one of these: {choices}. It is {value}.": [
        "{field}에는 다음 중 하나를 써야 합니다: {choices}. 지금 값: {value}", "{field}には次のどれかを指定してください：{choices}。今の値：{value}"],
    "{field} must be a list whose entries have {names}.": [
        "{field}에는 목록을 써야 하고, 항목마다 {names}이(가) 있어야 합니다.", "{field}にはリストを指定してください。各項目に{names}が必要です。"],
    "{field} must be a list of whole numbers.": ["{field}에는 정수 목록을 써야 합니다.", "{field}には整数のリストを指定してください。"],
    "“{name}”: a file name can only have small letters and numbers here.": [
        "“{name}”: 이 파일 이름에는 소문자와 숫자만 쓸 수 있습니다.", "「{name}」：このファイル名には小文字と数字だけを使ってください。"],
    "“{name}” is not a chart: it needs live_notes with an id and a call_time each.": [
        "“{name}”: 채보 파일이 아닙니다. live_notes의 노트마다 id와 call_time이 있어야 합니다.",
        "「{name}」は譜面ではありません。live_notesの各ノートにidとcall_timeが必要です。"],
    "{field}: the game has no {value}.": ["{field}: 게임에 {value}이(가) 없습니다.", "{field}：ゲームに{value}がありません。"],
    "The SQL could not be applied, and nothing was changed: {reason}": [
        "SQL을 적용하지 못했습니다. 바뀐 것은 없습니다: {reason}", "SQLを適用できませんでした。何も変更されていません：{reason}"],
    "The SQL could not be applied to {files}: {reason}. The other databases were changed.": [
        "{files}에는 SQL을 적용하지 못했습니다: {reason}. 나머지 데이터베이스는 바뀌었습니다.",
        "{files}にはSQLを適用できませんでした：{reason}。ほかのデータベースは変更されました。"],
    "This add-on could not be installed, and nothing was changed ({reason}).": [
        "이 애드온을 설치하지 못했습니다. 바뀐 것은 없습니다 ({reason}).",
        "このアドオンはインストールできませんでした。何も変更されていません（{reason}）。"],
    "The game data is in use, so nothing was changed. Stop the Elichika server first, then try again.": [
        "게임 데이터가 사용 중이라 아무것도 바꾸지 않았습니다. Elichika 서버를 먼저 멈춘 뒤 다시 해 보세요.",
        "ゲームデータが使用中のため、何も変更していません。先にElichikaサーバーを停止してから、もう一度お試しください。"],
    "The disk or the game data failed halfway ({reason}). This add-on is installed only in part; the next installation finishes it first.": [
        "저장 공간이나 게임 데이터 문제로 설치가 중간에 멈췄습니다 ({reason}). 이 애드온은 일부만 설치되었습니다. 다음에 무엇이든 설치하면 이 설치부터 마저 끝냅니다.",
        "ディスクかゲームデータの問題で、インストールが途中で止まりました（{reason}）。このアドオンは一部だけ入っています。次に何かをインストールすると、先に残りが追加されます。"],
    "“{name}” is already used by the game or an installed mod. Nothing was installed.": [
        "“{name}” 이름은 게임이나 설치된 모드가 이미 쓰고 있습니다. 아무것도 설치하지 않았습니다.",
        "「{name}」という名前は、ゲームかインストール済みのMODがすでに使っています。何もインストールしていません。"],
}
for _source, _values in _ADDON_ZIP_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# MV timeline pack ("MV 타임라인 팩") install and restore (adminui.tools.mv_timeline, mv_timeline_pack,
# mv_studio_stock refusals the jobs translate).
_MV_TIMELINE_PACK_STRINGS = {
    "Install MV": ["MV 설치", "MVをインストール"],
    "Install": ["설치", "インストール"],
    "Choose an MV package to install the song, stage, and timeline together.": [
        "MV 팩을 선택해 곡, 무대, 타임라인을 함께 설치합니다.", "MVパックを選んで、楽曲・ステージ・タイムラインをまとめてインストールします。"],
    "Choose one MV package (.sifasmv or .zip).": [
        "MV 팩(.sifasmv 또는 .zip) 하나를 선택하세요.", "MVパック（.sifasmvまたは.zip）を1つ選んでください。"],
    "The selected MV package is no longer available.": [
        "선택한 MV 팩이 더 이상 없습니다.", "選択したMVパックが見つかりません。"],
    "Use Install MV for a full MV song package.": [
        "곡과 타임라인이 함께 든 팩은 ‘MV 설치’에서 설치하세요.", "楽曲とタイムラインが入ったパックには「MVをインストール」を使ってください。"],
    "MV installation cancelled.": ["MV 설치를 취소했습니다.", "MVのインストールをキャンセルしました。"],
    "MV installed. Open 3D MV and choose Load MV from game.": [
        "MV를 설치했습니다. 3D MV에서 ‘게임에서 MV 불러오기’를 선택하세요.", "MVをインストールしました。3D MVで「ゲームからMVを読み込む」を選んでください。"],
    "MV installed. With the server running, reconnect the GL Android game and check the MV list.": [
        "MV를 설치했습니다. 서버를 실행한 상태에서 GL Android 게임에 다시 접속해 MV 목록을 확인하세요.",
        "MVをインストールしました。サーバーの起動中にGL Androidゲームへ再接続し、MV一覧を確認してください。"],
    "MV installed. With the server running, reconnect the GL game and check the MV list.": [
        "MV를 설치했습니다. 서버를 실행한 상태에서 GL 게임에 다시 접속해 MV 목록을 확인하세요.",
        "MVをインストールしました。サーバーの起動中にGLゲームへ再接続し、MV一覧を確認してください。"],
    "The GL iOS game cannot play this MV, because its files could not be converted. The log says why.": [
        "파일을 iOS용으로 변환하지 못해 GL iOS 게임에서는 이 MV를 재생할 수 없습니다. 이유는 로그에 있습니다.",
        "ファイルをiOS用に変換できなかったため、GL iOSゲームではこのMVを再生できません。理由はログに記録されています。"],
    "This MV cannot be converted for the iPhone game, so it was not installed.": [
        "이 MV는 iPhone 게임용으로 변환할 수 없어 설치하지 않았습니다.",
        "このMVはiPhone版ゲーム用に変換できないため、インストールしませんでした。"],
    "Camera ZIP": ["카메라 ZIP", "カメラ ZIP"],
    "Select one or more ZIPs. The camera is applied to both platforms when compatible. Otherwise only the original platform is updated.": ["ZIP을 한 번에 여러 개 선택할 수 있습니다. 호환되면 두 플랫폼에 적용하며, 변환할 수 없으면 원본 플랫폼에만 적용합니다.", "複数のZIPを一度に選択できます。対応する場合は両方の端末向けに適用し、変換できない場合は元のプラットフォームだけに適用します。"],
    "Camera conversion failed. Only the original platform was updated.": ["카메라를 변환할 수 없어 원본 플랫폼에만 적용했습니다.", "カメラを変換できなかったため、元のプラットフォームにのみ適用しました。"],
    "The base timelines do not have matching editable objects.": ["기본 타임라인의 편집 대상이 서로 다릅니다.", "元のタイムラインの編集対象が一致しません。"],
    "The target platform’s original timeline is unavailable.": ["대상 플랫폼의 원본 타임라인을 불러올 수 없습니다.", "変換先の元のタイムラインを読み込めません。"],
    "The converted camera did not pass the original MV checks.": ["변환된 카메라가 원본 MV 대조 검사를 통과하지 못했습니다.", "変換したカメラは元のMVとの照合に合格しませんでした。"],
    "Repaired a truncated legacy penlight clip from the complete clip on the same track.": [
        "같은 트랙의 온전한 클립을 사용해 잘린 응원봉 데이터를 복구했습니다.",
        "同じトラックの完全なクリップを使って、欠けていたペンライトのデータを復元しました。"],
    "Automatic applies to GL and JP where the MV exists.": [
        "자동을 선택하면 해당 MV가 있는 GL·JP에 적용됩니다.", "自動では、対象のMVがあるGL・JPに適用されます。"],
    "Replace Live Camera Timeline (zip)": ["라이브 카메라 타임라인 교체 (zip)", "ライブカメラタイムライン置換 (zip)"],
    "Choose a live camera ZIP with livetimeline.txt and a timeline file. Use Restore MV timeline to undo.": [
        "livetimeline.txt와 타임라인 파일이 들어 있는 ZIP을 선택하세요. ‘MV 타임라인 복원’으로 되돌릴 수 있습니다.",
        "livetimeline.txt とタイムラインファイルを含む ZIP を選択してください。元に戻すには「MVタイムラインの復元」を使います。"],
    "Install MV timeline pack (.sifasmv)": ["MV 타임라인 팩 설치 (.sifasmv)", "MVタイムラインパックのインストール (.sifasmv)"],
    "Install an MV timeline pack from MV Studio, or an old live camera timeline zip, into a 3D MV slot. It works in the Android and the iOS game. A backup is kept, and Restore MV timeline undoes it. Drop the file into sukusta/mvtimeline.": [
        "MV Studio에서 만든 MV 타임라인 팩이나 예전 라이브 카메라 타임라인 zip을 3D MV 슬롯에 설치합니다. Android와 iOS 게임에서 모두 쓸 수 있습니다. 백업을 남기며, ‘MV 타임라인 복원’으로 되돌릴 수 있습니다. 파일은 sukusta/mvtimeline에 넣으세요.",
        "MV Studioで作成したMVタイムラインパックや旧ライブカメラタイムラインzipを3D MVスロットにインストールします。AndroidとiOSのどちらのゲームでも使えます。バックアップを残し、「MVタイムラインの復元」で元に戻せます。ファイルはsukusta/mvtimelineに入れてください。"],
    "Installed before this error: {count} of {total}.": [
        "{total}개 중 {count}개를 설치한 뒤 오류가 났습니다.", "{total}個のうち{count}個をインストールした後でエラーになりました。"],
    "This timeline has new camera or face clips. Checking them needs the asset editing tools (modtools) and UnityPy.": [
        "이 타임라인에는 새로 추가한 카메라나 얼굴 클립이 있습니다. 이를 확인하려면 에셋 편집 도구(modtools)와 UnityPy가 필요합니다.",
        "このタイムラインには新しく追加したカメラや顔のクリップがあります。確認にはアセット編集ツール（modtools）とUnityPyが必要です。"],
    "Target 3D MV slot": ["설치할 3D MV 슬롯", "インストール先の3D MVスロット"],
    "The pack's own target comes first; the pack's details are shown with it. Several files each go into the slot they name.": [
        "팩에 지정된 대상이 맨 위에 있으며, 팩 정보가 함께 표시됩니다. 파일을 여러 개 고르면 각각 파일에 적힌 슬롯에 설치됩니다.",
        "パックで指定された対象が先頭に表示され、パックの情報も一緒に表示されます。複数のファイルを選ぶと、それぞれファイルで指定されたスロットに入ります。"],
    "Automatic: a pack goes into the game its MV is from, an old zip into GL and JP.": [
        "자동: 팩은 원본 MV가 있는 게임에, 예전 zip은 GL과 JP 모두에 설치합니다.",
        "自動：パックは元のMVがあるゲームに、以前のzipはGLとJPの両方に入ります。"],
    "Other target 3D asset ID (optional)": ["다른 대상 3D 에셋 ID (선택)", "別の対象3DアセットID（任意）"],
    "Any 3D MV of the region, e.g. 1012001. Overrides the slot above.": [
        "해당 지역의 아무 3D MV나 지정할 수 있습니다(예: 1012001). 위의 슬롯 대신 사용됩니다.",
        "その地域の任意の3D MVを指定できます（例：1012001）。上のスロットより優先されます。"],
    "Region": ["지역", "地域"],
    "GL and JP": ["GL과 JP", "GLとJP"],
    "Change the stage too (recommended)": ["무대도 함께 바꾸기 (권장)", "ステージも一緒に変更（推奨）"],
    "Puts the pack's stage, stage effect, props, quality and shader into the slot with the timeline. Off: the slot keeps its own stage, and the timeline's stage-bound tracks (stage effects, stage lights) may address objects that stage does not have.": [
        "팩의 무대·무대 효과·소품·품질·셰이더를 타임라인과 함께 슬롯에 넣습니다. 끄면 슬롯의 원래 무대를 유지하며, 타임라인의 무대 연동 트랙(무대 효과, 무대 조명)이 그 무대에 없는 오브젝트를 가리킬 수 있습니다.",
        "パックのステージ・ステージエフェクト・小道具・品質・シェーダーをタイムラインと一緒にスロットに入れます。オフの場合はスロットの元のステージを保ち、タイムラインのステージ連動トラック（ステージエフェクト、ステージ照明）がそのステージにないオブジェクトを指すことがあります。"],
    "Restore MV timeline": ["MV 타임라인 복원", "MVタイムラインの復元"],
    "Put back the original timeline and stage of a 3D MV that MV Studio's \"apply to game\" or an MV timeline pack replaced. A backup is taken first.": [
        "MV Studio의 ‘게임에 적용’이나 MV 타임라인 팩으로 바뀐 3D MV의 원래 타임라인과 무대를 되돌립니다. 먼저 백업합니다.",
        "MV Studioの「ゲームに適用」やMVタイムラインパックで置き換えた3D MVの元のタイムラインとステージを戻します。先にバックアップします。"],
    "Replaced MV timeline": ["바뀐 MV 타임라인", "置き換えたMVタイムライン"],
    "Legacy live timeline zip": ["예전 라이브 타임라인 zip", "旧ライブタイムラインzip"],
    "source": ["원본", "元"],
    "stage": ["무대", "ステージ"],
    "yes": ["예", "あり"],
    "no": ["아니요", "なし"],
    "Pack target": ["팩 대상", "パックの対象"],
    "Source slot": ["원본 슬롯", "元のスロット"],
    "MV": ["MV", "MV"],
    "3D lives": ["3D 라이브", "3Dライブ"],
    "stage changed": ["무대 변경됨", "ステージ変更あり"],
    "lives": ["라이브", "ライブ"],
    "custom": ["변경됨", "変更あり"],
    "stock": ["원래", "オリジナル"],
    "Stage-bound tracks in this timeline: ": ["이 타임라인의 무대 연동 트랙: ", "このタイムラインのステージ連動トラック："],
    "MV timeline pack installed — restart the server to apply.": [
        "MV 타임라인 팩을 설치했습니다 — 적용하려면 서버를 다시 시작하세요.", "MVタイムラインパックをインストールしました — 反映するにはサーバーを再起動してください。"],
    "Choose an installed MV timeline to restore.": ["복원할 MV 타임라인을 선택하세요.", "復元するMVタイムラインを選択してください。"],
    "This MV already plays its original timeline.": ["이 MV는 이미 원래 타임라인을 재생합니다.", "このMVはすでに元のタイムラインを再生しています。"],
    "The original MV timeline and stage are back — restart the server to apply.": [
        "원래 MV 타임라인과 무대로 되돌렸습니다 — 적용하려면 서버를 다시 시작하세요.", "元のMVタイムラインとステージに戻しました — 反映するにはサーバーを再起動してください。"],
    "Select a file first (drop it into Download/sukusta/mvtimeline or …/addons).": [
        "먼저 파일을 선택하세요 (Download/sukusta/mvtimeline 또는 …/addons에 넣으세요).", "先にファイルを選択してください（Download/sukusta/mvtimeline または …/addons に入れてください）。"],
    "Choose GL, JP or both.": ["GL, JP 또는 둘 다를 선택하세요.", "GL、JP、または両方を選択してください。"],
    "Choose the 3D MV slot to install into.": ["설치할 3D MV 슬롯을 선택하세요.", "インストール先の3D MVスロットを選択してください。"],
    "This platform has no timeline in the pack and plays the source MV's original timeline.": [
        "팩에 이 플랫폼의 타임라인이 없어 원본 MV의 원래 타임라인을 재생합니다.", "パックにこのプラットフォームのタイムラインがないため、元MVの元のタイムラインを再生します。"],
    "The Android and the iOS timeline in this pack are different. Both were installed as they are.": [
        "이 팩의 Android 타임라인과 iOS 타임라인이 서로 다릅니다. 둘 다 그대로 설치했습니다.",
        "このパックのAndroid用タイムラインとiOS用タイムラインは内容が異なります。どちらもそのままインストールしました。"],
    "This timeline was not made with MV Studio, so only its structure was checked, not its values. Restore MV timeline puts the original back.": [
        "MV Studio로 만든 타임라인이 아니라서 값은 확인하지 않고 구조만 확인했습니다. \"MV 타임라인 복원\"으로 원본을 되살릴 수 있습니다.",
        "MV Studioで作られたタイムラインではないため、値は確認せず、構造だけを確認しました。「MVタイムラインの復元」で元に戻せます。"],
    "The stage is not applied. The timeline's stage-bound tracks (stage effects, stage lights) address objects of the source MV's stage, which this slot's stage may not have: they may not play or may show errors.": [
        "무대를 바꾸지 않았습니다. 타임라인의 무대 연동 트랙(무대 효과, 무대 조명)은 원본 MV 무대의 오브젝트를 가리키므로, 이 슬롯의 무대에 그 오브젝트가 없으면 재생되지 않거나 오류가 날 수 있습니다.",
        "ステージは変更していません。タイムラインのステージ連動トラック（ステージエフェクト、ステージ照明）は元MVのステージのオブジェクトを指すため、このスロットのステージにそのオブジェクトがないと再生されなかったりエラーになったりすることがあります。"],
    "Other MV slots or 3D rhythm-game lives use this 3D MV too; they change with it.": [
        "다른 MV 슬롯이나 3D 리듬게임 라이브도 이 3D MV를 사용하므로 함께 바뀝니다.", "他のMVスロットや3Dリズムゲームのライブもこの3D MVを使うため、一緒に変わります。"],
    # refusals of mv_timeline_pack and mv_studio_stock
    "The file is not a valid MV timeline pack.": ["올바른 MV 타임라인 팩이 아닙니다.", "正しいMVタイムラインパックではありません。"],
    "The MV timeline pack is too large or has too many files.": ["MV 타임라인 팩이 너무 크거나 파일이 너무 많습니다.", "MVタイムラインパックが大きすぎるか、ファイルが多すぎます。"],
    "The MV timeline pack contains a file name it may not use.": ["MV 타임라인 팩에 사용할 수 없는 파일 이름이 있습니다.", "MVタイムラインパックに使用できないファイル名があります。"],
    "A timeline in the MV timeline pack is damaged or is not a UnityFS bundle.": ["MV 타임라인 팩의 타임라인이 손상되었거나 UnityFS 번들이 아닙니다.", "MVタイムラインパックのタイムラインが破損しているか、UnityFSバンドルではありません。"],
    "The MV timeline pack has no timeline.": ["MV 타임라인 팩에 타임라인이 없습니다.", "MVタイムラインパックにタイムラインがありません。"],
    "Choose a new app-owned preview catalog directory.": [
        "앱에서 관리할 새 미리보기 카탈로그 폴더를 선택하세요.", "アプリが管理する新しいプレビュー用カタログフォルダーを選んでください。"],
    "Preparing the before-mod catalog took too long.": [
        "편집 전 카탈로그를 준비하는 데 시간이 너무 오래 걸렸습니다.", "編集前のカタログの準備に時間がかかりすぎました。"],
    "Preparing the before-mod catalog was cancelled.": [
        "편집 전 카탈로그 준비를 취소했습니다.", "編集前のカタログの準備をキャンセルしました。"],
    "The installed Global Android catalogs are incomplete.": [
        "설치된 글로벌 Android 카탈로그가 완전하지 않습니다.", "インストール済みのグローバル版Androidカタログが不完全です。"],
    "The installed Global Android catalogs changed during preview preparation.": [
        "미리보기를 준비하는 동안 글로벌 Android 카탈로그가 변경되었습니다.", "プレビューの準備中にグローバル版Androidカタログが変更されました。"],
    "The selected MV has no verified before-mod catalog.": [
        "선택한 MV에는 확인된 편집 전 카탈로그가 없습니다.", "選択したMVには検証済みの編集前カタログがありません。"],
    "This MV timeline pack needs a newer Elichika.": ["이 MV 타임라인 팩을 설치하려면 더 새로운 Elichika가 필요합니다.", "このMVタイムラインパックにはより新しいElichikaが必要です。"],
    "This MV needs a newer Elichika.": ["이 MV를 설치하려면 더 새로운 Elichika가 필요합니다.", "このMVにはより新しいElichikaが必要です。"],
    "A player owns neither the original costume nor the member's first costume, so a costume this MV update retires cannot be replaced.": [
        "플레이어가 원래 의상도 멤버의 첫 의상도 갖고 있지 않아, 이 MV 업데이트로 없어지는 의상을 바꿀 수 없습니다.",
        "プレイヤーが元の衣装もメンバーの最初の衣装も持っていないため、このMV更新でなくなる衣装を置き換えられません。"],
    "Check live_timeline_file in the TXT. It must name one existing file in the ZIP.": [
        "TXT의 live_timeline_file 경로와 일치하는 파일이 ZIP 안에 한 개 있어야 합니다.",
        "TXT の live_timeline_file に一致するファイルが ZIP 内に 1 つ必要です。"],
    "Check live_timeline_num in the TXT. Enter a positive 3D MV slot ID.": [
        "TXT의 live_timeline_num에 양의 정수인 3D MV 슬롯 ID를 입력하세요.",
        "TXT の live_timeline_num に正の整数の 3D MV スロット ID を指定してください。"],
    "The stage settings in the timeline TXT are invalid. Check the stage and quality IDs.": [
        "타임라인 TXT의 무대 설정을 읽을 수 없습니다. 무대와 화질 ID를 확인하세요.",
        "タイムライン TXT のステージ設定が無効です。ステージと画質の ID を確認してください。"],
    "The ZIP contains multiple timeline settings. Put each timeline in a separate ZIP.": [
        "ZIP에 타임라인 설정이 여러 개 있습니다. 각 타임라인을 별도 ZIP으로 나눠 주세요.",
        "ZIP 内に複数のタイムライン設定があります。タイムラインごとに ZIP を分けてください。"],
    "The live timeline zip has no readable livetimeline.txt or timeline file.": ["라이브 타임라인 zip에 읽을 수 있는 livetimeline.txt나 타임라인 파일이 없습니다.", "ライブタイムラインzipに読み取れるlivetimeline.txtまたはタイムラインファイルがありません。"],
    "The pack's source MV is not in this region's game data.": ["팩의 원본 MV가 이 지역의 게임 데이터에 없습니다.", "パックの元MVがこの地域のゲームデータにありません。"],
    "Choose the 3D MV of this region that the timeline was made from.": ["이 타임라인을 만든 이 지역의 3D MV를 선택하세요.", "このタイムラインの作成元となったこの地域の3D MVを選択してください。"],
    "The timeline's source MV belongs to an MV-only song. Choose a stock game MV.": ["타임라인의 원본 MV가 MV 전용 곡에 속해 있습니다. 게임 기본 MV를 선택하세요.", "タイムラインの元MVはMV専用曲のものです。ゲーム標準のMVを選択してください。"],
    "The MV's source changes, so every platform needs its timeline again (or none, to play the source's original).": ["MV의 원본이 바뀌므로 모든 플랫폼의 타임라인을 다시 지정해야 합니다(원본의 원래 타임라인을 재생하려면 지정하지 않음).", "MVの元が変わるため、すべてのプラットフォームのタイムラインを指定し直す必要があります（元の元タイムラインを再生する場合は指定しない）。"],
    "Choose the stage explicitly: a stage id, a stage effect and a quality set, with an optional prop skeleton and shader variant.": ["무대를 명확히 지정하세요: 무대 ID, 무대 효과, 품질 세트(소품 스켈레톤과 셰이더 변형은 선택).", "ステージを明示的に指定してください：ステージID、ステージエフェクト、品質セット（小道具スケルトンとシェーダーバリアントは任意）。"],
    "The chosen stage, stage effect, prop skeleton or shader variant is not in this region's game catalogs.": ["선택한 무대, 무대 효과, 소품 스켈레톤 또는 셰이더 변형이 이 지역의 게임 카탈로그에 없습니다.", "選択したステージ、ステージエフェクト、小道具スケルトン、またはシェーダーバリアントがこの地域のゲームカタログにありません。"],
    "The game's timeline changed after the check. Check it again, then apply.": ["확인 후 게임의 타임라인이 바뀌었습니다. 다시 확인한 뒤 적용하세요.", "確認後にゲームのタイムラインが変わりました。もう一度確認してから適用してください。"],
    "The selected MV has no 3D timeline in this region.": ["선택한 MV는 이 지역에 3D 타임라인이 없습니다.", "選択したMVはこの地域に3Dタイムラインがありません。"],
    "The native timeline and its dependencies must match the selected stage template.": ["타임라인과 그 의존성이 원본 MV와 맞지 않습니다. 이 팩은 원본 MV의 타임라인으로 만든 것이 아닙니다.", "タイムラインとその依存関係が元MVと一致しません。このパックは元MVのタイムラインから作成されたものではありません。"],
    "The timeline must use the native format of its selected platform.": ["타임라인이 해당 플랫폼의 형식이 아닙니다.", "タイムラインがそのプラットフォームの形式ではありません。"],
    "Install the base MV's original timeline for this platform locally, or allow the download, to verify the edit.": ["편집을 확인하려면 이 플랫폼의 원본 MV 타임라인이 로컬에 있어야 합니다. 게임에서 해당 MV를 한 번 받아 두세요.", "編集を確認するには、このプラットフォームの元MVタイムラインがローカルに必要です。ゲームでそのMVを一度ダウンロードしてください。"],
}
for _source, _values in _MV_TIMELINE_PACK_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# Every other refusal the MV timeline tools can show (mv_studio_stock, mv_studio_native_assets and
# mv_studio_manage store messages, and modtools' MV timeline platform conversion, whose ko/ja match
# modtools' own), so a job never falls back to English.
_MV_TIMELINE_REFUSAL_STRINGS = {
    "The source MV's original timeline is not on this server. Install the asset editing tools (modtools) so Elichika can download it, then install again.": [
        "원본 MV의 원래 타임라인이 이 서버에 없습니다. Elichika가 내려받을 수 있도록 에셋 편집 도구(modtools)를 설치한 뒤 다시 설치하세요.",
        "元MVの元のタイムラインがこのサーバーにありません。Elichikaがダウンロードできるようアセット編集ツール（modtools）をインストールしてから、もう一度インストールしてください。"],
    "The source MV's original timeline could not be downloaded. Check the connection, then install again.": [
        "원본 MV의 원래 타임라인을 내려받지 못했습니다. 연결을 확인한 뒤 다시 설치하세요.",
        "元MVの元のタイムラインをダウンロードできませんでした。接続を確認してから、もう一度インストールしてください。"],
    "Choose a 3D MV of this region.": ["이 지역의 3D MV를 고르세요.", "この地域の3D MVを選んでください。"],
    "This MV belongs to an MV-only song. Update the song instead.": [
        "이 MV는 MV 전용 곡의 것입니다. 곡을 업데이트하세요.", "このMVはMV専用曲のものです。曲を更新してください。"],
    "Fingerprints must be short text values for android or ios.": [
        "지문 값은 android 또는 ios용 짧은 문자열이어야 합니다.", "フィンガープリントはandroidかios用の短い文字列にしてください。"],
    "Provide each native timeline as an unpacked UnityFS bundle.": [
        "게임용 타임라인은 압축을 푼 UnityFS 번들로 넣어 주세요.", "ゲーム用タイムラインは展開済みのUnityFSバンドルで指定してください。"],
    "The native timeline exceeds the supported file size.": [
        "게임용 타임라인이 지원하는 파일 크기를 넘습니다.", "ゲーム用タイムラインが対応するファイルサイズを超えています。"],
    "The selected Unity file has no unique native timeline container.": [
        "선택한 Unity 파일에 게임용 타임라인 컨테이너가 하나만 있지 않습니다.", "選んだUnityファイルにゲーム用タイムラインのコンテナーが1つだけではありません。"],
    "The selected Unity timeline container is empty.": [
        "선택한 Unity 타임라인 컨테이너가 비어 있습니다.", "選んだUnityタイムラインのコンテナーが空です。"],
    "The timeline changes a serialized game type used by the stage.": [
        "타임라인이 무대가 쓰는 게임 데이터 형식을 바꿉니다.", "タイムラインがステージで使うゲームのデータ形式を変えています。"],
    "The timeline changes native container, script or resource data.": [
        "타임라인이 게임 컨테이너, 스크립트 또는 리소스 데이터를 바꿉니다.", "タイムラインがゲームのコンテナー・スクリプト・リソースのデータを変えています。"],
    "The timeline introduces a reference outside the selected stage template.": [
        "타임라인이 원본 MV 밖을 참조합니다.", "タイムラインが元MVの外を参照しています。"],
    "The native Unity timeline could not be read against the selected stage template.": [
        "게임용 Unity 타임라인을 원본 MV와 비교해 읽지 못했습니다.", "ゲーム用Unityタイムラインを、元MVと照らし合わせて読み込めませんでした。"],
    "A game catalog is missing the base MV's native timeline pack.": [
        "게임 목록에 원본 MV의 타임라인 팩이 없습니다.", "ゲームの一覧に元MVのタイムラインパックがありません。"],
    "A game catalog is missing the base MV's native timeline.": [
        "게임 목록에 원본 MV의 타임라인이 없습니다.", "ゲームの一覧に元MVのタイムラインがありません。"],
    "The supplied original timeline does not match the base MV's catalogued size.": [
        "받은 원래 타임라인이 게임 목록에 적힌 원본 MV의 크기와 다릅니다.", "取得した元のタイムラインが、ゲームの一覧にある元MVのサイズと一致しません。"],
    "Provide a native timeline for Android, iOS or both.": [
        "Android, iOS 또는 둘 다의 게임용 타임라인을 넣어 주세요.", "Android、iOS、または両方のゲーム用タイムラインを指定してください。"],
    "Provide the original timelines per platform.": [
        "원래 타임라인을 플랫폼별로 넣어 주세요.", "元のタイムラインをプラットフォームごとに指定してください。"],
    "A game catalog is missing a complete package of the base MV.": [
        "게임 목록에 원본 MV의 패키지가 온전히 있지 않습니다.", "ゲームの一覧に元MVのパッケージがそろっていません。"],
    "A game catalog is missing its main package.": ["게임 목록에 main 패키지가 없습니다.", "ゲームの一覧にmainパッケージがありません。"],
    "The region's game databases are incomplete.": [
        "이 지역의 게임 데이터베이스가 완전하지 않습니다.", "この地域のゲームデータベースがそろっていません。"],
    "Close the database editor so MV Studio can update all catalogs in one transaction.": [
        "모든 게임 목록을 한 번에 고칠 수 있도록 데이터베이스 편집기를 닫으세요.", "すべてのゲームの一覧を一度に更新できるよう、データベースエディターを閉じてください。"],
    "Select the GL or JP catalog.": ["GL 또는 JP 목록을 고르세요.", "GLまたはJPの一覧を選んでください。"],
    "The installed game database layout does not support this MV.": [
        "설치된 게임 데이터베이스 구조가 이 MV를 지원하지 않습니다.", "インストール済みのゲームデータベースの構造がこのMVに対応していません。"],
    "Choose add-on filenames from the installer list, without filesystem paths.": [
        "설치 목록에서 파일을 고르세요(경로 없이 파일 이름만).", "インストール一覧からファイルを選んでください（パスなしのファイル名のみ）。"],
    # modtools' MV timeline platform conversion (a missing platform converted during the install)
    "Choose Android or iOS.": ["Android 또는 iOS를 선택하세요.", "AndroidかiOSを選んでください。"],
    "Enter the 3D asset ID of the MV this timeline belongs to.": [
        "이 타임라인이 속한 MV의 3D 에셋 ID를 입력하세요.", "このタイムラインのMVの3DアセットIDを入力してください。"],
    "The timeline is already for the output platform.": ["이미 변환할 플랫폼용 타임라인입니다.", "すでに変換先のプラットフォーム用のタイムラインです。"],
    "The timeline is not for the chosen source platform.": [
        "선택한 원래 플랫폼용 타임라인이 아닙니다.", "選んだ変換元のプラットフォーム用のタイムラインではありません。"],
    "This file is not a native live timeline.": ["이 파일은 게임의 라이브 타임라인이 아닙니다.", "このファイルはゲームのライブタイムラインではありません。"],
    "This 3D MV is not in the game catalog of this region.": [
        "이 3D MV는 이 지역의 게임 카탈로그에 없습니다.", "この3D MVはこの地域のゲームカタログにありません。"],
    "The game catalog has no original timeline of this 3D MV for the output platform.": [
        "게임 카탈로그에 이 3D MV의 변환할 플랫폼용 원본 타임라인이 없습니다.", "ゲームカタログにこの3D MVの変換先プラットフォーム用の元のタイムラインがありません。"],
    "The original timeline of this 3D MV for the output platform is not available locally. Allow the download.": [
        "이 3D MV의 변환할 플랫폼용 원본 타임라인이 로컬에 없습니다. 다운로드를 허용하세요.",
        "この3D MVの変換先プラットフォーム用の元のタイムラインがローカルにありません。ダウンロードを許可してください。"],
    "The timeline does not belong to this 3D MV:": ["이 3D MV의 타임라인이 아닙니다:", "この3D MVのタイムラインではありません："],
    "The converted timeline would differ from the source, so nothing was converted:": [
        "변환 결과가 원래 타임라인과 달라지므로 변환하지 않았습니다:", "変換結果が元のタイムラインと異なるため、変換しませんでした："],
    "The timeline holds data this server's MV Studio tools do not write: the pack was made by a newer MV Studio or changed elsewhere. Updating Elichika and its asset editing tools (modtools) lets this server check it.": [
        "타임라인에 이 서버의 MV Studio 도구가 쓰지 않는 데이터가 있습니다. 더 새로운 MV Studio로 만들었거나 다른 곳에서 바뀐 팩입니다. Elichika와 에셋 편집 도구(modtools)를 업데이트하면 이 서버에서 확인할 수 있습니다.",
        "タイムラインに、このサーバーのMV Studioツールが書き込まないデータがあります。より新しいMV Studioで作られたか、ほかの場所で変更されたパックです。Elichikaとアセット編集ツール（modtools）を更新すると、このサーバーで確認できます。"],
    "The pack was made by a newer MV Studio: its timeline holds data this server's MV Studio tools do not write. Updating Elichika and its asset editing tools (modtools) lets this server check it.": [
        "더 새로운 MV Studio로 만든 팩입니다. 타임라인에 이 서버의 MV Studio 도구가 쓰지 않는 데이터가 있습니다. Elichika와 에셋 편집 도구(modtools)를 업데이트하면 이 서버에서 확인할 수 있습니다.",
        "より新しいMV Studioで作られたパックです。タイムラインに、このサーバーのMV Studioツールが書き込まないデータがあります。Elichikaとアセット編集ツール（modtools）を更新すると、このサーバーで確認できます。"],
    "The timeline's values could not be checked: the check ran out of time or memory, or the original timeline was not available.": [
        "타임라인 값을 확인하지 못했습니다. 확인 시간이나 메모리가 부족했거나 원래 타임라인을 쓸 수 없었습니다.",
        "タイムラインの値を確認できませんでした。確認の時間かメモリが足りなかったか、元のタイムラインを使えませんでした。"],
    # the install's question when the values could not be checked (mv_timeline_pack, adminui panel)
    "Nothing was installed yet: this server could not check the pack's timeline values. Choose Install anyway to install it as it is, or Cancel.": [
        "아직 아무것도 설치하지 않았습니다. 이 서버에서 팩의 타임라인 값을 확인하지 못했습니다. 그대로 설치하려면 ‘그래도 설치’를, 그만두려면 ‘취소’를 고르세요.",
        "まだ何もインストールしていません。このサーバーではパックのタイムラインの値を確認できませんでした。そのままインストールするには「それでもインストール」を、やめるには「キャンセル」を選んでください。"],
    "The pack's timeline values could not be checked.": [
        "팩의 타임라인 값을 확인하지 못했습니다.", "パックのタイムラインの値を確認できませんでした。"],
    "Installed without checking the timeline values (you chose Install anyway).": [
        "타임라인 값을 확인하지 않고 설치했습니다(‘그래도 설치’를 골랐습니다).",
        "タイムラインの値を確認せずにインストールしました（「それでもインストール」を選びました）。"],
    "Install without checking the timeline values?": [
        "타임라인 값을 확인하지 않고 설치할까요?", "タイムラインの値を確認せずにインストールしますか？"],
    "Install anyway (values not checked)": ["그래도 설치(값 확인 안 함)", "それでもインストール（値は未確認）"],
    "Not installed — waiting for your choice": ["설치하지 않음 — 선택을 기다리는 중", "未インストール — 選択待ち"],
    "The pack's timeline values are checked for structure only: install the asset editing tools (modtools) to check that MV Studio made them.": [
        "팩 타임라인의 값은 구조만 확인합니다. MV Studio가 만든 값인지 확인하려면 에셋 편집 도구(modtools)를 설치하세요.",
        "パックのタイムラインの値は構造だけを確認します。MV Studioが作った値か確認するには、アセット編集ツール（modtools）をインストールしてください。"],
    "The pack file changed after you were asked, so it is asked about again.": [
        "질문한 뒤에 팩 파일이 바뀌어서 다시 묻습니다.", "確認した後でパックのファイルが変わったため、もう一度確認します。"],
}
for _source, _values in _MV_TIMELINE_REFUSAL_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang][_source] = _text

# Remove MV (adminui.tools.mv_remove, web/ui/mv-remove.js, and the refusals and warnings of
# mv_song_remove and mv_studio_manage that its jobs show).
_MV_REMOVE_STRINGS = {
    "Remove MV": ["MV 삭제", "MVを削除"],
    "Remove an installed MV and everything its installation added. Original game songs are not changed. A backup is kept.": [
        "설치한 MV와 그 설치로 추가된 것을 모두 삭제합니다. 원래 게임 곡은 바뀌지 않습니다. 백업을 남깁니다.",
        "インストールしたMVと、インストール時に追加されたものをすべて削除します。元のゲームの楽曲は変わりません。バックアップを残します。"],
    "Installed MV": ["설치된 MV", "インストール済みのMV"],
    "installed from an MV file": ["MV 파일로 설치", "MVファイルからインストール"],
    "made in MV Studio": ["MV Studio에서 만듦", "MV Studioで作成"],
    "installation did not finish": ["설치가 끝나지 않음", "インストールが完了していません"],
    "removed; its files are not all cleaned up yet": ["삭제됨, 파일 정리가 남음", "削除済み・ファイルの整理が残っています"],
    "Select an installed MV.": ["설치된 MV를 고르세요.", "インストール済みのMVを選んでください。"],
    "This MV is not installed. It may have been removed already.": [
        "설치되어 있지 않은 MV입니다. 이미 삭제되었을 수 있습니다.", "インストールされていないMVです。すでに削除されているかもしれません。"],
    "Review the removal first.": ["먼저 삭제 내용을 확인하세요.", "先に削除内容を確認してください。"],
    "Choose preview or remove": ["확인 또는 삭제를 고르세요.", "確認か削除を選んでください。"],
    "Removal blocked: ": ["삭제할 수 없습니다: ", "削除できません: "],
    "Review complete. Nothing has been removed yet.": [
        "확인을 마쳤습니다. 아직 아무것도 삭제하지 않았습니다.", "確認が終わりました。まだ何も削除していません。"],
    "The MV removal did not report a completed operation.": [
        "MV 삭제가 끝났다는 결과를 받지 못했습니다.", "MVの削除が完了したという結果を受け取れませんでした。"],
    "MV removed. Reconnect the game from its title screen.": [
        "MV를 삭제했습니다. 게임 타이틀 화면에서 다시 접속하세요.", "MVを削除しました。ゲームをタイトル画面から再接続してください。"],
    "MV removed. Start the server, then connect the game.": [
        "MV를 삭제했습니다. 서버를 시작한 뒤 게임에 접속하세요.",
        "MVを削除しました。サーバーを起動してから、ゲームに接続してください。"],
    "MV removed. Restart the server, then reconnect the game.": [
        "MV를 삭제했습니다. 서버를 다시 시작한 뒤 게임에 다시 접속하세요.",
        "MVを削除しました。サーバーを再起動してから、ゲームに再接続してください。"],
    # panel
    "Reload list": ["목록 새로고침", "一覧を更新"],
    "Loading installed MVs…": ["설치된 MV를 불러오는 중…", "インストール済みのMVを読み込み中…"],
    "No installed MV was found.": ["설치된 MV가 없습니다.", "インストール済みのMVはありません。"],
    "Reviewing…": ["확인하는 중…", "確認中…"],
    "Removing…": ["삭제하는 중…", "削除中…"],
    "Remove this MV": ["이 MV 삭제", "このMVを削除"],
    "Remove “{title}”? A backup is kept, so you can restore it later.": [
        "‘{title}’을(를) 삭제할까요? 백업이 남아서 나중에 되돌릴 수 있습니다.",
        "「{title}」を削除しますか？バックアップが残るので、あとで元に戻せます。"],
    "What is removed": ["삭제되는 것", "削除されるもの"],
    "Game data": ["게임 데이터", "ゲームデータ"],
    "Files": ["파일", "ファイル"],
    "MV files moved to the backup": ["백업으로 옮기는 MV 파일", "バックアップに移すMVファイル"],
    "Player data": ["플레이어 데이터", "プレイヤーデータ"],
    "Costume changes": ["의상 변경", "衣装の変更"],
    "Member's own costume": ["멤버가 입은 의상", "メンバーの衣装"],
    "Live decks": ["라이브 덱", "ライブデッキ"],
    "MV decks of other songs": ["다른 곡의 MV 덱", "ほかの楽曲のMVデッキ"],
    "Last played decks of other songs": ["다른 곡의 마지막 플레이 덱", "ほかの楽曲の前回プレイしたデッキ"],
    "This MV was already removed, but some of its files are still here. Finishing the clean-up deletes them and moves its MV files into its backup. Nothing else changes.": [
        "이 MV는 이미 삭제했지만 일부 파일이 아직 남아 있습니다. 정리를 마치면 이 파일을 지우고, MV 파일은 백업으로 옮깁니다. 다른 것은 바뀌지 않습니다.",
        "このMVはすでに削除しましたが、一部のファイルがまだ残っています。整理を終えると、これらのファイルを削除し、MVファイルはバックアップに移します。ほかには何も変わりません。"],
    "Finish the clean-up": ["정리 마치기", "整理を終える"],
    "Delete the files “{title}” left behind?": ["‘{title}’이(가) 남긴 파일을 지울까요?", "「{title}」が残したファイルを削除しますか？"],
    "What is kept": ["남겨 두는 것", "残すもの"],
    "Kept because another MV uses it.": ["다른 MV가 쓰고 있어서 남겨 둡니다.", "ほかのMVが使っているので残します。"],
    "SIFAC stage library files are shared, so they are not removed.": [
        "SIFAC 무대 파일은 여러 MV가 함께 쓰는 파일이라 삭제하지 않습니다.",
        "SIFACステージのファイルはほかのMVと共有なので削除しません。"],
    "MV files left alone because it is not known which MV they came from": [
        "어느 MV의 것인지 알 수 없어서 그대로 두는 MV 파일", "どのMVのものか分からないため、そのまま残すMVファイル"],
    "No install record was found for this MV, so what it added was worked out from its song ID.": [
        "이 MV의 설치 기록이 없어서, 곡 ID를 기준으로 추가된 항목을 찾았습니다.",
        "このMVのインストール記録がないため、楽曲IDをもとに追加された項目を調べました。"],
    "No install record was found for this MV, so its MV file was used: ": [
        "이 MV의 설치 기록이 없어서 MV 파일로 확인했습니다: ", "このMVのインストール記録がないため、MVファイルで確認しました: "],
    "This installation did not finish. Only what it added is removed.": [
        "끝나지 않은 설치입니다. 이 설치가 추가한 것만 삭제합니다.",
        "完了していないインストールです。このインストールで追加したものだけを削除します。"],
    "The game data and player data are backed up first. Nothing else is changed.": [
        "먼저 게임 데이터와 플레이어 데이터를 백업합니다. 다른 것은 바뀌지 않습니다.",
        "先にゲームデータとプレイヤーデータをバックアップします。ほかには何も変わりません。"],
    "Backup: ": ["백업: ", "バックアップ: "],
    "Space freed: ": ["확보한 공간: ", "空いた容量: "],
    "Removed rows": ["삭제하는 행", "削除する行"],
    "Show the log": ["로그 보기", "ログを表示"],
    "The removal did not complete. Check the log.": [
        "삭제가 끝나지 않았습니다. 로그를 확인하세요.", "削除が完了しませんでした。ログを確認してください。"],
    "The connection was interrupted. Waiting for the result…": [
        "연결이 끊어져 결과를 기다리고 있습니다…", "接続が中断されました。結果を待っています…"],
    # mv_song_remove
    "Select an MV installed from an MV file.": ["MV 파일로 설치한 MV를 고르세요.", "MVファイルからインストールしたMVを選んでください。"],
    "Stop the game server before removing an MV.": ["MV를 삭제하기 전에 게임 서버를 멈추세요.", "MVを削除する前にゲームサーバーを停止してください。"],
    "Remove MV could not check whether the game server is running, so nothing was removed.": [
        "게임 서버가 실행 중인지 확인할 수 없어서 아무것도 삭제하지 않았습니다.",
        "ゲームサーバーが動いているか確認できなかったため、何も削除していません。"],
    "Remove MV works on GL game data. MVs installed from MV files are GL only.": [
        "MV 삭제는 GL 게임 데이터에서만 됩니다. MV 파일로 설치한 MV는 GL에만 있습니다.",
        "MVの削除はGLのゲームデータで行います。MVファイルからインストールしたMVはGLだけにあります。"],
    "The removal review is out of date. Review the song again before removing it.": [
        "삭제 내용을 확인한 뒤에 데이터가 바뀌었습니다. 다시 확인한 뒤 삭제하세요.",
        "削除内容を確認した後でデータが変わりました。もう一度確認してから削除してください。"],
    "The GL game databases are incomplete.": ["GL 게임 데이터베이스가 일부 없습니다.", "GLのゲームデータベースが一部ありません。"],
    "Close the database editor so the MV can be removed from all catalogs in one transaction.": [
        "모든 게임 목록에서 MV를 한 번에 삭제할 수 있도록 데이터베이스 편집기를 닫으세요.",
        "すべてのゲームの一覧からMVを一度に削除できるよう、データベースエディターを閉じてください。"],
    "A GL game database is linked to another file. Remove MV cannot change it safely.": [
        "GL 게임 데이터베이스가 다른 파일에 연결되어 있어서 안전하게 바꿀 수 없습니다.",
        "GLのゲームデータベースが別のファイルにリンクされているため、MVの削除で安全に変更できません。"],
    "The game data changed during the removal. Review the MV again, then try again.": [
        "삭제하는 동안 게임 데이터가 바뀌었습니다. MV를 다시 확인한 뒤 다시 시도하세요.",
        "削除中にゲームデータが変わりました。MVをもう一度確認してから、やり直してください。"],
    "Another program is using the game databases. Close the database editor and stop the game server, then try again.": [
        "다른 프로그램이 게임 데이터베이스를 쓰고 있습니다. 데이터베이스 편집기를 닫고 게임 서버를 멈춘 뒤 다시 시도하세요.",
        "ほかのプログラムがゲームデータベースを使っています。データベースエディターを閉じ、ゲームサーバーを停止してから、やり直してください。"],
    "There is not enough free space. Free up some space, then try again.": [
        "저장 공간이 부족합니다. 공간을 비운 뒤 다시 시도하세요.",
        "空き容量が足りません。空き容量を増やしてから、やり直してください。"],
    "A game database cannot be written. Check that the Elichika folder can be written to, then try again.": [
        "게임 데이터베이스에 쓸 수 없습니다. Elichika 폴더에 쓸 수 있는지 확인한 뒤 다시 시도하세요.",
        "ゲームデータベースに書き込めません。Elichikaのフォルダーに書き込めるか確認してから、やり直してください。"],
    "A game database could not be read or written because of a storage error. Check the storage, then try again.": [
        "저장소 오류로 게임 데이터베이스를 읽거나 쓰지 못했습니다. 저장소를 확인한 뒤 다시 시도하세요.",
        "ストレージのエラーでゲームデータベースを読み書きできませんでした。ストレージを確認してから、やり直してください。"],
    "A deck or the home screen uses this MV's costume, and the player does not have the original costume to put back. Change that costume in the game, then try again.": [
        "덱이나 홈 화면에서 이 MV의 의상을 쓰고 있는데, 대신 넣을 원래 의상이 없습니다. 게임에서 그 의상을 바꾼 뒤 다시 시도하세요.",
        "デッキかホーム画面でこのMVの衣装を使っていますが、代わりに戻す元の衣装を持っていません。ゲームでその衣装を変えてから、やり直してください。"],
    "A player record uses this MV's costume in a place Remove MV cannot change. Change that costume in the game, then try again.": [
        "MV 삭제로는 바꿀 수 없는 곳에서 이 MV의 의상을 쓰고 있습니다. 게임에서 그 의상을 바꾼 뒤 다시 시도하세요.",
        "MVの削除では変更できない場所でこのMVの衣装を使っています。ゲームでその衣装を変えてから、やり直してください。"],
    "The game database has a trigger that would also change other data. Remove MV cannot continue.": [
        "게임 데이터베이스에 다른 데이터까지 바꾸는 트리거가 있어서 MV 삭제를 계속할 수 없습니다.",
        "ゲームデータベースにほかのデータも変えるトリガーがあるため、MVの削除を続けられません。"],
    "An MV removal that was interrupted has been finished.": [
        "중간에 멈춘 MV 삭제를 마저 끝냈습니다.", "途中で止まったMVの削除を最後まで終えました。"],
    "The removed MV's leftover files were cleaned up.": [
        "삭제한 MV의 남은 파일을 정리했습니다.", "削除したMVの残りのファイルを整理しました。"],
    "The MV was removed, but some of its files could not be deleted yet. The game does not use them. They are deleted the next time you remove or install an MV.": [
        "MV는 삭제했지만 일부 파일은 아직 지우지 못했습니다. 게임은 이 파일을 쓰지 않습니다. 다음에 MV를 삭제하거나 설치할 때 지웁니다.",
        "MVは削除しましたが、一部のファイルはまだ削除できていません。ゲームはこれらのファイルを使いません。次にMVを削除またはインストールするときに削除します。"],
    # database_maintenance (every tool that changes the game databases)
    "Database maintenance is busy. Retry after the current operation finishes.": [
        "다른 데이터베이스 작업이 진행 중입니다. 지금 작업이 끝난 뒤 다시 시도하세요.",
        "ほかのデータベース作業が進行中です。今の作業が終わってから、やり直してください。"],
    "Database maintenance could not start safely. Retry after checking the runtime.": [
        "데이터베이스 작업을 안전하게 시작하지 못했습니다. 실행 폴더를 확인한 뒤 다시 시도하세요.",
        "データベース作業を安全に開始できませんでした。実行フォルダーを確認してから、やり直してください。"],
    # mv_studio_manage (shared with Remove MV)
    ("This MV was installed from an MV file. Remove it with Remove MV in Elichika (the Server content tab in the "
     "app, or the Database Admin page)."): [
        "MV 파일로 설치한 MV입니다. Elichika의 ‘MV 삭제’에서 삭제하세요(앱에서는 ‘서버 콘텐츠’ 탭, 그 밖에는 ‘서버 콘텐츠’ 페이지).",
        "MVファイルでインストールしたMVです。Elichikaの「MVを削除」で削除してください（アプリでは「サーバーコンテンツ」タブ、それ以外では「サーバーコンテンツ」ページ）。"],
    "This song belongs to the installed SIFAC songs. Remove it with the SIFAC tools in Elichika.": [
        "설치된 SIFAC 곡입니다. Elichika의 SIFAC 도구에서 삭제하세요.",
        "インストール済みのSIFACの楽曲です。ElichikaのSIFACツールで削除してください。"],
    # the job manager's own words after a tool's summary (adminui.jobs)
    "; server restarted": [" 서버를 다시 시작했습니다.", " サーバーを再起動しました。"],
    "; server restart cancelled": [" 서버 재시작은 취소했습니다.", " サーバーの再起動は取り消しました。"],
    "(took {seconds}s)": ["({seconds}초 걸림)", "（{seconds}秒）"],
    "A live in progress uses this song. Finish the live in the game, then try again.": [
        "진행 중인 라이브가 이 곡을 쓰고 있습니다. 게임에서 라이브를 끝낸 뒤 다시 시도하세요.",
        "進行中のライブがこの楽曲を使っています。ゲームでライブを終えてから、やり直してください。"],
    "A profile showcase or ranking uses this song. Change it to another song in the game, then try again.": [
        "프로필이나 랭킹에 이 곡이 설정되어 있습니다. 게임에서 다른 곡으로 바꾼 뒤 다시 시도하세요.",
        "プロフィールかランキングにこの楽曲が設定されています。ゲームでほかの楽曲に変えてから、やり直してください。"],
    "A deck for another song uses this song's costume. Change that costume in the game, then try again.": [
        "다른 곡의 덱이 이 곡의 의상을 쓰고 있습니다. 게임에서 그 의상을 바꾼 뒤 다시 시도하세요.",
        "ほかの楽曲のデッキがこの楽曲の衣装を使っています。ゲームでその衣装を変えてから、やり直してください。"],
    "The song was removed, but players' records for it could not be cleaned. The game ignores records of songs it no longer has.": [
        "곡은 삭제했지만 이 곡의 플레이 기록은 정리하지 못했습니다. 게임은 없는 곡의 기록을 무시합니다.",
        "楽曲は削除しましたが、この楽曲のプレイ記録は整理できませんでした。ゲームはない楽曲の記録を無視します。"],
    "The change was saved, but some files it no longer needs could not be moved or deleted. The game does not use them.": [
        "변경은 저장했지만, 더는 필요 없는 파일 일부를 옮기거나 지우지 못했습니다. 게임은 그 파일을 쓰지 않습니다.",
        "変更は保存しましたが、不要になったファイルの一部を移動または削除できませんでした。ゲームはそれらのファイルを使いません。"],
    "The change was saved, but older MV Studio backups could not be deleted.": [
        "변경은 저장했지만, 오래된 MV Studio 백업을 지우지 못했습니다.",
        "変更は保存しましたが、古いMV Studioのバックアップを削除できませんでした。"],
    "Stop the game server before removing an MV-only song.": [
        "MV 전용 곡을 삭제하기 전에 게임 서버를 멈추세요.", "MV専用曲を削除する前にゲームサーバーを停止してください。"],
    "Select a song registered by MV Studio.": ["MV Studio에 등록된 곡을 고르세요.", "MV Studioに登録された楽曲を選んでください。"],
}
_REQUEST_STRINGS = {
    "Open the database admin page by IP address, for example http://127.0.0.1:8772/.": [
        "서버 콘텐츠 페이지는 IP 주소로 열어 주세요. 예: http://127.0.0.1:8772/",
        "サーバーコンテンツのページはIPアドレスで開いてください。例: http://127.0.0.1:8772/"],
    "This request came from another page. Open the database admin page itself and try again.": [
        "다른 페이지에서 온 요청입니다. 서버 콘텐츠 페이지를 직접 열어 다시 시도하세요.",
        "ほかのページからのリクエストです。サーバーコンテンツのページを直接開いて、やり直してください。"],
}
for _source, _values in [*_MV_REMOVE_STRINGS.items(), *_REQUEST_STRINGS.items()]:
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang].setdefault(_source, _text)

# SIFAC songs and stages (adminui.tools.sifac and the refusals of sifac_catalog, sifac_units and sifac_install).
_SIFAC_STRINGS = {
    "Install SIFAC songs and stages": ["SIFAC 곡·무대 설치", "SIFACの楽曲・ステージをインストール"],
    ("Install the 3D MVs and stages of SIFAC for the iPhone, iPad, Mac and Android clients of this server. Original "
     "game songs are not changed. A song brings its own stage with it."): [
        "SIFAC의 3D MV와 무대를 이 서버에 접속하는 iPhone, iPad, Mac, Android용으로 설치합니다. 원래 게임 곡은 바뀌지 않습니다. 곡을 고르면 그 곡의 무대도 함께 설치됩니다.",
        "SIFACの3D MVとステージを、このサーバーに接続するiPhone、iPad、Mac、Android用にインストールします。元のゲームの楽曲は変わりません。楽曲を選ぶと、そのステージも一緒にインストールされます。"],
    "Repairing the installed stages for iPhone and Mac": [
        "설치된 무대를 iPhone·Mac에 맞게 고치는 중", "インストール済みのステージをiPhone・Mac用に修正中"],
    "Songs and stages": ["곡과 무대", "楽曲とステージ"],
    "Search songs": ["곡 찾기", "楽曲を検索"],
    "Search songs and stages": ["곡·무대 찾기", "楽曲・ステージを検索"],
    "Playing now": ["지금 무대", "現在のステージ"],
    "No SIFAC song is installed yet.": ["아직 설치한 SIFAC 곡이 없습니다.", "インストール済みのSIFACの楽曲はまだありません。"],
    "Try again": ["다시 시도", "再試行"],
    "Open the installer": ["설치 화면 열기", "インストール画面を開く"],
    "Set all three slots separately": ["세 칸을 각각 설정하기", "3つの枠を個別に設定"],
    "The stage assignments changed. Select the song again.": [
        "무대 배정이 변경되었습니다. 곡을 다시 선택하세요.", "ステージの割り当てが変更されました。楽曲を選び直してください。"],
    "This song is not installed. Select an installed song.": [
        "이 곡이 설치되어 있지 않습니다. 설치된 곡을 선택하세요.", "この楽曲は未導入です。導入済みの楽曲を選択してください。"],
    "Apply, then reconnect from the title screen to use the new stages.": [
        "적용한 뒤 게임 타이틀 화면에서 다시 접속하면 새 무대를 사용할 수 있습니다.",
        "適用後、タイトル画面から再接続すると新しいステージを使用できます。"],
    "Change only one stage slot": ["무대 칸 하나만 바꾸기", "ステージ枠を一つだけ変える"],
    "Hall, Outdoor and Special are the stages the game offers for a song.": [
        "홀·야외·특별은 게임에서 곡마다 고를 수 있는 무대 칸입니다.", "ホール・屋外・特別は、ゲームで楽曲ごとに選べるステージ枠です。"],
    "Include Beginner, Intermediate and Advanced charts": ["초급·중급·상급 채보 함께 설치", "初級・中級・上級の譜面もインストール"],
    "Use the verified chart cache or download it with the songs. A failed chart download does not block songs.": ["확인된 채보가 없으면 곡과 함께 받습니다. 채보를 받지 못해도 곡은 설치합니다.", "確認済みの譜面がなければ楽曲と一緒に取得します。譜面を取得できなくても楽曲はインストールできます。"],
    "Charts unavailable. Retry the song update or add sifac-charts.zip in the chart installer.": ["채보를 적용하지 못했습니다. 곡 업데이트를 다시 실행하거나 변환 채보 설치에서 sifac-charts.zip을 추가하세요.", "譜面を適用できませんでした。楽曲の更新を再試行するか、譜面インストールで sifac-charts.zip を追加してください。"],
    "Beginner, Intermediate and Advanced charts are ready.": ["초급·중급·상급 채보를 적용했습니다.", "初級・中級・上級の譜面を適用しました。"],
    "Download missing files from archive.org": ["없는 파일은 archive.org에서 받기", "足りないファイルをarchive.orgからダウンロード"],
    "Files you already have are used first. A stopped download continues the next time.": [
        "이미 있는 파일을 먼저 씁니다. 멈춘 다운로드는 다음에 이어서 받습니다.",
        "すでにあるファイルを先に使います。止めたダウンロードは次回に続きから再開します。"],
    "Files you already have (optional)": ["이미 가지고 있는 파일 (선택)", "手元にあるファイル（任意）"],
    "Files of the selected songs and stages in sukusta/{folder} and …/addons are found by themselves.": [
        "sukusta/{folder}와 …/addons에 있는 파일은 고른 곡·무대에 맞게 자동으로 찾습니다.",
        "sukusta/{folder} と …/addons にあるファイルは、選んだ楽曲・ステージに合わせて自動で見つけます。"],
    "Keep the files for Android clients too": ["Android용 파일도 함께 보관", "Android用のファイルも残す"],
    "Needs about twice the space. Off: Android clients of this server list the songs but cannot play them.": [
        "공간이 약 두 배 필요합니다. 끄면 이 서버에 접속한 Android 게임에 곡은 보이지만 재생할 수 없습니다.",
        "約2倍の空き容量が必要です。オフにすると、このサーバーに接続したAndroidのゲームには楽曲が表示されますが、再生できません。"],
    "Update or repair SIFAC songs and stages": ["SIFAC 곡·무대 업데이트·복구", "SIFACの楽曲・ステージを更新・修復"],
    ("Check the installed SIFAC songs and stages and repair what is missing or damaged, or install all songs and stages "
     "at once."): [
        "설치한 SIFAC 곡·무대를 확인해 없거나 손상된 것을 복구합니다. 모든 곡과 무대를 한꺼번에 설치할 수도 있습니다.",
        "インストールしたSIFACの楽曲・ステージを確認して、足りないものや壊れているものを修復します。すべての楽曲とステージをまとめてインストールすることもできます。"],
    "Update or repair": ["업데이트·복구", "更新・修復"],
    "SIFAC stages": ["SIFAC 무대 선택", "SIFACのステージ"],
    "Choose the stage an installed SIFAC song plays on, for all stage slots or for one.": [
        "설치한 SIFAC 곡의 무대를 고릅니다. 모든 무대 칸에 한꺼번에 넣거나 한 칸만 바꿀 수 있습니다.",
        "インストールしたSIFACの楽曲のステージを選びます。すべてのステージ枠をまとめて、または1つだけ変えられます。"],
    "Set the stage": ["무대 적용", "ステージを設定"],
    "Song": ["곡", "楽曲"],
    "Stage slot": ["무대 칸", "ステージ枠"],
    "All stage slots": ["모든 무대 칸", "すべてのステージ枠"],
    "Hall": ["강당", "ホール"],
    "Outdoor": ["야외", "屋外"],
    "Special": ["특별", "特別"],
    "Stage": ["무대", "ステージ"],
    "Remove SIFAC songs and stages": ["SIFAC 곡·무대 삭제", "SIFACの楽曲・ステージを削除"],
    ("Remove installed SIFAC songs and stages with everything their installation added. A song whose chosen stage is "
     "removed plays on its own stage again."): [
        "설치한 SIFAC 곡·무대와 그 설치로 추가된 것을 모두 삭제합니다. 골라 둔 무대를 삭제하면 그 곡은 원래 무대로 돌아갑니다.",
        "インストールしたSIFACの楽曲・ステージと、そのとき追加されたものをすべて削除します。選んでいたステージを削除すると、その楽曲は元のステージに戻ります。"],
    "Remove": ["삭제", "削除"],
    "Installed songs and stages": ["설치된 곡과 무대", "インストール済みの楽曲とステージ"],
    "All songs and stages": ["모든 곡과 무대", "すべての楽曲とステージ"],
    "Check and repair what is installed": ["설치된 항목 확인·복구", "インストール済みの項目を確認・修復"],
    "installed": ["설치됨", "インストール済み"],
    "the song's own stage": ["이 곡의 원래 무대", "この楽曲の元のステージ"],
    "The SIFAC kit is missing. Add sifac-kit.zip below, then load the list again.": [
        "SIFAC 키트가 없습니다. 아래에서 sifac-kit.zip을 추가한 뒤 목록을 다시 불러오세요.",
        "SIFACキットがありません。下でsifac-kit.zipを追加してから、一覧を読み込み直してください。"],
    "Select songs or stages.": ["곡이나 무대를 고르세요.", "楽曲かステージを選んでください。"],
    "Select a song and a stage.": ["곡과 무대를 고르세요.", "楽曲とステージを選んでください。"],
    "Cancelled. Finished downloads are kept.": ["취소했습니다. 받은 파일은 남겨 둡니다.", "キャンセルしました。ダウンロード済みのファイルは残します。"],
    "Everything is already installed.": ["이미 모두 설치되어 있습니다.", "すでにすべてインストールされています。"],
    "Checking the installed files and databases": ["설치된 파일과 데이터베이스 확인", "インストール済みのファイルとデータベースを確認"],
    "Reading the file": ["파일 읽기", "ファイルを読み込み"],
    "Downloading": ["다운로드", "ダウンロード"],
    "Continuing the download": ["다운로드 이어받기", "ダウンロードを再開"],
    "Trying again": ["다시 시도", "再試行"],
    "Converting for iOS": ["iOS용으로 변환", "iOS用に変換"],
    "Not finished": ["미완료", "未完了"],
    "Ready": ["준비됨", "準備完了"],
    "The SIFAC songs and stages are installed.": ["SIFAC 곡·무대를 설치했습니다.", "SIFACの楽曲・ステージをインストールしました。"],
    "The SIFAC songs and stages are removed.": ["SIFAC 곡·무대를 삭제했습니다.", "SIFACの楽曲・ステージを削除しました。"],
    "The stage is set.": ["무대를 적용했습니다.", "ステージを設定しました。"],
    "The song already plays on this stage.": ["이미 이 무대를 쓰고 있습니다.", "すでにこのステージを使っています。"],
    "Still used by an installed song": ["설치된 곡이 쓰고 있어 남김", "インストール済みの楽曲が使っているため残します"],
    "Reconnect the game from its title screen.": ["게임 타이틀 화면에서 다시 접속하세요.", "ゲームをタイトル画面から再接続してください。"],
    "Start the server, then connect the game.": ["서버를 시작한 뒤 게임에 접속하세요.", "サーバーを起動してから、ゲームに接続してください。"],
    # refusals
    "This is not the SIFAC catalog this Elichika version was made for.": [
        "이 Elichika 버전에 맞는 SIFAC 목록이 아닙니다.", "このElichikaのバージョンに合うSIFACカタログではありません。"],
    "This is not the SIFAC kit this Elichika version was made for.": [
        "이 Elichika 버전에 맞는 SIFAC 키트가 아닙니다.", "このElichikaのバージョンに合うSIFACキットではありません。"],
    "The SIFAC kit is damaged. Choose it again.": ["SIFAC 키트가 손상되었습니다. 다시 고르세요.", "SIFACキットが壊れています。選び直してください。"],
    "Unknown SIFAC song or stage.": ["알 수 없는 SIFAC 곡이나 무대입니다.", "不明なSIFACの楽曲かステージです。"],
    "There is not enough free space for the SIFAC files.": ["SIFAC 파일을 저장할 공간이 부족합니다.", "SIFACのファイルを保存する空き容量が足りません。"],
    "These SIFAC files are missing or damaged. Add them, or allow the download.": [
        "없거나 손상된 SIFAC 파일이 있습니다. 파일을 추가하거나 다운로드를 켜세요.",
        "足りないか壊れているSIFACのファイルがあります。追加するか、ダウンロードをオンにしてください。"],
    "This SIFAC file does not have the expected contents.": ["SIFAC 파일의 내용이 예상과 다릅니다.", "SIFACのファイルの内容が想定と異なります。"],
    "The SIFAC download folder is not safe to use.": ["SIFAC 다운로드 폴더를 안전하게 쓸 수 없습니다.", "SIFACのダウンロードフォルダーを安全に使えません。"],
    "Some SIFAC files are not finished. The finished ones are kept: run it again to continue.": [
        "일부 SIFAC 파일을 끝내지 못했습니다. 끝난 파일은 남아 있으니 다시 실행하면 이어서 합니다.",
        "一部のSIFACファイルが終わりませんでした。終わったファイルは残っているので、もう一度実行すると続きから始めます。"],
    "Another MV already uses these SIFAC song numbers. Nothing was changed.": [
        "다른 MV가 이미 이 SIFAC 곡 번호를 쓰고 있습니다. 아무것도 바꾸지 않았습니다.",
        "ほかのMVがすでにこのSIFAC楽曲の番号を使っています。何も変更していません。"],
    "The record of the installed SIFAC songs is damaged. Nothing was changed.": [
        "설치된 SIFAC 곡의 기록이 손상되었습니다. 아무것도 바꾸지 않았습니다.",
        "インストール済みのSIFAC楽曲の記録が壊れています。何も変更していません。"],
    "A SIFAC row was changed by another tool. Nothing was changed.": [
        "다른 도구가 SIFAC 데이터를 바꿨습니다. 아무것도 바꾸지 않았습니다.",
        "ほかのツールがSIFACのデータを変更しています。何も変更していません。"],
    "The installed SIFAC songs changed. Start again.": [
        "설치된 SIFAC 곡이 그사이 바뀌었습니다. 다시 시작하세요.", "インストール済みのSIFAC楽曲が変わりました。もう一度始めてください。"],
    "The SIFAC songs would not be complete in the game database. Nothing was changed.": [
        "게임 데이터베이스에 SIFAC 곡이 온전히 들어가지 않습니다. 아무것도 바꾸지 않았습니다.",
        "ゲームデータベースにSIFACの楽曲が完全に入りません。何も変更していません。"],
    "A prepared SIFAC file is missing or changed. Start again.": [
        "준비한 SIFAC 파일이 없거나 바뀌었습니다. 다시 시작하세요.", "準備したSIFACのファイルがないか、変わっています。もう一度始めてください。"],
    "These SIFAC songs are installed for Android only. Install them once more first.": [
        "이 SIFAC 곡은 Android용으로만 설치되어 있습니다. 먼저 한 번 더 설치하세요.",
        "このSIFACの楽曲はAndroid用だけインストールされています。先にもう一度インストールしてください。"],
    "Remove the chart that was added to this SIFAC song first.": [
        "이 SIFAC 곡에 추가한 채보를 먼저 삭제하세요.", "このSIFACの楽曲に追加した譜面を先に削除してください。"],
    "This game database does not fit the SIFAC catalog.": [
        "이 게임 데이터베이스는 SIFAC 목록과 맞지 않습니다.", "このゲームデータベースはSIFACカタログに合いません。"],
    ("A mod or newer game data replaced a pack of the game these SIFAC songs use. Nothing was changed. "
     "Installed SIFAC songs can still be removed."): [
        "모드나 새 게임 데이터가 이 SIFAC 곡에 필요한 게임 원본 팩을 바꾸었습니다. 아무것도 바꾸지 않았습니다. "
        "설치된 SIFAC 곡은 삭제할 수 있습니다.",
        "MODまたは新しいゲームデータが、このSIFACの楽曲に必要なゲーム本来のパックを置き換えました。何も変更していません。"
        "インストール済みのSIFACの楽曲は削除できます。"],
    "A file with a SIFAC chart's name belongs to another song. Nothing was changed.": [
        "SIFAC 채보와 이름이 같은 다른 곡의 파일이 있습니다. 아무것도 바꾸지 않았습니다.",
        "SIFACの譜面と同じ名前の、ほかの楽曲のファイルがあります。何も変更していません。"],
    "The other region has an older form of these SIFAC files. Remove its SIFAC songs, then try again.": [
        "다른 지역에 설치된 SIFAC 파일의 형식이 예전 것입니다. 그 지역의 SIFAC 곡을 삭제한 뒤 다시 시도하세요.",
        "もう一方の地域のSIFACファイルが古い形式です。その地域のSIFAC楽曲を削除してから、もう一度お試しください。"],
    "The game database of this region lacks something these SIFAC songs use. Nothing was changed.": [
        "이 지역의 게임 데이터베이스에 SIFAC 곡에 필요한 항목이 없습니다. 아무것도 바꾸지 않았습니다.",
        "この地域のゲームデータベースに、SIFACの楽曲に必要な項目がありません。何も変更していません。"],
    "Start the Elichika server once, so it can prepare the game databases of this region.": [
        "Elichika 서버를 한 번 시작해 이 지역의 게임 데이터베이스를 준비한 뒤 다시 시도하세요.",
        "Elichikaサーバーを一度起動して、この地域のゲームデータベースを準備してください。"],
    "Install the SIFAC song first.": ["SIFAC 곡을 먼저 설치하세요.", "先にSIFACの楽曲をインストールしてください。"],
    "This stage is not installed, or belongs to the other group.": [
        "설치되지 않았거나 다른 그룹의 무대입니다.", "インストールされていないか、ほかのグループのステージです。"],
    # The names of the stages in Elichika 17.39 are Korean; the others are plain translations of them.
    "Stage of Live": ["스테이지 오브 라이브", "ステージ・オブ・ライブ"],
    "School Gymnasium": ["학원 체육관", "学園の体育館"],
    "Beach": ["해변", "ビーチ"],
    "Pedestrian Street": ["보행자 천국", "歩行者天国"],
    "Outdoor Arena": ["야외 아레나", "野外アリーナ"],
    "Night and Light": ["나이트 앤 라이트", "ナイト・アンド・ライト"],
    "Grass Park": ["잔디 공원", "芝生の公園"],
    "Fairy Tale World": ["메르헨 월드", "メルヘンワールド"],
    "Broadway": ["브로드웨이", "ブロードウェイ"],
    "Grand Castle": ["그랜드 캐슬", "グランドキャッスル"],
    "Chinatown": ["차이나타운", "チャイナタウン"],
    "Cyberspace": ["사이버 스페이스", "サイバースペース"],
    "Dream Marine": ["드림 마린호", "ドリームマリン号"],
    "Twinkle Park": ["트윙클 파크", "トゥインクルパーク"],
    "Floral Garden": ["플로럴 가든", "フローラルガーデン"],
    "Nine's Dream Hall": ["나인즈 드림 홀", "ナインズドリームホール"],
    "Seaside Park": ["해변 공원", "海辺の公園"],
    "Cherry Blossom Garden": ["벚꽃 정원 (가칭)", "桜の庭園（仮）"],
    "Grand Arena": ["그랜드 아레나", "グランドアリーナ"],
    "Sunshine Arena · Day": ["선샤인 아레나 · 낮", "サンシャインアリーナ・昼"],
    "Sunshine Arena · Sunset": ["선샤인 아레나 · 노을", "サンシャインアリーナ・夕"],
    "Sunshine Arena · Night": ["선샤인 아레나 · 밤", "サンシャインアリーナ・夜"],
    "Natural Cafe": ["내추럴 카페", "ナチュラルカフェ"],
    "Twilight City": ["트와일라이트 시티", "トワイライトシティ"],
    "Rock Fire": ["록 파이어", "ロックファイア"],
    "Nakamise Street": ["나카미세 상점가", "仲見世通り"],
    "Ancient City Garden": ["고도 정원", "古都の庭園"],
    "Tropical Resort": ["트로피컬 리조트", "トロピカルリゾート"],
    "Live of Night Rock": ["라이브 오브 나이트 록", "ライブ・オブ・ナイトロック"],
    "Starry Hill Road": ["별밤 언덕길 (가칭)", "星空の坂道（仮）"],
}
for _source, _values in _SIFAC_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang].setdefault(_source, _text)

# Converted arcade charts of SIFAC songs (the chart tools of adminui.tools.sifac and the refusals of sifac_charts).
_SIFAC_CHART_STRINGS = {
    "Install converted SIFAC charts": ["SIFAC 변환 채보 설치", "変換したSIFAC譜面をインストール"],
    ("Give installed SIFAC songs the charts of the arcade game for Beginner, Intermediate and Advanced, in every game region "
     "that has the song. Make the chart package on a computer with sifac_chart_convert.py. The charts have no appeal "
     "chances."): [
        "설치한 SIFAC 곡에 아케이드판 채보(초급, 중급, 상급)를 넣습니다. 그 곡이 있는 모든 게임 지역에 함께 들어갑니다. "
        "채보 패키지는 컴퓨터에서 sifac_chart_convert.py로 만듭니다. 어필 찬스는 없습니다.",
        "インストールしたSIFACの楽曲に、アーケード版の譜面（初級、中級、上級）を入れます。その楽曲があるすべてのゲーム地域に入ります。"
        "譜面パッケージはパソコンで sifac_chart_convert.py を使って作ります。アピールチャンスはありません。"],
    "Installed SIFAC songs": ["설치된 SIFAC 곡", "インストール済みのSIFACの楽曲"],
    "Chart package": ["채보 패키지", "譜面パッケージ"],
    "The ZIP file that sifac_chart_convert.py wrote. Put it in sukusta/{folder} or …/addons, then press ↻.": [
        "sifac_chart_convert.py가 만든 ZIP 파일입니다. sukusta/{folder} 또는 …/addons에 넣은 뒤 ↻를 누르세요.",
        "sifac_chart_convert.py が作ったZIPファイルです。sukusta/{folder} か …/addons に入れてから ↻ を押してください。"],
    "Remove converted SIFAC charts": ["SIFAC 변환 채보 삭제", "変換したSIFAC譜面を削除"],
    ("Take the converted charts of SIFAC songs out again, in every game region. The songs stay and get back the "
     "Advanced chart they were installed with."): [
        "SIFAC 곡에 넣은 변환 채보를 모든 게임 지역에서 삭제합니다. 곡은 그대로 남고, 상급 채보는 곡을 설치했을 때의 것으로 돌아갑니다.",
        "SIFACの楽曲に入れた変換譜面を、すべてのゲーム地域から削除します。楽曲は残り、上級の譜面は楽曲をインストールしたときのものに戻ります。"],
    "Songs with converted charts": ["변환 채보가 있는 곡", "変換譜面がある楽曲"],
    "No SIFAC song has converted charts yet.": ["아직 변환 채보가 있는 SIFAC 곡이 없습니다.", "変換譜面があるSIFACの楽曲はまだありません。"],
    "All installed songs that the chart package has": ["채보 패키지에 있는 설치된 곡 전부", "譜面パッケージにあるインストール済みの楽曲すべて"],
    "All converted charts": ["모든 변환 채보", "すべての変換譜面"],
    "converted charts": ["변환 채보 있음", "変換譜面あり"],
    "files are left of converted charts that the restored databases do not know": [
        "복원한 데이터베이스에는 없는 변환 채보의 파일이 남아 있음",
        "復元したデータベースにない変換譜面のファイルが残っています"],
    "a chart file is missing or changed: install the charts again": [
        "채보 파일이 없거나 바뀌었습니다. 채보를 다시 설치하세요", "譜面ファイルがないか、変わっています。譜面をもう一度インストールしてください"],
    "Checking the chart package": ["채보 패키지 확인", "譜面パッケージを確認"],
    "The converted charts are already installed.": ["변환 채보가 이미 설치되어 있습니다.", "変換譜面はすでにインストールされています。"],
    "None of the installed SIFAC songs is in the chart package.": [
        "설치된 SIFAC 곡 가운데 이 채보 패키지에 들어 있는 곡이 없습니다.", "インストール済みのSIFACの楽曲は、この譜面パッケージに入っていません。"],
    "Converted charts installed": ["변환 채보 설치", "変換譜面をインストール"],
    "In the chart package, but the SIFAC song is not installed": [
        "채보 패키지에는 있지만 SIFAC 곡이 설치되지 않음", "譜面パッケージにはあるが、SIFACの楽曲が未インストール"],
    "Not in the chart package": ["채보 패키지에 없음", "譜面パッケージにない"],
    "Converted charts removed": ["변환 채보 삭제", "変換譜面を削除"],
    "The converted SIFAC charts are installed.": ["SIFAC 변환 채보를 설치했습니다.", "変換したSIFAC譜面をインストールしました。"],
    "The converted SIFAC charts are removed.": ["SIFAC 변환 채보를 삭제했습니다.", "変換したSIFAC譜面を削除しました。"],
    # refusals of sifac_charts
    "Choose the folder or the ZIP file of the converted SIFAC charts.": [
        "변환한 SIFAC 채보의 폴더나 ZIP 파일을 고르세요.", "変換したSIFAC譜面のフォルダーかZIPファイルを選んでください。"],
    "This is not a package of converted SIFAC charts.": [
        "변환한 SIFAC 채보 패키지가 아닙니다.", "変換したSIFAC譜面のパッケージではありません。"],
    "A converted SIFAC chart is damaged or has notes that cannot be installed. Nothing was changed.": [
        "변환한 SIFAC 채보가 손상되었거나 설치할 수 없는 노트가 있습니다. 아무것도 바꾸지 않았습니다.",
        "変換したSIFAC譜面が壊れているか、インストールできないノーツがあります。何も変更していません。"],
    "The chart package does not have this song.": ["채보 패키지에 이 곡이 없습니다.", "譜面パッケージにこの楽曲がありません。"],
    "The SIFAC song is not complete in the game database. Nothing was changed.": [
        "게임 데이터베이스의 SIFAC 곡이 온전하지 않습니다. 아무것도 바꾸지 않았습니다.",
        "ゲームデータベースのSIFACの楽曲が完全ではありません。何も変更していません。"],
    "This SIFAC song already has a chart of that difficulty from another tool. Nothing was changed.": [
        "이 SIFAC 곡에는 다른 도구가 넣은 같은 난이도의 채보가 이미 있습니다. 아무것도 바꾸지 않았습니다.",
        "このSIFACの楽曲には、ほかのツールが入れた同じ難易度の譜面がすでにあります。何も変更していません。"],
    "The game has no open song of that difficulty to copy the play settings from. Nothing was changed.": [
        "플레이 설정을 가져올 같은 난이도의 열린 곡이 게임에 없습니다. 아무것도 바꾸지 않았습니다.",
        "プレイ設定をコピーできる同じ難易度の解放済み楽曲がゲームにありません。何も変更していません。"],
    "The Advanced chart of this SIFAC song is missing or changed. Install the SIFAC songs once more first.": [
        "이 SIFAC 곡의 상급 채보가 없거나 바뀌었습니다. 먼저 SIFAC 곡을 한 번 더 설치하세요.",
        "このSIFACの楽曲の上級の譜面がないか、変わっています。先にSIFACの楽曲をもう一度インストールしてください。"],
    "The other region has other converted charts for this SIFAC song. Install them for both regions.": [
        "다른 지역에는 이 SIFAC 곡의 다른 변환 채보가 있습니다. 두 지역에 함께 설치하세요.",
        "もう一方の地域には、このSIFACの楽曲の別の変換譜面があります。両方の地域にまとめてインストールしてください。"],
    "An earlier change of the SIFAC songs or charts was cut off. Run it once more without --dry-run.": [
        "이전의 SIFAC 곡·채보 변경이 도중에 끊겼습니다. --dry-run 없이 한 번 더 실행하세요.",
        "前回のSIFACの楽曲・譜面の変更が途中で止まりました。--dry-run なしでもう一度実行してください。"],
    "The original Advanced chart was not found. Install the SIFAC songs once more to get it back.": [
        "원래의 상급 채보를 찾지 못했습니다. SIFAC 곡을 한 번 더 설치하면 돌아옵니다.",
        "元の上級の譜面が見つかりません。SIFACの楽曲をもう一度インストールすると戻ります。"],
    "The folder of the kept SIFAC charts is not safe to use.": [
        "보관한 SIFAC 채보 폴더를 안전하게 쓸 수 없습니다.", "保管したSIFAC譜面のフォルダーを安全に使えません。"],
}
for _source, _values in _SIFAC_CHART_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang].setdefault(_source, _text)


# --- Interface review, 2026-12-23 ------------------------------------------------------------------------------
# Texts added so that a first-time user can follow the panel without a manual. Like the blocks above:
# an English source string -> [Korean, Japanese].

# The page itself: tool list, navigation, console and progress, panel settings, questions before a risky tool.
_UI_SHELL_STRINGS = {
    # Heading: the same name the three apps give this screen.
    "Elichika · Server content": ["Elichika · 서버 콘텐츠", "Elichika · サーバーコンテンツ"],
    "Pick what you want to do from the list. On a narrow screen, swipe the list sideways to see more.": [
        "목록에서 할 일을 고르세요. 화면이 좁으면 목록을 옆으로 밀어 더 볼 수 있습니다.",
        "一覧からやりたいことを選んでください。画面が狭いときは一覧を横にスワイプすると続きが表示されます。"],
    "Close": ["닫기", "閉じる"],
    "Language": ["언어", "言語"],
    # A failed job: one plain line and the message; the traceback is folded away.
    "This did not finish. The reason is on the next line.": [
        "작업을 끝내지 못했습니다. 이유는 다음 줄에 있습니다.",
        "作業を完了できませんでした。理由は次の行にあります。"],
    "Technical details (send these when you ask for help):": [
        "기술 정보 (도움을 요청할 때 함께 보내 주세요):",
        "技術情報（サポートを依頼するときに一緒に送ってください）:"],
    "Technical details": ["기술 정보 보기", "技術情報を表示"],
    # A list that could not be loaded.
    "Could not load the list: ": ["목록을 불러오지 못했습니다: ", "一覧を読み込めませんでした: "],
    "The bundled official costume CDN index is missing. Update the app before restoring costumes.": [
        "원본 의상 목록이 앱에 들어 있지 않습니다. 앱을 최신 버전으로 바꾼 뒤 다시 시도해 주세요.",
        "公式衣装の一覧がアプリに含まれていません。アプリを更新してからやり直してください。"],
    "Adding files… ({done}/{total}) {name}": ["파일을 추가하는 중… ({done}/{total}) {name}",
                                              "ファイルを追加中…（{done}/{total}）{name}"],
    "Nothing matches.": ["맞는 항목이 없습니다.", "一致する項目がありません。"],
    # Review before a costume is removed: plain names for where it is worn.
    "Game data entries to remove: ": ["삭제되는 게임 정보: ", "削除されるゲーム情報: "],
    "MV decks": ["MV 덱", "MVデッキ"],
    "Last played decks": ["마지막 플레이 덱", "前回プレイしたデッキ"],
}

#
# (the blocks are kept apart on purpose)
#

# Backup, restore, removal and settings tools.
_UI_SAFETY_STRINGS = {
    # Backup Database (adminui.tools.backup)
    "No database files were found, so nothing was backed up. Start the server once, then try again.": [
        "백업할 데이터베이스 파일을 찾지 못했습니다. 아무것도 백업되지 않았습니다. 서버를 한 번 시작한 뒤 다시 해 보세요.",
        "データベースファイルが見つからないため、何もバックアップされませんでした。サーバーを一度開始してからやり直してください。"],
    "The backup could not be made. The lines above say why.": [
        "백업하지 못했습니다. 위의 기록에서 이유를 확인해 주세요.",
        "バックアップできませんでした。上のログで理由を確認してください。"],
    "Saved in: {folder}.": ["저장한 곳: {folder}.", "保存先: {folder}。"],
    "Backup saved. If the server is stopped, start it again": [
        "백업을 마쳤습니다. 서버가 멈춰 있으면 다시 시작해 주세요.",
        "バックアップが完了しました。サーバーが止まっている場合は、もう一度開始してください。"],
    "Backup saved, but {count} file(s) were not found and are not in it. If the server is stopped, start it again": [
        "백업을 마쳤지만, 찾지 못한 파일 {count}개는 백업에 들어가지 않았습니다. 서버가 멈춰 있으면 다시 시작해 주세요.",
        "バックアップは完了しましたが、見つからないファイル {count}件は含まれていません。サーバーが止まっている場合は、もう一度開始してください。"],
    ("Copy the game data, the server data and all accounts (the database files) into a folder named after the date "
     "and time. Some things that are kept elsewhere, such as game notices, are not in the backup."): [
        "게임 데이터, 서버 데이터, 모든 계정(데이터베이스 파일)을 날짜와 시간 이름의 폴더에 복사합니다. "
        "게임 공지처럼 다른 곳에 저장되는 일부 정보는 백업에 들어가지 않습니다.",
        "ゲームデータ、サーバーデータ、すべてのアカウント（データベースファイル）を日時の名前のフォルダーにコピーします。"
        "ゲームのお知らせなど、別の場所に保存される一部の情報はバックアップに含まれません。"],
    # Restore Database (adminui.tools.restore)
    ("Bring the game data, the server data and all accounts back to the time of a backup. The state from just before "
     "is backed up first, so you can go back. Things that are not in a backup, such as game notices, stay as they are."): [
        "게임 데이터, 서버 데이터, 모든 계정을 백업한 때의 상태로 되돌립니다. 되돌리기 직전의 상태를 먼저 자동으로 "
        "백업하므로 다시 돌아올 수 있습니다. 게임 공지처럼 백업에 들어가지 않는 정보는 바뀌지 않습니다.",
        "ゲームデータ、サーバーデータ、すべてのアカウントをバックアップ時点の状態に戻します。直前の状態は先に自動で"
        "バックアップされるので、元に戻せます。ゲームのお知らせなど、バックアップに含まれない情報は変わりません。"],
    "Restore this backup?": ["이 백업으로 복원할까요?", "このバックアップを復元しますか？"],
    ("Every account on this server and the game data go back to the time of the chosen backup. Progress made after "
     "that time is replaced. The current state is saved first, as a backup marked “saved automatically just before "
     "a restore”, so you can return to it by restoring that backup."): [
        "이 서버의 모든 계정과 게임 데이터가 고른 백업 때의 상태로 돌아갑니다. 그 뒤에 진행한 내용은 백업 때의 "
        "내용으로 바뀝니다. 지금 상태는 먼저 ‘복원 직전 자동 저장’이라고 표시되는 백업으로 저장되므로, 그 백업을 "
        "복원하면 되돌릴 수 있습니다.",
        "このサーバーのすべてのアカウントとゲームデータが、選んだバックアップの時点に戻ります。それ以降の進行は"
        "バックアップ時点の内容に置き換えられます。現在の状態は先に「復元の直前に自動保存」と表示されるバックアップ"
        "として保存されるので、それを復元すれば元に戻せます。"],
    "Restore this backup": ["이 백업으로 복원", "このバックアップを復元"],
    "{when} · {count} files · {size} MB": ["{when} · 파일 {count}개 · {size} MB", "{when} · ファイル {count}件 · {size} MB"],
    "{when} · saved automatically just before a restore · {count} files · {size} MB": [
        "{when} · 복원 직전 자동 저장 · 파일 {count}개 · {size} MB",
        "{when} · 復元の直前に自動保存 · ファイル {count}件 · {size} MB"],
    ("Restore finished. The state from just before it was saved as {folder}. If the server is stopped, start it "
     "again, then connect the game again from its title screen"): [
        "복원을 마쳤습니다. 복원 직전의 상태는 {folder} 백업으로 저장했습니다. 서버가 멈춰 있으면 다시 시작한 뒤, "
        "게임 타이틀 화면에서 다시 접속해 주세요.",
        "復元が完了しました。復元直前の状態は {folder} というバックアップに保存しました。サーバーが止まっている場合は"
        "もう一度開始し、ゲームのタイトル画面から接続し直してください。"],
    ("The restore did not finish: {count} file(s) could not be put back ({files}). The game data may now be mixed. "
     "To return to the state from just before this restore, restore the backup {folder}."): [
        "복원을 끝내지 못했습니다. 파일 {count}개를 되돌리지 못했습니다({files}). 게임 데이터가 섞인 상태일 수 "
        "있습니다. 복원 직전의 상태로 돌아가려면 {folder} 백업을 복원해 주세요.",
        "復元を完了できませんでした。ファイル {count}件を戻せませんでした（{files}）。ゲームデータが混ざった状態に"
        "なっている可能性があります。復元直前の状態に戻すには、{folder} というバックアップを復元してください。"],
    ("Restore finished. If the server is stopped, start it again, then connect the game again from its title "
     "screen"): [
        "복원을 마쳤습니다. 서버가 멈춰 있으면 다시 시작한 뒤, 게임 타이틀 화면에서 다시 접속해 주세요.",
        "復元が完了しました。サーバーが止まっている場合はもう一度開始し、ゲームのタイトル画面から接続し直してください。"],
    ("The restore did not finish: {count} file(s) could not be put back ({files}). The game data may now be mixed. "
     "Choose another backup and restore again."): [
        "복원을 끝내지 못했습니다. 파일 {count}개를 되돌리지 못했습니다({files}). 게임 데이터가 섞인 상태일 수 "
        "있습니다. 다른 백업을 골라 다시 복원해 주세요.",
        "復元を完了できませんでした。ファイル {count}件を戻せませんでした（{files}）。ゲームデータが混ざった状態に"
        "なっている可能性があります。別のバックアップを選んで、もう一度復元してください。"],
    "Some SIFAC songs or stages of this backup have no files on this device any more. "
    "Get them back with \"Update or repair SIFAC songs and stages\".": [
        "이 백업에 있는 SIFAC 곡·무대 중 일부는 이제 이 기기에 파일이 없습니다. \"SIFAC 곡·무대 업데이트·복구\"로 다시 받으세요.",
        "このバックアップにあるSIFACの楽曲・ステージの一部は、この端末にファイルがありません。"
        "「SIFACの楽曲・ステージを更新・修復」で取得し直してください。"],
    "This backup folder holds no backup files, so no game data was changed. Choose another backup.": [
        "이 백업 폴더에는 복원할 파일이 없어서 게임 데이터는 바뀌지 않았습니다. 다른 백업을 골라 주세요.",
        "このバックアップフォルダーには復元できるファイルがないため、ゲームデータは変更されていません。別のバックアップを選んでください。"],
    # Swap JP Client Dictionary
    ("Replace the text of the Japanese (JP) game with another language. The Japanese text is overwritten, and this "
     "tool cannot bring it back. To be able to go back, run “Backup Database” first and later choose that backup "
     "in “Restore Database” (this also takes all accounts back to that time)."): [
        "일본판(JP) 게임의 글자를 다른 언어로 바꿉니다. 원래 일본어 글자는 덮어쓰며, 이 도구로는 일본어로 되돌릴 수 "
        "없습니다. 되돌리려면 먼저 ‘데이터베이스 백업’을 해 두고, 나중에 ‘데이터베이스 복원’에서 그 백업을 고르세요"
        "(모든 계정도 그때 상태로 돌아갑니다).",
        "日本版(JP)ゲームの文字を別の言語に置き換えます。元の日本語は上書きされ、このツールでは日本語に戻せません。"
        "元に戻せるよう、先に「データベースのバックアップ」を実行し、戻すときは「データベースの復元」でその"
        "バックアップを選んでください（すべてのアカウントもその時点に戻ります）。"],
    "Overwrite the Japanese text?": ["일본어 글자를 덮어쓸까요?", "日本語の文字を上書きしますか？"],
    ("The Japanese text of the JP game is overwritten with the chosen language. If you have not made a backup with "
     "“Backup Database”, this cannot be undone."): [
        "일본판(JP) 게임의 일본어 글자를 고른 언어로 덮어씁니다. ‘데이터베이스 백업’으로 백업해 두지 않았다면 "
        "되돌릴 수 없습니다.",
        "日本版(JP)ゲームの日本語の文字を、選んだ言語で上書きします。「データベースのバックアップ」でバックアップして"
        "いない場合は元に戻せません。"],
    "Replace the text": ["글자 바꾸기", "文字を置き換える"],
    "Text replaced. If the server is stopped, start it again": [
        "글자를 바꿨습니다. 서버가 멈춰 있으면 다시 시작해 주세요.",
        "文字を置き換えました。サーバーが止まっている場合は、もう一度開始してください。"],
    # Clear Pack Cache
    ("Delete the game files this server has downloaded, to free storage. Installed mods are kept. The game downloads "
     "a file again when it needs it."): [
        "이 서버가 받아 둔 게임 파일을 지워 저장 공간을 비웁니다. 설치한 모드는 그대로 둡니다. 지운 파일은 게임에서 "
        "필요할 때 다시 받습니다.",
        "このサーバーがダウンロードしたゲームファイルを削除して、空き容量を増やします。インストールしたMODはそのまま"
        "残ります。削除したファイルは、ゲームで必要になったときにもう一度ダウンロードされます。"],
    "Delete the downloaded game files?": ["받아 둔 게임 파일을 지울까요?", "ダウンロードしたゲームファイルを削除しますか？"],
    ("The game files this server has downloaded are deleted. The game downloads them again when it needs them. If you "
     "chose to also delete the files of removed mods, those files are deleted for good and cannot be downloaded again."): [
        "이 서버가 받아 둔 게임 파일을 지웁니다. 지운 파일은 게임에서 필요할 때 다시 받습니다. 삭제한 모드의 파일도 "
        "지우도록 선택했다면, 그 파일은 완전히 지워지며 다시 받을 수 없습니다.",
        "このサーバーがダウンロードしたゲームファイルを削除します。削除したファイルは、ゲームで必要になったときに"
        "もう一度ダウンロードされます。削除したMODのファイルも消すように選んだ場合、それらのファイルは完全に削除され、"
        "もう一度ダウンロードすることはできません。"],
    "Delete the files": ["파일 지우기", "ファイルを削除"],
    # Game Graphics Quality
    ("Edit the game’s live and MV graphics profiles. Changes are saved on this server and apply after you connect "
     "the game again from its title screen."): [
        "게임의 라이브·MV 화질 프로필을 편집합니다. 바꾼 내용은 이 서버에 저장되며, 게임 타이틀 화면에서 다시 "
        "접속하면 적용됩니다.",
        "ゲームのライブ・MV画質プロフィールを編集します。変更はこのサーバーに保存され、ゲームのタイトル画面から"
        "接続し直すと反映されます。"],
    # Costume Clone
    "With the Rina board": ["리나 보드를 쓴 모습", "璃奈ちゃんボードあり"],
    "Bare face": ["맨얼굴", "素顔"],
}

#
# (the blocks are kept apart on purpose)
#

# Tools that install costumes, songs, cards, MVs and other files.
_UI_INSTALL_STRINGS = {
    # What a failed or cancelled installation says about the server (adminui/tools/installers.py).
    "The server is stopped now. Start it again with “Start server”.":
        ["지금 서버가 꺼져 있습니다. ‘서버 시작’으로 다시 켜 주세요.",
         "サーバーは停止しています。「サーバー開始」でもう一度起動してください。"],
    "The server was not stopped.": ["서버는 중지하지 않았습니다.", "サーバーは停止していません。"],
    "Choose a file first. Use “Add files” to bring one in from this device.":
        ["먼저 파일을 고르세요. ‘파일 추가’로 이 기기의 파일을 넣을 수 있습니다.",
         "先にファイルを選んでください。「ファイル追加」でこの端末のファイルを追加できます。"],
    "{name} was not found. Press ↻ to reload the list, or add the file again with “Add files”.":
        ["{name} 파일을 찾지 못했습니다. ↻를 눌러 목록을 다시 불러오거나 ‘파일 추가’로 파일을 다시 넣어 주세요.",
         "{name} が見つかりません。↻で一覧を読み込み直すか、「ファイル追加」でもう一度追加してください。"],
    "{key}: installed {done}/{total} file(s). These chosen files were not found: {names}. Add them again with “Add files”.":
        ["{key}: 파일 {total}개 중 {done}개를 설치했습니다. 고른 파일 중 찾지 못한 것: {names}. ‘파일 추가’로 다시 넣어 주세요.",
         "{key}: {total}個中{done}個のファイルをインストールしました。選んだファイルのうち見つからなかったもの: {names}。「ファイル追加」でもう一度追加してください。"],
    "Could not install {name}: the installer failed (exit {code}). Check that this file was made for this installer, then try again.":
        ["{name} 파일을 설치하지 못했습니다(설치 도구 오류 {code}). 이 설치 도구에 맞는 파일인지 확인한 뒤 다시 해 주세요.",
         "{name} をインストールできませんでした（インストーラーのエラー {code}）。このインストーラー用のファイルか確認して、もう一度お試しください。"],
    "{key}: cancelled after {done}/{total} file(s).":
        ["{key}: 파일 {total}개 중 {done}개를 설치한 뒤 취소했습니다.",
         "{key}: {total}個中{done}個のファイルをインストールしたところでキャンセルしました。"],
    "The server did not stop. Installation has not started.":
        ["서버가 멈추지 않아 설치를 시작하지 않았습니다.", "サーバーが停止しなかったため、インストールを開始していません。"],
    "The tool finished but the server could not restart. Retry starting it manually.":
        ["작업은 끝났지만 서버를 다시 시작하지 못했습니다. ‘서버 시작’으로 직접 켜 주세요.",
         "作業は完了しましたが、サーバーを再起動できませんでした。「サーバー開始」で起動してください。"],
    # A wrong file.
    "Choose a readable Live Addon ZIP.":
        ["곡 애드온 ZIP을 열 수 없습니다. 파일이 손상됐거나 ZIP이 아닙니다. 곡 애드온 ZIP을 다시 골라 주세요.",
         "楽曲アドオンZIPを開けません。壊れているか、ZIPではありません。楽曲アドオンのZIPを選び直してください。"],
    "The MV ZIP directory is invalid.":
        ["MV 파일을 열 수 없습니다. 손상됐거나 MV 팩(.sifasmv)이 아닙니다. MV 팩을 다시 골라 주세요.",
         "MVファイルを開けません。壊れているか、MVパック（.sifasmv）ではありません。MVパックを選び直してください。"],
    "The MV ZIP is damaged or uses an unsupported compression method.":
        ["MV 파일을 열 수 없습니다. 손상됐거나 MV 팩(.sifasmv)이 아닙니다. MV 팩을 다시 골라 주세요.",
         "MVファイルを開けません。壊れているか、MVパック（.sifasmv）ではありません。MVパックを選び直してください。"],
    "The MV archive is missing manifest.json.":
        ["이 파일은 MV 팩이 아닙니다. MV 팩(.sifasmv)을 골라 주세요.",
         "このファイルはMVパックではありません。MVパック（.sifasmv）を選んでください。"],
    "The MV archive contains invalid JSON.":
        ["MV 팩 안의 정보가 깨져 있습니다. MV 팩을 다시 받아 주세요.",
         "MVパックの中の情報が壊れています。MVパックをもう一度入手してください。"],
    # What the installers say about themselves and their file list (adminui/tools/registry.py).
    "Files you can install appear here. Use “Add files” to choose one from this device; files put in the sukusta/{folder} folder are listed too.":
        ["설치할 수 있는 파일이 여기에 나옵니다. ‘파일 추가’로 이 기기의 파일을 고르세요. sukusta/{folder} 폴더에 넣어 둔 파일도 여기에 나옵니다.",
         "インストールできるファイルがここに表示されます。「ファイル追加」でこの端末のファイルを選べます。sukusta/{folder} フォルダーに入れたファイルもここに表示されます。"],
    "Files you can install appear here. Use “Add files” to choose one from this device; files put in the sukusta/{folder} folder are listed too. Pick several to install them one after another (on a computer: hold Ctrl/Cmd and click).":
        ["설치할 수 있는 파일이 여기에 나옵니다. ‘파일 추가’로 이 기기의 파일을 고르세요. sukusta/{folder} 폴더에 넣어 둔 파일도 여기에 나옵니다. 여러 개를 고르면 차례로 설치합니다. (컴퓨터에서는 Ctrl/Cmd를 누른 채 클릭)",
         "インストールできるファイルがここに表示されます。「ファイル追加」でこの端末のファイルを選べます。sukusta/{folder} フォルダーに入れたファイルもここに表示されます。複数選ぶと順番にインストールします。（パソコンではCtrl/Cmdを押しながらクリック）"],
    "You can pick several costumes to extract at once (on a computer: hold Ctrl/Cmd and click).":
        ["여러 의상을 골라 한 번에 추출할 수 있습니다. (컴퓨터에서는 Ctrl/Cmd를 누른 채 클릭)",
         "複数の衣装を選んで一度に抽出できます。（パソコンではCtrl/Cmdを押しながらクリック）"],
    "Adds costumes from a costume add-on ZIP. Press “Add files” and choose the ZIP you downloaded.":
        ["의상 애드온 ZIP으로 의상을 추가합니다. ‘파일 추가’를 눌러 받은 ZIP 파일을 고르세요.",
         "衣装アドオンZIPで衣装を追加します。「ファイル追加」を押して、ダウンロードしたZIPを選んでください。"],
    "Adds a song from a song add-on ZIP. Press “Add files” and choose the ZIP you downloaded.":
        ["곡 애드온 ZIP으로 곡을 추가합니다. ‘파일 추가’를 눌러 받은 ZIP 파일을 고르세요.",
         "楽曲アドオンZIPで曲を追加します。「ファイル追加」を押して、ダウンロードしたZIPを選んでください。"],
    "Adds a card from a card add-on ZIP. The card is added to the Japanese game only, on Android and iOS. Press “Add files” and choose the ZIP you downloaded.":
        ["카드 애드온 ZIP으로 카드를 추가합니다. 카드는 일본판 게임(Android, iOS)에만 추가됩니다. ‘파일 추가’를 눌러 받은 ZIP 파일을 고르세요.",
         "カードアドオンZIPでカードを追加します。カードは日本版のゲーム（Android・iOS）にのみ追加されます。「ファイル追加」を押して、ダウンロードしたZIPを選んでください。"],
    "Adds a tower / DLP from an add-on ZIP. Press “Add files” and choose the ZIP you downloaded.":
        ["타워 / DLP 애드온 ZIP을 설치합니다. ‘파일 추가’를 눌러 받은 ZIP 파일을 고르세요.",
         "タワー / DLP アドオンZIPをインストールします。「ファイル追加」を押して、ダウンロードしたZIPを選んでください。"],
    "Applies a .sql file to the game and account databases (advanced). Press “Add files” and choose the .sql file.":
        ["게임 데이터와 계정 데이터베이스에 .sql 파일을 적용합니다(고급). ‘파일 추가’를 눌러 .sql 파일을 고르세요.",
         "ゲームデータとアカウントのデータベースに .sql ファイルを適用します（上級者向け）。「ファイル追加」を押して .sql ファイルを選んでください。"],
    ("Install an MV timeline pack from MV Studio, or an old live camera timeline zip, into a 3D MV "
     "slot. It works in the Android and the iOS game. A backup is kept, and Restore MV timeline "
     "undoes it. Press “Add files” and choose the file."):
        ["MV Studio에서 만든 MV 타임라인 팩이나 예전 라이브 카메라 타임라인 zip을 3D MV 슬롯에 설치합니다. Android와 iOS 게임에서 모두 쓸 수 있습니다. 백업을 남기며, ‘MV 타임라인 복원’으로 되돌릴 수 있습니다. ‘파일 추가’를 눌러 파일을 고르세요.",
         "MV Studioで作成したMVタイムラインパックや旧ライブカメラタイムラインzipを3D MVスロットにインストールします。AndroidとiOSのどちらのゲームでも使えます。バックアップを残し、「MVタイムラインの復元」で元に戻せます。「ファイル追加」を押してファイルを選んでください。"],
    "Both Global and Japan": ["글로벌과 일본 모두", "グローバルと日本の両方"],
    # Results of the extract tool and of the dictionary swap.
    "No costumes matched. Pick a character or type a search first.":
        ["맞는 의상이 없습니다. 먼저 캐릭터를 고르거나 검색어를 입력하세요.",
         "該当する衣装がありません。先にキャラクターを選ぶか検索語を入力してください。"],
    "Pick a costume to extract first, or turn on “Extract all matches”.":
        ["먼저 추출할 의상을 고르거나 ‘일치 항목 모두 추출’을 켜세요.",
         "先に抽出する衣装を選ぶか、「一致するものをすべて抽出」をオンにしてください。"],
    "Extracted to {folder}. Open it in the asset editing tools.":
        ["{folder}에 추출했습니다. ‘에셋 편집 도구’에서 열어 보세요.",
         "{folder} に抽出しました。「アセット編集ツール」で開いてください。"],
    "Extracted {done}/{total} costumes to {folder}. Open them in the asset editing tools.":
        ["의상 {done}/{total}개를 {folder}에 추출했습니다. ‘에셋 편집 도구’에서 열어 보세요.",
         "衣装 {done}/{total} 個を {folder} に抽出しました。「アセット編集ツール」で開いてください。"],
    "Extracted {done}/{total} costumes.":
        ["의상 {done}/{total}개를 추출했습니다.", "衣装 {done}/{total} 個を抽出しました。"],
    "Nothing was extracted: the game files of this costume are missing and could not be downloaded. See the log above.":
        ["추출하지 못했습니다. 이 의상의 게임 파일이 없고 내려받지도 못했습니다. 위 기록을 확인하세요.",
         "抽出できませんでした。この衣装のゲームファイルがなく、ダウンロードもできませんでした。上のログを確認してください。"],
    "Nothing was extracted: the game files of this costume are not on this device. Turn on the option that downloads missing files and try again.":
        ["추출하지 못했습니다. 이 의상의 게임 파일이 이 기기에 없습니다. 빠진 파일을 내려받는 옵션을 켜고 다시 해 주세요.",
         "抽出できませんでした。この衣装のゲームファイルがこの端末にありません。不足ファイルをダウンロードするオプションをオンにして、もう一度お試しください。"],
    "Dictionary swap complete — restart the server. (Swap back to ja to revert.)":
        ["사전 교체를 마쳤습니다. 서버를 다시 시작해 주세요. (되돌리려면 ja로 다시 교체하세요.)",
         "辞書の入れ替えが完了しました。サーバーを再起動してください。（元に戻すには ja に入れ替え直してください。）"],
    # Rarer refusals of the installers, of the server control and of Add files.
    "The selected costume package changed before installation.":
        ["고른 의상 파일이 설치 전에 바뀌었습니다. 파일을 다시 고른 뒤 설치해 주세요.",
         "選んだ衣装ファイルがインストール前に変更されました。ファイルを選び直してからインストールしてください。"],
    "The costume package changed during installation. Check the backup before restarting.":
        ["설치하는 동안 의상 파일이 바뀌었습니다. 서버를 다시 시작하기 전에 백업을 확인해 주세요.",
         "インストール中に衣装ファイルが変更されました。サーバーを再起動する前にバックアップを確認してください。"],
    "The costume installation was cancelled before it finished. If the server had been stopped already, it is still stopped: start it again with “Start server”.":
        ["의상 설치를 끝내기 전에 취소했습니다. 서버를 이미 중지한 뒤였다면 꺼진 상태 그대로이니 ‘서버 시작’으로 다시 켜 주세요.",
         "衣装のインストールが終わる前にキャンセルしました。サーバーをすでに停止していた場合は停止したままなので、「サーバー開始」で起動してください。"],
    "Choose up to 128 add-on filenames from the installer list.":
        ["목록에서 파일을 128개까지 골라 주세요.",
         "一覧からファイルを128個まで選んでください。"],
    "Costume installation was cancelled before writing.":
        ["의상 설치를 시작하기 전에 취소했습니다. 바뀐 것은 없습니다.",
         "衣装のインストールを始める前にキャンセルしました。何も変更されていません。"],
    "Choose a costume ZIP from the installer list.":
        ["목록에서 의상 ZIP을 골라 주세요.",
         "一覧から衣装のZIPを選んでください。"],
    "Choose one to 128 different costume ZIPs to install.":
        ["설치할 의상 ZIP을 1개에서 128개까지 골라 주세요.",
         "インストールする衣装ZIPを1〜128個選んでください。"],
    "Thumbnail preparation was cancelled before installation.":
        ["썸네일을 준비하는 중에 취소했습니다. 설치된 것은 없습니다.",
         "サムネイルの準備中にキャンセルしました。何もインストールされていません。"],
    "Server preparation could not complete. Retry the tool after setup finishes.":
        ["서버 준비가 아직 끝나지 않았습니다. 준비가 끝난 뒤 다시 실행해 주세요.",
         "サーバーの準備がまだ終わっていません。準備が終わってからもう一度実行してください。"],
    "Automatic restart is available in the Android app only. Turn it off here and restart the server manually.":
        ["자동 다시 시작은 Android 앱에서만 됩니다. 이 옵션을 끄고, 설치 뒤에 서버를 직접 다시 시작해 주세요.",
         "自動再起動はAndroidアプリでのみ使えます。このオプションをオフにして、インストール後にサーバーを手動で再起動してください。"],
    "The server controller needs an app update before database tools can run safely.":
        ["이 작업을 안전하게 하려면 앱을 최신 버전으로 업데이트해야 합니다.",
         "この操作を安全に行うには、アプリを最新版に更新する必要があります。"],
    "Could not reserve an upload batch; choose the files again.":
        ["파일을 올릴 준비를 하지 못했습니다. 파일을 다시 골라 주세요.",
         "アップロードの準備ができませんでした。ファイルを選び直してください。"],
    "The add-on upload timed out or disconnected; choose the file again.":
        ["파일을 올리는 중에 연결이 끊겼습니다. 파일을 다시 골라 주세요.",
         "アップロード中に接続が切れました。ファイルを選び直してください。"],
    "The add-on upload exceeded five minutes; choose the file again.":
        ["파일을 올리는 데 5분이 넘게 걸려 중단했습니다. 파일을 다시 골라 주세요.",
         "アップロードに5分以上かかったため中断しました。ファイルを選び直してください。"],
    "There is not enough free space in the add-on drop folder.":
        ["저장 공간이 부족해 파일을 추가하지 못했습니다. 공간을 비운 뒤 다시 해 주세요.",
         "空き容量が足りないため、ファイルを追加できませんでした。空きを作ってからもう一度お試しください。"],
    "The chosen file could not be saved in the add-on drop folder.":
        ["고른 파일을 저장하지 못했습니다. 다시 해 주세요.",
         "選んだファイルを保存できませんでした。もう一度お試しください。"],
    "Could not reserve a unique add-on filename; choose the file again.":
        ["파일 이름을 정하지 못했습니다. 파일을 다시 골라 주세요.",
         "ファイル名を決められませんでした。ファイルを選び直してください。"],
    "Each chosen file must be nonempty and no larger than 512 MiB.":
        ["빈 파일이거나 512MB보다 큰 파일은 추가할 수 없습니다. 다른 파일을 골라 주세요.",
         "空のファイルや512MBを超えるファイルは追加できません。別のファイルを選んでください。"],
    "Choose between one and 128 files per Add files batch.":
        ["한 번에 1개에서 128개까지 추가할 수 있습니다.",
         "一度に追加できるのは1〜128個です。"],
    "The selected files exceed the 8 GiB total limit per Add files batch.":
        ["고른 파일이 모두 합쳐 8GB를 넘습니다. 나누어서 추가해 주세요.",
         "選んだファイルの合計が8GBを超えています。分けて追加してください。"],
    "Choose a file with a valid filename.":
        ["파일 이름을 읽을 수 없습니다. 이름을 바꾼 뒤 다시 골라 주세요.",
         "ファイル名を読み取れません。名前を変えてから選び直してください。"],
    "The add-on drop folder is unavailable.":
        ["파일을 넣어 둘 폴더를 쓸 수 없습니다. 앱을 다시 시작한 뒤 해 보세요.",
         "ファイルを置くフォルダーが使えません。アプリを再起動してからお試しください。"],
}

#
# (the blocks are kept apart on purpose)
#

# SIFAC songs, stages and charts.
_UI_SIFAC_STRINGS = {
    "Choose the version of the game you play. The Global and the Japanese version are installed separately.": [
        "플레이하는 게임 버전을 고르세요. 글로벌판과 일본판은 따로 설치됩니다.",
        "遊んでいるゲームの版を選んでください。グローバル版と日本版は別々にインストールされます。"],
    ("Install the 3D MVs and stages of SIFAC for the iPhone, iPad, Mac and Android clients of this server. Original "
     "game songs are not changed. A song brings its own stage with it. Afterwards you can change a song's stage in "
     "\"SIFAC stages\" and add arcade charts in \"Install converted SIFAC charts\"."): [
        "SIFAC의 3D MV와 무대를 이 서버에 접속하는 iPhone, iPad, Mac, Android용으로 설치합니다. 원래 게임 곡은 바뀌지 않습니다. "
        "곡을 고르면 그 곡의 무대도 함께 설치됩니다. 설치한 뒤에는 \"SIFAC 무대 선택\"에서 무대를 바꾸고, "
        "\"SIFAC 변환 채보 설치\"에서 아케이드 채보를 넣을 수 있습니다.",
        "SIFACの3D MVとステージを、このサーバーに接続するiPhone、iPad、Mac、Android用にインストールします。元のゲームの楽曲は変わりません。"
        "楽曲を選ぶと、そのステージも一緒にインストールされます。インストール後は「SIFACのステージ」でステージを変え、"
        "「変換したSIFAC譜面をインストール」でアーケード譜面を入れられます。"],
    ("Remove installed SIFAC songs and stages with everything their installation added, and the converted charts of the "
     "removed songs. A song whose chosen stage is removed plays on its own stage again."): [
        "설치한 SIFAC 곡·무대와 그 설치로 추가된 것을 모두 삭제합니다. 삭제하는 곡의 변환 채보도 함께 삭제됩니다. "
        "골라 둔 무대를 삭제하면 그 곡은 원래 무대로 돌아갑니다.",
        "インストールしたSIFACの楽曲・ステージと、そのとき追加されたものをすべて削除します。削除する楽曲の変換譜面も一緒に削除されます。"
        "選んでいたステージを削除すると、その楽曲は元のステージに戻ります。"],
    "Remove the selected SIFAC songs and stages?": ["고른 SIFAC 곡·무대를 삭제할까요?", "選んだSIFACの楽曲・ステージを削除しますか？"],
    ("They are removed from this game region, together with the converted charts of these songs. To use them again you "
     "have to install (download) them again."): [
        "이 게임 지역에서 삭제되고, 그 곡의 변환 채보도 함께 삭제됩니다. 다시 쓰려면 새로 설치(다운로드)해야 합니다.",
        "このゲーム地域から削除され、その楽曲の変換譜面も一緒に削除されます。もう一度使うには、インストール（ダウンロード）し直す必要があります。"],
    "Remove the converted charts of the selected songs?": ["고른 곡의 변환 채보를 삭제할까요?", "選んだ楽曲の変換譜面を削除しますか？"],
    "The songs stay. To use the charts again, install the chart package again.": [
        "곡은 그대로 남습니다. 다시 쓰려면 채보 패키지를 다시 설치해야 합니다.",
        "楽曲は残ります。もう一度使うには、譜面パッケージをインストールし直してください。"],
    ("Select your songs and choose sifac-charts.zip from the list or use \"Add files\". "
     "An existing ZIP is ready to use. To download charts automatically, enable charts when downloading SIFAC songs. "
     "Beginner, Intermediate and Advanced apply to every region with the song. There are no appeal chances."): [
        "곡을 고르고 목록에서 sifac-charts.zip을 선택하거나 ‘파일 추가’로 불러오세요. 이미 가진 ZIP을 그대로 쓸 수 있습니다. "
        "채보를 자동으로 받으려면 SIFAC 곡을 내려받을 때 채보 설치를 켜세요. 곡이 있는 모든 지역에 초급·중급·상급을 설치합니다. 어필 찬스는 없습니다.",
        "楽曲を選び、一覧または「ファイル追加」から sifac-charts.zip を選択してください。手元のZIPをそのまま使えます。"
        "自動で取得するには、SIFAC楽曲のダウンロード時に譜面のインストールを有効にしてください。楽曲があるすべての地域に初級・中級・上級をインストールします。アピールチャンスはありません。"],
    "Your chart file (sifac-charts.zip). Add it with \"Add files\", or put it in sukusta/{folder} and press ↻.": [
        "채보 파일(sifac-charts.zip)입니다. \"파일 추가\"로 넣거나 sukusta/{folder} 폴더에 넣은 뒤 ↻를 누르세요.",
        "譜面ファイル（sifac-charts.zip）です。「ファイル追加」で入れるか、sukusta/{folder} に入れてから ↻ を押してください。"],
    "No chart file found here. Add your sifac-charts.zip with \"Add files\".": [
        "채보 파일이 없습니다. \"파일 추가\"로 sifac-charts.zip을 넣으세요.",
        "譜面ファイルがありません。「ファイル追加」で sifac-charts.zip を入れてください。"],
    "The SIFAC song list file (sifac-kit.zip) is missing. Add it with \"Add files\" below, then press \"Try again\".": [
        "SIFAC 곡 목록 파일(sifac-kit.zip)이 없습니다. 아래 \"파일 추가\"로 넣은 뒤 \"다시 시도\"를 누르세요.",
        "SIFACの楽曲リストのファイル（sifac-kit.zip）がありません。下の「ファイル追加」で入れてから「再試行」を押してください。"],
    "The SIFAC song list file (sifac-kit.zip) is missing. Open \"Install SIFAC songs and stages\", add the file there "
    "with \"Add files\", then come back and run this tool again.": [
        "SIFAC 곡 목록 파일(sifac-kit.zip)이 없습니다. \"SIFAC 곡·무대 설치\"를 열어 \"파일 추가\"로 넣은 뒤, 여기로 돌아와 다시 실행하세요.",
        "SIFACの楽曲リストのファイル（sifac-kit.zip）がありません。「SIFACの楽曲・ステージをインストール」を開いて「ファイル追加」で入れてから、"
        "ここに戻ってもう一度実行してください。"],
    "Next, you can change a song's stage in \"SIFAC stages\" and add arcade charts in \"Install converted SIFAC charts\".": [
        "이제 \"SIFAC 무대 선택\"에서 무대를 바꾸고, \"SIFAC 변환 채보 설치\"에서 아케이드 채보를 넣을 수 있습니다.",
        "次は「SIFACのステージ」でステージを変えたり、「変換したSIFAC譜面をインストール」でアーケード譜面を入れたりできます。"],
    "To use them again, install them again in \"Install SIFAC songs and stages\".": [
        "다시 쓰려면 \"SIFAC 곡·무대 설치\"에서 다시 설치하세요.",
        "もう一度使うには「SIFACの楽曲・ステージをインストール」でインストールし直してください。"],
    "To use the charts again, install them again in \"Install converted SIFAC charts\".": [
        "채보를 다시 쓰려면 \"SIFAC 변환 채보 설치\"에서 다시 설치하세요.",
        "譜面をもう一度使うには「変換したSIFAC譜面をインストール」でインストールし直してください。"],
    "{songs} songs · {stages} stages": ["곡 {songs}개 · 무대 {stages}개", "{songs}曲・ステージ{stages}個"],
    "Nothing was removed.": ["삭제한 것이 없습니다.", "削除したものはありません。"],
    # What serverctl writes into the log of a job when it stops and starts the server.
    "sent stop signal to any running elichika server": [
        "실행 중인 서버에 중지 신호를 보냈습니다", "実行中のサーバーに停止の合図を送りました"],
    "stopped the elichika server": ["서버를 중지했습니다", "サーバーを停止しました"],
    "no running elichika server found (nothing to stop)": [
        "실행 중인 서버가 없습니다 (중지할 것 없음)", "実行中のサーバーはありません（停止するものなし）"],
    "restarted the elichika server": ["서버를 다시 시작했습니다", "サーバーを再起動しました"],
    "restart cancelled by a manual server stop": [
        "서버를 직접 중지했기 때문에 다시 시작하지 않았습니다", "サーバーを手動で停止したため、再起動しませんでした"],
    "tool failed or was cancelled; server kept stopped": [
        "작업이 실패했거나 취소되어 서버를 중지한 채로 둡니다", "作業が失敗したか取り消されたため、サーバーは停止したままです"],
    "installation failed; server kept stopped. Check the log or restore a backup before restarting.": [
        "설치에 실패해 서버를 중지한 채로 둡니다. 다시 시작하기 전에 기록을 확인하거나 백업을 복원하세요.",
        "インストールに失敗したため、サーバーは停止したままです。再起動する前にログを確認するか、バックアップを復元してください。"],
    "server restart requested after the tool finishes": [
        "작업이 끝나면 서버를 다시 시작합니다", "作業が終わったらサーバーを再起動します"],
}

#
# (the blocks are kept apart on purpose)
#

# Texts that were shown in English because they had no translation.
_UI_WORDING_STRINGS = {
    # Character pickers ("id — name", built from character_names.CHARACTERS). The id stays in front. Result lines
    # ("Honoka Kousaka · costume name") keep the English name.
    "1 — Honoka Kousaka": ["1 — 코사카 호노카", "1 — 高坂穂乃果"],
    "2 — Eli Ayase": ["2 — 아야세 에리", "2 — 絢瀬絵里"],
    "3 — Kotori Minami": ["3 — 미나미 코토리", "3 — 南ことり"],
    "4 — Umi Sonoda": ["4 — 소노다 우미", "4 — 園田海未"],
    "5 — Rin Hoshizora": ["5 — 호시조라 린", "5 — 星空凛"],
    "6 — Maki Nishikino": ["6 — 니시키노 마키", "6 — 西木野真姫"],
    "7 — Nozomi Tojo": ["7 — 토죠 노조미", "7 — 東條希"],
    "8 — Hanayo Koizumi": ["8 — 코이즈미 하나요", "8 — 小泉花陽"],
    "9 — Nico Yazawa": ["9 — 야자와 니코", "9 — 矢澤にこ"],
    "101 — Chika Takami": ["101 — 타카미 치카", "101 — 高海千歌"],
    "102 — Riko Sakurauchi": ["102 — 사쿠라우치 리코", "102 — 桜内梨子"],
    "103 — Kanan Matsuura": ["103 — 마츠우라 카난", "103 — 松浦果南"],
    "104 — Dia Kurosawa": ["104 — 쿠로사와 다이아", "104 — 黒澤ダイヤ"],
    "105 — You Watanabe": ["105 — 와타나베 요우", "105 — 渡辺曜"],
    "106 — Yoshiko Tsushima": ["106 — 츠시마 요시코", "106 — 津島善子"],
    "107 — Hanamaru Kunikida": ["107 — 쿠니키다 하나마루", "107 — 国木田花丸"],
    "108 — Mari Ohara": ["108 — 오하라 마리", "108 — 小原鞠莉"],
    "109 — Ruby Kurosawa": ["109 — 쿠로사와 루비", "109 — 黒澤ルビィ"],
    "201 — Ayumu Uehara": ["201 — 우에하라 아유무", "201 — 上原歩夢"],
    "202 — Kasumi Nakasu": ["202 — 나카스 카스미", "202 — 中須かすみ"],
    "203 — Shizuku Osaka": ["203 — 오사카 시즈쿠", "203 — 桜坂しずく"],
    "204 — Karin Asaka": ["204 — 아사카 카린", "204 — 朝香果林"],
    "205 — Ai Miyashita": ["205 — 미야시타 아이", "205 — 宮下愛"],
    "206 — Kanata Konoe": ["206 — 코노에 카나타", "206 — 近江彼方"],
    "207 — Setsuna Yuki": ["207 — 유키 세츠나", "207 — 優木せつ菜"],
    "208 — Emma Verde": ["208 — 엠마 베르데", "208 — エマ・ヴェルデ"],
    "209 — Rina Tennoji": ["209 — 텐노지 리나", "209 — 天王寺璃奈"],
    "210 — Shioriko Mifune": ["210 — 미후네 시오리코", "210 — 三船栞子"],
    "211 — Mia Taylor": ["211 — 미아 테일러", "211 — ミア・テイラー"],
    "212 — Lanzhu Zhong": ["212 — 쇼우 란쥬", "212 — 鐘嵐珠"],
    # Rina's two face models in the costume clone tool.
    "1 (with mask)": ["1 (리나 보드 착용)", "1（璃奈ちゃんボードあり）"],
    "2 (no mask)": ["2 (맨얼굴)", "2（素顔）"],
}

for _block in (_UI_SHELL_STRINGS, _UI_SAFETY_STRINGS, _UI_INSTALL_STRINGS, _UI_SIFAC_STRINGS, _UI_WORDING_STRINGS):
    for _source, _values in _block.items():
        for _lang, _text in zip(("ko", "ja"), _values):
            _TABLES[_lang].setdefault(_source, _text)

_ANDROID_BANK_STRINGS = {
    "Repair": ("복구", "修復"),
    "Use repair to restore missing songs.": ("목록에서 사라진 곡은 복구를 눌러 다시 등록하세요.", "一覧から消えた楽曲は「修復」で再登録できます。"),
    "Invalid stage": ("무대 정보를 확인하세요.", "ステージ情報を確認してください。"),
    "Install or update the SIFAC songs first.": ("먼저 SIFAC 곡을 설치하거나 업데이트하세요.", "先にSIFACの楽曲をインストールまたは更新してください。"),
    "Loading…": ("불러오는 중…", "読み込み中…"),
}
for _source, _values in _ANDROID_BANK_STRINGS.items():
    for _lang, _text in zip(("ko", "ja"), _values):
        _TABLES[_lang].setdefault(_source, _text)
