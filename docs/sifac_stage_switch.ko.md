# SIFAC MV 스테이지 바꾸기

설치한 SIFAC MV는 처음에는 곡과 함께 이식한 자기 스테이지에서 재생됩니다. 같은 곡을 다른 라이브러리 스테이지로
만든 빌드(페어 빌드)가 모든 검사를 통과했으면, 서버 관리 페이지에서 그 스테이지를 골라 바꿀 수 있습니다.
스테이지마다 같은 카메라로 찍은 썸네일이 함께 보여 서로 구별하기 쉽습니다.

## 사용자: 스테이지 고르기

1. 서버 관리 페이지(`/webui/admin`)에서 **SIFAC stages** 버튼을 누릅니다.
2. 설치한 MV마다 고를 수 있는 스테이지가 썸네일과 이름(`st011 · 011_grandcastle` 등)으로 나옵니다.
   - **Own stage**(원래 스테이지)는 MV를 설치할 때의 스테이지입니다. 언제든 이것으로 되돌릴 수 있습니다.
   - 썸네일이 없거나 받아 오지 못한 스테이지는 이름만 보입니다. 고르는 데는 지장이 없습니다.
   - **Now**는 지금 게임이 쓰는 스테이지입니다. 고른 것과 다르면 "다시 시작하면 바뀜"이 붙습니다.
3. 스테이지를 고르고 **Save**를 누른 뒤 서버를 한 번 다시 시작합니다.
   서버가 시작할 때 그 곡의 GL Android 카탈로그 행을 고른 스테이지의 빌드로 바꿉니다.
   게임은 바뀐 스테이지 파일과 Timeline을 처음 재생할 때 한 번 내려받습니다.
4. 원래대로 돌리려면 **Own stage**를 고르고 Save, 서버 재시작.

알아 둘 것:

- 보이는 스테이지는 **그 곡을 그 스테이지로 만든 빌드가 모든 검사(G-NS, G-SM, G-LIGHT, G-LEDGER, G-SIZE, G-INSTALL)를
  통과한 것**뿐이고, 지금 설치한 그 버전의 곡용이어야 합니다. 다른 버전용 빌드만 있으면 "Built for another version of this MV"로
  알려 주고 고를 수 없게 합니다(곡을 새 버전으로 다시 설치하거나 페어를 다시 빌드해야 함).
- 같은 시리즈 안에서만 바꿉니다: μ's 곡은 μ's 스테이지(st001–st019), Aqours·Saint Snow 곡은 Aqours 스테이지(st101–st112).
  원작 게임 규칙(스테이지 시리즈 검사)이라 다른 시리즈 페어는 아예 빌드되지 않습니다.
- 바꾸는 것은 GL Android 카탈로그뿐입니다. iOS 카탈로그와 masterdata, 곡 팩 파일 자체는 그대로입니다.
- 다른 스테이지로 재생 중인 곡은 Install MV / Remove MV가 거절됩니다. 먼저 Own stage로 돌리고 서버를 한 번 다시 시작하세요.
- 스테이지 파일, 링크 파일, 썸네일은 모두 archive.org → GitHub 릴리스 순서로 받아 크기와 SHA-256을 확인합니다.
  원본 게임 CDN에서는 받지 않습니다. 미리 받아 두려면 "SIFAC 스테이지 전체 받기"(`download_sifac_stages`)를 쓰면
  각 스테이지의 썸네일도 함께 받습니다(썸네일을 받지 못해도 스테이지 받기는 실패하지 않습니다).
- 지금 빌드의 스테이지 라이브러리에 링크된 페어가 없으면 "No installed MV has another stage in this build."가 나옵니다.
  (2026-12-12 기준: 매니페스트에 아직 스테이지가 없고, 실제 곡의 페어 링크도 아직 만들지 않았습니다.)

## 동작 방식 (요약)

- `assetdata/sifac_stage_library.json`의 스테이지 항목에 `link`(형식 `elichika.sifac-stage-link/1`)가 있으면, 그 안의
  곡마다 페어 빌드가 바꾸는 행(스테이지 번들 1개 + Timeline들)과 그 파일(링크 파일
  `sifacstage_<id>_<live id>_<sha256 앞 16자>.bin`)이 고정됩니다. 규칙은 `sifac_stage_links.py`와
  `assetdata/sifac_stage_links.go`가 같고, `tests/fixtures/sifac_stage_link_cases.json`이 둘을 맞춥니다.
- 선택은 `config.json` 옆 `sifac_stage_choices.json`에 저장됩니다. 서버 시작 때
  `clientdb/upgrades/sifac_stage_links.go`가 행을 바꾸고, 바꾼 내용은 GL masterdata의 `_elichika_sifac_stage_applied`에
  같은 트랜잭션으로 기록합니다. 되돌릴 때는 바꾸기 전 행을 그대로 되살리고, 그 사이 다른 도구가 바꾼 행은 건드리지 않고 알립니다.
- 스테이지에 새 버전이 나오면 예전 링크는 오래된 것(stale)이 되어 아무것도 제공하지 않습니다. 그 스테이지를 고른 곡은
  다음 시작 때 원래 스테이지로 돌아갑니다. 페어를 다시 빌드해 링크를 새로 만들어야 합니다.
- 썸네일: 스테이지 항목의 `thumbnail`(`sifacstage_<id>_thumb_<sha256 앞 16자>.png`, 크기, SHA-256).
  관리 페이지는 `sifac_stage_thumbnail?stage=<id>`로 가져오고, 서버는 스테이지 파일처럼 받아 확인해 팩 캐시 폴더에 둡니다.
  게임(`/static`)에는 내주지 않습니다.

## 메인테이너: 스테이지 추가하기

스테이지 하나를 바꿀 수 있는 스테이지로 만들려면 아래 순서로 합니다. 1–2는 port_song이 그 스테이지로 빌드하기 위한 것,
3–6은 Elichika가 그 스테이지를 내주고 고르게 하기 위한 것입니다.

1. **스테이지 레지스트리 항목** — `qa/native-mv/server/data/sifac_stage_registry.json`의 `stages`에 추가합니다.
   경로는 모두 스테이지 데이터 루트(`stageDataRoot` / `SIFAC_STAGE_DATA_ROOT`) 기준이고 모든 파일을 sha256으로 고정합니다.

   ```json
   "st014": {
    "pac": {"path": "stage/st014.pac", "sha256": "<sha256>", "source": "PS4 SIFAC stage/st014.pac"},
    "pickerStage": 1000601,
    "pickerStageNote": "The m_live_stage row whose scene the stock stage shell keeps (bg0006_01_s1).",
    "ledger": {"path": "ledgers/st014/ledger.json", "sha256": "<sha256>", "source": "<어떻게 만들었는지>"},
    "palette": "centre-member",
    "compose": {"profile": "r18c", "takeStorage": "auto"}
   }
   ```

   `sifac_stage_registry.py`가 형식을 검사합니다(`test_sifac_stage_registry.py`). 아직 원장이 없으면
   `"ledger": null`과 `"ledgerMissing": "<이유>"`를 적습니다. 이 상태에서는 `config_entry`가 그 스테이지의 port_song 빌드를
   거절합니다(P1·P12가 원장을 읽음). 스테이지 합성(`sifac_stage_compose.py`)은 원장 없이도 돌릴 수 있습니다.
   물·바다 재질의 환경 항이 0이 아닌 스테이지(예: st003, st006, st018, st106, st109, st110)는 water/sea 프로그램이 아직
   없어서 합성이 거절합니다(`stage_environment_programs.WATER_REFUSAL`, D02 임시 규칙).
2. **스테이지 원장(ledger)** — 그 스테이지에서 처리하지 못한 원본 레코드를 분류한 `ledgers/stNNN/ledger.json`.
   st011 원장은 Daring(0510) 원장 생성기의 stage-swap 모드로 만들었습니다(레코드 663개). 생성기 입력은 그 스테이지에서
   한 곡의 prepare_stage 영수증, 모션 요약, 큐 표와 손으로 쓴 결정 파일입니다. 생성기는 아직 이 저장소에 커밋되어 있지
   않습니다. st101은 Aqours·Saint Snow 곡이 모두 compile_cues에서 멈추고(op 201–212 유닛 명령 미연결, D15) μ's 곡은
   시리즈 검사에 걸려 원장을 만들 곡이 없습니다(레지스트리의 `ledgerMissing`).
3. **스테이지 파일과 썸네일을 라이브러리에 추가** — `docs/sifac_stage_library.ko.md` 1절과 7절.

   ```bash
   python3 -I -B qa/native-mv/server/sifac_stage_thumbnail.py --pac-dir /경로/stage \
     --noesis-tools /경로/noesis-llsifac/tools --blender /경로/blender --out ~/stage-thumbs/$(date +%Y%m%d-%H%M%S) --stage st014
   OUT=~/sifac-upload/$(date +%Y%m%d-%H%M%S)
   python3 -I sifac_stage_library.py add --out "$OUT" \
     --stage st014 014_<이름> /경로/st014-스테이지-팩 --thumbnail st014 ~/stage-thumbs/<폴더>/st014.png
   ```

4. **페어 빌드** — 링크할 곡마다 그 스테이지로 port_song을 끝까지(P11 검사까지) 돌립니다. 곡과 스테이지는 같은 시리즈여야 합니다.

   ```bash
   python3 -I -B qa/native-mv/server/port_song.py --song 0580 --stage st014 --host HOST.json WORK/0580-st014
   ```

   `WORK/0580-st014/gates.json`의 `pass`가 true이고 G-NS, G-SM, G-LIGHT, G-LEDGER, G-SIZE, G-INSTALL이 모두 통과해야 합니다.
5. **링크 만들기** — 사용자가 설치하는 그 곡 팩(자기 스테이지 빌드, `.sifasmv`)과 페어 WORK 폴더를 짝지어 줍니다.

   ```bash
   python3 -I -B qa/native-mv/server/sifac_stage_link_build.py --stage st014 \
     --song /경로/SIFAC-0580-....sifasmv WORK/0580-st014 [--song ... ...] --out ~/sifac-link/$(date +%Y%m%d-%H%M%S)
   ```

   페어가 곡과 스테이지 번들·Timeline·그 의존 행 말고 다른 것을 바꾸면 거절합니다(멤버, 피커 스테이지 등).
   거절하면 매니페스트는 그대로이고 출력 폴더도 생기지 않습니다. 성공하면 `files/`의 링크 파일을 출력된 명령대로
   archive.org와 GitHub 릴리스에 올리거나(1–3절과 같음) 업로드 워크플로(6절)를 씁니다. 업로드 워크플로는 링크 파일과
   썸네일도 스테이지 파일처럼 계획에 넣습니다.
6. 매니페스트를 확인(`python3 -I sifac_stage_library.py check`, `python3 -I sifac_stage_links.py check`)하고 커밋한 뒤
   새 Elichika 빌드를 냅니다. 사용자는 그 빌드에서 관리 페이지로 고릅니다.

## 아직 안 된 것 / 알려진 한계

- 실제 곡의 페어 링크는 아직 없습니다. 지금 검증은 합성 페어 빌드로 했습니다:
  `qa/native-mv/server/test_sifac_stage_link_build.py`가 port_song 모양의 WORK 폴더(곡 하나를 자기 스테이지, st004,
  st019로)에서 링크를 만들고 `tests/fixtures/sifac_stage_link_swap.json`을 쓰며,
  `clientdb/upgrades/sifac_stage_links_fixture_test.go`가 그 결과를 실제 SQLite 설치에 적용해 행 바꾸기와 되돌리기를 확인합니다.
- 링크 파일 이름에 곡 id가 들어가므로, 같은 스테이지를 고른 곡마다 스테이지 번들을 따로 받습니다(곡당 수십 MB).
  같은 바이트의 번들을 곡끼리 나눠 쓰는 것은 나중 일입니다.
- 썸네일은 원작 셰이더·조명·이펙트 없이 텍스처 색만으로 그립니다(무광 렌더). 구별용이지 실제 화면과 같지는 않습니다.
- 원장 생성기가 저장소에 없어서 새 스테이지 원장은 아직 손이 많이 갑니다(2단계).
