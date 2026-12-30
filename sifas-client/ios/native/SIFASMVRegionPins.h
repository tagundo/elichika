#pragma once
// Every address and piece of code that the hand-written sources use directly, for the pinned Global 3.12.0
// game. SIFASMVRegionPinsJP.h is the same list for the Japanese game: ios/build/region_pins.py finds each line's
// counterpart there and proves it (region_pins.json). Change this file, then run that script.
#include <cstddef>
#include <cstdint>
constexpr uint32_t kSIFASMVRegion=1;                     // 1 Global, 2 Japanese
#define SIFASMV_REGION "GL"
#define SIFASMV_PROFILE "GL-3.12.0-offline-static"

// Game code. The names of these functions are in region_pins.json.
constexpr uintptr_t kInitializeMetadata=0x101037c34;     // fills in one metadata usage list
constexpr uintptr_t kObjectNew=0x101014950;              // il2cpp object of a class pointer
constexpr uintptr_t kClassInit=0x10102e358;              // runs a class's static constructor once
constexpr uintptr_t kClockNow=0x100a91d70;               // the clock TimeManager.Update reads
constexpr uintptr_t kParticleWake=0x100611ce4;           // ParticleSystem leaves culling
constexpr uintptr_t kTypeFromHandle=0x103b9bad0;
constexpr uintptr_t kIsInstance=0x103af6d4c;
constexpr uintptr_t kGCHandleAlloc=0x103a95ee4;
constexpr uintptr_t kGCHandleGetTarget=0x103a95da0;
constexpr uintptr_t kGCHandleFree=0x103a95fb0;
constexpr uintptr_t kObjectAlive=0x103952e5c;
constexpr uintptr_t kObjectInstanceID=0x103952b08;
constexpr uintptr_t kWhiteTexture=0x10396e548;
constexpr uintptr_t kBehaviourActive=0x1039300fc;
#define SIFAS_BEHAVIOUR_ACTIVE_CODE 0xff,0xc3,0x00,0xd1,0xf4,0x4f,0x01,0xa9,0xfd,0x7b,0x02,0xa9,0xfd,0x83,0x00,0x91,0xf3,0x03,0x00,0xaa,0x94,0xf0,0x00,0xf0,0x81,0xaa,0x47,0xf9,0xe1,0x01,0x00,0xb5 // code at kBehaviourActive

// The export queue: scene change, picker and saved formation.
constexpr uintptr_t kQueueCurrentState=0x101ae5080;
constexpr uintptr_t kQueueUserMembers=0x101e47a88;
constexpr uintptr_t kQueueMemberByID=0x103212a44;
constexpr uintptr_t kQueueMapCtor=0x1031f78e0;
constexpr uintptr_t kQueueMapAdd=0x1031f8354;
constexpr uintptr_t kQueueGetSceneManager=0x1035bc074;
constexpr uintptr_t kQueueSceneTransitioning=0x10162d11c;
constexpr uintptr_t kQueueChangeScene=0x10161d2d8;
constexpr uintptr_t kQueueLeaveScene=0x101379258;
constexpr uintptr_t kQueueTransitionCtor=0x101378f64;
constexpr uintptr_t kQueueClickDeck=0x1018c02a0;
constexpr uintptr_t kQueueGetTab=0x1018bfd84;
constexpr uintptr_t kQueueChangeStage=0x10157cc48;
constexpr uintptr_t kQueuePlayRoutine=0x10157cbb4;
constexpr uintptr_t kQueueStartCoroutine=0x103950828;
// Where the game calls the hooked functions while it loads the MV scene (return addresses).
constexpr intptr_t kQueueAssetsCaller=0x101ea098c;
constexpr intptr_t kQueueNextSceneCaller=0x101379964;
constexpr intptr_t kQueueLiveVOCaller=0x101379ac0;
constexpr intptr_t kQueueQualityCaller=0x101379acc;
// Usage lists, by number, and the cells they fill in.
constexpr uint32_t kQueueMapUsage=42467;                 // LivePartnerState, Dictionary<Int32,Int32>
constexpr uint32_t kQueuePickerUsage=41973;              // the original MV picker action
constexpr uintptr_t kQueueMemberByIDInfo=0x10589e760;
constexpr uintptr_t kQueueMapClass=0x105868670;
constexpr uintptr_t kQueueMapCtorInfo=0x1058df3b0;
constexpr uintptr_t kQueueMapAddInfo=0x1058df3c0;
constexpr uintptr_t kQueueSceneManagerClass=0x105869110;
constexpr uintptr_t kQueueGetManagerInfo=0x1058f1538;
constexpr uintptr_t kQueueTransitionClass=0x105882970;

// The stock MV scene as the unified app's editor drives it, with the first bytes of the code.
constexpr uintptr_t kEditorSynchronizer=0x101522bb0;
constexpr uintptr_t kEditorSeek=0x1015519b4;
constexpr uintptr_t kEditorPause=0x10154a114;
constexpr uintptr_t kEditorResume=0x10154a280;
#define SIFAS_EDITOR_SYNCHRONIZER_CODE "003840f9c0035fd6" // code at kEditorSynchronizer
#define SIFAS_EDITOR_SEEK_CODE "ff0301d1f65701a9f44f02a9fd7b03a9fdc30091f40301aaf30300aa350f0290" // code at kEditorSeek
#define SIFAS_EDITOR_PAUSE_CODE "ffc300d1f44f01a9fd7b02a9fd830091f30300aae11f0079540f02f088b66139" // code at kEditorPause
#define SIFAS_EDITOR_RESUME_CODE "f44fbea9fd7b01a9fd430091081040b91f09007161010054" // code at kEditorResume

// Il2CppType of a class.
constexpr uintptr_t kTypeLiveMvDeckSelectScene=0x1047fcc80;
constexpr uintptr_t kTypeLiveMvDeckSelectRoot=0x1048704f0;
constexpr uintptr_t kTypeLiveMember3DAssetVO=0x1047e5200;
constexpr uintptr_t kTypeLiveQualitySettingVO=0x1048538d0;
constexpr uintptr_t kTypeLiveMvVO=0x104854750;
constexpr uintptr_t kTypeLiveSettingVO=0x104853890;
constexpr uintptr_t kTypeMemberModelPathVO=0x10484ca40;
constexpr uintptr_t kTypeMemberFacialPathVO=0x10484c9e0;
constexpr uintptr_t kTypeMemberFacialAnimationPathVO=0x10484c980;
constexpr uintptr_t kTypeLiveMvCoreScene=0x104801650;
constexpr uintptr_t kTypeLiveMvManager=0x104884410;
constexpr uintptr_t kTypeLiveTimeSynchronizer=0x104882ec0;
constexpr uintptr_t kTypeLiveDirector=0x104882ef0;
constexpr uintptr_t kTypeLive3DAssetVO=0x1048530f0;
constexpr uintptr_t kTypeLiveStage3DAssetVO=0x10485b780;
constexpr uintptr_t kTypeStageModelPathVO=0x10484d460;

// Unity's app controller and Metal surface, for an export that goes on behind other windows of a Mac.
constexpr uintptr_t kUnityResign=0x1000191ec;
constexpr uintptr_t kUnityActivate=0x100018ef8;
constexpr uintptr_t kUnityTerminate=0x100019290;
constexpr uintptr_t kUnityDisplayLink=0x10000de80;
constexpr uintptr_t kUnityRepaint=0x10000dedc;
constexpr uintptr_t kUnityPresent=0x10000e0a0;
constexpr uintptr_t kDisplayManager=0x100013580;
constexpr uintptr_t kMainDisplay=0x1000135c8;
constexpr uintptr_t kMetalSurface=0x100011e6c;
#define SIFAS_MAC_RENDER_PINS(X) \
    X(0x10000deb0, 0x39400108, 0x350000a8, 0xaa1303e0, 0x95043f31) \
    X(0x100019240, 0xaa1303e0, 0x9504124f, 0x52800020, 0x94307830) \
    X(0x100018f9c, 0x95040be1, 0x9002c228, 0x3902e11f) \
    X(0x1000192a4, 0xf002c208, 0x3942d508, 0x34000048, 0x9430775d) \
    X(0x10000dedc, 0xa9be4ff4, 0xa9017bfd, 0x910043fd, 0xaa0003f3) \
    X(0x10000e0b0, 0xd002c268, 0x9102dd08, 0x39400108, 0xd002c269) \
    X(0x100014de8, 0xf9404800, 0xf9004a7f, 0x9503db2c, 0xf9404e61, 0x9102c260, 0x9503db4a) \
    X(0x100014d74, 0xf9404800, 0xb5000160, 0xf9403660, 0x95041760) \
    X(0x100014d9c, 0xf9404a60, 0xb4000140, 0x95043dbf) \
    X(0x1000144e8, 0xf9403a60, 0xaa1403e2, 0x95041974, 0x8b170e78, 0xf9404f08, 0xf9004f00) \
    X(0x1000123bc, 0xf9401a60, 0x95041d10, 0xaa1d03fd, 0x9503e5c2, 0xf90036a0)

// __DATA,__sifas_cfg of the game: the settings SIFASFeatures.dylib writes.
constexpr uintptr_t kFOVConfig=0x1057338a0;
// The pinned SIFASFeatures.dylib: its own addresses.
#define SIFAS_FEATURE_UUID 0x4c,0x4c,0x44,0x62,0x55,0x55,0x31,0x44,0xa1,0x10,0xcb,0x94,0xf1,0xba,0x04,0xb0
constexpr uintptr_t kFeatureTextAddress=0x4000;
constexpr size_t kFeatureTextSize=0xb360;
constexpr uint64_t kFeatureTextFNV1a=0x4a17cfa051377179ULL;
constexpr uintptr_t kFeaturePoll=0x4024;                 // -[SIFASFeatures poll:]
constexpr uintptr_t kFeatureShouldReceiveTouch=0x51ec;   // -[SIFASFeatures gestureRecognizer:shouldReceiveTouch:]
constexpr uintptr_t kFeatureShouldBegin=0x5590;          // -[SIFASFeatures gestureRecognizerShouldBegin:]
constexpr uintptr_t kFeatureReadPreferences=0x4a5c;      // _readPreferences
constexpr uintptr_t kFeaturePollCall=0x4064;
constexpr uintptr_t kFeatureObjectMinCall=0x4ab4;
constexpr uintptr_t kFeatureObjectMaxCall=0x4afc;
constexpr uintptr_t kFeatureDoubleMinCall=0x4adc;
constexpr uintptr_t kFeatureDoubleMaxCall=0x4b20;
constexpr uint32_t kFeaturePollCallCode=0x9400027e;      // code at kFeaturePollCall
constexpr uint32_t kFeatureObjectMinCallCode=0x94002a31; // code at kFeatureObjectMinCall
constexpr uint32_t kFeatureObjectMaxCallCode=0x94002a1f; // code at kFeatureObjectMaxCall
constexpr uint32_t kFeatureDoubleMinCallCode=0x94002a27; // code at kFeatureDoubleMinCall
constexpr uint32_t kFeatureDoubleMaxCallCode=0x94002a16; // code at kFeatureDoubleMaxCall
