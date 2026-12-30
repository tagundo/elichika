#!/usr/bin/env bash
#
# Elichika 서버 업데이트 스크립트 (DB 보존)
#
# 보존 대상:
#   - serverdata.db, userdata.db          (파일)
#   - assets/db/gl/, assets/db/jp/        (디렉터리)
#   - assets/ 안의 저장소에 없는 파일        (추가한 곡의 채보, 넣어 둔 zip, 거기에 둔 팩 폴더)
#
# 흐름: 데이터 백업 -> 코드/에셋 업데이트 & 빌드 -> 성공 시 데이터 복원
#       실패 시 백업은 상위 디렉터리에 그대로 남겨둠
#
# 주의: elichika 프로젝트 루트에서 실행할 것.

set -uo pipefail   # 미정의 변수/파이프 실패를 잡되, 조건문(&&,||) 오작동을 막기 위해 -e 는 쓰지 않음

# ---------------------------------------------------------------------------
# 0. 사전 점검 — 프로젝트 루트에서 실행되는지 확인
# ---------------------------------------------------------------------------
if [ ! -e .git ] || [ ! -d assets ]; then
    echo "ERROR: elichika 프로젝트 루트에서 실행해야 합니다 (.git / assets 가 보이지 않음)." >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# 0-1. 실행 중인 서버 종료
#   빌드/rebuild_assets 가 serverdata.db 등을 열기 때문에, 기존 인스턴스가
#   살아 있으면 "database is locked (SQLITE_BUSY)" 로 실패한다. 먼저 종료한다.
#
#   주의:
#   - Termux 에서는 `pkill -x elichika` 가 `./elichika` 실행 형태와 안 맞아 못 죽인다.
#   - 그래서 커맨드라인(-f)으로 매칭하고, SIGTERM 을 씹을 수 있으니 SIGKILL(-9) 로 죽인다.
#   - 패턴 '(^|/)elichika( |$)' 는 서버 바이너리(./elichika, /path/elichika)만 잡고,
#     이 업데이트 스크립트(update_elichika3)나 디렉터리명(elichika3 / elichika3_test)은 건드리지 않는다.
# ---------------------------------------------------------------------------
echo "==> Stopping any running elichika..."
pkill -9 -f '(^|/)elichika( |$)' 2>/dev/null || true
for _ in $(seq 1 10); do
    pgrep -f '(^|/)elichika( |$)' >/dev/null 2>&1 || break
    sleep 1
    pkill -9 -f '(^|/)elichika( |$)' 2>/dev/null || true
done
sleep 1   # 파일 락이 풀릴 시간을 준다

# ---------------------------------------------------------------------------
# 백업 경로 정의 (상위 디렉터리에 저장)
# ---------------------------------------------------------------------------
BACKUP_GL="../elichika_backup_gl"
BACKUP_JP="../elichika_backup_jp"
BACKUP_SERVER="../serverdata.db.backup"
BACKUP_USER="../userdata.db.backup"
BACKUP_KEEP="../elichika_backup_files"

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
    local path
    for path in "$BACKUP_GL" "$BACKUP_JP" "$BACKUP_SERVER" "$BACKUP_USER" "$BACKUP_USER-journal" "$BACKUP_KEEP"; do
        [ ! -e "$path" ] || echo "  $path" >&2
    done
}

# ---------------------------------------------------------------------------
# 1. 이전 실패로 남은 백업 되돌리기
# ---------------------------------------------------------------------------
recover_backup "$BACKUP_GL"     assets/db/gl
recover_backup "$BACKUP_JP"     assets/db/jp
recover_backup "$BACKUP_SERVER" serverdata.db
recover_accounts "$BACKUP_USER"
put_back "$BACKUP_KEEP" . || exit 1

# ---------------------------------------------------------------------------
# 2. 데이터 백업 (디렉터리는 cp -r, 파일은 cp)
# ---------------------------------------------------------------------------
echo "==> Backing up databases..."
[ -d assets/db/gl ] && cp -r assets/db/gl "$BACKUP_GL"
[ -d assets/db/jp ] && cp -r assets/db/jp "$BACKUP_JP"
[ -f serverdata.db ] && cp serverdata.db "$BACKUP_SERVER"
[ -f userdata.db ]   && cp userdata.db   "$BACKUP_USER"
# 저장 도중에 종료된 서버는 -journal 파일을 남긴다. SQLite 는 이 파일로 덜 쓴 부분을 되돌리므로,
# 이것 없이 userdata.db 만 복사하면 DB 가 깨진다. 항상 한 쌍으로 백업하고 복원한다.
[ -f userdata.db-journal ] && cp userdata.db-journal "$BACKUP_USER-journal"

# 원본이 있었는데 백업이 안 만들어졌다면(디스크/권한 문제 등) 위험하므로 중단
backup_failed=0
{ [ -d assets/db/gl ] && [ ! -d "$BACKUP_GL" ]; }     && backup_failed=1
{ [ -d assets/db/jp ] && [ ! -d "$BACKUP_JP" ]; }     && backup_failed=1
{ [ -f serverdata.db ] && [ ! -f "$BACKUP_SERVER" ]; } && backup_failed=1
{ [ -f userdata.db ]   && [ ! -f "$BACKUP_USER" ]; }   && backup_failed=1
{ [ -f userdata.db-journal ] && [ ! -f "$BACKUP_USER-journal" ]; } && backup_failed=1
if [ "$backup_failed" -ne 0 ]; then
    echo "ERROR: 백업 생성 실패. 업데이트를 중단합니다 (원본은 그대로 보존됨)." >&2
    exit 1
fi

# 아래 submodule deinit 은 assets/ 를 통째로 지운다. 서버가 저장한 추가 곡의 채보와 사용자가 넣어 둔 파일은
# 어디에서도 다시 받을 수 없으므로 복사해 둔다. 팩 폴더(수 GB 일 수 있음)가 assets/ 안에 있으면 옮겨 둔다.
keep_copy() {
    [ -e "$1" ] || return 0
    [ ! -e "$BACKUP_KEEP/$1" ] || return 0
    if ! { mkdir -p "$BACKUP_KEEP/$(dirname "$1")" && cp -r "$1" "$BACKUP_KEEP/$1"; }; then
        put_back_packs
        echo "ERROR: $1 백업 실패. 업데이트를 중단합니다 (원본은 그대로 보존됨)." >&2
        exit 1
    fi
}
PACKS="$(pack_folder_inside)"
case "$PACKS" in assets/*) ;; *) PACKS="" ;; esac
put_back_packs() {   # 실패했을 때, assets/ 가 아직 그대로면 서버가 계속 쓸 수 있게 제자리에
    [ -z "$PACKS" ] || [ ! -e assets/.git ] || [ -e "$PACKS" ] || [ ! -e "$BACKUP_KEEP/$PACKS" ] ||
        mv "$BACKUP_KEEP/$PACKS" "$PACKS"
}
if [ -n "$PACKS" ] && ! { mkdir -p "$BACKUP_KEEP/$(dirname "$PACKS")" && mv "$PACKS" "$BACKUP_KEEP/$PACKS"; }; then
    echo "ERROR: $PACKS 백업 실패. 업데이트를 중단합니다 (원본은 그대로 보존됨)." >&2
    exit 1
fi
for path in assets/stages assets/package assets/data; do
    keep_copy "$path"
done
if [ -e assets/.git ]; then
    git -C assets ls-files --others --directory --no-empty-directory -z > "$BACKUP_KEEP.list" 2>/dev/null </dev/null
    while IFS= read -r -d '' path <&3; do
        case "$path" in db/gl|db/gl/*|db/jp|db/jp/*|*__pycache__*) continue ;; esac
        keep_copy "assets/${path%/}"
    done 3< "$BACKUP_KEEP.list"
    rm -f "$BACKUP_KEEP.list"
fi

# ---------------------------------------------------------------------------
# 3. 코드 / 서브모듈 업데이트 및 빌드
# ---------------------------------------------------------------------------
echo "==> Updating code and assets..."

# install.sh 가 elichika / elichika_utility.sh / shortcut.sh 에 chmod 를 하면
# git 이 실행권한 비트(100644->100755)를 "로컬 변경"으로 보고 pull 을 막는다.
# 모드 변경을 추적하지 않도록 해서 이 충돌을 방지한다.
git config core.fileMode false

update_ok=1
{
    git pull \
    && git submodule deinit -f assets \
    && git submodule update --init --recursive --checkout assets \
    && { CGO_ENABLED=0 go build -o elichika || go build -o elichika; } \
    && ./elichika rebuild_assets
} || update_ok=0

# ---------------------------------------------------------------------------
# 4. 결과 처리
# ---------------------------------------------------------------------------
if [ "$update_ok" -eq 1 ]; then
    echo "==> Restoring databases..."
    mkdir -p assets/db

    # [핵심] 대상 디렉터리가 이미 존재하면 mv 가 "교체"가 아니라 "그 안으로 이동(중첩)"이 된다.
    #        서브모듈 재체크아웃/rebuild_assets 후 gl·jp 가 기본본으로 다시 생겨 있을 수 있으므로,
    #        반드시 먼저 제거한 뒤 백업본을 옮긴다.
    restored=1   # 하나라도 돌려놓지 못하면 0: 백업은 지우지 않고 끝에서 알린다
    if [ -d "$BACKUP_GL" ]; then
        rm -rf assets/db/gl
        mv "$BACKUP_GL" assets/db/gl || restored=0
    fi
    if [ -d "$BACKUP_JP" ]; then
        rm -rf assets/db/jp
        mv "$BACKUP_JP" assets/db/jp || restored=0
    fi
    put_back "$BACKUP_KEEP" . || restored=0   # 새로 받은 파일은 그대로 두고 없는 것만 채운다

    # 파일은 mv -f 로 안전하게 덮어쓴다.
    [ ! -f "$BACKUP_SERVER" ] || mv -f "$BACKUP_SERVER" serverdata.db || restored=0
    restore_accounts "$BACKUP_USER" userdata.db || restored=0

    # 단축키 재생성 — 생성기(shortcut.sh)는 main 에만 유지되므로 main 에서 받아 실행한다.
    # (테스트 설치는 Test 코드를 체크아웃하므로 로컬 bin/shortcut.sh 가 오래됐을 수 있음)
    _sc="$(mktemp 2>/dev/null || echo /tmp/elichika_shortcut.sh)"
    if curl -fsSL "https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/shortcut.sh" -o "$_sc" && [ -s "$_sc" ]; then
        bash "$_sc"
    elif [ -f ./bin/shortcut.sh ]; then
        chmod +x ./bin/shortcut.sh
        ./bin/shortcut.sh
    fi
    rm -f "$_sc"

    if [ "$restored" -ne 1 ]; then
        echo "ERROR: 업데이트는 끝났지만 데이터를 모두 돌려놓지 못했습니다. 남은 백업은 다음 위치에 있습니다:" >&2
        print_backup_locations
        exit 1
    fi
    echo "==> Updated successfully with preserved databases!"
else
    put_back_packs
    echo "ERROR: 업데이트 실패! 백업은 다음 위치에 그대로 보존되어 있습니다:" >&2
    print_backup_locations
    exit 1
fi
