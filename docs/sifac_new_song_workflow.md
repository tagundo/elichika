# SIFAC 신곡을 SIFAS MV로 제작하는 흐름

새 곡 제작은 원본 자료 확인, 네이티브 자산 변환, 새 곡 등록, `.sifasmv` 조립으로 진행합니다.
같은 캐릭터의 바인드 모델과 같은 무대의 기본 자산은 곡 사이에서 재사용할 수 있습니다.
모션 시작 프레임, 카메라, 무대 큐와 음원은 각 곡의 원본에 맞춥니다.

## 원본과 캐릭터 프로필

Noesis의 `sifas_avatar_rig.py`로 SIFAS 캐릭터 번들의 실제 Animator에 연결된 Avatar를
리타깃용 JSON으로 내보냅니다. 캐릭터 프로필에는 이 JSON과 호환 Unity 모션 템플릿을
지정합니다. 원본 모델 폴더는 곡 사이에서 공유합니다.

```sh
python tools/sifac_anim_retarget.py --batch "$motions" --models-dir "$original_models" \
  --profiles "$cast_profiles" --song-clocks "$song_clocks" --format unity \
  --outdir "$native_motions" --plan-only
```

계획에서 모션과 원본 모델의 캐릭터 번호·이름, 본 목록, 중복 모델과 출력 경로를 확인합니다.
`song_clocks`는 SIFAC 곡 번호별 원본 프레임을 지정합니다. 예를 들어 0550의 시험 범위는
`{"0550":{"start":600,"end":7526}}`입니다. 이 시작점은 원본 AWB와 아케이드 녹화의
음원 및 카메라 컷을 비교해 구했습니다. 스코어 리드 3664ms는 무대 큐와 입 모양을
계산하는 데 사용합니다. 계획을 검토한 뒤 Blender에서 `--plan-only`를 떼고 변환합니다.

## 음원, 카메라와 무대

- `prepare_sifac_song_audio.py`는 원본 AWB와 채널 1 SCD 또는 스코어 PAC를 읽어
  새 SIFAS ACB/AWB를 만듭니다. 출력 영수증의 실제 음원 길이와 템포를 사용합니다.
- `prepare_sifac_solo_timeline.py`는 호환 GL Android 솔로 Timeline에 원본 BSCAM,
  입 모양, 안무 길이를 연결합니다. 기존 검증에 사용한 12035 솔로 템플릿 계열을 받습니다.
  Noesis `tools/sifac_lip_sync.py export`에서 만든 `--lip-plan`을 지정하면 곡쌍에서
  검증한 립싱크 강도를 함께 기록합니다. 계획은 같은 가사 BTLB, 출연자, 스코어 시작점과
  실측 음원 길이에 연결됩니다. 버전 3 계획은 같은 원본 입 모양이 정확히 이어지는
  곳의 전환 경계도 지정할 수 있습니다. Noesis에서 같은 곡 순정 참조에 `--repeat-joins`를
  쓰거나, 연속 모프 얼굴을 원본 영상과 비교한 경우 `--repeat-join-evidence`를 사용합니다.
  일반 가져오기는 기존 강도와 전환을 사용합니다.
- `sifac_0540_stage.py`에는 호환 무대용 `--stage-pac`, `--stage-timeline`, `--score`,
  `--duration`이 있습니다. 원본 무대 모델과 각 곡의 큐를 별도로 지정합니다.

무대 효과는 원본 타임라인의 그룹 번호를 stage PAC의 GMK 정의와 맞춰 연결합니다.
애니메이션·재질, 레이저, 스포트라이트 등 이미 지원하는 종류에 이 경로를 사용합니다.
새로운 효과와 무대 트랙은 사전 계획에서 따로 확인합니다.

캐릭터 조명은 패키지 조립 시 무대 PAC의 조명 그룹 2에서 읽습니다. 환경광은 원본 엔진
타임라인의 `LiveMemberAmbientTrack`에 연결합니다. `--shared-directional`을 지정하면
Android 3D 무대의 원본 엔진이 해당 곡의 무대에 저장된 방향광을 재생 시점에 선택한 의상과
얼굴에 연결합니다. 독립 SIFAS 프로필은 방향광의 색을 네이티브 환경광에 반영합니다.
결과에는 원본 무대 해시와 프로필별 조명 적용 방식이 기록됩니다.

```sh
PYTHONPATH="$modtools" SIFAC_TOOLS_DIR="$noesis/tools" \
  python qa/native-mv/server/plan_sifac_stage_effects.py \
  --stage-pac "$stage_pac" --stage-timeline "$stage_btlb" \
  --score "$score" --duration "$duration"
```

계획은 그룹과 정의의 연결 상태를 확인합니다. 실제 빌드는 본·재질·이펙트 에셋까지
해결해야 합니다. 0550에서는 일반 그룹 명령 16개가 원본 정의에 연결됐고,
`fireFlowerF` 두 곳과 별도 제어 트랙이 추가 확인 대상으로 남았습니다.

## 새 곡 패키지

새 곡 ID, 정확한 캐스트, 네이티브 타임라인과 무대 의존성을 등록한 각 GL Android
데이터 루트를 준비합니다. 3D 무대용 fixture에 stage-motion 패킷이 있으면 채널을 보존하며
공통 조명 형식으로 변환합니다. 정적인 무대는 `--duration`에 실측 재생 시간을 넘기면
조명 전용 패킷을 만들 수 있습니다. 독립 클라이언트는 Unity Timeline에서 무대 모션을 재생합니다.

```sh
python qa/native-mv/server/build_mv_song_pack.py \
  --stock "$stock_root" --editor "$editor_fixture" --standalone "$standalone_fixture" \
  --stage-pac "$stage_pac" --modtools "$modtools" --noesis-tools "$noesis/tools" \
  --shared-directional --duration "$duration" \
  --nodescale-source-travel "$source_travel_json" \
  --live-id "$allocated_live_id" --output "$destination.sifasmv"
```

무대 변환에 사용한 PAC을 지정하면 원본에 들어 있는 환경광과 방향광을 조립합니다.
호환 셰이더는 GL Android 카탈로그에서 찾습니다. 기존 패키지 캐시를 사용할 때는
`--asset-pack-root`로 해당 경로를 지정할 수 있습니다. Android 3D 무대의 공통 방향광을
사용하려면 stage-motion 형식 5를 지원하는 Elichika 빌드가 필요합니다.

팩은 임시 이름으로 먼저 쓰고, 노드 스케일링 게이트를 통과한 뒤에만 결과 이름을 받습니다.
게이트는 `qa/native-mv/server/nodescale_safe.py`이고, `sifac_pack_gate.py`가 모든 팩 작성
경로에서 호출합니다. 위반이 하나라도 있으면 빌드가 실패하고 결과 파일은 남지 않습니다.
몸 클립의 이동은 `Reference/Move`에 있어야 하고, `Hips_Position`의 X/Z는 상수여야 합니다.
한 캐릭터의 Move 값으로 나눈 이동도 실패합니다. 모든 몸 클립은 나누지 않은 이동이라는 증명이
있어야 하고, 증명이 없으면 빌드가 실패합니다(기본값). 증명은 다음 중 하나입니다.

- `--nodescale-source-travel`: 변환 원본의 루트 모션 JSON `{"clips": {"<클립 이름>": [[x, y, z], ...]}}`.
  noesis `sifac_anim_retarget`가 각 `.anim` 옆에 쓰는 `CLIP.source-root.json`을
  `sifac_anim_to_bundle.source_travel_on_grid(read_source_root(...), 프레임 수)`로 클립의 60 Hz
  프레임 격자에 옮긴 값입니다.
- `--nodescale-reference`: 비교할 팩. 그 팩의 몸 클립이 이동 앵커
  (`qa/native-mv/server/data/sifac_body_travel_anchors.json`, 원본과 대조해 증명된 몸 클립)일
  때만 증명이 됩니다.
- 몸 클립 자체가 이동 앵커와 바이트 단위로 같은 경우.

기존 팩에서 만드는 개정판과 점검표 추가는 입력 팩과 비교하고, 그 입력 팩의 몸 클립도 이동
앵커여야 합니다. 입력 팩에 이미 나눗셈이 숨어 있으면 출력과 입력이 같아도 실패합니다.
새로 증명한 몸 클립(새 곡, 새 개정판)은 증명 근거와 함께 앵커 목록에 추가합니다.
무대 캐리어로 공연자 조명을 넣은 팩은 의상(suit)을 하나도 소유할 수 없습니다. 멤버는 자기
의상을 입고, 그 의상의 node scaling이 그대로 적용됩니다.
이전 판이 가진 의상을 새 판이 없애면(예: 0540 R29, 0550 R6의 자리 의상 복제 폐기) 대상
프로필에 `"requires": ["retired-costume-repair/1"]`을 넣어야 게이트를 통과합니다. 이 기능을
아는 설치기는 모든 곡의 MV 덱, 라이브 덱, 홈 의상, 마지막 플레이 덱에 저장된 그 의상을 원래
의상(없으면 멤버의 첫 의상)으로 바꾸고 소유 기록을 지웁니다. 둘 다 없는 플레이어가 있으면
아무것도 바꾸지 않고 설치를 멈춥니다. 이 기능이 없는 이전 설치기는 "The MV target is
incomplete."로 설치를 거부하고 아무것도 바꾸지 않습니다.
`--balanced-directional`은 곡 전용 의상 복제를 만들므로 `--test-only-slot-costume-clones`를
함께 줄 때만 시험용으로 동작합니다.

이 명령은 새 곡의 카탈로그 변경과 해당 파일을 묶습니다. 원래 SIFAS의 2D 곡은
별도 곡으로 유지할 수 있습니다. 최종 후보를 3D 무대의 원본 엔진에서 열어 확인하고,
독립 SIFAS 대상은 같은 패키지로 시작부터 곡 선택 복귀까지 검증합니다.

0550에서는 호노카의 실제 SIFAS Avatar에 6,927프레임 모션을 변환하고, 115.41984초
음원과 카메라 57컷 및 입 모양 210개를 네이티브 자산으로 준비했습니다. 신곡 패키지
조립과 설치는 별도 새 슬롯 fixture에서 검증했습니다. 0550의 완성 무대는 효과 연결과
원본 엔진 재생 확인을 거쳐야 합니다.

## iOS 클라이언트의 무대 큐 자료

iOS 클라이언트는 SIFAC 곡의 무대 큐를 앱 번들 대신 서버의 `sifac-runtime` 폴더에서 읽습니다.
통합형 IPA와 Mac 앱은 필요한 파일을 앱에 담고 있어, 시작할 때와 곡이나 무대를 바꾼 뒤에
설치된 masterdata에 맞춰 자동으로 게시합니다. 단독형 IPA는 게임 서버 주소에서 이를 내려받습니다.
PC나 Docker 서버는 `ci/prepare_sifac.py`가 만든 `sifac-runtime.zip`으로 한 번 게시합니다.

```sh
python3 ci/prepare_sifac.py --client 351b4fa6….sifasmv --output sifac
python3 sifac_runtime_data.py publish --root <서버 폴더> --source sifac/sifac-runtime.zip
```

그 뒤 관리 화면에서 설치 작업이 끝날 때마다 새 무대 배정이 자동으로 반영됩니다. 게임이 읽은 무대와
게시된 무대가 다르면 클라이언트는 추측하지 않고 그 곡의 큐를 사용하지 않습니다.

## 3D 무대의 SIFAC 변환 점검표

완성한 GL Android 팩에 원본의 무대 큐와 검증 시점을 넣을 수 있습니다. 먼저 원본 PAC,
BTLB와 곡 스코어로 점검표 초안을 만듭니다. `target`은 검토할 `editor` 또는 `standalone`
프로필입니다.

```sh
SIFAC_TOOLS_DIR="$noesis/tools" python qa/native-mv/server/build_sifac_stage_review.py \
  "$package" --target "$target" --stage "$stage_id" --modtools "$modtools" \
  --stage-pac "$stage_pac" --stage-timeline "$stage_btlb" --score "$score" \
  --duration "$duration" > "$stage_review"
python qa/native-mv/server/add_sifac_stage_review.py \
  "$package" "$stage_review" "$reviewed_package" --target "$target"
```

초안은 원본에서 읽은 큐를 표시합니다. 실제 변환 결과를 확인한 항목은 `state`를 `bound`로
바꾸고 대상 본·재질 등을 `target`에 기록합니다. 추가 검증 시점은 항목의 시간 범위 안에서
`checkpoints`에 넣습니다. GLES3 테스트 렌더와 실제 원본 엔진에서 확인한 프레임은 각각
`gles3`, `native` 근거로 기록합니다. 기존 에셋과 카탈로그는 이 과정에서 그대로 보존됩니다.

점검표를 포함한 팩을 설치하고 게임 MV에서 곡을 불러오면 3D 무대에 **SIFAC 변환 점검표**가
표시됩니다. 효과의 시간 버튼을 누르면 지원되는 기기에서 원본 엔진의 해당 시각으로 이동합니다.

## 전광판 샘플링 복원

원본 이펙트 텍스처와 무대의 전광판 슬롯이 모두 점 샘플링을 쓰는 경우,
가져온 Android 무대의 전광판 머티리얼을 원본 중간 렌더 타깃 크기에 맞춥니다.
예를 들어 Daring의 사이버 무대는 960×540을 사용합니다.

```sh
python qa/native-mv/server/stage_monitor_sampling.py "$stage" "$revised_stage" \
  --material mon_001_mt --material mon_002_mt --target 960 540
```

수정된 머티리얼은 중간 화면의 픽셀 중심에서 입자 합성을 계산하고,
원본 아틀라스 셀 경계 안에서 가까운 텍셀을 읽습니다. 조립 전에 출력 보고서에서
선택한 머티리얼의 GLES3 프로그램만 바뀌었는지 확인합니다.
