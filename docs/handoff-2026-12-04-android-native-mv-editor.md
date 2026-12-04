# Elichika Android 원본 MV 편집 인수인계

작성일 2026-12-04 UTC. 저장소는 `tagundo/elichika`이고, 웹 편집기 서브모듈은 `tagundo/SIFAS-MODDING-HELPING-TOOLS`다. 이 문서는 Android 원본 MV 실시간 편집 작업과 2026-12-04 클라우드 연결 중단 시점의 코드 보존 상태를 기록한다. 각 Actions 링크에서 이후 결과를 다시 확인할 수 있다.

## 가장 먼저 알아야 할 상태

- 사용자 요구는 SIFAS를 별도 설치하거나 원본 화면으로 전환하지 않고 **Elichika APK 자체의 3D MV 편집기에서 원본 Unity 화면을 보면서 타임라인을 편집**하는 것이다. 타임라인, 편집 도구, 원본 화면은 하나의 앱 창에 있어야 한다. PlayCover GL·JP와 통합 IPA도 이전에 요청됐으며, 이번 장의 실제 러닝타임 증거는 Android GL이다.
- 일반 Android 설치본의 원본 MV 편집 기능은 아직 배포 전이다. 아래 증거는 GitHub Actions의 ARM64 Android에서 실행한 **실제 Unity 및 실제 편집기** 시험이다. 사용한 GL 샘플은 live `12035`, asset `1203503`, stage `1000601`이다. 다른 곡·기기·Android JP와 Apple 전체 기능은 이 시험의 범위 밖이다.
- **같은 APK 안의 Unity 워커에서 원본 프레임이 떴다.** 두 번째 워커 시험에서 편집기와 다른 PID로 원본 프레임을 표시했고, ADB로 편집기 재생 버튼을 실제 터치해 일시정지와 재개를 확인했다. 24초 탐색도 원본 재생·음악 시계에 반영됐다. 이어진 창 포커스 검사에서 시험이 중단됐으므로 닫기·재열기·워커 손실 복구는 후속 시험이 필요하다. [워커 시험](https://github.com/tagundo/elichika/actions/runs/47297326458)
- **실제 편집기에서 Camera1 화각 변경·Undo·Redo가 원본 Unity 투영에 반영됐다.** 기존 Android 호스트에서 미리보기 닫기 후 앱 종료가 재현돼 실행 전체는 실패로 표시된다. 편집 결과는 닫기 전에 별도로 저장됐다. [Camera1 편집 시험](https://github.com/tagundo/elichika/actions/runs/47297348346)
- **별도 루프백 포트 연결을 통과했다.** Android 원본 Unity가 `18463` 포트의 시험 서버로 실제 로그인하고 1280×720 첫 프레임과 음악 진행을 확인했다. 일반 앱이 자체적으로 전용 서버·계정을 준비하는 Go 통합은 별도 작업이다. [전용 포트 시험](https://github.com/tagundo/elichika/actions/runs/47297495100)

## GitHub에 보존한 기준점

아래 브랜치는 독립적으로 만든 검증 후보를 포함한다. 필요한 변경끼리 통합한 뒤 같은 APK로 최종 검증해야 한다.

| 항목 | 원격 기준점 | 용도 |
| --- | --- | --- |
| Android 현재 통합 작업 | `codex/native-mv-editor-web-recovery` · `13d59920c29064379ec04c1f9214e45cb644ec3a` | 이전 호스트 재사용, 같은 앱 워커 초기 구현, 웹 셰이더 후보 및 전용 루프백 포트 QA. [브랜치](https://github.com/tagundo/elichika/tree/codex/native-mv-editor-web-recovery) |
| 같은 앱 워커 시작 수정 | `codex/native-mv-worker-measured-start` · `c566da4591808a967a4f57b0d0f0bb428f99e11a` · 시험 트리거 `246eb6eacea591af0a7442e1fb9f6fe05f6e7e13` | 실제 프레임과 터치를 확인한 소스. `d841ea3`에서 부모 레이아웃 순회가 끝난 뒤 자식 배치를 실행하고, `c566da4`에서 연결·가시성·크기 확인 후 시작하도록 수정. [소스](https://github.com/tagundo/elichika/tree/codex/native-mv-worker-measured-start) |
| 워커 전용 계정 재로그인 | `codex/native-mv-worker-retained-account` · `6c03629378dbd39c6514380d21f7e2fc62532b98` | 원본 Unity가 이미 저장한 동일 계정 ID와 키를 확인한 뒤 기존 인증 카운트를 사용하는 후보. SDK 빌드 및 실제 재열기 검증이 남았다. [소스](https://github.com/tagundo/elichika/commit/6c03629378dbd39c6514380d21f7e2fc62532b98) |
| 실제 편집기 Camera1 복구 | `codex/native-mv-live-camera-recovery-qa` · `04909418539a9efc2ff70b0cf1f6005ed0128900` · 시험 트리거 `8f96239a1eb052c0594a6ca9111cc609e67a7e3a` | Android 편집기에서 검증한 현재 Camera1 구현. [소스](https://github.com/tagundo/elichika/tree/codex/native-mv-live-camera-recovery-qa) |
| 카메라 직접 원본 엔진 증거 | `codex/native-mv-camera-fov-slot-qa` · `448a1c8d0c451cd0bac3bb9c2c1398f3da3db5ac` | 좁은 범위의 원본 카메라 setter와 복원 검증. [소스](https://github.com/tagundo/elichika/commit/448a1c8d0c451cd0bac3bb9c2c1398f3da3db5ac) |
| 일시정지 화면 및 품질 | `codex/native-mv-preview-quality-read-override` · `f3dd7a80f25ad4d97fdfe142090bdbebf883d303` | 저장 없이 품질 적용, 원본 Floor 파티클 샘플링, 일시정지 중 원본 카메라 갱신을 조합한 실제 검증. [소스](https://github.com/tagundo/elichika/commit/f3dd7a80f25ad4d97fdfe142090bdbebf883d303) |
| 품질 UI와 워커 연결 | `codex/native-mv-worker-quality` · `a4b47778908a44776a9afdd5d4f4b81916825ac5` | 옵션을 켠 빌드와 끈 빌드 모두 컴파일했다. 실제 워커로 전달하는 전체 시험은 미실행. [소스](https://github.com/tagundo/elichika/commit/a4b47778908a44776a9afdd5d4f4b81916825ac5) |
| 16KB 네이티브 라이브러리 | `codex/native-mv-editor-android` · `599af0444239b90e00e7692815818421a46f5e4b` | `qa/native-mv/page-compat/relayout.py`, 원본 런타임 APK 조합 QA, 실제 4KB·16KB Android 링커 검사. [브랜치](https://github.com/tagundo/elichika/tree/codex/native-mv-editor-android) |
| ModTools 웹 편집기 | `codex/native-mv-transport-ui` · `a0cf4e6c9240f1cc18a9d6d001db63b4fb407e94` | `c076b06`에서 닫기 응답 후 웹 렌더러 전환과 편집 큐, `522b3cf`에서 기존 품질 조절 UI 연동, `a0cf4e6`에서 Android 3D MV 입안 재질 호환 후보. Elichika `9f77cdd`가 이 gitlink를 사용한다. [ModTools 브랜치](https://github.com/tagundo/SIFAS-MODDING-HELPING-TOOLS/tree/codex/native-mv-transport-ui) |

## 실제 Android 검증과 해석

### 같은 APK의 원본 화면과 터치

원본 Unity를 같은 APK·같은 UID의 비공개 `:original_mv` 프로세스에서 실행한다. `OriginalMvWorkerActivity`는 같은 태스크의 투명 창을 사용해 편집기가 보고한 미리보기 사각형에만 원본 `SurfaceView`를 배치한다. 편집기와의 통신은 타입을 제한한 Messenger와 세션 토큰을 사용한다. 편집 문서와 프로젝트는 MainActivity에 있다. 초기 private VirtualDisplay 방식은 AOSP의 첫 Activity 배치 제약 때문에 현재 경로에서 제외됐다.

최초 시험 `47294387654`에서는 워커가 사각형을 받았지만 Unity 초기화 전 레이아웃에서 정체됐다. 수정 뒤 `47297326458`에서 편집기 PID 1919와 워커 PID 2556이 같은 태스크에서 실행됐다. 워커와 편집기가 모두 **752×168** 첫 프레임을 기록했다. 실제 Android 터치 이벤트가 웹 편집기의 재생 버튼에 전달됐고, 원본 엔진은 정지·24초 탐색·재개를 응답했다. 검증 끝부분의 `mCurrentFocus` 검사에서 `The original editor window lost focus behind its Unity output`로 중단됐다. 이 때문에 정상 닫기, 같은 문서 재열기, 워커만 종료한 뒤 복구하는 검사는 실행되지 않았다.

`editor-transport-failure.json`의 `originalFrame`은 실패 진단이 편집기 PID 로그를 기준으로 집계해 `false`로 나올 수 있다. 워커와 편집기의 개별 첫 프레임 로그 및 실제 native transport 기록을 함께 본다. 다음 시험에서는 터치와 키보드 입력, 앱 전환, 태스크 노출을 확인해 **QA의 포커스 판정이 부적절한지 실제 입력 문제가 있는지** 구분한다. [최초 실패](https://github.com/tagundo/elichika/actions/runs/47294387654) · [수정 후 검증](https://github.com/tagundo/elichika/actions/runs/47297326458) · [수정 후 증거 ZIP](https://github.com/tagundo/elichika/actions/runs/47297326458/artifacts/15823362644)

### Camera1 화각 실시간 편집

실제 앱의 Camera1 `0_442` 구간은 0초부터 약 7.366667초까지다. 실제 편집기 화각 보정 입력을 바꾸고 안전한 타입의 타임라인 패킷을 보내 원본 카메라에 적용했다. 6.100초 정지 화면에서 화각이 28.072487°에서 30.072487°로 바뀌었고 원본 투영 행렬의 Y 값이 4.000000에서 3.722630으로 바뀌었다. 7.717초의 다른 샷에는 덮어쓰지 않았다. Undo에서 28.072487°로 돌아왔고 Redo에서 재적용됐다. 원본 클립과 프로젝트 내보내기를 영구 수정한 검증은 아니다.

최초 편집기 시험 `47295992311`은 기기에 없는 선택적 그래프 열거 함수와 정지 시 원본 카메라 비활성 상태에서 막혔다. 복구본은 검증된 generic binding, Animator 계층, 실제 활성 카메라 확인을 사용하고 해당 Android 런타임에 없는 열거만 생략한다. 타임라인과 음악 시계가 정지했음을 확인한 뒤 원본 카메라만 다시 그리게 한다. 회복 시험에서 이 경로를 통과했고, 기존 웹 렌더러로 돌아오는 과정에서 별도로 앱 PID가 사라졌다. [첫 시험](https://github.com/tagundo/elichika/actions/runs/47295992311) · [실제 편집 성공 및 닫기 실패](https://github.com/tagundo/elichika/actions/runs/47297348346) · [직접 Unity 투영 검증](https://github.com/tagundo/elichika/actions/runs/47292306969)

### Floor 효과 및 정지 중 화면 갱신

1. 낮은 품질에서는 원본 Unity가 무대 효과 트랙을 음소거했다. 고품질 10에서는 실제 재생 중 원본 파티클 시스템 24개 및 보이는 파티클 23개가 확인됐다. 기존 품질 값을 저장 파일에 쓰지 않고 해당 원본 로드에만 적용한 경로도 검증했다. [고품질 원본 결과](https://github.com/tagundo/elichika/actions/runs/47292302198) · [설정 미기록 검증](https://github.com/tagundo/elichika/actions/runs/47294196337)
2. 원본 일시정지에서는 음악과 타임라인을 멈추는 것 외에 카메라가 이전 프레임을 상단 텍스처로 계속 보여 줬다. 정지한 시각에 파티클을 복원해도 이 상태에서는 픽셀이 바뀌지 않았다. `47293625835`의 752×168 캡처는 기존 시각과 새 시각 각각에서 편집 전·이동·Undo 픽셀이 모두 동일했다. [정지·파티클 단독 시험](https://github.com/tagundo/elichika/actions/runs/47293625835)
3. `f3dd7a8`은 원본 카메라 관리자의 다시 그리기 동작을 호출하고, Director와 CRI 음악의 정지 상태와 시계 값이 유지됨을 확인한다. `47295688166`에서 기존 18.957초 시각의 이동·Undo 픽셀 검사를 통과했다. 9.140초 새 위치에서는 Unity가 보이는 파티클 16개를 기록했으나 캡처 픽셀 기준을 통과하지 못했다. 두 곳 모두 화면으로 검증됐다고 기록하면 안 된다. [일시정지 결합 시험](https://github.com/tagundo/elichika/actions/runs/47295688166) · [증거 ZIP](https://github.com/tagundo/elichika/actions/runs/47295688166/artifacts/15820674843)

다음 Floor 검증에서는 원본과 이동본의 샘플이 각각 상대편 구간 바깥에 있어야 하고, 카메라가 바닥을 프레이밍하는 시각을 사용해야 한다. 기존 정확한 효과 구간은 약 18.316667–21.833333초이고 다음 stock Floor 이벤트는 26.166667초다. 유력한 후속 시험은 시작을 21.560초로 옮기고 약 22.200333초를 샘플링하는 것이다. 같은 클립 나이를 비교하고 이동본의 종료가 다음 이벤트 전에 오도록 한다. 해당 시점 카메라 프레이밍은 미확인이다. `editor_live_floor_qa.py`의 `TARGET_START`, `editor_floor_render_qa.py`의 `NEW_TIME`, `native-mv-runtime.yml`의 시각 검증을 함께 갱신한다. 차이가 없으면 픽셀 기준을 낮추기 전에 카메라와 효과의 실제 화면 범위를 확인한다.

### 웹 미리보기 종료 충돌

Unity를 한 번도 로드하지 않은 대조군에서 동일한 GL 무대를 정상 웹 경로로 열어도 앱이 종료됐다. Android WebView Chromium의 그래픽 스레드에서 ANGLE 셰이더 컴파일러가 충돌했다. Unity만 분리해도 이 웹 렌더링 문제가 남는다. 실제 장면 전체의 AA나 WebGL2를 끄는 대신, Android 앱의 MV에서만 입안 재질의 깊이 계산을 기본 방식으로 쓰는 ModTools 후보 `a0cf4e6`이 있다. Chromium 회귀 검사는 통과했다. 실제 Android 웹 단독 검증은 별도 Actions에서 확인한다. [Unity 없는 실제 재현](https://github.com/tagundo/elichika/actions/runs/47292552501) · [후보 Android 검증](https://github.com/tagundo/elichika/actions/runs/47294906071)

`c076b06`의 닫기 확인 절차는 원본 응답을 받거나 실제 닫힌 상태를 확인한 뒤 웹 미리보기를 올린다. 보류 편집은 순서대로 전송하고, 엔진 연결이 끊겨도 열린 프로젝트와 Undo 상태를 보호한다. 기존 닫기 후보에서 Unity pause·Surface 숨기기·응답 송신이 완료된 뒤 웹 전환 쪽에서 종료되는 순서가 관찰됐다. `47294906071`이 웹 단독에서 통과하면 같은 gitlink를 쓴 앱으로 원본→웹 전환·같은 편집 문서·워커 재열기를 연이어 검사한다.

### 전용 포트, 일반 APK 계정 준비, 16KB

Android 제품에는 기본 Elichika 서버나 사용자의 기존 게임 계정을 수정하지 않고 앱 내부에서 원본 플레이어를 시작할 전용 준비 경로가 필요하다. `90359d1`에서 선택한 전용 포트 QA는 첫 실행에서 managed string 참조를 잘못 전달해 원본 getter 확인에 실패했다. `0808455a9f0a32da99879848ecd92327568da1ae`에서 참조를 직접 전달하도록 수정했고, `47297495100`으로 **포트 18463, 실제 로그인 HTTP 200, 원본 음악·타임라인 진행, 1280×720 프레임**을 확인했다. 이 시험은 외부 시험 픽스처를 ADB reverse로 연결했다. Android 앱 자체의 전용 서버 실행·계정 준비를 검증한 결과는 아니다. [실패한 첫 시험](https://github.com/tagundo/elichika/actions/runs/47296400954) · [통과한 포트 시험](https://github.com/tagundo/elichika/actions/runs/47297495100)

정확한 GL 공급본의 호환되지 않던 원본 ELF 7개를 실행 코드와 메모리 보호 배치를 보존하며 재배치했다. 기존 APK 검사에서 118개 네이티브 파일이 모두 통과했고 실제 Android Bionic 16KB 환경에서 재배치한 7개가 로드됐다. 4KB Android에서 재배치본과 실제 원본 MV 재생도 성공했다. **16KB Android에서 전체 Unity 프레임워크와 MV 화면 재생**은 아직 별도 검증이 필요하다. [16KB 실제 링커](https://github.com/tagundo/elichika/actions/runs/47290888021) · [4KB Android 원본 MV와 APK 검사](https://github.com/tagundo/elichika/actions/runs/47290126344)

## 클라우드 연결 및 로컬 초안 복구

약 08:20 UTC부터 기존 Cloud 환경의 상태는 provider 기준 running, 연결은 offline이었다. 셸 복구가 시간 초과돼 로컬 파일을 다시 확인할 수 없었다. 위 GitHub 브랜치와 이미 시작한 Actions는 연결과 독립적으로 남아 있다. 작업환경을 지우거나 재생성한 기록은 없다. 재접속되면 현재 파일과 `git status`를 먼저 확인해 미커밋 작업을 보존한다.

| 기존 경로 | 용도 |
| --- | --- |
| `/tmp/elichika-native-mv-web-recovery` | Elichika 통합 작업. 연결 이후 GitHub connector로 푸시한 포트 수정 및 후속 QA 커밋이 있어 로컬보다 원격이 앞설 수 있다. |
| `/dev/shm/elichika-native-editor-android` | Android 실시간 편집 초기 QA와 16KB 소스. |
| `/tmp/elichika-native-mv-transport-ui` | ModTools 웹 편집기 별도 체크아웃. |
| `/tmp/elichika-native-mv-private-preview` | 일반 APK용 전용 Go 서버 초안. 연결 중단 직전 GitHub 푸시를 확인하지 못한 부분이다. |
| `/tmp/elichika-worker-measure-start`, `/tmp/elichika-worker-retained-login` | 워커 배치와 재로그인 작업. 대응 변경은 위 원격 브랜치에 보존했다. |
| `/workspace/scratch/sifas-delivery-20261127/workflow-android/LLAS_GL_FOVMOD_2026.11.27.1.apk` | 버전 고정 GL 원본 공급 APK의 이전 로컬 경로. CI의 공급본은 `sifas-client-v2026.12.03.2` 릴리스에서 가져오고 조합기가 SHA를 검증한다. |

Go 초안이 있는 기존 Cloud 상태로 돌아갈 수 있으면, 빌드 전에도 소스 후보를 검토용 원격 브랜치에 먼저 커밋한다. 기존 소스를 복구할 수 없을 때의 확인된 설계는 아래와 같다.

- `libelichika.so native-mv-preview` 명령은 앱의 전용 0700 작업 폴더에서 실행한다. 기존 사용자 서버와 DB는 그대로 관리한다. 환경 `ELICHIKA_MV_PREVIEW_ROOT`와 실제 cwd가 일치하는지 확인하고, 소유권 표시 없는 기존 DB·심볼릭 링크를 DB 초기화 전에 거부한다. 앱 소유 전용 데이터에 기존 DB 유지보수 잠금을 적용한다.
- 첫 실행에서는 기존 Go 계정 생성 로직과 세션 저장소를 사용해 전용 계정을 만든다. 전용 소유권 파일 `native-mv-profile.bin`은 ASCII `ELMVPR01` 8바이트와 big-endian int32 UID다. 이후 같은 전용 계정을 재사용한다. Unity 쪽 원본 `UserKey.SetIDPW`는 PlayerPrefs에 계정을 저장하므로 매번 다른 계정을 넣으면 다음 워커가 시작을 거부할 수 있다.
- 서버는 `127.0.0.1:0`에서 열고 앱이 생성한 매번 다른 `ELICHIKA_READY_TOKEN`으로 기존 준비 확인 메커니즘을 사용한다. `native-mv-handoff.bin`은 0600으로 원자적으로 전달하며 정확히 52바이트다. `ELMV0001` 8바이트, big-endian uint32 포트, int32 UID, int32 인증 카운트, 32바이트 키 순이다. 최초는 카운트 0, 이후 계정이 인증됐다면 초안의 반복 프로토콜은 카운트 -1 및 0으로 채운 키다. 일반 재열기에서 이 -1 분기는 **Android와 네이티브 양쪽에 아직 연결하고 확인해야 한다**. 지금 원격의 `6c03629` 후보는 미리 제공된 정확한 계정과 저장 키가 일치하는 반복 **시험**의 소스다.
- 앱은 소유한 자식 프로세스 및 준비 응답을 확인한 뒤 비공개 파일을 읽고 지운다. 네이티브에는 지정된 IPv4 루프백 포트와 필요한 자격만 넘기고 버퍼를 지운다. 참가자 자격이나 토큰은 로그, 자바스크립트, Intent, 공개 HTTP 응답에 넣지 않는다. 전용 Go 경로에서 WebUI·관리 기능은 열 필요가 없다.
- 기존 CDN 캐시를 재사용할 수 있다. 일반 초기화에서 양 지역 DB에 마이그레이션을 적용하므로 일반 앱 DB를 미리보기 쪽에 심볼릭 링크하거나 하드링크하면 안 된다. 이전에 확인한 설치 자산은 약 823 MiB라서 매번 전체 복사하는 방식도 피해야 한다. 기존 준비 데이터를 읽기 전용으로 공유할 수 있는 범위와 전용 쓰기 영역의 경계를 검증한 뒤 초기 복사 비용을 줄인다.
- Go 초안은 기존 Cloud에서 단일 스레드 빌드와 실제 서명된 로그인·반복 계정·CDN 팩 GET 검증을 하려던 상태였다. 그 결과는 아직 없다. 포트 18463의 Unity QA 통과만으로 일반 APK 전용 Go 경로까지 통과했다고 판단하면 안 된다.

## 다음 세션에서 진행할 순서

1. **원격부터 확보한다.** 아래 명령은 새 체크아웃 또는 원격 접근이 복구된 후 사용한다. 기존 작업공간에서는 우선 상태를 확인하고, 테스트 후보를 선택할 때 로컬 수정이 있는 브랜치를 덮어쓰지 않는다. 공식 릴리스 태그는 이 작업의 검증에 필요하지 않다.

```bash
git status --short --branch
git fetch origin
git log -1 --oneline origin/codex/native-mv-editor-web-recovery
git log -1 --oneline origin/codex/native-mv-worker-measured-start
git log -1 --oneline origin/codex/native-mv-live-camera-recovery-qa

gh run view 47294906071 -R tagundo/elichika --json status,conclusion,jobs
gh run view 47297326458 -R tagundo/elichika --json status,conclusion,jobs
gh run view 47297348346 -R tagundo/elichika --json status,conclusion,jobs
gh run view 47297495100 -R tagundo/elichika --json status,conclusion,jobs
```

2. **새 웹 호스트 결과부터 확인한다.** `47294906071`의 Elichika APK 빌드와 native host 컴파일은 성공했다. 이 웹 전용 실제 기기 실행을 확인하고, 실패했다면 로그에서 같은 원인과 같은 UI 재현인지 확인한다. 일반 원본 재생 도중 종료 문제가 해결됐다고 앞서 판단하지 않는다.
3. **동일 호스트에 워커 측정 수정과 재열기 시험을 통합한다.** `c566da4`의 실제 첫 프레임·터치 관측을 기준으로 포커스 검증을 해결한다. 편집기 창의 실제 입력이 정상인지 키보드·포커스·앱 전환까지 확인한다. 기존 웹 호스트를 쓰는 `47297326458` 아티팩트에는 첫 프레임과 터치 증거가 있다. 같은 문서 유지, 정상 종료, 동일 프로젝트 재열기, 워커만 종료한 뒤 프로젝트와 Undo 유지까지 이어서 검증한다. 필요하면 `6c03629`를 함께 검증한다.
4. **Camera1과 Floor 증거를 같은 후보로 모은다.** Camera1 최초 샷의 편집·Undo·Redo·구간 밖 보존은 실제 앱에서 이미 확인했다. 측정이 성공한 카메라 후보를 워커에 붙이고, 실제 화면 확인과 정상 닫기까지 반복한다. Floor는 기존과 새 시각 모두에서 실제 픽셀 비교를 통과시키고 정지 동안 Director·음악 시계가 이동하지 않는지 확인한다. 기능 광고는 검증된 트랙·원본 게임 품질과 연결한다.
5. **일반 설치 경로에서 픽스처 의존성을 제거한다.** 전용 Go 초안 복구 또는 재작성, 같은 계정 재로그인, 기존 캐시 공유, 일반 APK 설치 후 사용자의 실제 서버·계정 DB 보존을 검증한다. 별도 SIFAS 패키지 없는 설치에서 실제 원본 영상·음악과 편집 결과를 확인한다. 4KB 및 실제 16KB Android의 전체 APK, 렌더러·오디오, 정상 종료와 재열기까지 검증하고 그때 배포 여부를 판단한다.

### QA 실행 명령과 호스트 고정

`.github/workflows/android.yml`은 정상 APK를 빌드하거나 선택한 진단만 실행한다. `original_mv_editor_host_run`으로 이전 APK를 재사용할 때는 Android 앱과 ModTools gitlink가 같아야 한다. 워크플로는 이 조건을 검사한다. 동일 SHA의 소스에서 검증할 수 없으면 그 후보의 새 호스트를 먼저 빌드한다. `release_tag`는 시험 실행에서 비워 둔다.

```bash
# 측정 보정 워커 검사. 기존 호스트의 웹 수정은 별개다.
gh workflow run android.yml -R tagundo/elichika \
  --ref codex/native-mv-worker-measured-start \
  -f original_mv_editor_qa=true \
  -f original_mv_editor_host_run=47289709281 \
  -f original_mv_editor_diagnostics=isolated-editor

# 실제 3D MV 웹 경로만 검사. 현재 ModTools gitlink로 새 앱을 빌드한다.
gh workflow run android.yml -R tagundo/elichika \
  --ref codex/native-mv-editor-web-recovery \
  -f original_mv_editor_qa=true \
  -f original_mv_editor_diagnostics=web-only

# Camera1 복구 후보. 편집 근거는 닫기 시도 전에 아티팩트로 저장된다.
gh workflow run android.yml -R tagundo/elichika \
  --ref codex/native-mv-live-camera-recovery-qa \
  -f original_mv_editor_qa=true \
  -f original_mv_editor_host_run=47289709281 \
  -f original_mv_editor_diagnostics=camera-live

# 원본 정지 화면과 Floor. 품질·파티클·원본 카메라 갱신을 같이 검사한다.
gh workflow run android.yml -R tagundo/elichika \
  --ref codex/native-mv-preview-quality-read-override \
  -f original_mv_editor_qa=true \
  -f original_mv_editor_host_run=47268143088 \
  -f original_mv_editor_diagnostics=floor-quality-replay
```

클라우드가 오프라인일 때는 GitHub connector로 별도의 진단 브랜치에 push 전용 래퍼를 만들어 기존 재사용 워크플로를 실행할 수 있다. 이번에는 워커, Camera1, 전용 포트 세 경로를 그렇게 이어서 실행했다. 일반 브랜치와 릴리스 트리거를 바꿀 필요가 없다. Actions에서 실행한 원본 GL 시험은 실제 사용자 계정 대신 폐기 가능한 테스트 계정과 선택한 곡의 검증된 원본 리소스를 사용했다.

## 이전 작업과 범위

- 사용자가 첨부했던 기존 문서 이름은 `handoff-2026-12-01-followcam-onward.md`이다. 원본의 로컬 첨부 경로는 초기 대화에 있다. 이 문서는 해당 문서를 덮어쓰지 않으며, 읽을 수 없었던 항목의 상태를 새로 추정하지 않았다. [이전 작업 공간 페이지](https://chatgpt.com/space/page_5bd05d68f2008191a68341c0da030f9c)
- 이전 세션의 통합 IPA·PlayCover 자료는 같은 화면 연동의 검증 후보였다. 실제 Apple 기기 원본 MV 실시간 편집, 전체 모딩 기능 동등성, JP·GL MP4 내보내기 동등성을 이 Android 결과로 판단할 수 없다. [PlayCover GL 이전 아티팩트](https://github.com/tagundo/elichika/actions/artifacts/15809102706) · [PlayCover JP 이전 아티팩트](https://github.com/tagundo/elichika/actions/artifacts/15808539090) · [Mac 이전 아티팩트](https://github.com/tagundo/elichika/actions/artifacts/15810184064) · [통합 IPA 이전 아티팩트](https://github.com/tagundo/elichika/actions/artifacts/15815833447)
