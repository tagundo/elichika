#!/usr/bin/env bash
#
# Elichika 서버 업데이트 — 완전 재설치 + 데이터 보존 (Termux/Android)
#
# 절차:
#   1. userdata.db / serverdata.db / config.json / assets(gl,jp) 백업,
#      설치한 모드의 파일(static 등)은 옆으로 옮겨 둠
#   2. 설치 디렉터리 완전 삭제 후 install.sh 로 재설치
#   3. 백업 복원
#   4. 에셋 재빌드 및 shortcut 실행
#   실패 시: 어디에 백업이 남아 있는지 안내하고 종료.
#
# 주의: 현재 elichika 설치 디렉터리(보통 elichika3, 테스트는 elichika3_test) 안에서 실행할 것.

set -uo pipefail   # -e 는 조건문(&&,||) 오작동 위험이 있어 일부러 미사용

# ---------------------------------------------------------------------------
# 0. 경로/브랜치 확정 — 절대경로로 고정해 cd 이후 경로 혼동을 원천 차단
# ---------------------------------------------------------------------------
INSTALL_DIR="$(pwd)"
INSTALL_NAME="$(basename "$INSTALL_DIR")"   # 보통 "elichika3" 또는 "elichika3_test"
PARENT_DIR="$(dirname "$INSTALL_DIR")"

if [ ! -x ./elichika ] && [ ! -d assets ]; then
    echo "ERROR: elichika 설치 디렉터리(예: elichika3) 안에서 실행하세요." >&2
    exit 1
fi

# 재설치 시 게임 CODE 는 현재 체크아웃된 브랜치(테스트 설치는 Test)에서 받아오지만,
# 헬퍼 스크립트(install.sh)는 항상 main 에서 받아온다(스크립트는 main 에만 유지).
CUR_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)"
INSTALL_URL="https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/install.sh"

# 백업 경로 (전부 절대경로)
BK_USER="$PARENT_DIR/userdata.db.temp"
BK_SERVER="$PARENT_DIR/serverdata.db.temp"
BK_CONFIG="$PARENT_DIR/config.json.temp"
BK_GL="$PARENT_DIR/gl.temp"
BK_JP="$PARENT_DIR/jp.temp"
BK_KEEP="$PARENT_DIR/elichika_files.temp"

# 재설치로 지워지지만 다시 받을 수 없는 것: 설치한 모드의 유일한 파일(static, 예전 타워 이미지는 encrypted_data),
# 추가한 곡의 채보, 넣어 둔 zip, 설치 기록과 백업. 데이터베이스만 남으면 게임 목록에는 있는데 파일이 없는
# 코스튬·곡이 된다. 그 밖에 저장소에 없는 파일은 아래에서 git 이 찾아 함께 보관한다.
KEEP=(static assets/stages assets/package assets/data encrypted_data backup backup_db .costume-management
    .costume-cdn-backups .game-quality addon-receipts unfinished_addon.json imported_packs.json serverstate.db .local-webui-credentials.key)

# 계정 DB 와, 저장 도중에 종료된 서버가 남긴 -journal 은 한 쌍이다. 떨어지거나 다른 시점의 것과 섞이면 DB 가 깨진다.
recover_accounts() {
    local kept
    if [ -e "$1" ] && [ -e userdata.db ]; then
        kept="$1.$(date +%Y%m%d-%H%M%S)"
        [ ! -e "$1-journal" ] || mv "$1-journal" "$kept-journal"
        mv "$1" "$kept" && echo "    이전 업데이트의 백업을 보관했습니다: $kept"
    elif [ -e "$1" ]; then
        # 복사해 두면 두 파일 사이에서 멈춰도 백업은 온전하다
        [ ! -e "$1-journal" ] || cp -f "$1-journal" userdata.db-journal || { rm -f userdata.db-journal; return 1; }
        mv "$1" userdata.db || return 1
        echo "    이전 업데이트의 백업을 되돌렸습니다: userdata.db"
    fi
    rm -f "$1-journal"
}

# $1 의 계정을 $2 로 돌려놓는다. -journal 은 복사하고 마지막에 지우므로 어느 순간에 멈춰도 백업이나 $2 는 온전하다.
restore_accounts() {
    [ -f "$1" ] || return 0
    if [ -f "$1-journal" ]; then
        cp -f "$1-journal" "$2-journal" || return 1
    else
        rm -f "$2-journal"
    fi
    mv -f "$1" "$2" || return 1
    rm -f "$1-journal"
}

print_backup_locations() {
    echo "  $BK_USER"   >&2
    # 저장 도중에 종료된 서버의 계정은 두 파일이 함께 있어야 온전하다
    [ ! -e "$BK_USER-journal" ] || echo "  $BK_USER-journal" >&2
    echo "  $BK_SERVER" >&2
    echo "  $BK_CONFIG" >&2
    echo "  $BK_GL"     >&2
    echo "  $BK_JP"     >&2
    echo "  $BK_KEEP"   >&2
}

# $1 안의 항목을 $2 로 옮긴다. $2 에 이미 있는 파일은 건드리지 않는다. 하나라도 옮기지 못하면 실패를 돌려준다.
merge_into() {
    local entry target failed=0
    mkdir -p "$2" || return 1
    for entry in "$1"/* "$1"/.[!.]* "$1"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        target="$2/$(basename "$entry")"
        if [ ! -e "$target" ] && [ ! -L "$target" ]; then
            mv "$entry" "$target" || failed=1
        elif [ -d "$entry" ] && [ -d "$target" ]; then
            merge_into "$entry" "$target" || failed=1
        fi
    done
    return $failed
}

# 옮겨 둔 파일($1)을 $2 에 돌려놓는다. 다 돌려놓지 못하면 남은 파일을 지우지 않고 어디에 있는지 알린다.
put_back() {
    [ -d "$1" ] || return 0
    if merge_into "$1" "$2"; then
        rm -rf "$1"
    else
        echo "ERROR: 일부 파일을 돌려놓지 못했습니다. 지우지 않고 여기에 보관합니다: $1" >&2
        return 1
    fi
}

# config.json 의 cdn_cache_dir 이 서버 폴더 안에 있으면 그 상대 경로. 설치한 모드의 유일한 파일이 거기에 있다.
pack_folder_inside() {
    local folder
    folder="$(sed -n 's/.*"cdn_cache_dir"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' config.json 2>/dev/null | head -n 1 | sed 's#\\/#/#g')"
    folder="${folder#"$PWD"/}"
    while [ "${folder#./}" != "$folder" ]; do folder="${folder#./}"; done
    folder="${folder%/}"
    case "/$folder/" in
        //*|*/../*|/./|/~*) return 0 ;;   # 비어 있음, 서버 폴더 밖(절대 경로), 서버 폴더 자체, 홈
    esac
    [ -d "$folder" ] && printf '%s\n' "$folder"
    return 0
}

# 이전 업데이트가 실패해 남은 백업($1)은 유일한 사본일 수 있다. 지우지 않고 원래 자리($2)로 돌려놓거나,
# 그 자리에 이미 파일이 있으면 날짜를 붙여 보관한다.
recover_backup() {
    local kept
    [ -e "$1" ] || return 0
    if [ -e "$2" ]; then
        kept="$1.$(date +%Y%m%d-%H%M%S)"
        mv "$1" "$kept" && echo "    이전 업데이트의 백업을 보관했습니다: $kept"
    else
        mkdir -p "$(dirname "$2")"
        mv "$1" "$2" && echo "    이전 업데이트의 백업을 되돌렸습니다: $2"
    fi
}

# ---------------------------------------------------------------------------
# 1. 이전 실패로 남은 백업 되돌리기
# ---------------------------------------------------------------------------
recover_accounts "$BK_USER"
recover_backup "$BK_SERVER" serverdata.db
recover_backup "$BK_CONFIG" config.json
recover_backup "$BK_GL"     assets/db/gl
recover_backup "$BK_JP"     assets/db/jp
put_back "$BK_KEEP" . || exit 1

# ---------------------------------------------------------------------------
# 2. 백업 (cp 사용 — 재설치 전 단계가 실패해도 원본은 그대로 유지)
# ---------------------------------------------------------------------------
echo "==> Backing up databases..."
[ -f userdata.db ]   && cp -f userdata.db   "$BK_USER"
# 저장 도중에 종료된 서버가 남긴 -journal 이 없으면 DB 가 깨지므로 한 쌍으로 백업하고 복원한다.
[ -f userdata.db-journal ] && cp -f userdata.db-journal "$BK_USER-journal"
[ -f serverdata.db ] && cp -f serverdata.db "$BK_SERVER"
[ -f config.json ]   && cp -f config.json   "$BK_CONFIG"
[ -d assets/db/gl ]  && cp -r assets/db/gl  "$BK_GL"
[ -d assets/db/jp ]  && cp -r assets/db/jp  "$BK_JP"

# 원본이 있었는데 백업이 안 만들어졌으면(권한/용량 문제) 아무것도 지우지 않고 중단
fail=0
{ [ -f userdata.db ]   && [ ! -f "$BK_USER" ];   } && fail=1
{ [ -f userdata.db-journal ] && [ ! -f "$BK_USER-journal" ]; } && fail=1
{ [ -f serverdata.db ] && [ ! -f "$BK_SERVER" ]; } && fail=1
{ [ -f config.json ]   && [ ! -f "$BK_CONFIG" ]; } && fail=1
{ [ -d assets/db/gl ]  && [ ! -d "$BK_GL" ];     } && fail=1
{ [ -d assets/db/jp ]  && [ ! -d "$BK_JP" ];     } && fail=1
if [ "$fail" -ne 0 ]; then
    echo "ERROR: 백업 생성 실패. 아무것도 삭제하지 않고 중단합니다." >&2
    exit 1
fi
# 저장소와 서브모듈에 없는, 사용자가 만들었거나 도구가 저장한 모든 파일. git 저장소가 아니면 아무것도 나오지 않는다.
others() {
    local repo name
    for repo in . assets modtools; do
        [ -e "$repo/.git" ] || continue
        git -C "$repo" ls-files --others --directory --no-empty-directory -z 2>/dev/null </dev/null |
            while IFS= read -r -d '' name; do printf '%s\0' "${repo#.}${repo:+/}${name%/}"; done
    done
}
keep_file() {
    local path="${1#/}"
    [ -e "$path" ] || [ -L "$path" ] || return 0
    case "$path" in
        elichika|elichika.exe|config.json|assets|modtools|*__pycache__*) return 0 ;;
        userdata.db|userdata.db-*|serverdata.db|serverdata.db-*|assets/db/gl|assets/db/gl/*|assets/db/jp|assets/db/jp/*) return 0 ;;
    esac
    mkdir -p "$BK_KEEP/$(dirname "$path")" && mv "$path" "$BK_KEEP/$path" && return 0
    put_back "$BK_KEEP" .
    echo "ERROR: $path 을(를) 옮기지 못했습니다. 아무것도 삭제하지 않고 중단합니다." >&2
    exit 1
}
PACKS="$(pack_folder_inside)"
for path in "${KEEP[@]}" ${PACKS:+"$PACKS"}; do
    keep_file "$path"
done
OTHERS="$BK_KEEP.list"
others > "$OTHERS"
while IFS= read -r -d '' path <&3; do
    keep_file "$path"
done 3< "$OTHERS"
rm -f "$OTHERS"
echo "    backup OK"

# ---------------------------------------------------------------------------
# 3. 완전 재설치
# ---------------------------------------------------------------------------
echo "==> Reinstalling $INSTALL_NAME (branch: $CUR_BRANCH) ..."
cd "$PARENT_DIR" || { put_back "$BK_KEEP" .; echo "ERROR: '$PARENT_DIR' 로 이동 실패" >&2; exit 1; }

# install.sh 가 'rm -rf "$INSTALL_NAME"' 를 수행하므로 여기서 별도 삭제는 불필요.
# 같은 디렉터리/브랜치로 재설치되도록 INSTALL_NAME, BRANCH 를 넘긴다.
curl -L "$INSTALL_URL" | BRANCH="$CUR_BRANCH" INSTALL_NAME="$INSTALL_NAME" bash

# install.sh 는 내부 실패에도 0 으로 끝날 수 있으므로, 결과물(빌드 산출물)로 성공 판정한다.
if [ ! -x "$INSTALL_NAME/elichika" ]; then
    echo "ERROR: 재설치 실패 ($INSTALL_NAME/elichika 가 없음)." >&2
    echo "백업은 다음 위치에 그대로 보존되어 있습니다:" >&2
    print_backup_locations
    exit 1
fi

# ---------------------------------------------------------------------------
# 4. 복원 (CWD = 부모. temp 파일은 부모에 있으므로 '../' 를 붙이지 않는다)
# ---------------------------------------------------------------------------
echo "==> Restoring databases..."

restored=1   # 하나라도 돌려놓지 못하면 0: 백업은 지우지 않고 끝에서 알린다
# 파일: mv -f 로 안전하게 덮어씀
restore_accounts "$BK_USER" "$INSTALL_NAME/userdata.db" || restored=0
[ ! -f "$BK_SERVER" ] || mv -f "$BK_SERVER" "$INSTALL_NAME/serverdata.db" || restored=0
[ ! -f "$BK_CONFIG" ] || mv -f "$BK_CONFIG" "$INSTALL_NAME/config.json"   || restored=0

# 디렉터리: 대상이 이미 존재하면 mv 가 "그 안으로 중첩"되므로 먼저 제거 후 이동
mkdir -p "$INSTALL_NAME/assets/db"
if [ -d "$BK_GL" ]; then
    rm -rf "$INSTALL_NAME/assets/db/gl"
    mv "$BK_GL" "$INSTALL_NAME/assets/db/gl" || restored=0
fi
if [ -d "$BK_JP" ]; then
    rm -rf "$INSTALL_NAME/assets/db/jp"
    mv "$BK_JP" "$INSTALL_NAME/assets/db/jp" || restored=0
fi

# 옮겨 둔 모드 파일 등: 새로 설치된 파일은 그대로 두고 없는 것만 채운다.
put_back "$BK_KEEP" "$INSTALL_NAME" || restored=0
if [ "$restored" -ne 1 ]; then
    echo "ERROR: 업데이트는 끝났지만 데이터를 모두 돌려놓지 못했습니다. 남은 백업은 다음 위치에 있습니다:" >&2
    print_backup_locations
    exit 1
fi

# ---------------------------------------------------------------------------
# 5. 에셋 재빌드 및 마무리
# ---------------------------------------------------------------------------
cd "$INSTALL_NAME" || { echo "ERROR: '$INSTALL_NAME' 로 이동 실패" >&2; exit 1; }

echo "==> Rebuilding assets..."
if ./elichika rebuild_assets; then
    # 단축키 재생성 — 생성기는 main 에만 유지되므로 main 에서 받아 실행한다.
    _sc="$(mktemp 2>/dev/null || echo /tmp/elichika_shortcut.sh)"
    if curl -fsSL "https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/shortcut.sh" -o "$_sc" && [ -s "$_sc" ]; then
        bash "$_sc"
    elif [ -f ./bin/shortcut.sh ]; then
        chmod +x ./bin/shortcut.sh
        ./bin/shortcut.sh
    fi
    rm -f "$_sc"
    echo "==> Updated successfully with preserved databases!"
else
    echo "ERROR: rebuild_assets 실패. 데이터는 복원됐지만 에셋 재빌드가 실패했습니다." >&2
    exit 1
fi
