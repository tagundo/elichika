# SIFAC MV 곡 라이브러리

이식한 SIFAC MV 곡 팩(`.sifasmv`)은 APK에 넣지 않고 곡마다 따로 배포합니다. 스테이지 라이브러리
(`docs/sifac_stage_library.ko.md`)와 같은 방식입니다.

- 목록, 크기, SHA-256은 `assetdata/sifac_song_packs.json`(매니페스트)에 고정됩니다. archive.org 목록은 md5만 보여 주므로
  업로드 작업이 내려받지 않고 확인할 수 있게 md5도 함께 고정합니다(`add`가 계산).
- 받는 곳은 두 곳뿐입니다: archive.org 아이템 `elichika-sifac-songs`(먼저), Elichika GitHub 저장소의 릴리스 `sifac-songs`.
  원본 게임 CDN에서는 받지 않습니다.
- 파일 이름은 `sifacsong_<live id>_<sha256 앞 16자>.sifasmv`입니다. 내용이 바뀌면 이름도 바뀌므로 이미 올린 파일을 덮어쓰지 않습니다.

## 사용자: 곡 받기

Elichika 관리 화면(앱에서는 "서버 콘텐츠" 탭)의 **SIFAC MV 곡 받기**:

1. 목록에 곡마다 `설치됨` / `이전 버전 설치됨` / `설치 안 됨`이 표시됩니다(↻로 다시 읽기).
2. 곡을 고르거나 `설치하지 않은 곡 모두 받기`를 켜고 **받아서 설치**를 누릅니다.
3. 곡마다 archive.org → GitHub 순서로 받아 크기와 SHA-256을 확인하고 `<런타임 폴더>/sifac-songs/`에 저장한 뒤,
   서버를 한 번 멈추고 모두 설치합니다(앱에서는 끝난 뒤 서버를 다시 시작). 설치한 팩 파일은 지웁니다.
   실행할 때마다 먼저 `sifac-songs/`에서 지금 매니페스트에 없는 팩 파일(`*.sifasmv`, 이전 버전)과 `*.sifasmv.part`를 지웁니다.
   그 폴더 바로 안의 일반 파일만 지우고, 다른 파일, 하위 폴더, 심볼릭 링크는 건드리지 않습니다.
- 매니페스트를 함께 넣지 않는 빌드(macOS, iOS)에서는 "아직 공개된 SIFAC MV 곡이 없습니다"라고 표시합니다.
4. 끝나면 설치/이미 설치됨/실패 개수를 한 줄로 알려 줍니다. 실패한 곡은 다시 실행하면 재시도합니다.
   취소하거나 끊긴 다운로드는 `.part` 파일로 남고 다음 실행 때 이어서 받습니다.
- 지금의 MV 설치는 곡 팩에 들어 있는 팩만 쓸 수 있고 SIFAC 스테이지 라이브러리 팩은 아직 쓰지 못합니다.
  그래서 매니페스트의 `stages`가 비어 있지 않은 곡은 받지 않고 "이 Elichika 버전에서는 아직 설치할 수 없어 건너뜁니다"라고
  알려 줍니다(다시 실행해도 바뀌지 않으므로 재시도 안내는 하지 않습니다). `add`가 이런 팩을 고정하지 않으므로 보통은 나오지 않습니다.

## 메인테이너: 곡 추가

저장소 폴더에서 빌드한 팩을 넘깁니다. MV 설치가 거부할 팩은 거부하고 매니페스트를 바꾸지 않습니다: 읽을 수 없는 팩,
설치와 같은 카탈로그 검사(`mv_song_pack._catalog`, 곧 `validate_delta`)를 통과하지 못하는 팩, SIFAC 스테이지 라이브러리 팩을 쓰는 팩.

```bash
OUT=~/sifac-song-upload/$(date +%Y%m%d-%H%M%S)
python3 -I sifac_song_packs.py add --out "$OUT" /경로/팩1.sifasmv /경로/팩2.sifasmv ...
python3 -I sifac_song_packs.py check
```

- 같은 live id의 곡은 새 팩으로 바뀝니다(`updated`). 그대로인 곡은 `unchanged`이고 올릴 파일에 들어가지 않습니다.
- 처음 `add`할 때 archive.org 소유 표시 값(`archive_session`)을 만듭니다. 손으로 바꾸지 않습니다.
- 곡의 카탈로그가 SIFAC 스테이지 팩 이름(`sifacstage_…`)을 쓰면 거부합니다. MV 설치가 라이브러리 스테이지를 쓸 수 있게 될 때까지
  `stages`는 늘 비어 있고, `check`(업로드 워크플로의 사전 검사 포함)는 `stages`가 있는 곡을 문제로 보고합니다.
- `"$OUT"/files/`가 이번에 올릴 파일, `SHA256SUMS`가 확인값입니다.

## 메인테이너: 올리기 (GitHub Actions)

`.github/workflows/sifac-song-library-upload.yml`가 GitHub 릴리스와 archive.org에 모두 올립니다. 규칙은 스테이지 업로드
작업(`docs/sifac_stage_library.ko.md` 6절)과 같습니다: 사람이 직접 실행할 때만, 커밋된 매니페스트의 SHA-256을 입력으로 확인,
`dry_run=true`가 기본, 쓰는 단계는 환경 `sifac-stage-archive`(검토자 승인, 브랜치 제한, archive.org 키)를 씁니다.

1. 매니페스트를 커밋해 push합니다.
2. 파일이 있는 곳을 정합니다.
   - 곡 팩을 만든 워크플로 실행이 `sifac-song-packs` 아티팩트를 남겼다면 그 실행 번호를 `source_run_id`로 줍니다.
     아티팩트 안의 파일 이름은 상관없고, 매니페스트의 크기와 SHA-256이 같은 파일을 씁니다.
   - 아니면 `add`가 출력한 `gh release upload` 명령으로 먼저 GitHub 릴리스에 올리고 `source_run_id`는 비웁니다.
3. 시험 실행:

   ```bash
   gh workflow run sifac-song-library-upload.yml --repo tagundo/elichika --ref <브랜치> \
     -f branch=<브랜치> -f manifest_sha256=<sha256sum assetdata/sifac_song_packs.json> \
     -f source_run_id=<실행 번호 또는 빈 값> -f dry_run=true
   ```

4. 같은 명령을 `-f dry_run=false`로 실행하고 Review deployments에서 승인합니다. 작업은 GitHub 릴리스에 없는 파일만 올리고
   (릴리스가 없으면 Latest가 아닌 릴리스로 만듭니다), 공개 주소에서 다시 받아 확인한 뒤, archive.org에 없는 파일만 올리고
   다시 받아 확인합니다. 같은 이름에 다른 내용이 있으면 아무것도 덮어쓰지 않고 실패합니다.

두 작업 모두 먼저 `survey` 단계에서 두 곳의 파일 목록만 읽고(내려받지 않음), 어느 한 곳에라도 없는 파일만 모으고(collect),
올리고, 다시 받아 확인합니다(fetch는 릴리스에 없던 파일, confirm은 archive.org에 없던 파일만). 두 곳에 모두 있는 파일은 목록으로만
확인합니다: GitHub 릴리스 목록의 크기(GitHub가 digest를 보여 주면 SHA-256도), archive.org 목록의 크기와 md5. 값이 다르면
아무것도 덮어쓰지 않고 실패합니다. 그래서 곡이 많아져도 러너 디스크에는 이번에 새로 올릴 파일만 놓입니다.

Android 빌드는 두 매니페스트를 Python 파일 옆에 복사합니다(`.github/workflows/android.yml`). 매니페스트를 바꾼 뒤 새 빌드를
내야 앱 목록에 반영됩니다.
