#pragma once
// Written by ios/build/region_pins.py from SIFASMVRegionPins.h for the pinned Japanese 3.12.0 game; do not edit.
// region_pins.json says what each line is and why it is the counterpart.
#include <cstddef>
#include <cstdint>
constexpr uint32_t kSIFASMVRegion=2;                     // 1 Global, 2 Japanese
#define SIFASMV_REGION "JP"
#define SIFASMV_PROFILE "JP-3.12.0-offline-static"

// Game code. The names of these functions are in region_pins.json.
constexpr uintptr_t kInitializeMetadata=0x101035ed4;     // fills in one metadata usage list
constexpr uintptr_t kObjectNew=0x101012bf0;              // il2cpp object of a class pointer
constexpr uintptr_t kClassInit=0x10102c5f8;              // runs a class's static constructor once
constexpr uintptr_t kClockNow=0x100a90040;               // the clock TimeManager.Update reads
constexpr uintptr_t kParticleWake=0x100610284;           // ParticleSystem leaves culling
constexpr uintptr_t kTypeFromHandle=0x103b87f1c;
constexpr uintptr_t kIsInstance=0x103ae3198;
constexpr uintptr_t kGCHandleAlloc=0x103a82330;
constexpr uintptr_t kGCHandleGetTarget=0x103a821ec;
constexpr uintptr_t kGCHandleFree=0x103a823fc;
constexpr uintptr_t kObjectAlive=0x10393ef18;
constexpr uintptr_t kObjectInstanceID=0x10393ebc4;
constexpr uintptr_t kWhiteTexture=0x10395a74c;
constexpr uintptr_t kBehaviourActive=0x10391c1b8;
#define SIFAS_BEHAVIOUR_ACTIVE_CODE 0xff,0xc3,0x00,0xd1,0xf4,0x4f,0x01,0xa9,0xfd,0x7b,0x02,0xa9,0xfd,0x83,0x00,0x91,0xf3,0x03,0x00,0xaa,0x94,0xf0,0x00,0xd0,0x81,0xd6,0x41,0xf9,0xe1,0x01,0x00,0xb5 // code at kBehaviourActive

// The export queue: scene change, picker and saved formation.
constexpr uintptr_t kQueueCurrentState=0x101ae5d78;
constexpr uintptr_t kQueueUserMembers=0x101e32d54;
constexpr uintptr_t kQueueMemberByID=0x1031ff1f4;
constexpr uintptr_t kQueueMapCtor=0x1031e4090;
constexpr uintptr_t kQueueMapAdd=0x1031e4b04;
constexpr uintptr_t kQueueGetSceneManager=0x1035a8824;
constexpr uintptr_t kQueueSceneTransitioning=0x101628f7c;
constexpr uintptr_t kQueueChangeScene=0x101618df4;
constexpr uintptr_t kQueueLeaveScene=0x101375524;
constexpr uintptr_t kQueueTransitionCtor=0x101375230;
constexpr uintptr_t kQueueClickDeck=0x1018b9fc0;
constexpr uintptr_t kQueueGetTab=0x1018b9aa4;
constexpr uintptr_t kQueueChangeStage=0x101578818;
constexpr uintptr_t kQueuePlayRoutine=0x101578784;
constexpr uintptr_t kQueueStartCoroutine=0x10393c8e4;
// Where the game calls the hooked functions while it loads the MV scene (return addresses).
constexpr intptr_t kQueueAssetsCaller=0x101e8b954;
constexpr intptr_t kQueueNextSceneCaller=0x101375c30;
constexpr intptr_t kQueueLiveVOCaller=0x101375d8c;
constexpr intptr_t kQueueQualityCaller=0x101375d98;
// Usage lists, by number, and the cells they fill in.
constexpr uint32_t kQueueMapUsage=42464;                 // LivePartnerState, Dictionary<Int32,Int32>
constexpr uint32_t kQueuePickerUsage=41970;              // the original MV picker action
constexpr uintptr_t kQueueMemberByIDInfo=0x105888600;
constexpr uintptr_t kQueueMapClass=0x105852e70;
constexpr uintptr_t kQueueMapCtorInfo=0x1058c9168;
constexpr uintptr_t kQueueMapAddInfo=0x1058c9178;
constexpr uintptr_t kQueueSceneManagerClass=0x105853900;
constexpr uintptr_t kQueueGetManagerInfo=0x1058db2e8;
constexpr uintptr_t kQueueTransitionClass=0x10586d0e8;

// The stock MV scene as the unified app's editor drives it, with the first bytes of the code.
constexpr uintptr_t kEditorSynchronizer=0x10151e4d4;
constexpr uintptr_t kEditorSeek=0x10154d1ec;
constexpr uintptr_t kEditorPause=0x10154594c;
constexpr uintptr_t kEditorResume=0x101545ab8;
#define SIFAS_EDITOR_SYNCHRONIZER_CODE "003840f9c0035fd6" // code at kEditorSynchronizer
#define SIFAS_EDITOR_SEEK_CODE "ff0301d1f65701a9f44f02a9fd7b03a9fdc30091f40301aaf30300aa950e02d0" // code at kEditorSeek
#define SIFAS_EDITOR_PAUSE_CODE "ffc300d1f44f01a9fd7b02a9fd830091f30300aae11f0079d40e02d0882e7339" // code at kEditorPause
#define SIFAS_EDITOR_RESUME_CODE "f44fbea9fd7b01a9fd430091081040b91f09007161010054" // code at kEditorResume

// Il2CppType of a class.
constexpr uintptr_t kTypeLiveMvDeckSelectScene=0x1047e8dc0;
constexpr uintptr_t kTypeLiveMvDeckSelectRoot=0x10485c650;
constexpr uintptr_t kTypeLiveMember3DAssetVO=0x1047d1340;
constexpr uintptr_t kTypeLiveQualitySettingVO=0x10483f9f0;
constexpr uintptr_t kTypeLiveMvVO=0x104840870;
constexpr uintptr_t kTypeLiveSettingVO=0x10483f9b0;
constexpr uintptr_t kTypeMemberModelPathVO=0x104838b60;
constexpr uintptr_t kTypeMemberFacialPathVO=0x104838b00;
constexpr uintptr_t kTypeMemberFacialAnimationPathVO=0x104838aa0;
constexpr uintptr_t kTypeLiveMvCoreScene=0x1047ed790;
constexpr uintptr_t kTypeLiveMvManager=0x104870520;
constexpr uintptr_t kTypeLiveTimeSynchronizer=0x10486efd0;
constexpr uintptr_t kTypeLiveDirector=0x10486f000;
constexpr uintptr_t kTypeLive3DAssetVO=0x10483f210;
constexpr uintptr_t kTypeLiveStage3DAssetVO=0x1048478a0;
constexpr uintptr_t kTypeStageModelPathVO=0x104839580;

// Unity's app controller and Metal surface, for an export that goes on behind other windows of a Mac.
constexpr uintptr_t kUnityResign=0x100017d5c;
constexpr uintptr_t kUnityActivate=0x100017a68;
constexpr uintptr_t kUnityTerminate=0x100017e00;
constexpr uintptr_t kUnityDisplayLink=0x10000c9f0;
constexpr uintptr_t kUnityRepaint=0x10000ca4c;
constexpr uintptr_t kUnityPresent=0x10000cc10;
constexpr uintptr_t kDisplayManager=0x1000120f0;
constexpr uintptr_t kMainDisplay=0x100012138;
constexpr uintptr_t kMetalSurface=0x1000109dc;
#define SIFAS_MAC_RENDER_PINS(X) \
    X(0x10000ca20, 0x39400108, 0x350000a8, 0xaa1303e0, 0x9503f53d) \
    X(0x100017db0, 0xaa1303e0, 0x9503c85b, 0x52800020, 0x943075f9) \
    X(0x100017b0c, 0x9503c1ed, 0xf002c168, 0x3922e11f) \
    X(0x100017e14, 0xf002c168, 0x3962d508, 0x34000048, 0x94307526) \
    X(0x10000ca4c, 0xa9be4ff4, 0xa9017bfd, 0x910043fd, 0xaa0003f3) \
    X(0x10000cc20, 0xd002c1c8, 0x9122dd08, 0x39400108, 0xd002c1c9) \
    X(0x100013958, 0xf9404800, 0xf9004a7f, 0x95039138, 0xf9404e61, 0x9102c260, 0x95039156) \
    X(0x1000138e4, 0xf9404800, 0xb5000160, 0xf9403660, 0x9503cd6c) \
    X(0x10001390c, 0xf9404a60, 0xb4000140, 0x9503f3cb) \
    X(0x100013058, 0xf9403a60, 0xaa1403e2, 0x9503cf80, 0x8b170e78, 0xf9404f08, 0xf9004f00) \
    X(0x100010f2c, 0xf9401a60, 0x9503d31c, 0xaa1d03fd, 0x95039bce, 0xf90036a0)

// __DATA,__sifas_cfg of the game: the settings SIFASFeatures.dylib writes.
constexpr uintptr_t kFOVConfig=0x10571dd20;
// The pinned SIFASFeatures.dylib: its own addresses.
#define SIFAS_FEATURE_UUID 0x4c,0x4c,0x44,0x79,0x55,0x55,0x31,0x44,0xa1,0xa4,0x3d,0x05,0xc6,0x19,0xf7,0x8c
constexpr uintptr_t kFeatureTextAddress=0x4000;
constexpr size_t kFeatureTextSize=0xb21c;
constexpr uint64_t kFeatureTextFNV1a=0x4a3e3013e5598e2cULL;
constexpr uintptr_t kFeaturePoll=0x4024;                 // -[SIFASFeatures poll:]
constexpr uintptr_t kFeatureShouldReceiveTouch=0x51ec;   // -[SIFASFeatures gestureRecognizer:shouldReceiveTouch:]
constexpr uintptr_t kFeatureShouldBegin=0x5594;          // -[SIFASFeatures gestureRecognizerShouldBegin:]
constexpr uintptr_t kFeatureReadPreferences=0x4a5c;      // _readPreferences
constexpr uintptr_t kFeaturePollCall=0x4064;
constexpr uintptr_t kFeatureObjectMinCall=0x4ab4;
constexpr uintptr_t kFeatureObjectMaxCall=0x4afc;
constexpr uintptr_t kFeatureDoubleMinCall=0x4adc;
constexpr uintptr_t kFeatureDoubleMaxCall=0x4b20;
constexpr uint32_t kFeaturePollCallCode=0x9400027e;      // code at kFeaturePollCall
constexpr uint32_t kFeatureObjectMinCallCode=0x940029e0; // code at kFeatureObjectMinCall
constexpr uint32_t kFeatureObjectMaxCallCode=0x940029ce; // code at kFeatureObjectMaxCall
constexpr uint32_t kFeatureDoubleMinCallCode=0x940029d6; // code at kFeatureDoubleMinCall
constexpr uint32_t kFeatureDoubleMaxCallCode=0x940029c5; // code at kFeatureDoubleMaxCall
