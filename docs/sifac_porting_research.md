# 조사 노트 — SIFAC의 카메라·무대·이펙트를 SIFAS로

`docs/dance_live_timeline.md` §8의 요약을 뒷받침하는 **상세 조사 결과**입니다.
저장소(noesis-llsifac · SIFAS-MODDING-HELPING-TOOLS · elichika) 코드 분석과 공개
자료(LL hax 문서, GameBanana, 리버싱 저장소)를 함께 확인했습니다.

SIFAS 캐릭터의 모델과 리그를 사용하고, 외부 댄스는 그 리그에 리타깃합니다.
카메라 트랙은 편집 가능한 SIFAS 샷에 적용할 수 있습니다. 애니메이션 무대 GLB는
편집기에서 타임라인과 함께 재생할 수 있습니다. 게임에서 새 무대와 이펙트를
실행하려면 호환 Unity 번들과 타임라인 연결이 필요합니다.

---

## 1. 카메라 — 가장 현실적 (데이터)

**확인된 사실**
- SIFAS의 카메라는 독립 에셋이 아니라 **`LiveTimelineData`(라이브 타임라인) 안의
  키프레임**입니다(noesis `sifac_camera.py` 주석, elichika 문서, 그리고 커뮤니티
  근거 ↓ 모두 일치).
- SIFAC 카메라(`.bscam`/BSCM) 추출·변환은 **이미 구현**: `sifac_camera.py`가
  위치·회전·FOV를 프레임별로 샘플링해 SIFAS Y-up 공간의 JSON으로 내보냅니다(테스트
  7/7).
- **커뮤니티 선례**: GameBanana에 *"Camera LiveTimeline Solo Front/Back"* SIFAS
  모드가 존재 → 카메라 타임라인이 실제로 모딩 대상이며, 사용자가 말한 "카메라 라이브
  타임라인"이 별도 개념으로 통용됨을 확인.

3D MV에서 게임의 타임라인을 열고 편집 가능한 카메라 샷을 선택합니다. 카메라 편집기의
**카메라 트랙 불러오기**로 `mv-camera-track/1` JSON을 엽니다. 기본값은 원본 트랙의
시간을 사용하며, **샷 길이에 맞추기**를 선택하면 전체 트랙을 해당 샷 길이로 늘이거나
줄입니다. 가져온 편집은 실행 취소와 기존 타임라인 내보내기를 지원합니다.

포맷과 단위는 `modtools/webtools/core/mv_studio_camera_import.py`에 정의돼 있습니다.
기존 원본 엔진의 샷은 자신의 샘플 시간과 Unity 위치·회전·FOV 바인딩을 유지합니다.
카메라 JSON은 샷 하나를 대상으로 하므로 여러 카메라 컷은 각각 배치해야 합니다.

Noesis의 `sifac-camera/1` 출력은 `modtools`에서
`python -m webtools.tools.mv_camera_convert --help`로 변환 옵션을 확인할 수 있습니다.
소스의 좌표계, 렌즈 축, 정면 방향과 길이 단위를 선택합니다. 변환은 기록된 타임스탬프를
유지하며, 타임라인 샘플 사이에 놓인 카메라 컷은 한 샘플 간격 안에서 보간될 수 있습니다.

---

## 2. 무대(stage) — 추출 O, 재패키징 ✗(Unity 필요)

- **추출**: SIFAC 무대 지오메트리는 `sifac_convert.py --preset stages`로 **FBX+PNG**.
- **편집기 미리보기**: 내장 텍스처와 애니메이션이 있는 GLB를 무대 에셋으로 불러오면
  첫 애니메이션이 MV 시간에 맞춰 재생됩니다. 정지 상태에서 시간을 옮겨도 같은 시간의
  무대가 표시됩니다.
- **변환**: 작동하는 SIFAS 무대가 되려면 SIFAS 프리팹/셰이더/컴포넌트로 **Unity
  에디터에서 번들을 새로 빌드**해야 합니다. elichika가 커스텀 코스튬에 대해 명시한 벽과
  동일("assetbundle을 새로 빌드할 방법 없음", "UABE/UABEA로 기존 에셋 수정만").
- **마스터 스키마 미상**: `live_stage_master_id`가 가리키는 **`m_live_stage` 마스터
  테이블 정의가 elichika Go 코드에 없습니다.** 그래서 새 무대를 "정의"하긴 어렵고,
  도구는 **이미 게임이 쓰는 stage id를 재사용**(`list_existing_3d_values`)합니다.
- **등록·지정**: 완성된 SIFAS 무대 번들만 있으면 이 도구가 `live_stage_master_id`
  지정/`stage` 테이블 등록은 처리.

---

## 3. 무대 이펙트(.efx) — 가장 멀다

- **추출**: `.efx`/`.efxa`는 `live` 프리셋으로 아카이브에서 **추출만** 됩니다
  (`sifac_native.py`의 타입 매핑, `sifac_extract.py` live 프리셋).
- **파서 없음**: noesis-llsifac에 **`.efx` 구조를 해석하는 파서가 전혀 없습니다.**
  매직/필드 레이아웃 미상, 추출 후에는 raw 바이너리 블롭. → SIFAS로 변환하려면
  **포맷 역분석 + Unity 이펙트 번들 재빌드** 둘 다 필요.
- **등록·지정**: 완성된 SIFAS `stage_effect` 번들이 있으면
  `m_live_3d_asset.stage_effect_asset_path` 지정은 이 도구가 처리.

---

## 4. (참고) 입싱크·표정

- **립싱크**: 완전 검증됨. SIFAS-MODDING `live_timeline/` 5단계로 SCD→입모양(A/I/U/E/O/N),
  타임라인 필드(`m_Start`/`m_Duration`/`m_DisplayName`)가 이미 고정.
- **표정**: 별도 `member_facial`/`member_facial_animation` 번들 + 타임라인 표정 트랙.
  SCD가 `*facial*.scd`도 같은 포맷으로 다루므로 데이터는 있으나, 표정 **트랙 편집기는
  아직 없음**(카메라 주입기와 같은 TypeTree 작업 필요).

---

## 난이도 정리

| 요소 | 추출 | SIFAS 변환 | 등록·지정 | 막는 것 |
|------|:---:|:---:|:---:|------|
| 카메라 | ✅ | ✅ 편집 가능한 기존 샷의 키프레임 교체 | ✅ | 입력의 좌표계와 컷 구간을 확인해야 함 |
| 무대 | ✅ FBX | ❌ Unity 재빌드 | ✅ | `m_live_stage` 스키마 + 번들 빌드 |
| 무대이펙트 | ⚠️ raw만 | ❌ RE+Unity | ✅ | `.efx` 파서 없음 |
| 표정 | ✅ SCD | ⚠️ 트랙 편집기 필요 | ✅ | 타임라인 표정 키 필드명 |
| 립싱크 | ✅ SCD | ✅ 완료 | ✅ | — |

Love Live Radio의 SIFAC MV Viewer는 Windows에서 PC판을 재생해 영상으로 출력합니다.
골격, 카메라, 무대 트랙은 Noesis 도구가 다루며, 댄스 변환에는 SIFAS 원본 리그의
바인드 포즈와 설치 대상 클립의 경로가 필요합니다.

---

## 출처

- Love Live Radio — [SIFAC MV Viewer](https://www.loveliveradio.ca/extra/#sifac-mv-viewer)
- [Noesis SIFAC 도구](https://github.com/tagundo/noesis-llsifac/tree/2a26ecacfea9082a6e17dad010c953101ced6a58/tools)
- LL Hax Docs — SIFAS: <https://carette.codeberg.page/ll-hax-docs/sifas/> ·
  저장소 <https://codeberg.org/carette/ll-hax-docs>
- GameBanana — *Camera LiveTimeline Solo Front/Back (beta)* (SIFAS):
  <https://gamebanana.com/mods/574578>
- Francesco149 / reversing-sifas (주로 네트워크 프로토콜):
  <https://github.com/Francesco149/reversing-sifas>
- nosyrbllewe / LLASDecryptor (SIFAS DB 복호):
  <https://github.com/nosyrbllewe/LLASDecryptor>
- UABEA (Unity 에셋 번들 에디터): <https://github.com/nesrak1/UABEA>
- 저장소 내부 근거: `noesis-llsifac/tools/sifac_camera.py`,
  `noesis-llsifac/tools/sifac_native.py`(.efx 매핑),
  `SIFAS-MODDING-HELPING-TOOLS/live_timeline/`(타임라인 편집),
  `elichika/asset_manager/generic_asset.go`(자산 테이블),
  `elichika/live_install_core.py`(무대/이펙트 지정).
