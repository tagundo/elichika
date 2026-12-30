"""Costume addon installer for elichika (refactored).

기능은 원본 costume_addon_installer-2.py와 100% 동일하게 유지하면서
중복 코드를 데이터 테이블과 헬퍼 함수로 정리한 버전입니다.

구조:
  1. 데이터 테이블  - 캐릭터 이름 / 기본 썸네일 / member_model 의존성
  2. 헬퍼 함수      - 백업, zip 처리, 암호화, 해시 생성, DB 삽입
  3. 메인 흐름      - zip 선택 -> 추출/설정 읽기 -> 암호화 -> DB 등록

Android와 iOS 게임은 같은 파일을 서로 다른 플랫폼 번호로 읽는다. zip에 한쪽 파일만 있으면
나머지 버전을 만들어 함께 설치한다(costume_prepare). 원본 zip은 바꾸지 않는다.

주의: 애드온 zip 안의 .txt 설정은 실행하지 않고 값만 읽습니다(addon_zip).
설정 변수(costume_file 등)는 모듈 전역 변수이며, 애드온마다 기본값으로
되돌린 뒤 채우므로 앞 애드온의 값이 다음 애드온으로 넘어가지 않습니다.
"""

import os
import zipfile
import platform
import random
import sys
import shutil
import hashlib
import traceback
import zlib
from datetime import datetime
import costume_installed
import costume_prepare
from addon_store import alone, commit, database, pack_folder, recover, store_pack, undo
from addon_zip import BAD_NAME, FAILED, AddonError, check_free, load_addon, unpack
from sukusta_paths import installer_scan_path, termux_storage_missing, use_cli_picker
from costume_installer_defaults import (COSTUME_DEFAULTS, COSTUME_FILES, DEFAULT_THUMBNAILS, DEPENDENCIES, costume_settings,
                                        unused_costume_files)
from unity_platforms import NUMBERS, ONLY, ROLES, CannotFit, _with_original, other, sentence, text

# ============================================================
# 1. 데이터 테이블
# ============================================================

# 백업 대상 파일 목록
filelist = [
    "assets/db/gl/asset_a_en.db",
    "assets/db/gl/asset_i_en.db",
    "assets/db/gl/asset_a_ko.db",
    "assets/db/gl/asset_i_ko.db",
    "assets/db/gl/asset_a_zh.db",
    "assets/db/gl/asset_i_zh.db",
    "assets/db/gl/dictionary_en_k.db",
    "assets/db/gl/dictionary_ko_k.db",
    "assets/db/gl/dictionary_zh_k.db",
    "assets/db/gl/masterdata.db",
    "assets/db/jp/asset_a_ja.db",
    "assets/db/jp/asset_i_ja.db",
    "assets/db/jp/dictionary_ja_k.db",
    "assets/db/jp/masterdata.db",
    "serverdata.db",
    "userdata.db",
]

# 에셋 DB 등록 순서 (원본의 처리 순서 그대로)
ASSET_DB_PATHS = [
    "assets/db/jp/asset_a_ja.db",
    "assets/db/jp/asset_i_ja.db",
    "assets/db/gl/asset_a_en.db",
    "assets/db/gl/asset_i_en.db",
    "assets/db/gl/asset_a_ko.db",
    "assets/db/gl/asset_i_ko.db",
    "assets/db/gl/asset_a_zh.db",
    "assets/db/gl/asset_i_zh.db",
]

# 패키지 매핑 등록 순서 (원본은 GL 먼저, JP 나중)
PACKAGE_DB_PATHS = [
    "assets/db/gl/asset_a_en.db",
    "assets/db/gl/asset_i_en.db",
    "assets/db/gl/asset_a_ko.db",
    "assets/db/gl/asset_i_ko.db",
    "assets/db/gl/asset_a_zh.db",
    "assets/db/gl/asset_i_zh.db",
    "assets/db/jp/asset_a_ja.db",
    "assets/db/jp/asset_i_ja.db",
]

MASTER_DBS = ("assets/db/jp/masterdata.db", "assets/db/gl/masterdata.db")

# 사전(코스튬 이름) DB: (경로, 사용할 이름 변수 키)
DICTIONARY_DBS = [
    ("assets/db/gl/dictionary_en_k.db", "en"),
    ("assets/db/gl/dictionary_ko_k.db", "ko"),
    ("assets/db/gl/dictionary_zh_k.db", "zh"),
    ("assets/db/jp/dictionary_ja_k.db", "ja"),
]

CHARACTER_NAMES = {1: 'Honoka Kousaka',
 2: 'Eli Ayase',
 3: 'Kotori Minami',
 4: 'Umi Sonoda',
 5: 'Rin Hoshizora',
 6: 'Maki Nishikino',
 7: 'Nozomi Tojo',
 8: 'Hanayo Koizumi',
 9: 'Nico Yazawa',
 101: 'Chika Takami',
 102: 'Riko Sakurauchi',
 103: 'Kanan Matsuura',
 104: 'Dia Kurosawa',
 105: 'You Watanabe',
 106: 'Yoshiko Tsushima',
 107: 'Hanamaru Kunikida',
 108: 'Mari Ohara',
 109: 'Ruby Kurosawa',
 201: 'Ayumu Uehara',
 202: 'Kasumi Nakasu',
 203: 'Shizuku Osaka',
 204: 'Karin Asaka',
 205: 'Ai Miyashita',
 206: 'Kanata Konoe',
 207: 'Setsuna Yuki',
 208: 'Emma Verde',
 209: 'Rina Tennoji',
 210: 'Shioriko Mifune',
 211: 'Mia Taylor',
 212: 'Lanzhu Zhong'}

# DEPENDENCIES 형식:
#   ('dep',     target, value) -> 무조건 (target_path, value) 삽입
#   ('face_or', target, value) -> facedynamic 파일이 있으면 (target_path, facedynamic_path) 삽입,
#                                 없으면 (target_path, value) 삽입
#   target: 'C' = costume_path, 'R' = rina_unmask_costume_path (리나 가면 해제 전용)


def db_platform(db_path):
    """에셋 DB 경로에서 플랫폼을 알아낸다 ('android' / 'ios')."""
    return 'ios' if '/asset_i_' in db_path else 'android'

# ============================================================
# 2. 헬퍼 함수
# ============================================================

def backup_operate(files):
    """DB 백업. 가능하면 공유 백업 모듈(lz4 압축 + 공유 sukusta 위치 + 전체 asset DB
    글롭)을 사용하고, 불가하면 기존 방식(로컬 backup_db 폴더, 무압축)으로 대체한다."""
    try:
        import database_backup
        if database_backup.backup_database_files():
            return
    except Exception as exc:
        print(f"공유 백업 모듈 사용 실패, 기존 방식으로 대체: {exc}")

    # Fallback: 기존 로컬 방식 (디렉토리 구조를 유지하며 backup_db 로 복사)
    backup_folder = datetime.now().strftime("backup_db/%Y-%m-%d_%H-%M-%S")
    os.makedirs(backup_folder)
    for file_path in files:
        relative_path = os.path.relpath(file_path, start=".")
        dest_path = os.path.join(backup_folder, relative_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        shutil.copy(file_path, dest_path)
    print("Backup completed successfully.")


def is_termux():
    return 'com.termux' in os.getenv('PREFIX', '')


def clear_terminal():
    system = platform.system()
    if system == 'Windows':
        os.system('cls')
    elif system == 'Linux' or system == 'Darwin':
        os.system('clear')


def generate_crc32(path):
    """파일의 CRC32 체크섬을 8자리 16진수 문자열로 반환한다."""
    with open(path, 'rb') as f:
        file_data = f.read()
    return f"{zlib.crc32(file_data) & 0xFFFFFFFF:08x}"


def manipulate_file(data, keys_0, keys_1, keys_2):
    """게임 클라이언트가 읽을 수 있도록 XOR 스트림 암호화를 적용한다 (in-place)."""
    # Standalone copies retain the scalar below when the companion is absent.
    try:
        from sifas_asset_crypto import crypt_section
    except ModuleNotFoundError as exc:
        if exc.name != "sifas_asset_crypto":
            raise
    else:
        crypt_section(data, keys_0, keys_1, keys_2)
        return
    for i in range(len(data)):
        data[i] = data[i] ^ ((keys_1 ^ keys_0 ^ keys_2) >> 24 & 0xFF)
        keys_0 = (0x343fd * keys_0 + 0x269ec3) & 0xFFFFFFFF
        keys_1 = (0x343fd * keys_1 + 0x269ec3) & 0xFFFFFFFF
        keys_2 = (0x343fd * keys_2 + 0x269ec3) & 0xFFFFFFFF


def generate_unique_costume_id(cursor):
    """m_suit에 없는 무작위 코스튬 ID(0~999999999)를 생성한다."""
    while True:
        new_id = random.randint(0, 999999999)
        cursor.execute("SELECT COUNT(*) FROM main.m_suit WHERE id = ?;", (new_id,))
        if cursor.fetchone()[0] == 0:
            return new_id


def generate_unique_trade_id(cursor, channel_exchange_trade):
    """m_trade_product에 없는 무작위 교환소 ID 꼬리(0~999)를 생성한다."""
    while True:
        new_id = random.randint(0, 999)
        formatted_id = f"{channel_exchange_trade}{new_id:03}"
        cursor.execute("SELECT COUNT(*) FROM main.m_trade_product WHERE id = ?;", (formatted_id,))
        if cursor.fetchone()[0] == 0:
            return new_id


def unique_asset_path(cursor, table):
    """지정 테이블(member_model 또는 texture)에 없는 무작위 asset_path를 생성한다."""
    while True:
        new_hash = format(random.randint(0, 0xFFFFFFFF), 'x')
        cursor.execute(f"SELECT COUNT(*) FROM main.{table} WHERE asset_path = ?;", (new_hash,))
        if cursor.fetchone()[0] == 0:
            return new_hash


def parse_selection(user_input, max_n):
    """번호 선택 문자열을 인덱스 리스트(1-base)로 파싱한다.

    지원 형식:
      - "all" / "a"      : 전체 선택
      - "3"              : 단일 번호
      - "1,4,7"          : 쉼표 구분 다중 선택
      - "4-8"            : 범위 (4,5,6,7,8)
      - "1, 4-8, 14-23"  : 혼합 (공백 허용)
      - "8-4"            : 역순 범위도 4-8로 해석

    잘못된 토큰이나 범위를 벗어난 번호가 있으면 ValueError를 던진다.
    중복 선택은 처음 등장한 순서를 유지하며 제거된다.
    """
    text = user_input.strip().lower()
    if text in ('all', 'a', '*'):
        return list(range(1, max_n + 1))

    chosen = []
    seen = set()
    for token in text.split(','):
        token = token.strip()
        if not token:
            continue
        if '-' in token:
            parts = token.split('-')
            if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
                raise ValueError(f"Invalid range: '{token}'")
            start, end = int(parts[0]), int(parts[1])
            if start > end:
                start, end = end, start
            if start < 1 or end > max_n:
                raise ValueError(f"Range out of bounds (1-{max_n}): '{token}'")
            nums = range(start, end + 1)
        else:
            if not token.isdigit():
                raise ValueError(f"Invalid number: '{token}'")
            num = int(token)
            if not (1 <= num <= max_n):
                raise ValueError(f"Number out of bounds (1-{max_n}): '{token}'")
            nums = (num,)
        for n in nums:
            if n not in seen:
                seen.add(n)
                chosen.append(n)

    if not chosen:
        raise ValueError("Nothing selected")
    return chosen


def open_and_check_zip(file_path):
    """zip 내용을 나열하고, 중첩 zip이면 .nested 폴더에 풀고,
    아니면 batch_proccess_list에 추가한다."""
    global is_nested
    try:
        is_nested = False
        with zipfile.ZipFile(file_path, 'r') as zip_ref:
            print(f"Contents of '{file_path}':")
            for file_name in zip_ref.namelist():
                print(f" - {file_name}")
                if file_name.endswith('.zip'):
                    print(f"  -> Found nested zip file: {file_name}")
                    is_nested = True
            if is_nested:
                extracted_path = os.path.splitext(os.path.basename(file_path))[0]
                nested_path = os.path.join("assets", "package", ".nested", extracted_path)
                unpack(zip_ref, nested_path)
            else:
                batch_proccess_list.append(file_path)
    except zipfile.BadZipFile:
        print(f"Error: '{file_path}' is not a valid zip file.")
    except AddonError as e:
        print(f"{os.path.basename(file_path)}: {e}")
        problems.append((os.path.basename(file_path), e))
    except Exception as e:
        print(f"An error occurred: {e}")


# Where encrypted packs are written: the packs cache dir on Termux and in the apps,
# the static/ folder on PC/macOS.
PACK_DEST_DIR = pack_folder()


def crc32_prefix_rename(rel_name):
    """temp 내 파일을 CRC32 접두사로 개명하고
    (새 경로, 파일명(확장자 제외), 크기, 팩 저장 대상 경로)를 반환한다. 팩 이름으로 쓸 수 없는 이름은 거절한다."""
    src = temp_directory + rel_name
    checksum = generate_crc32(src)
    renamed = temp_directory + checksum + os.path.basename(rel_name)
    os.rename(src, renamed)
    filename = os.path.splitext(renamed.split("/")[-1])[0]
    if not valid_pack_filename(filename):
        raise AddonError(BAD_NAME, name=os.path.basename(rel_name))
    filesize = os.path.getsize(renamed)
    encrypted = PACK_DEST_DIR + os.path.splitext(renamed.split("/")[-1])[0]
    return renamed, filename, filesize, encrypted


def valid_pack_filename(filename):
    """팩 파일명은 소문자 영숫자만 허용된다."""
    return filename.isalnum() and filename.islower()


def encrypt_to_static(src_path, dest_path, label):
    """파일을 XOR 암호화하여 팩 저장 폴더(PACK_DEST_DIR)에 저장한다. 온전한 파일이 이미 있으면 건너뛰고 False를 반환한다."""
    if os.path.isfile(dest_path) and os.path.getsize(dest_path) == os.path.getsize(src_path):
        print(f"{label} already encrypted")
        return False
    with open(src_path, "rb") as f:
        data = bytearray(f.read())
    print(f"encrypting {label}")
    manipulate_file(data, 12345, 0, 0)
    store_pack(os.path.basename(dest_path), data)
    return True


def display_order_for_new_suit(cursor, chara_id):
    """새로 설치하는 의상이 그 캐릭터의 '최신' 자리에 오도록 display_order를 정한다.
    데이터 소스마다 display_order의 방향이 다르다(harasho: 낮을수록 최신, 다른
    빌드: 높을수록 최신). 런칭 의상(id 100011001, 가장 오래된 의상)이 중앙값보다
    높은 쪽에 있으면 '낮음=최신'이므로 멤버 MIN-1, 아니면 멤버 MAX+1을 쓴다."""
    cursor.execute("SELECT display_order FROM main.m_suit WHERE id = 100011001;")
    launch = cursor.fetchone()
    cursor.execute("SELECT display_order FROM main.m_suit ORDER BY display_order "
                   "LIMIT 1 OFFSET (SELECT COUNT(*)/2 FROM main.m_suit);")
    median = cursor.fetchone()
    lower_is_newer = bool(launch and median and launch[0] > median[0])
    if lower_is_newer:
        cursor.execute("SELECT MIN(display_order) FROM main.m_suit WHERE member_m_id = ?;",
                       (chara_id,))
        result = cursor.fetchone()
        return (result[0] if result[0] is not None else 1) - 1
    cursor.execute("SELECT MAX(display_order) FROM main.m_suit WHERE member_m_id = ?;",
                   (chara_id,))
    result = cursor.fetchone()
    return (result[0] if result[0] is not None else 0) + 1


def insert_dependencies(cursor, chara, costume_path, facedynamic_path, rina_path, has_facedynamic):
    """캐릭터별 member_model 의존성을 DEPENDENCIES 테이블에 따라 삽입한다."""
    entries = DEPENDENCIES.get(chara)
    if entries is None:
        return
    targets = {'C': costume_path, 'R': rina_path}
    for kind, target, value in entries:
        if kind == 'face_or' and has_facedynamic:
            cursor.execute(
                "INSERT INTO main.member_model_dependency (asset_path, dependency) VALUES (?, ?);",
                (targets[target], facedynamic_path))
        else:
            cursor.execute(
                "INSERT INTO main.member_model_dependency (asset_path, dependency) VALUES (?, ?);",
                (targets[target], value))


def facedynamic_for_db(ctx, db_path):
    """Return this platform's optional private face, never the other platform's.

    A single-platform archive uses the unsuffixed manifest field even on iOS.
    Older dual-platform archives may contain only an Android custom face; iOS
    then keeps the character's public default dependency instead of receiving
    an incompatible Android pack. Asset paths are shared only where a private
    face actually exists; no existing public member_model row is replaced.
    """
    suffix = '_ios' if ctx.get('dual') and db_platform(db_path) == 'ios' else ''
    present = ctx.get('has_facedynamic' + suffix, False)
    return (ctx.get('facedynamic_filename' + suffix),
            ctx.get('facedynamic_size' + suffix)) if present else (None, None)


def insert_thumbnail(cursor, ctx):
    cursor.execute("INSERT OR IGNORE INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');",
                   (ctx['thumbnail_filename'],))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (ctx['thumbnail_path'], ctx['thumbnail_filename'], ctx['thumbnail_size']))


def map_thumbnail(cursor, ctx):
    cursor.execute("INSERT OR IGNORE INTO main.m_asset_package_mapping (package_key, pack_name, file_size, metapack_name, metapack_offset, category) VALUES ('main', ?, ?, ?, '0', '8');",
                   (ctx['thumbnail_filename'], ctx['thumbnail_size'], None))
    cursor.execute("SELECT COUNT(*) FROM main.m_asset_package_mapping WHERE package_key = 'main';")
    update_main_asset = cursor.fetchone()[0]
    cursor.execute("REPLACE INTO main.m_asset_package (package_key, version, pack_num) VALUES ('main', ?, ?);",
                   (hashlib.sha1(str(random.random()).encode()).hexdigest(), update_main_asset))


def insert_asset_records(db_path, ctx, first_db=False):
    """에셋 DB 한 곳에 팩/모델/텍스처/의존성 레코드를 삽입한다.

    first_db=True(asset_a_ja)일 때만 무작위 asset_path를 생성한다 (원본과 동일한 생성 순서 유지).

    듀얼 플랫폼 모드(ctx['dual']=True)에서는 asset_path는 공유하되,
    iOS DB(asset_i_*)에는 iOS 팩 파일명/크기를 등록한다.
    """
    use_ios = ctx.get('dual') and db_platform(db_path) == 'ios'
    costume_filename = ctx['costume_filename_ios'] if use_ios else ctx['costume_filename']
    costume_size = ctx['costume_size_ios'] if use_ios else ctx['costume_size']
    rina_filename = ctx.get('rina_filename_ios') if use_ios else ctx.get('rina_filename')
    rina_size = ctx.get('rina_size_ios') if use_ios else ctx.get('rina_size')
    facedynamic_filename, facedynamic_size = facedynamic_for_db(ctx, db_path)

    with database(db_path) as conn:
        cursor = conn.cursor()

        if first_db and (ctx['has_facedynamic'] or ctx.get('has_facedynamic_ios')):
            ctx['facedynamic_path'] = unique_asset_path(cursor, 'member_model')
        if facedynamic_filename:
            cursor.execute("INSERT OR IGNORE INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');",
                           (facedynamic_filename,))
            cursor.execute("INSERT INTO main.member_model (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                           (ctx['facedynamic_path'], facedynamic_filename, facedynamic_size))

        if first_db:
            ctx['costume_path'] = unique_asset_path(cursor, 'member_model')
            while ctx['costume_path'] == ctx['facedynamic_path']:
                # The face may exist only in the later iOS catalog, so it is
                # not necessarily present in this database's member_model yet.
                ctx['costume_path'] = unique_asset_path(cursor, 'member_model')

        if ctx['has_thumbnail']:
            if first_db:
                ctx['thumbnail_path'] = unique_asset_path(cursor, 'texture')
            insert_thumbnail(cursor, ctx)

        # (light download auto delete fix)
        cursor.execute("INSERT OR IGNORE INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');",
                       (costume_filename,))

        if ctx['chara_id'] == 209:
            cursor.execute("INSERT OR IGNORE INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');",
                           (rina_filename,))

        cursor.execute("INSERT INTO main.member_model (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                       (ctx['costume_path'], costume_filename, costume_size))

        if ctx['chara_id'] == 209:
            if first_db:
                ctx['rina_path'] = unique_asset_path(cursor, 'member_model')
                while ctx['rina_path'] == ctx['facedynamic_path']:
                    ctx['rina_path'] = unique_asset_path(cursor, 'member_model')
            cursor.execute("INSERT INTO main.member_model (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                           (ctx['rina_path'], rina_filename, rina_size))

        insert_dependencies(cursor, ctx['chara_id'], ctx['costume_path'],
                            ctx['facedynamic_path'], ctx['rina_path'], bool(facedynamic_filename))
    return True


def insert_package_records(db_path, ctx):
    """에셋 DB 한 곳에 m_asset_package(_mapping) 레코드를 삽입한다.

    듀얼 플랫폼 모드에서는 iOS DB(asset_i_*)에 iOS 팩 파일을 매핑한다."""
    use_ios = ctx.get('dual') and db_platform(db_path) == 'ios'
    costume_filename = ctx['costume_filename_ios'] if use_ios else ctx['costume_filename']
    costume_size = ctx['costume_size_ios'] if use_ios else ctx['costume_size']
    rina_filename = ctx.get('rina_filename_ios') if use_ios else ctx.get('rina_filename')
    rina_size = ctx.get('rina_size_ios') if use_ios else ctx.get('rina_size')
    facedynamic_filename, facedynamic_size = facedynamic_for_db(ctx, db_path)

    with database(db_path) as conn:
        cursor = conn.cursor()

        donot_insert = None
        package_key_costume = "suit:" + str(ctx['costume_id'])
        category_costume = '3'
        fresh_version = hashlib.sha1(str(random.random()).encode()).hexdigest()

        def map_costume(pack_name, file_size):
            cursor.execute("INSERT INTO main.m_asset_package_mapping (package_key, pack_name, file_size, metapack_name, metapack_offset, category) VALUES (?, ?, ?, ?, '0', ?);",
                           (package_key_costume, pack_name, file_size, donot_insert, category_costume))

        # 코스튬 패키지: 항상 본체, 209는 가면 해제 모델, facedynamic이 있으면 추가
        map_costume(costume_filename, costume_size)
        pack_num = 1
        if ctx['chara_id'] == 209:
            map_costume(rina_filename, rina_size)
            pack_num += 1
        if facedynamic_filename:
            map_costume(facedynamic_filename, facedynamic_size)
            pack_num += 1
        cursor.execute("INSERT INTO main.m_asset_package (package_key, version, pack_num) VALUES (?, ?, ?);",
                       (package_key_costume, fresh_version, str(pack_num)))

        if ctx['has_thumbnail']:
            map_thumbnail(cursor, ctx)


# ============================================================
# 3. 메인 흐름
# ============================================================

# ---- 애드온 설정(costume_file 등)은 모듈 전역 변수: 애드온마다 기본값에서 시작해 zip 안의 .txt 값으로 채움 ----
globals().update(COSTUME_DEFAULTS)

check_json_config = "config.json"

if not os.path.exists(check_json_config):
    print('Config file is missing, Exiting...')
    sys.exit(1)

if use_cli_picker():
    modding_elichika_path = installer_scan_path("suit", "assets/package/suit/")
    if termux_storage_missing():
        print('Path is missing, please execute termux-setup-storage command and allow it')
        sys.exit(1)
    if not os.path.exists(modding_elichika_path):
        os.makedirs(modding_elichika_path)

encrypted_folder = PACK_DEST_DIR
print(f"packs are written to: {encrypted_folder}")
if not os.path.exists(encrypted_folder):
    os.makedirs(encrypted_folder)

batch_proccess_list = []
is_nested = False
mod_installed = False
installed_count = 0  # import callers can distinguish a partially skipped nested zip
known_count = 0      # add-ons that are installed already, with nothing missing
problems = []        # (zip name, AddonError) of every add-on whose ZIP was refused

# ---- 작업 폴더 초기화 ----
temp_directory = "assets/package/.cache/"
nested_path_batch = "assets/package/.nested/"


def begin_work():
    """작업 폴더는 관리 페이지와 함께 쓰므로, 다른 설치가 끝났을 때만 비우고 쓴다."""
    alone()
    for folder in (temp_directory, nested_path_batch):
        shutil.rmtree(folder, ignore_errors=True)


# ---- zip 파일 선택 (termux: 번호 입력 / PC: 파일 선택 대화상자) ----
if use_cli_picker():
    zip_files = []
    for root, dirs, files in os.walk(modding_elichika_path):
        for file in files:
            if file.endswith(".zip"):
                zip_files.append(os.path.relpath(os.path.join(root, file), modding_elichika_path))
    zip_files.sort()

    print("Available .zip files:")
    for i, zip_file in enumerate(zip_files, start=1):
        print(f"{i}. {zip_file}")

    if not zip_files:
        print("No .zip files found in " + modding_elichika_path)
        sys.exit(1)

    # 선택 형식: 3 / 1,4,7 / 4-8 / 1, 4-8, 14-23 / all
    while True:
        user_input = input("Select zip(s) - e.g. '3', '1,4,7', '4-8', '1, 4-8, 14-23', or 'all': ")
        try:
            chosen_numbers = parse_selection(user_input, len(zip_files))
            break
        except ValueError as e:
            print(f"Invalid input: {e}. Try again.")

    zip_file_paths = []
    for num in chosen_numbers:
        zip_file_paths.append(os.path.join(modding_elichika_path, zip_files[num-1]))
        print(f"Added: {zip_files[num-1]}")
    print(f"You chose {len(zip_file_paths)} file(s)")

    begin_work()
    for zf_p in zip_file_paths:
        open_and_check_zip(zf_p)

    do_you_think_want_add_this = input("Do you want to proceed? (y/n): ")
    if do_you_think_want_add_this != "n":
        pass
    else:
        clear_terminal()
        shutil.rmtree(temp_directory, ignore_errors=True)
        sys.exit(1)

    do_backup_is_important = input("would you like backup database? (y/n): ")
    if do_backup_is_important == "y":
        backup_operate(filelist)
    else:
        print('well then do your own risk')
else:
    import tkinter as tk
    from tkinter import filedialog
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()  # 메인 창 숨김
    zip_file_path = filedialog.askopenfilenames(title="Locate Zip File")
    if zip_file_path:
        for print_addon in zip_file_path:
            print(f"Selected: {print_addon}")
    else:
        print("No file selected")
        sys.exit(1)
    response = messagebox.askyesnocancel("Confirmation", "Do you want to backup database?")
    if response is True:
        print("User chose Yes.")
        backup_operate(filelist)
    elif response is False:
        print("User chose No.")
    elif response is None:
        sys.exit(1)

# termux는 위에서 이미 open_and_check_zip 처리를 끝냈으므로
# 여기서는 PC(tkinter) 선택 결과만 처리한다 (기존의 이중 처리 버그 수정)
if not use_cli_picker():
    begin_work()
    for zip_file_path_batch in zip_file_path:
        open_and_check_zip(zip_file_path_batch)

# 중첩 zip에서 풀린 zip들을 처리 목록에 추가
for nested_root, dirs, nested_files in os.walk(nested_path_batch):
    for nested_file in sorted(nested_files):
        if nested_file.endswith(".zip"):
            batch_proccess_list.append(os.path.join(nested_root, nested_file))

def say(notes):
    """양쪽 게임에 관한 안내를 출력하고, 관리 페이지가 결과에 쓸 수 있게 남긴다."""
    print(sentence(notes, costume_prepare.language()))
    costume_prepare.tell(os.path.basename(mass_addon), notes, inside=mass_addon.startswith(nested_path_batch))


def ask_which_model(notes):
    """제작자의 두 모델이 서로 다르면 어느 쪽을 쓸지 묻는다. 관리 페이지는 버튼으로 대신한다. 답은 이 애드온에만 쓰인다."""
    notes = [note for note in notes if note["kind"] in ("different", "unsure", "made_before") and not note.get("usual")]
    if not versions.asks or not notes:
        return None
    print(f"{os.path.basename(mass_addon)}: {sentence(notes, costume_prepare.language())}")
    for number, platform in enumerate(NUMBERS, start=1):
        print(f"{number}. {text('remake', costume_prepare.language(), A=platform, B=other(platform))}")
    return dict(zip("12", NUMBERS)).get(input("1 / 2 / Enter: ").strip())


def complete_installed(suit, files, notes):
    """이미 설치된 코스튬: 없거나 잘못된 파일만 넣고 번호는 그대로 둔다. 바뀐 것이 있으면 True."""
    global known_count
    needed = costume_installed.lacking(suit, plain_files(files), replace=any(note["kind"] == "remade" for note in notes))
    for (_, platform), (role, _) in needed.items():
        renamed, _, _, encrypted = files[role][platform]
        encrypt_to_static(renamed, encrypted, f"{role} ({platform})")
    costume_installed.write(suit, {place: files[role][place[1]][1:3] for place, (role, _) in needed.items()})
    half = costume_installed.rest(suit, {"en": costume_name_en, "ko": costume_name_ko, "zh": costume_name_zh, "ja": costume_name_ja})
    put_back = any(state == "lost" for _, state in needed.values())
    if thumbnail_file != "":
        renamed, filename, size, encrypted = crc32_prefix_rename(thumbnail_file)
        changes = costume_installed.Changes()
        costume_installed.write_picture(suit, filename, size, changes)
        put_back |= bool(changes)
        if costume_installed.has_picture(suit, filename):
            put_back |= encrypt_to_static(renamed, encrypted, "thumbnail")
    commit()
    title = costume_installed.name(suit, costume_prepare.language())
    whole = len(costume_installed.works_in(suit)) == 2
    notes = [note for note in notes if note["kind"] not in ("finished", "made", "stored", "decrypted") and not (whole and note["kind"] in ONLY)
             and (needed or note["kind"] != "remade")]
    if put_back:
        print("Its missing files were put back.")
        notes.insert(0, {"kind": "restored", "name": title})
    notes = [{"kind": "added", "B": platform, "name": title} for platform in NUMBERS
             if any(place[1] == platform and state in ("missing", "wrong") for place, (_, state) in needed.items())] + notes
    if half:
        notes.insert(0, {"kind": "rest", "name": title})
    if not needed and not put_back and not half:
        known_count += 1
        notes.insert(0, {"kind": "installed" if whole else "known", "name": title})
    say(notes)
    return bool(needed or put_back or half)


def install_recorded(install):
    """설치 기록을 남기는 설치기(전용 얼굴, 리나의 공유 보드)로 애드온을 설치한다."""
    global known_count
    result = install(mass_addon, root=os.getcwd(), do_backup=False)
    versions.make_from = ask_which_model(result["notes"]) or versions.make_from
    if versions.asks and versions.make_from:
        try:  # 같은 코스튬의 파일만 바뀐다
            result = install(mass_addon, root=os.getcwd(), do_backup=False)
        finally:
            versions.make_from = None
    say(result["notes"])
    known_count += not result["installed"]
    return result["installed"]


def drop_leftovers(number):
    """목록에 없는 번호로 남아 있는 행을 지운다. 이전 버전의 의상 삭제는 다운로드 목록과 이름을 남겼다."""
    for paths, table, column, value in (
            (MASTER_DBS, "m_suit_view", "suit_master_id", number), (PACKAGE_DB_PATHS, "m_asset_package", "package_key", f"suit:{number}"),
            (PACKAGE_DB_PATHS, "m_asset_package_mapping", "package_key", f"suit:{number}"),
            ([path for path, _ in DICTIONARY_DBS], "m_dictionary", "id", f"suit_name_{number}"), (["userdata.db"], "u_suit", "suit_master_id", number)):
        for path in paths:
            with database(path) as conn:
                conn.execute(f"DELETE FROM {table} WHERE {column}=?", (value,))


def unpacked(zip_path):
    """애드온을 풀고 설정을 전역 변수에 넣는다. 역할 -> 게임 -> (경로, 팩 이름, 크기, 저장할 경로)를 반환한다.

    두 버전이 다 있으면 안드로이드는 원래 항목, iOS는 *_ios 항목에 있다. 한 게임용이면 게임 자리는 None이다."""
    global chara_id
    globals().update(costume_settings(load_addon(zip_path, temp_directory, COSTUME_DEFAULTS, ("costume_file",),
                                                 COSTUME_FILES, unused=unused_costume_files)))
    files = {}
    for role in ROLES:
        for platform in NUMBERS if costume_file_ios != "" else (None,):
            file_name = globals()[role + ("_ios" if platform == "ios" else "")]
            if file_name:
                files.setdefault(role, {})[platform] = crc32_prefix_rename(file_name)
    chara_id = {212: 211, 211: 212}.get(chara_id, chara_id)  # 란쥬/미아 ID 교환
    return files


def plain_files(files):
    return {role: {platform: pack[0] for platform, pack in found.items()} for role, found in files.items()}


# ---- 애드온 하나 설치 ----
def install_addon(mass_addon):
    """애드온 하나를 설치하고 True를 반환한다. commit() 전에 멈추면 아무것도 남지 않는다."""
    global chara_id, costume_name_en, known_count
    recover()  # 다른 애드온의 설치가 중간에 끊겼다면 먼저 끝낸다
    # Generated private-face ZIPs have an exact literal schema and a managed
    # ownership receipt. Unknown legacy archives retain the original path.
    from costume_face_installer import is_generated_face_package, install_package as install_face_package
    from costume_scene_installer import install_package as install_scene_package, is_scene_package
    if is_generated_face_package(mass_addon):
        return install_recorded(install_face_package)
    if is_scene_package(mass_addon):  # 다른 zip 안에 있거나 메뉴에서 고른 경우
        return install_recorded(install_scene_package)
    with open(mass_addon, 'rb') as source:
        zipped = source.read()
    ready = versions.complete(zipped)
    if ready.problem is not None:
        raise ready.problem

    def files_of(ready):
        files = unpacked(ready.path or mass_addon)
        return {role: {platform or ready.games[0]: pack for platform, pack in found.items()} for role, found in files.items()}
    files = files_of(ready)
    chara_id_suit = chara_id if chara_id_append is None else chara_id_append

    # ---- 같은 파일의 코스튬이 이미 있으면 빠진 버전만 추가한다 ----
    installed = costume_installed.same(
        chara_id_suit, plain_files(files), ready.own, named=costume_name_en if versions.copies else None,
        convert=lambda data, target, native: _with_original(data, target, versions.original, native)[0])
    notes = list(ready.notes)
    if installed and installed.made_from:
        source = installed.made_from
        notes = [note for note in notes if note["kind"] not in ("different", "unsure")] + [{"kind": "made_before", "A": source, "B": other(source)}]

    # ---- 제작자의 두 모델 가운데 하나를 고른 경우: 이 애드온에만 적용한다 ----
    make_from = versions.wish(os.path.basename(mass_addon)) or ask_which_model(notes)
    if make_from:
        ready = versions.complete(zipped, make_from)
        if ready.problem is not None:
            raise ready.problem
        files, notes = files_of(ready), list(ready.notes)
    if installed:
        return complete_installed(installed, files, notes)
    is_dual_platform = costume_file_ios != ""
    platforms = tuple(NUMBERS) if is_dual_platform else ready.games[:1]
    check_free("id_costume", id_costume, MASTER_DBS, "m_suit", "id")
    if id_costume is not None:
        drop_leftovers(id_costume)

    print(f'Adding {costume_name_en} to {CHARACTER_NAMES[chara_id]}')

    if costume_description != "":
        print(f'Description: {costume_description}')

    # ---- 캐시 폴더(packs)로 암호화 저장 ----
    for role, found in files.items():
        for platform, (renamed, _, _, encrypted) in found.items():
            encrypt_to_static(renamed, encrypted, f"{role} ({platform})")
    if thumbnail_file != "":
        start_encrypt2, thumbnail_costume_filename, thumbnail_costume_size, encrypted_thumbnail = crc32_prefix_rename(thumbnail_file)
        encrypt_to_static(start_encrypt2, encrypted_thumbnail, "thumbnail")
    print("assets encrypted")

    # ---- 플랫폼에 맞는 에셋 DB에 팩/모델/의존성 등록 ----
    asset_ctx = {
        'chara_id': chara_id,
        'has_thumbnail': thumbnail_file != "",
        'thumbnail_filename': thumbnail_costume_filename if thumbnail_file != "" else None,
        'thumbnail_size': thumbnail_costume_size if thumbnail_file != "" else None,
        'costume_path': None,
        'facedynamic_path': None,
        'thumbnail_path': None,
        'rina_path': None,
        # 듀얼 플랫폼: iOS DB(asset_i_*)에는 *_ios 팩 파일을 등록한다
        'dual': is_dual_platform,
    }
    for role, key in (("costume_file", "costume"), ("rina_unmask_costume_file", "rina"), ("costume_facedynamic_file", "facedynamic")):
        for suffix, platform in (("", platforms[0]), ("_ios", "ios" if is_dual_platform else None)):
            _, filename, size, _ = files.get(role, {}).get(platform, (None,) * 4)
            asset_ctx.update({key + "_filename" + suffix: filename, key + "_size" + suffix: size})
            if key == "facedynamic":
                asset_ctx["has_facedynamic" + suffix] = filename is not None

    addon_asset_db_paths = [path for path in ASSET_DB_PATHS if db_platform(path) in platforms]
    for db_path in addon_asset_db_paths:
        insert_asset_records(db_path, asset_ctx, first_db=db_path == addon_asset_db_paths[0])

    costume_path = asset_ctx['costume_path']
    thumbnail_costume_path = asset_ctx['thumbnail_path']
    rina_unmask_costume_path = asset_ctx['rina_path']

    # ---- masterdata (JP) : 코스튬/교환소 ID, m_suit ----
    with database('assets/db/jp/masterdata.db') as conn:
        cursor = conn.cursor()

        channel_exchange_trade = 50000 + int(chara_id)
        if id_costume is None:
            costume_id_masterdata = generate_unique_costume_id(cursor)
        else:
            costume_id_masterdata = id_costume

        if id_trade_product is None:
            zgenerate_id = generate_unique_trade_id(cursor, channel_exchange_trade)
            trade_id_into_json = str(channel_exchange_trade) + str(zgenerate_id)
        else:
            formatted_id_trade_product = f"{id_trade_product:03}"
            trade_id_into_json = str(channel_exchange_trade) + str(formatted_id_trade_product)

        trade_content_into_json = str(trade_id_into_json) + "01"

        costume_dictionary = "suit_name_" + str(costume_id_masterdata)
        costume_dictionary_masterdata = "k." + costume_dictionary
        donot_insert = None

        display_order_new_ja = display_order_for_new_suit(cursor, chara_id)

        # 썸네일이 없으면 캐릭터 기본 썸네일 사용
        if thumbnail_file == "" and chara_id in DEFAULT_THUMBNAILS:
            thumbnail_costume_path = DEFAULT_THUMBNAILS[chara_id]

        cursor.execute("INSERT INTO main.m_suit (id, member_m_id, name, thumbnail_image_asset_path, suit_release_route, suit_release_value, model_asset_path, display_order) VALUES (?, ?, ?, ?, '2', '0', ?, ?);",
                       (costume_id_masterdata, chara_id_suit, costume_dictionary_masterdata, thumbnail_costume_path, costume_path, display_order_new_ja))

        if chara_id == 209:
            cursor.execute("INSERT INTO main.m_suit_view (suit_master_id, view_status, model_asset_path) VALUES (?, '2', ?);", (costume_id_masterdata, rina_unmask_costume_path))

    # ---- masterdata (GL) ----
    with database('assets/db/gl/masterdata.db') as conn:
        cursor = conn.cursor()

        display_order_new_gl = display_order_for_new_suit(cursor, chara_id)

        cursor.execute("INSERT INTO main.m_suit (id, member_m_id, name, thumbnail_image_asset_path, suit_release_route, suit_release_value, model_asset_path, display_order) VALUES (?, ?, ?, ?, '2', '0', ?, ?);",
                       (costume_id_masterdata, chara_id_suit, costume_dictionary_masterdata, thumbnail_costume_path, costume_path, display_order_new_gl))

        if chara_id == 209:
            cursor.execute("INSERT INTO main.m_suit_view (suit_master_id, view_status, model_asset_path) VALUES (?, '2', ?);", (costume_id_masterdata, rina_unmask_costume_path))

    # ---- userdata : 모든 유저에게 지급 + 나비 코스튬 교체 (두 게임에서 다 쓸 수 있을 때만) ----
    if len(platforms) == 1:
        notes.append({"kind": "home", "B": other(platforms[0])})
    with database('userdata.db') as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT user_id FROM u_status")
        user_ids = cursor.fetchall()
        for user_id_ins in user_ids:
            user_id_ins = user_id_ins[0]
            cursor.execute("INSERT INTO main.u_suit (user_id, suit_master_id, is_new) VALUES (?, ?, '0');", (user_id_ins, costume_id_masterdata))
            if len(platforms) == 2:
                cursor.execute("UPDATE u_member SET suit_master_id = ? WHERE user_id = ? AND member_master_id = ?;", (costume_id_masterdata, user_id_ins, chara_id))
            print(f"added to user id {user_id_ins}" + (" & changed navi costume" if len(platforms) == 2 else ""))

    # ---- 플랫폼에 맞는 에셋 DB에 다운로드 패키지 등록 ----
    package_ctx = dict(asset_ctx)
    package_ctx['costume_id'] = costume_id_masterdata
    for db_path in PACKAGE_DB_PATHS:
        if db_platform(db_path) in platforms:
            insert_package_records(db_path, package_ctx)
        elif asset_ctx['has_thumbnail']:
            # 의상 목록은 두 게임이 함께 쓰므로 그림은 양쪽에 등록한다
            with database(db_path) as conn:
                insert_thumbnail(conn.cursor(), asset_ctx)
                map_thumbnail(conn.cursor(), asset_ctx)

    # ---- 사전(코스튬 이름) 등록 ----
    if costume_name_en == "":
        costume_name_en = "suit:" + str(costume_id_masterdata)
    costume_names = {"en": costume_name_en, "ko": costume_name_ko,
                     "zh": costume_name_zh, "ja": costume_name_ja}
    for dict_db, lang in DICTIONARY_DBS:
        with database(dict_db) as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO main.m_dictionary (id, message) VALUES (?, ?);",
                           (costume_dictionary, costume_names[lang]))

    commit()
    say(notes)
    return True


# ---- 애드온별 설치 루프: 하나가 실패해도 되돌린 뒤 나머지를 계속 설치한다 ----
with costume_prepare.session(asks=use_cli_picker()) as versions:
    for mass_addon in batch_proccess_list:
        try:
            if install_addon(mass_addon):
                mod_installed = True
                installed_count += 1
        except Exception as error:
            if not isinstance(error, (AddonError, CannotFit)):
                traceback.print_exc(file=sys.stdout)
                error = AddonError(FAILED, reason=f"{type(error).__name__}: {error}")
            print(f"{os.path.basename(mass_addon)}: " + (sentence([error.note], costume_prepare.language()) if isinstance(error, CannotFit) else str(error)))
            problems.append((os.path.basename(mass_addon), error))
        finally:
            undo()
            print("deleting temp folder")
            shutil.rmtree(temp_directory, ignore_errors=True)

# ---- 마무리: 다운로드 안내 및 임시 폴더 정리 ----
if mod_installed:
    print("Added files are served automatically by Elichika; the source CDN setting is unchanged.")

    print("deleting nested folder")
    shutil.rmtree(nested_path_batch, ignore_errors=True)
    print("FINISHED")
else:
    print("Nothing installed")
