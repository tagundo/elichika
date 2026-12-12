# SIFAC 스테이지 라이브러리 올리기 (메인테이너용)

변환한 SIFAC 스테이지 팩은 APK에 넣지 않고 스테이지마다 따로 배포합니다. Elichika는 두 곳에서만 받습니다.

1. archive.org 아이템 (먼저 시도)
2. GitHub 릴리스 `tagundo/elichika` (archive.org가 실패하면)

원본 게임 CDN(`cdn_server`)에서는 절대 받지 않고, 게임을 CDN으로 보내지도 않습니다.
스테이지 목록, 크기, SHA-256은 `assetdata/sifac_stage_library.json`(매니페스트)에 고정되어 바이너리에 들어갑니다.
Android 빌드는 같은 매니페스트를 APK assets에도 복사해 확인 창에 개수와 최대 크기를 보여 줍니다.
(복사본이 없는 로컬 빌드는 개수 없이 확인 창만 보여 주고, 받을 목록은 서버의 매니페스트를 따릅니다.)
매니페스트를 바꾼 뒤 새 빌드를 내야 사용자에게 반영됩니다.

## 1. 업로드 폴더 만들기

`add`는 **저장소 폴더**(`sifac_stage_library.py`가 있는 폴더)에서 실행합니다.
실행할 때마다 **새 폴더**를 씁니다. 아래 예는 시각으로 폴더 이름을 만듭니다.

```bash
OUT=~/sifac-upload/$(date +%Y%m%d-%H%M%S)
python3 -I sifac_stage_library.py add --out "$OUT" \
  --archive-item elichika-sifac-stages --github-tag sifac-stages \
  --stage st011 011_grandcastle /경로/st011-스테이지-팩 \
  --stage st013 013_cyber /경로/st013-스테이지-팩
```

- 입력 파일은 게임에 보내는 그대로의(암호화된) 스테이지 팩 파일입니다 (파일당 256 MiB 이하).
- `--out`은 저장소 밖에 있고, 아직 없거나 비어 있는 폴더여야 합니다. 이미 쓴 폴더는 거부합니다.
- 입력 파일은 링크하지 않고 복사합니다. 복사본의 SHA-256 확인값(해시)을 다시 계산해 매니페스트 값과 다르면
  아무것도 쓰지 않고 멈춥니다.
  복사한 뒤 원본 파일을 다시 변환해도 업로드 파일은 바뀌지 않습니다.
- 처음에는 `--archive-item`과 `--github-tag` 중 하나 이상이 필요합니다. 그다음부터는 생략하면 매니페스트 값을 그대로 씁니다.
- `--archive-item`을 처음 주면 `add`가 archive.org 소유 표시에 쓸 세션 값(32자리 16진수)을 한 번 만들어
  매니페스트의 `archive_session`에 적습니다. 그 뒤로는 이 값을 계속 쓰며, 손으로 바꾸지 않습니다(2절).
  예외는 커밋하기 전에 매니페스트 변경을 잃어버렸을 때 하나뿐입니다(5절).
- 새 스테이지는 버전 1, 내용이 바뀐 스테이지는 버전이 1 올라가고
  새 이름 `sifacstage_<id>_v<버전>_<sha256 앞 16자>.bin`이 생깁니다. 그대로인 스테이지는 아무것도 바뀌지 않습니다.
- 결과:
  - `"$OUT"/files/`: 이번에 새로 추가되거나 바뀐 스테이지 파일. archive.org와 GitHub **모두에** 올립니다.
  - `"$OUT"/relocate/`: 아이템이나 태그를 바꿀 때만 생깁니다(4절). 이미 올린 파일이며 **새 곳에만** 올립니다.
  - `SHA256SUMS`: 매니페스트에 고정한 SHA-256 (`files/…`, `relocate/…` 경로).
  - `entries.json`: 확인용, 올리지 않음. 곳별 업로드 목록 `archive_upload`, `github_upload`가 들어 있습니다.
- 확인: `(cd "$OUT" && sha256sum -c SHA256SUMS)` (모든 줄이 OK여야 올립니다)
  macOS에는 `sha256sum`이 없을 수 있으니 `(cd "$OUT" && shasum -a 256 -c SHA256SUMS)`를 씁니다.
  괄호로 감싸므로 확인한 뒤에도 지금 있는 폴더(저장소 폴더)가 바뀌지 않습니다.
- 명령이 끝나면 이번 실행에 맞는 업로드 명령을 곳별로 출력합니다. **출력된 명령을 그대로 쓰세요.**
  설명 줄 아래에 명령이 한 줄씩 있습니다. 설명 줄은 빼고 명령 줄만 출력된 순서대로 붙여 넣습니다
  (bash, zsh, Windows Git Bash 모두 같습니다).
  폴더 경로는 절대 경로에 따옴표를 붙여 출력하므로 경로에 공백이 있어도 됩니다.
  마지막 단계의 명령은 저장소 폴더로 이동해 매니페스트를 확인하므로, 그 자리에서 바로 커밋할 수 있습니다.
- 폴더는 다 만들어진 뒤에 한 번에 생기고, 매니페스트는 맨 마지막에 바뀝니다.
  중간에 실패하면 폴더도 생기지 않고 매니페스트도 그대로이므로 같은 명령을 다시 실행하면 됩니다.

## 2. archive.org에 올리기 (1순위)

- 아이템 ID는 한 번 정하면 바꾸지 않습니다. 소문자·숫자·`_ . -`만 쓰고 5~80자입니다 (예: `elichika-sifac-stages`).
  기존 archive.org 업로드 도구(`tools/archive_inventory`, 이 브랜치에는 없음)와 같은 규칙입니다.
- 준비 (이 컴퓨터에서 처음 한 번):
  1. `python3 -m pip install internetarchive`
     pip이 설치를 거부하면(Homebrew Python 등에서 `externally-managed-environment` 오류)
     대신 `pipx install internetarchive`를 씁니다. pipx가 없으면 macOS에서는 `brew install pipx`로 설치합니다.
  2. `ia configure`로 로그인합니다. **반드시 `tagundo` archive.org 계정**으로 로그인합니다.
     GitHub 환경 `sifac-stage-archive`의 비밀값 `ELICHIKA_ARCHIVE_ACCESS_KEY` / `ELICHIKA_ARCHIVE_SECRET_KEY`(S3 키)가
     이 계정의 키입니다(6절).
     다른 계정으로 만든 아이템에는 자동 업로드 작업(6절)이 파일을 올릴 수 없습니다.
     어느 계정으로 로그인했는지는 `ia configure --check`로 확인합니다(internetarchive 5.3.0 이상).
     `The credentials for "…" are valid`의 따옴표 안 이름이 `tagundo` 계정의 것이어야 합니다.
     더 자세한 계정 정보는 `ia configure --whoami`로 볼 수 있습니다.
- **아이템은 처음 올릴 때 `ia` 명령으로 만듭니다**(웹 페이지로 만들지 않습니다).
  `add`는 archive.org에 올릴 파일이 있을 때마다 아래 모양의 명령을 출력합니다.
  처음이든 아니든 같은 소유 표시가 붙습니다.

  ```bash
  ia upload elichika-sifac-stages "$OUT"/files/* --checksum --no-derive \
    --metadata="mediatype:data" --metadata="collection:opensource_media" \
    --metadata="title:Elichika SIFAC stage library" --metadata="description:… No new license is asserted." \
    --metadata="elichikaaccount:tagundo" --metadata="elichikasession:<매니페스트의 archive_session 값>"
  ```

  `elichikaaccount`와 `elichikasession`은 이 아이템이 Elichika 메인테이너의 것임을 나타내는 소유 표시입니다.
  `elichikasession` 값은 매니페스트의 `archive_session`에 들어 있어 매니페스트와 함께 커밋되고,
  `add`가 출력하는 **모든** `ia upload` 명령에 같은 값으로 들어갑니다.
  아이템을 만드는 업로드가 이 표시를 저장하고, 이미 있는 아이템에서는 archive.org가 표시를 무시하므로 매번 붙여도 안전합니다.
  그래서 어느 실행의 폴더를 먼저 올려도 아이템은 표시와 함께 만들어집니다.
- 기존 archive.org 업로드 도구(`tools/archive_inventory`, 이 브랜치에는 없음)는 다른 표시도 요구하므로
  이 아이템을 그대로 이어받지 않습니다.
  스테이지 파일용 자동 업로드 작업(6절)은 아이템 ID, `elichikaaccount`(`tagundo`),
  매니페스트에 고정된 `elichikasession` 세 가지가 모두 맞고, archive.org 키의 계정이 직접 만든 아이템에만 올립니다.
- 그다음 실행도 출력된 명령을 그대로 씁니다. 모양은 위와 같고, 이번 실행의 파일만 올립니다.
  (`--checksum`은 이미 같은 내용으로 있는 파일을 건너뜁니다.)
- 만든 뒤 아이템 페이지 주소가 정확히 `https://archive.org/details/<--archive-item 값>`인지 확인합니다.
  다르면 Elichika는 archive.org에서 404를 받고 GitHub만 씁니다.
- 웹 페이지는 **이미 있는 아이템에 파일을 더할 때만** 씁니다: `https://archive.org/upload/?identifier=<아이템>`
  (아이템 페이지의 "Upload more files"와 같습니다). `https://archive.org/upload` 첫 화면은 항상 새 아이템을 만들고
  제목에서 ID를 정하므로 쓰지 않습니다. 파일은 폴더 없이 그대로 올립니다.
- 처리가 끝나면 `https://archive.org/download/<아이템>/<파일>`로 하나를 받아 SHA-256을 확인합니다.
- 예전 버전 파일은 지우거나 덮어쓰지 마세요. 이전 앱 빌드가 계속 그 파일을 받습니다.

## 3. GitHub 릴리스에 올리기 (2순위)

- 준비 (이 컴퓨터에서 처음 한 번): GitHub 명령 `gh`를 설치하고(https://cli.github.com, macOS는 `brew install gh`)
  `gh auth login`으로 `tagundo/elichika`에 릴리스를 올릴 수 있는 GitHub 계정으로 로그인합니다.
- 태그 하나(예: `sifac-stages`)를 계속 씁니다. 앱 릴리스가 Latest로 남도록 `--latest=false`를 붙입니다.
- 태그는 **절대 `v`(또는 `V`)로 시작하면 안 됩니다.** `v`로 시작하는 태그(예: `v2026.12.10.1`)는
  앱(APK)과 Docker 이미지 배포 작업을 시작시킵니다. `add`와 `check`가 이런 태그를 거부합니다.
- 처음(또는 태그를 바꾼 뒤): `add`는 매니페스트의 이전 태그와 다르면 릴리스를 만드는 명령을 출력합니다.
  `gh release create sifac-stages --repo tagundo/elichika --latest=false --title "SIFAC stage library" --notes "…" "$OUT"/files/*`
- 이후: `gh release upload sifac-stages --repo tagundo/elichika "$OUT"/files/*`
- `release not found`가 나오면 릴리스가 아직 없는 것이니 위 `gh release create` 형태로 올립니다.
- `--clobber`는 쓰지 않습니다. 이름에 SHA-256 확인값(해시)의 앞 16자가 들어 있어 같은 이름은 같은 내용입니다.
  (파일당 2 GiB, 릴리스당 1000개 제한)
  이미 있는 이름이 하나라도 섞이면 `gh`가 전부 거부하므로, 예전 실행의 폴더를 다시 올리지 않습니다.
- 저장소에서 릴리스 불변(immutable releases)을 켜면 이미 낸 릴리스에 파일을 더할 수 없습니다.
  그때는 아래 방법으로 새 태그를 만들고 현재 파일을 모두 다시 올립니다.

## 4. 아이템이나 태그를 바꿀 때

새 아이템이나 새 태그에는 현재 매니페스트의 모든 파일이 있어야 합니다. 현재 파일을 모두 한 폴더에 받아 두고
`--relocate-files`로 넘기면 각 파일을 크기와 SHA-256으로 확인한 뒤 `relocate/`에 넣습니다.

현재 파일을 한 폴더에 모으는 방법 (둘 중 하나):

- 예전 실행의 `OUT/files` 폴더들을 지우지 않고 두었다면, 그 안의 `.bin` 파일을 모두 한 폴더에 복사합니다.
- archive.org 아이템에서 받습니다. 예전 버전 파일도 함께 받지만 괜찮습니다.

  ```bash
  mkdir -p ~/sifac-current
  (cd ~/sifac-current && ia download elichika-sifac-stages --no-directories --glob 'sifacstage_*')
  ```

  GitHub 릴리스에서 받으려면:
  `gh release download sifac-stages --repo tagundo/elichika --dir ~/sifac-current --pattern 'sifacstage_*'`

모은 뒤 저장소 폴더에서 `python3 -I sifac_stage_library.py check --files ~/sifac-current`를 실행합니다.
OK가 나오면 현재 매니페스트의 모든 파일이 맞는 내용으로 들어 있는 것입니다.

```bash
OUT=~/sifac-upload/$(date +%Y%m%d-%H%M%S)
python3 -I sifac_stage_library.py add --out "$OUT" \
  --github-tag sifac-stages-2 --relocate-files ~/sifac-current
```

- `relocate/`는 **바뀐 곳에만** 올립니다(위 예에서는 새 태그). 바뀌지 않은 곳에는 이미 있으므로 다시 올리지 않습니다.
  GitHub은 이미 있는 이름이 섞이면 전부 거부하고, archive.org는 같은 이름을 덮어쓰며
  예전 본을 아이템 안의 이전 판 보관 폴더(`history`)로 옮깁니다.
- `--stage`를 함께 주면 새 스테이지는 `files/`에 들어가고 양쪽 모두에 올립니다.
- 아이템도 태그도 바뀌지 않았으면 `--relocate-files`는 거부됩니다.
- 아이템을 바꿔도 `archive_session`은 그대로 쓰며, 새 아이템을 만드는 명령에도 같은 소유 표시가 붙습니다.
- `add`가 출력한 곳별 명령(또는 `entries.json`의 `archive_upload`, `github_upload`)을 그대로 따른 뒤 커밋합니다.

## 5. 매니페스트 확인과 커밋

아래 명령은 모두 **저장소 폴더**에서 실행합니다. `add`가 출력한 마지막 단계의 명령(`cd <저장소 폴더> && …`)을
붙여 넣었다면 이미 저장소 폴더에 있습니다.

- `python3 -I sifac_stage_library.py check` (형식, 값, 정해진 모양까지 확인)
- 손으로 고친 뒤 모양만 맞추려면: `python3 -I sifac_stage_library.py format`
- 올린 파일을 다시 받아 확인: 이번에 올린 파일을 한 폴더에 받은 뒤
  `python3 -I sifac_stage_library.py check --files <받은 폴더> --only-present`
  (`--only-present`는 폴더에 있는 파일만 확인합니다. 빼면 현재 매니페스트의 **모든** 파일이 그 폴더에 있어야 합니다.)
- archive.org와 GitHub 양쪽에 올린 **뒤에** `assetdata/sifac_stage_library.json`만 커밋합니다.
  GitHub Actions로 archive.org에 올릴 때(6절)만 순서가 다릅니다. GitHub에 올린 뒤, 작업을 실행하기 **전에** 커밋해 push합니다.
  소유 표시 값(`archive_session`)도 이 파일에 들어 있으므로 함께 커밋됩니다.
- 커밋하기 전에 매니페스트 변경을 잃어버렸는데(작업 폴더를 되돌렸거나 다른 컴퓨터에서 작업하는 등)
  archive.org 아이템은 이미 만들어졌다면, `add`를 다시 실행하기 **전에** 소유 표시 값을 되살립니다.
  `https://archive.org/metadata/<아이템>`을 열어 `"metadata"` 안의 `"elichikasession"` 값을 찾고,
  매니페스트의 `archive_session` 줄이 `"archive_session": "<그 값>",`이 되도록 고친 뒤
  `python3 -I sifac_stage_library.py check`로 확인합니다. 손으로 고치는 경우는 이때뿐입니다.
  그러지 않으면 `add`가 새 값을 만들어, 커밋된 값과 아이템의 표시가 달라지고
  자동 업로드 작업(6절)이 그 아이템을 거부합니다.

## 6. GitHub Actions로 archive.org에 올리기

2절처럼 이 컴퓨터에서 `ia`로 올리는 대신, GitHub Actions 작업 `.github/workflows/sifac-stage-library-upload.yml`로
archive.org에 올릴 수 있습니다. archive.org 키(`ELICHIKA_ARCHIVE_ACCESS_KEY`, `ELICHIKA_ARCHIVE_SECRET_KEY`)는
GitHub 환경 `sifac-stage-archive`의 비밀값에만 두므로 이 컴퓨터에서 `ia configure`로 로그인할 필요가 없습니다.
작업은 사람이 직접 시작할 때만 확인하고 올리며, GitHub에는 아무것도 쓰지 않습니다.
(아래 "작업 등록"의 push 실행은 아무것도 하지 않고 끝납니다.)

작업은 두 단계(job)입니다.

- `plan`: 키 없이 확인만 합니다. 시험 실행(`dry_run=true`)은 여기서 끝납니다.
- `upload`: 키를 쓰는 유일한 단계입니다. 환경 `sifac-stage-archive`에서 **검토자가 승인해야** 시작합니다.
  그래서 실행 명령만으로는(사람이든, 작업을 실행할 수 있는 토큰이나 자동화 도구든) 아무것도 올라가지 않습니다.
  st011 스테이지 기기 확인이 끝나기 전에는 승인하지 않습니다. 승인은 사람이 직접 하고, 자동화 도구에 맡기지 않습니다.

처음 한 번 준비 (GitHub 웹, 저장소 관리자):

1. Settings → Environments → New environment에서 이름을 정확히 `sifac-stage-archive`로 만듭니다.
2. Required reviewers를 켜고 메인테이너 계정(`tagundo`)을 넣습니다.
3. Deployment branches and tags를 Selected branches and tags로 바꾸고, 작업을 실행할 브랜치
   (지금은 `codex/sifac-monitor-source-sampling`)만 넣습니다.
4. 같은 화면의 Environment secrets에 `ELICHIKA_ARCHIVE_ACCESS_KEY`, `ELICHIKA_ARCHIVE_SECRET_KEY`를 넣습니다.
5. Settings → Secrets and variables → Actions의 Repository secrets에 같은 이름의 값이 있으면 지웁니다.
   저장소 비밀값은 어느 브랜치의 어느 작업이든 읽을 수 있기 때문입니다.

`upload` 단계는 키를 쓰기 전에 이 환경을 확인합니다. 검토자 규칙이나 브랜치 제한이 없으면(환경이 없으면 GitHub가
규칙 없이 새로 만듭니다) 아무것도 올리지 않고 실패합니다.

작업 등록:

- 직접 실행(`workflow_dispatch`)만 있는 작업은 파일이 기본 브랜치(`main`)에 있어야 GitHub가 실행할 수 있습니다.
  이 파일은 `main`에 없으므로, 이 파일을 바꾸는 push가 `codex/sifac-monitor-source-sampling`에 들어오면
  GitHub가 작업을 등록하도록 했습니다. 그 push 실행은 두 단계 모두 건너뛰므로 아무것도 확인하거나 올리지 않습니다.
- 등록되었는지는 `gh workflow list --repo tagundo/elichika --all`에 `SIFAC stage library upload to archive.org`가
  보이는지로 확인합니다. 보이지 않으면 아래 `gh workflow run`이
  `could not find any workflows named sifac-stage-library-upload.yml`로 실패합니다.
- 작업할 브랜치를 바꾸면 이 파일의 `push` 아래 `branches`와 환경의 브랜치 제한(위 3)을 함께 바꿉니다.

작업이 하는 일:

1. 실행한 커밋의 매니페스트를 읽습니다.
2. GitHub 릴리스에서 현재 스테이지 파일을 모두 받아 크기와 SHA-256을 확인합니다. 그래서 **GitHub에 먼저** 올려야 합니다.
3. archive.org 아이템과 비교해 아이템에 없는 파일만 `ia`로 올립니다. 2절과 같은 소유 표시를 붙입니다.
   올릴 파일이 없어도, 아이템이 이미 있으면 그 아이템을 **키의 계정이 만들었는지** 먼저 확인합니다(아래 "계정 확인").
4. archive.org가 파일을 목록에 올릴 때까지 기다린 뒤, Elichika가 쓰는 주소에서 다시 받아 크기와 SHA-256을 확인합니다.

순서 (모두 저장소 폴더에서):

1. 1절처럼 `add`로 업로드 폴더를 만들고 `(cd "$OUT" && sha256sum -c SHA256SUMS)`로 확인합니다.
2. `add`가 출력한 명령 중 **GitHub 명령(`gh release create` 또는 `gh release upload`)만** 실행합니다.
   `ia upload` 명령은 건너뜁니다. 이 작업이 대신 올립니다.
3. `python3 -I sifac_stage_library.py check`가 OK인지 보고 `assetdata/sifac_stage_library.json`만 커밋해 push합니다.
   push가 거부되면 `git pull --rebase`로 다른 사람의 커밋을 받은 뒤 다시 push합니다.
4. `sha256sum assetdata/sifac_stage_library.json`(macOS: `shasum -a 256 assetdata/sifac_stage_library.json`)이
   출력하는 앞의 64글자가 `manifest_sha256` 값입니다.
5. 시험 실행: 확인만 하고 아무것도 올리지 않습니다. `<브랜치>`는 3에서 push한 브랜치입니다.

   ```bash
   gh workflow run sifac-stage-library-upload.yml --repo tagundo/elichika --ref <브랜치> \
     -f branch=<브랜치> -f manifest_sha256=<4의 값> -f dry_run=true
   ```

   실행 기록에 파일마다 `upload`(올릴 파일) 또는 `skip`(이미 있음)이 나옵니다.
   아이템이 아직 없으면 `the first upload creates it`가 나옵니다.
6. 같은 명령을 `-f dry_run=false`로 다시 실행합니다. `plan` 단계가 끝나면 `upload` 단계가 승인을 기다립니다.
   실행 페이지의 Review deployments에서 `sifac-stage-archive`를 고르고 Approve and deploy를 누르면 실제로 올립니다.
   `plan` 단계 기록의 `upload` / `skip` 목록을 보고 승인합니다.
7. 끝나면 `https://archive.org/details/elichika-sifac-stages`가 열리는지 봅니다(2절).
8. `$OUT` 폴더는 지우지 않고 둡니다. 아이템이나 태그를 바꿀 때 씁니다(4절).

입력값 세 가지:

- `branch`: `--ref`(웹에서는 "Use workflow from")로 고른 브랜치 이름과 같아야 합니다.
- `manifest_sha256`: 내가 확인한 매니페스트의 SHA-256입니다. 실행한 커밋의 매니페스트와 다르면 거부합니다.
- `dry_run`: 기본값은 `true`(시험 실행)입니다. `false`일 때만 올립니다.

작업이 거부하는 경우 (아무것도 올리지 않고 실패합니다):

- 태그나 다른 브랜치에서 실행했거나 `branch` 값이 다를 때
- `manifest_sha256`이 다르거나 매니페스트가 `check`를 통과하지 못할 때
- 매니페스트의 archive.org 아이템, `archive_session`, GitHub 태그 중 하나라도 비어 있거나 스테이지가 하나도 없을 때
- 실행한 뒤 그 브랜치의 매니페스트가 바뀌었을 때 (매니페스트가 아닌 파일만 바뀐 push는 괜찮습니다)
- GitHub 릴리스에 파일이 없거나(초안 릴리스는 공개되지 않아 없는 것과 같습니다) 크기나 SHA-256이 다를 때
- 매니페스트에 없는 파일이 끼어 있을 때
- archive.org 아이템의 소유 표시(아이템 ID, `elichikaaccount`, `elichikasession`)가 다르거나 아이템이 내려졌을 때
- archive.org 아이템을 키의 계정이 아닌 다른 계정이 만들었을 때 (아래 "계정 확인")
- archive.org가 키를 받아들이지 않을 때
- archive.org에 같은 이름의 파일이 다른 내용으로 있을 때 (덮어쓰지 않습니다)
- 환경 `sifac-stage-archive`에 검토자 규칙이나 브랜치 제한이 없을 때 (키를 쓰기 전에 멈춥니다)
- 환경 비밀값 두 개 중 하나라도 비어 있을 때

계정 확인:

- 소유 표시 세 가지는 모두 공개된 값입니다(`archive_session`은 커밋해 push한 매니페스트에 있습니다).
  그래서 다른 사람이 같은 ID와 같은 표시로 아이템을 먼저 만들고, 공개된 GitHub 릴리스의 파일을 그 안에 넣을 수도 있습니다.
  표시만 보면 이런 아이템도 "맞는 아이템"처럼 보입니다.
- 그래서 키를 쓰는 단계는 archive.org에 키의 계정을 묻고(`ia configure --check`와 같은 방법),
  아이템을 만든 계정(아이템 정보의 `uploader`)과 같은지 확인합니다. 올릴 파일이 없어도 확인하고,
  올린 뒤와 다시 받아 확인하는 마지막 단계에서도 다시 확인합니다. 다르면 작업이 실패합니다.
- 계정 이메일과 키는 기록에 나오지 않습니다. 비교용으로 이메일의 SHA-256만 작업 안에서 잠깐 씁니다.
- 다른 계정이 이 이름의 아이템을 먼저 만들었다면 그 아이템은 쓸 수 없습니다. 4절대로 새 아이템 ID로 바꿉니다.
- `tagundo` 계정의 이메일을 바꾼 경우, 바꾸기 전에 만든 아이템은 `uploader`가 예전 이메일이라 이 확인에서 거부될 수 있습니다.

다시 실행하기:

- 몇 번을 다시 실행해도 안전합니다. archive.org에 같은 이름, 같은 크기, 같은 md5(archive.org가 보여 주는 확인값)로
  이미 있는 파일은 건너뜁니다.
- 올릴 파일이 없으면 기록에 `nothing to upload`가 나오고 `ia`를 실행하지 않습니다. 계정 확인과 다시 받아 확인하는 단계만 돕니다.
- archive.org는 올린 파일을 처리하는 데 시간이 걸립니다. 작업은 최대 60분 기다리고, 그래도 목록에 없으면
  `re-run the workflow later`를 남기고 실패합니다. 아이템 페이지에 파일이 보인 뒤 다시 실행하면 확인만 하고 끝납니다.
  처리가 끝나기 전에 다시 실행하면 같은 파일을 한 번 더 올릴 수 있습니다. 내용이 같아 앱에는 영향이 없고,
  아이템 안의 이전 판 보관 폴더에 같은 본이 하나 더 남을 뿐입니다.
- 작업이 끝날 때까지 그 커밋으로 만든 빌드는 archive.org에서 받지 못하고 GitHub에서 받습니다.
  이 사이에는 앱 릴리스를 내지 않는 것이 좋습니다.

## 7. 스테이지 썸네일

관리 페이지(SIFAC stages, `docs/sifac_stage_switch.ko.md`)는 스테이지마다 썸네일 한 장을 보여 줍니다. 우리가 가진 SIFAC
데이터에는 스테이지 선택 그림이 없어서, 스테이지의 3D 데이터로 직접 그립니다. 모든 스테이지가 같은 카메라·크기·셰이딩이라
그림의 차이는 스테이지뿐입니다.

- 카메라: 가져온 스테이지(Blender Z-up)에서 (0, 14, 3) m 위치, (0, -4, 2.5) m를 바라봄, 20 mm 렌즈 / 36 mm 센서,
  480×270. 스테이지의 glTF/Unity 좌표(Y-up)로는 (0, 3, -14)에서 (0, 2.5, 4)를 봅니다(관객 쪽, 무대 앞 위).
- 무광(텍스처 색 그대로), 검은 배경, Cycles CPU 32샘플 seed 0, 노이즈 제거 없음. PNG는 Pillow가 메타데이터 없이 다시 써서
  같은 입력이면 같은 바이트입니다(스레드 수와 무관).
- 그림은 게임 데이터에서 나온 것이라 저장소에 커밋하지 않습니다. 스테이지 파일처럼 archive.org와 GitHub 릴리스에 올리고
  매니페스트에 크기와 SHA-256으로 고정합니다(`"thumbnail": {"file", "size", "sha256"}`,
  파일 이름 `sifacstage_<id>_thumb_<sha256 앞 16자>.png`, 4 MiB 이하 PNG).

그리기 (원본 PAC 폴더, noesis-llsifac `tools` 폴더, Blender 4.x 필요; `--modtools` 기본값은 저장소의 ModTools 서브모듈):

```bash
THUMBS=~/stage-thumbs/$(date +%Y%m%d-%H%M%S)
python3 -I -B qa/native-mv/server/sifac_stage_thumbnail.py --pac-dir /경로/stage \
  --noesis-tools /경로/noesis-llsifac/tools --blender /경로/blender --out "$THUMBS"
```

`$THUMBS`에 `stNNN.png`, `SHA256SUMS`, `thumbnails.json`(입력 PAC의 SHA-256, 카메라, 도구 버전)이 생깁니다.
`--stage stNNN`으로 일부만 그릴 수 있습니다. 그리지 못한 스테이지는 `thumbnails.json`의 `failed`에 남고 종료 코드가 1입니다.

고정과 업로드는 `add`의 `--thumbnail`로 합니다. 매니페스트에 있는(또는 같은 실행에서 `--stage`로 추가하는) 스테이지만 됩니다.

```bash
python3 -I sifac_stage_library.py add --out "$OUT" --thumbnail st011 "$THUMBS/st011.png" --thumbnail st101 "$THUMBS/st101.png"
```

- 새 그림은 `files/`에 들어가 1–3절처럼 두 곳 모두에 올립니다. 같은 그림이면 아무것도 바뀌지 않습니다.
- 스테이지에 새 버전이 나와도 썸네일은 그대로 유지됩니다. 다시 그리려면 `--thumbnail`로 새 그림을 줍니다.
- `check --files`는 썸네일 파일도 확인하고, 아이템이나 태그를 바꿀 때(4절)는 썸네일도 새 곳에 옮겨야 합니다.
- 업로드 워크플로(6절)는 썸네일과 곡×스테이지 링크 파일도 스테이지 파일처럼 계획에 넣습니다.
- 앱의 "SIFAC 스테이지 전체 받기"는 스테이지마다 썸네일도 받습니다. 썸네일을 받지 못하면 기록만 남기고 실패로 치지 않습니다
  (관리 페이지는 그 스테이지를 이름만 보여 줌).

## 동작 요약

- 게임이 스테이지를 요청하면 Elichika가 디스크에 있는 파일을 주고, 없으면 archive.org → GitHub 순서로 받아
  크기와 SHA-256을 확인한 뒤 저장하고 줍니다. 둘 다 실패하면 요청이 실패합니다(CDN으로 넘기지 않음).
- 느린 연결이라도 계속 받는 중이면 전체 시간 제한 없이 끝까지 받습니다. 5분 안에 응답이 없거나
  1분 동안 64 KiB도 오지 않으면 그 소스를 포기하고 다음 소스로 넘어갑니다.
- 앱의 "SIFAC 스테이지 전체 받기"(데스크톱 메뉴 8 → 3, 서버 명령 `download_sifac_stages`)는 전체를 미리 받습니다.
  현재 버전이 이미 있으면 건너뛰고, 크기는 맞지만 내용이 다른 파일은 다시 받습니다.
- 예전 버전 파일은 자동으로 지우지 않습니다. 필요 없으면 팩 캐시 폴더에서 `sifacstage_<id>_v<예전 버전>_*`를 직접 지워도 됩니다.
  팩 캐시 폴더의 파일 이름에는 `.bin`이 없습니다. `.bin`은 archive.org와 GitHub에 올리는 파일 이름에만 붙습니다.
- 저장 위치는 팩 캐시 폴더입니다(Android: 공용 Download/sukusta/packs, PC: `cdn_cache_dir` 또는 `static/`).
  앱을 업데이트해도 남습니다. 파일을 지우면 필요할 때 다시 받습니다.
- 관리 화면(adminui)의 "Clear Pack Cache"는 팩 캐시 폴더를 비우므로 받아 둔 스테이지 파일도 함께 지웁니다.
  지운 스테이지는 게임이 요청할 때 다시 받고, 미리 받아 두려면 "SIFAC 스테이지 전체 받기"를 다시 실행합니다.
