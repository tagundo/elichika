# SIFAC 스테이지 라이브러리 올리기 (메인테이너용)

변환한 SIFAC 스테이지 팩은 APK에 넣지 않고 스테이지마다 따로 배포합니다. Elichika는 두 곳에서만 받습니다.

1. archive.org 아이템 (먼저 시도)
2. GitHub 릴리스 `tagundo/elichika` (archive.org가 실패하면)

원본 게임 CDN(`cdn_server`)에서는 절대 받지 않고, 게임을 CDN으로 보내지도 않습니다.
스테이지 목록, 크기, SHA-256은 `assetdata/sifac_stage_library.json`(매니페스트)에 고정되어 바이너리에 들어갑니다.
Android 빌드는 같은 매니페스트를 APK assets에도 복사해 확인 창에 개수와 크기를 보여 줍니다.
매니페스트를 바꾼 뒤 새 빌드를 내야 사용자에게 반영됩니다.

## 1. 업로드 폴더 만들기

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
  그래서 `"$OUT"/files/`에는 **이번에 올릴 파일만** 있습니다(`entries.json`의 `upload` 목록과 같음).
- 입력 파일은 링크하지 않고 복사합니다. 복사본을 다시 해시해 매니페스트 값과 다르면 아무것도 쓰지 않고 멈춥니다.
  복사한 뒤 원본 파일을 다시 변환해도 업로드 파일은 바뀌지 않습니다.
- 처음에는 `--archive-item`과 `--github-tag` 중 하나 이상이 필요합니다. 그다음부터는 생략하면 매니페스트 값을 그대로 씁니다.
- 새 스테이지는 버전 1, 내용이 바뀐 스테이지는 버전이 1 올라가고
  새 이름 `sifacstage_<id>_v<버전>_<sha256 앞 16자>.bin`이 생깁니다. 그대로인 스테이지는 아무것도 바뀌지 않습니다.
- 결과: `"$OUT"/files/`(올릴 파일), `SHA256SUMS`(매니페스트에 고정한 SHA-256), `entries.json`(확인용, 올리지 않음).
- 확인: `cd "$OUT"/files && sha256sum -c ../SHA256SUMS` (모두 OK여야 올립니다)
- 폴더는 다 만들어진 뒤에 한 번에 생기고, 매니페스트는 맨 마지막에 바뀝니다.
  중간에 실패하면 폴더도 생기지 않고 매니페스트도 그대로이므로 같은 명령을 다시 실행하면 됩니다.

## 2. archive.org에 올리기 (1순위)

- 아이템 ID는 한 번 정하면 바꾸지 않습니다 (예: `elichika-sifac-stages`, 소문자·숫자·`_ . -`만).
- 웹: https://archive.org/upload 에서 아이템을 만들고 `files/` 안의 파일을 폴더 없이 그대로 올립니다.
- CLI: `python3 -m pip install internetarchive` → `ia configure` →
  `ia upload elichika-sifac-stages "$OUT"/files/* --metadata="mediatype:data" --metadata="title:Elichika SIFAC stages"`
- 처리가 끝나면 `https://archive.org/download/<아이템>/<파일>`로 하나를 받아 SHA-256을 확인합니다.
- 예전 버전 파일은 지우거나 덮어쓰지 마세요. 이전 앱 빌드가 계속 그 파일을 받습니다.

## 3. GitHub 릴리스에 올리기 (2순위)

- 태그 하나(예: `sifac-stages`)를 계속 씁니다. 앱 릴리스가 Latest로 남도록 `--latest=false`를 붙입니다.
- 처음: `gh release create sifac-stages --repo tagundo/elichika --title "SIFAC stage library" --notes "Elichika가 자동으로 받는 SIFAC 스테이지 팩" --latest=false "$OUT"/files/*`
- 이후: `gh release upload sifac-stages --repo tagundo/elichika "$OUT"/files/*`
- `--clobber`는 쓰지 않습니다. 이름에 해시가 들어 있어 같은 이름은 같은 내용입니다. (파일당 2 GiB, 릴리스당 1000개 제한)
  이미 있는 이름이 하나라도 섞이면 `gh`가 전부 거부하므로, 예전 실행의 폴더를 다시 올리지 않습니다.
- 저장소에서 릴리스 불변(immutable releases)을 켜면 이미 낸 릴리스에 파일을 더할 수 없습니다.
  그때는 아래 방법으로 새 태그를 만들고 현재 파일을 모두 다시 올립니다.

## 4. 아이템이나 태그를 바꿀 때

새 아이템이나 새 태그에는 현재 매니페스트의 모든 파일이 있어야 합니다. 현재 파일을 모두 한 폴더에 받아 두고
`--relocate-files`로 넘기면 각 파일을 크기와 SHA-256으로 확인한 뒤 업로드 폴더에 함께 넣습니다.

```bash
OUT=~/sifac-upload/$(date +%Y%m%d-%H%M%S)
python3 -I sifac_stage_library.py add --out "$OUT" \
  --github-tag sifac-stages-2 --relocate-files /경로/현재-스테이지-파일들
```

(`--stage`를 함께 주면 새 스테이지도 같이 추가됩니다.) `files/`를 새 아이템이나 새 태그에 모두 올린 뒤 커밋합니다.

## 5. 매니페스트 확인과 커밋

- `python3 -I sifac_stage_library.py check` (형식, 값, 정해진 모양까지 확인)
- 손으로 고친 뒤 모양만 맞추려면: `python3 -I sifac_stage_library.py format`
- 올린 파일을 다시 받아 확인: `python3 -I sifac_stage_library.py check --files <받은 폴더>`
- archive.org와 GitHub 양쪽에 올린 **뒤에** `assetdata/sifac_stage_library.json`만 커밋합니다.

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
