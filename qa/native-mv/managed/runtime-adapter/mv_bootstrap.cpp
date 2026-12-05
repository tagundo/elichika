#include "mv_bootstrap.h"
#include "mv_flow.h"
#include "mv_stage_motion.h"
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
#include "mv_live_camera_slot.hpp"
#endif

#include <algorithm>
#include <array>
#include <chrono>
#include <cstring>
#include <dlfcn.h>
#include <initializer_list>
#include <limits>
#include <map>
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
#include <link.h>
#endif
#include <memory>
#include <mutex>
#include <optional>
#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
#include <exception>
#include <queue>
#include <unordered_set>
#endif
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

namespace {
static_assert(MV_STAGE_MOTION_MAX_BYTES == mv_stage_motion::maxBytes);
using Clock = std::chrono::steady_clock;
using Ref = void *;
using Meta = const void *;
using Class = void *;
using Method = const void *;
using Field = void *;

// Exact Build 3.12.0 GL managed constants; see the original enum metadata.
constexpr int32_t mvScene = 35;
constexpr int32_t noScene = 1;
constexpr int32_t splashScene = 30;
constexpr int32_t titleScene = 31;
constexpr int32_t languageScene = 61;
constexpr int32_t playing = 1;
constexpr uint32_t isStatic = 0x10;
constexpr int previewEditsCommand = 4;
constexpr uint32_t floorEditCapabilities =
    (1U << (MV_EDIT_ASSET_RETIME - 1)) | (1U << (MV_EDIT_ASSET_CLONE - 1)) | (1U << (MV_EDIT_ASSET_DELETE - 1));

struct NullableDeck {
    int32_t value;
    uint8_t hasValue;
    uint8_t padding[3];
};
static_assert(sizeof(NullableDeck) == 8);

using AuthorizationKey = std::array<uint8_t, 32>;

void erase_key(AuthorizationKey &key) {
    for (volatile uint8_t &byte : key) byte = 0;
}

struct Api {
    Ref (*domain_get)();
    const Meta *(*domain_get_assemblies)(Ref, size_t *);
    Meta (*assembly_get_image)(Meta);
    Class (*class_from_name)(Meta, const char *, const char *);
    Class (*class_from_type)(Meta);
#if defined(ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF) || defined(ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV)
    Class (*class_from_system_type)(Ref);
#endif
#if defined(ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF) || defined(ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV) || defined(ELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
    void *(*resolve_icall)(const char *);
#endif
    Class (*class_get_parent)(Class);
    Class (*class_get_nested_types)(Class, void **);
    const char *(*class_get_name)(Class);
    Class (*class_get_element_class)(Class);
    int32_t (*class_get_rank)(Class);
    Meta (*class_get_type)(Class);
    int32_t (*class_value_size)(Class, uint32_t *);
    bool (*class_is_assignable_from)(Class, Class);
    Field (*class_get_field_from_name)(Class, const char *);
    Method (*class_get_methods)(Class, void **);
    const char *(*method_get_name)(Method);
    uint32_t (*method_get_param_count)(Method);
    Meta (*method_get_param)(Method, uint32_t);
    Meta (*method_get_return_type)(Method);
    uint32_t (*method_get_flags)(Method, uint32_t *);
    Meta (*field_get_type)(Field);
    void (*field_get_value)(Ref, Field, void *);
    void (*field_set_value)(Ref, Field, void *);
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
    uint32_t (*field_get_flags)(Field);
#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
    void (*field_static_get_value)(Field, void *);
#endif
    void (*field_static_set_value)(Field, void *);
    void (*runtime_class_init)(Class);
#endif
    Ref (*type_get_object)(Meta);
    Ref (*method_get_object)(Method, Class);
    uintptr_t (*array_length)(Ref);
    Ref (*array_new)(Class, uintptr_t);
    Ref (*value_box)(Class, void *);
    const char16_t *(*string_chars)(Ref);
    int32_t (*string_length)(Ref);
    Ref (*string_new)(const char *);
    Ref (*object_new)(Class);
    Class (*object_get_class)(Ref);
    void *(*object_unbox)(Ref);
    Ref (*runtime_invoke)(Method, Ref, void **, Ref *);
    Ref (*thread_current)();
    uint32_t (*gchandle_new)(Ref, bool);
    Ref (*gchandle_get_target)(uint32_t);
    void (*gchandle_free)(uint32_t);

    explicit Api(void *handle) {
#define EXPORT(name) name = reinterpret_cast<decltype(name)>(dlsym(handle, "il2cpp_" #name)); \
    if (!name) throw std::runtime_error("Original IL2CPP export unavailable: " #name)
        EXPORT(domain_get);
        EXPORT(domain_get_assemblies);
        EXPORT(assembly_get_image);
        EXPORT(class_from_name);
        EXPORT(class_from_type);
#if defined(ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF) || defined(ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV)
        EXPORT(class_from_system_type);
#endif
#if defined(ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF) || defined(ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV) || defined(ELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
        EXPORT(resolve_icall);
#endif
        EXPORT(class_get_parent);
        EXPORT(class_get_nested_types);
        EXPORT(class_get_name);
        EXPORT(class_get_element_class);
        EXPORT(class_get_rank);
        EXPORT(class_get_type);
        EXPORT(class_value_size);
        EXPORT(class_is_assignable_from);
        EXPORT(class_get_field_from_name);
        EXPORT(class_get_methods);
        EXPORT(method_get_name);
        EXPORT(method_get_param_count);
        EXPORT(method_get_param);
        EXPORT(method_get_return_type);
        EXPORT(method_get_flags);
        EXPORT(field_get_type);
        EXPORT(field_get_value);
        EXPORT(field_set_value);
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
        EXPORT(field_get_flags);
#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
        EXPORT(field_static_get_value);
#endif
        EXPORT(field_static_set_value);
        EXPORT(runtime_class_init);
#endif
        EXPORT(type_get_object);
        EXPORT(method_get_object);
        EXPORT(array_length);
        EXPORT(array_new);
        EXPORT(value_box);
        EXPORT(string_chars);
        EXPORT(string_length);
        EXPORT(string_new);
        EXPORT(object_new);
        EXPORT(object_get_class);
        EXPORT(object_unbox);
        EXPORT(runtime_invoke);
        EXPORT(thread_current);
        EXPORT(gchandle_new);
        EXPORT(gchandle_get_target);
        EXPORT(gchandle_free);
#undef EXPORT
    }
};

struct PlaybackCommand {
    int command;
    int64_t id;
    double seconds;
    std::array<MvTimelineEdit, MV_TIMELINE_EDIT_LIMIT> edits{};
    size_t editCount = 0;
};

#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
struct FreeCameraCommand {
    int64_t id;
    std::optional<MvFreeCameraPose> pose;
};

bool normalize_free_camera_pose(MvFreeCameraPose &pose) {
    for (float coordinate : pose.position) {
        if (!std::isfinite(coordinate) || std::abs(coordinate) > 10000) return false;
    }
    double lengthSquared = 0;
    for (float component : pose.rotation) lengthSquared += static_cast<double>(component) * component;
    if (!std::isfinite(lengthSquared) || std::abs(lengthSquared - 1.0) > 0.01 ||
        !mv_live_camera::validFov(pose.verticalFov)) return false;
    const double length = std::sqrt(lengthSquared);
    for (float &component : pose.rotation) component = static_cast<float>(component / length);
    return true;
}
#endif

struct PlaybackReading {
    double position;
    double duration;
    int32_t audioTime;
    bool timelinePlaying;
    bool musicPlaying;
    bool musicPaused;
};

struct Game {
    Api &api;
    Ref domain;
    Class sceneManager, liveDirector, transitionData, splashTransitionData, action, byte;
    Method find, getArrayItem, alive, auth, state, sceneInitialized, sceneTransitioning, sceneId;
    Method user, live, liveMv, assetState, commonState, liveStage, difficulty;
    Method nonce, liveMaster, stage, vo, assetId;
    Method deckSource, getTabs, getStages, deckTabLive, stageId, stageLocked, is2d, isMovie, play;
    Method transitionCtor, transitionId, transition, getTimeline, getTime, getPlayState;
    Method getMusic, getMusicTime, isMusicPlaying;
    Method login, endpoint, currentUserId, setIdAndPassword, setAuthCount, setArrayItem, createDelegate, completionMethod;
    Method getLanguages, languageCode, setLanguage, savePreferences, splashCtor, splashId;
    Method turnOffAutomaticPlatformSignIn, isAutomaticPlatformSignIn;
    Field tabDeck, stateDeck;
    Method getDuration = nullptr, getMusicLength = nullptr, isMusicPaused = nullptr;
    Class stockPausePopup = nullptr, stockPauseFrame = nullptr;
    Method popupFrame = nullptr, popupGameObject = nullptr, setPopupActive = nullptr, isPopupActive = nullptr;

    Game(Api &a, Ref d) : api(a), domain(d) {
        const Class integer = klass("System", "Int32"), boolean = klass("System", "Boolean");
        const Class wide = klass("System", "Int64"), doubleType = klass("System", "Double");
        const Class voidType = klass("System", "Void");
        action = klass("System", "Action");
        byte = klass("System", "Byte");
        const Class object = klass("System", "Object"), type = klass("System", "Type"), string = klass("System", "String");
        const Class array = klass("System", "Array"), unityObject = klass("UnityEngine", "Object");
        const Class sceneEnum = klass("LLAS.DM.Dbapi", "SceneId");
        const Class playEnum = klass("UnityEngine.Playables", "PlayState");
        const Class playable = klass("UnityEngine.Playables", "PlayableDirector");
        const Class directorBase = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class music = klass("LLAS.Scene.Live.Components", "LiveMusicMachine");
        const Class account = klass("DotUnder.Structure", "UserModel"), stateObject = klass("DotUnder", "StateObject");
        const Class mvRecord = klass("DotUnder.Structure", "LiveMv"), liveRecord = klass("DotUnder.Structure", "Live");
        const Class stageRecord = klass("DotUnder.Structure", "LiveStage");
        const Class dm = klass("LLAS.DM", "LiveMvDeckSelectDM"), liveDm = klass("LLAS.DM", "LiveMvDM");
        const Class deckVo = nested(dm, "LiveMvDeckSelectVO"), tabVo = nested(dm, "DeckTabVO");
        const Class stageVo = nested(dm, "SelectableStageVO"), mvVo = nested(liveDm, "LiveMvVO");
        sceneManager = klass("LLAS", "SceneManager");
        liveDirector = klass("LLAS.Scene.Live", "LiveDirector");
        transitionData = nested(klass("LLAS.Scene.EntryPoint", "LiveMvScene"), "TransitionData");
        splashTransitionData = nested(klass("LLAS.Scene.EntryPoint", "SplashScene"), "TransitionData");

        find = method(unityObject, "FindObjectsOfType", true, unityObject, {type}, true);
        alive = method(unityObject, "op_Implicit", true, boolean, {unityObject});
        getArrayItem = method(array, "GetValue", false, object, {integer});
        const Class authDm = klass("LLAS.DM", "AuthDM"), userKey = klass("DotUnder", "UserKey");
        auth = method(authDm, "get_IsLoggedIn", true, boolean);
        login = method(authDm, "Login", true, voidType, {action});
        endpoint = method(klass("DotUnder", "Config"), "get_ServerEndpoint", true, string);
        currentUserId = named_method(userKey, "GetID", 0);
        const Class nullableId = api.class_from_type(api.method_get_return_type(currentUserId));
        if (!nullableId || std::strcmp(api.class_get_name(nullableId), "Nullable`1") != 0) {
            throw std::runtime_error("Original stored user ID accessor differs");
        }
        const Ref emptyBytes = api.array_new(byte, 0);
        if (!emptyBytes) throw std::runtime_error("Original authorization array class unavailable");
        setIdAndPassword = method(userKey, "SetIDPW", true, voidType, {integer, api.object_get_class(emptyBytes)});
        setAuthCount = method(userKey, "SetAuthCount", true, voidType, {integer});
        setArrayItem = method(array, "SetValue", false, voidType, {object, integer});
        const Class delegate = klass("System", "Delegate");
        createDelegate = method(delegate, "CreateDelegate", true, delegate,
                                {type, klass("System.Reflection", "MethodInfo")});
        completionMethod = method(klass("System.Runtime.CompilerServices", "RuntimeHelpers"),
                                  "PrepareConstrainedRegions", true, voidType);
        const Class settings = klass("LLAS.DM", "SettingsDM"), language = nested(settings, "Language");
        getLanguages = method(settings, "GetLanguageList", true, language, {}, true);
        languageCode = method(language, "get_Code", false, string);
        setLanguage = method(settings, "SetCurrentLanguage", true, voidType, {language});
        savePreferences = method(klass("DotUnder", "LocalStorage"), "Save", true, voidType);
        turnOffAutomaticPlatformSignIn = method(klass("LLAS.DM", "HomeMenuTopPopupDM"),
                                               "SetAutoGPGSSignInOff", true, voidType);
        isAutomaticPlatformSignIn = method(klass("LLAS.DM", "TitleDM"), "IsAutoGPGSSignIn", true, boolean);
        state = method(klass("DotUnder", "State"), "get_Inst", true, stateObject);
        sceneInitialized = method(sceneManager, "get_Initialized", false, boolean);
        sceneTransitioning = method(sceneManager, "get_IsTransition", false, boolean);
        sceneId = method(sceneManager, "get_CurrentSceneId", false, sceneEnum);
        user = method(stateObject, "get_UserModel", false, account);
        live = method(stateObject, "get_Live", false, liveRecord);
        liveMv = method(stateObject, "get_LiveMv", false, mvRecord);
        assetState = method(stateObject, "get_LiveAssetState", false, klass("DotUnder", "LiveAssetState"));
        commonState = method(stateObject, "get_LiveCommonState", false, klass("DotUnder", "LiveCommonState"));
        liveStage = method(liveRecord, "get_LiveStage", false, stageRecord);
        difficulty = method(stageRecord, "get_LiveDifficultyId", false, integer);
        nonce = method(mvRecord, "get_UniqId", false, wide);
        liveMaster = method(mvRecord, "get_LiveMasterId", false, integer);
        stage = method(mvRecord, "get_LiveStageMasterId", false, integer);
        vo = method(liveDm, "GetLiveMvVO", true, mvVo);
        assetId = method(mvVo, "get_AssetMasterId", false, integer);
        deckSource = method(dm, "GetLiveMvDeckSelectVO", true, deckVo, {integer});
        getTabs = method(dm, "GetTabVOs", true, tabVo, {integer}, true);
        getStages = method(dm, "GetSelectableStageVOs", true, stageVo, {integer}, true);
        deckTabLive = method(tabVo, "get_LiveMasterId", false, integer);
        stageId = method(stageVo, "get_StageId", false, integer);
        stageLocked = method(stageVo, "get_IsLocked", false, boolean);
        is2d = method(deckVo, "get_Is2dOnly", false, boolean);
        isMovie = method(deckVo, "get_IsMovieLive", false, boolean);
        play = method(dm, "Play", true, voidType, {tabVo, integer, integer, action});
        const Class nullable = api.class_from_type(api.method_get_return_type(named_method(tabVo, "get_LiveMvDeckType", 0)));
        uint32_t nullableAlignment = 0;
        if (!nullable || std::strcmp(api.class_get_name(nullable), "Nullable`1") ||
            api.class_value_size(nullable, &nullableAlignment) != sizeof(NullableDeck)) {
            throw std::runtime_error("Original deck nullable layout differs");
        }
        tabDeck = field(tabVo, "<LiveMvDeckType>k__BackingField", nullable);
        stateDeck = field(mvRecord, "<LiveMvDeckType>k__BackingField", nullable);
        transitionCtor = method(transitionData, ".ctor", false, voidType);
        transitionId = method(transitionData, "get_Id", false, sceneEnum);
        splashCtor = method(splashTransitionData, ".ctor", false, voidType);
        splashId = method(splashTransitionData, "get_Id", false, sceneEnum);
        transition = method(sceneManager, "TransitionScene", false, voidType,
                            {klass("LLAS", "TransitionDataBase"), sceneEnum});
        getTimeline = method(directorBase, "get_TimelineDirector", false, playable);
        getTime = method(playable, "get_time", false, doubleType);
        getPlayState = method(playable, "get_state", false, playEnum);
        getMusic = method(directorBase, "get_MusicMachine", false, music);
        getMusicTime = method(music, "get_MusicPlayingTime", false, integer);
        isMusicPlaying = method(music, "get_IsPlayingMusic", false, boolean);
    }

    Class klass(const char *space, const char *name) {
        size_t count = 0;
        const Meta *assemblies = api.domain_get_assemblies(domain, &count);
        if (!assemblies || count == 0 || count > 512) throw std::runtime_error("Original managed domain has no expected assembly list");
        Class found = nullptr;
        for (size_t i = 0; i < count; ++i) {
            const Meta image = api.assembly_get_image(assemblies[i]);
            const Class match = image ? api.class_from_name(image, space, name) : nullptr;
            if (!match) continue;
            if (found && found != match) throw std::runtime_error(std::string("Ambiguous managed class: ") + name);
            found = match;
        }
        if (!found) throw std::runtime_error(std::string("Original class unavailable: ") + space + "." + name);
        return found;
    }

    Class nested(Class owner, const char *name) {
        void *iterator = nullptr;
        Class found = nullptr;
        while (const Class child = api.class_get_nested_types(owner, &iterator)) {
            if (std::strcmp(api.class_get_name(child), name) != 0) continue;
            if (found) throw std::runtime_error(std::string("Ambiguous original nested class: ") + name);
            found = child;
        }
        if (!found) throw std::runtime_error(std::string("Original nested class unavailable: ") + name);
        return found;
    }

    Method named_method(Class owner, const char *name, uint32_t count) {
        void *iterator = nullptr;
        Method found = nullptr;
        while (const Method candidate = api.class_get_methods(owner, &iterator)) {
            if (std::strcmp(api.method_get_name(candidate), name) != 0 || api.method_get_param_count(candidate) != count) continue;
            if (found) throw std::runtime_error(std::string("Ambiguous original method: ") + name);
            found = candidate;
        }
        if (!found) throw std::runtime_error(std::string("Original method unavailable: ") + name);
        return found;
    }

    Method method(Class owner, const char *name, bool staticMethod, Class result,
                  std::initializer_list<Class> parameters = {}, bool arrayResult = false) {
        Method found = nullptr;
        void *iterator = nullptr;
        while (const Method candidate = api.class_get_methods(owner, &iterator)) {
            uint32_t modifications = 0;
            if (std::strcmp(api.method_get_name(candidate), name) != 0 ||
                api.method_get_param_count(candidate) != parameters.size() ||
                !!(api.method_get_flags(candidate, &modifications) & isStatic) != staticMethod) continue;
            const Class returned = api.class_from_type(api.method_get_return_type(candidate));
            if (!returned || (arrayResult ? api.class_get_element_class(returned) : returned) != result) continue;
            if (arrayResult && api.class_get_rank(returned) != 1) continue;
            uint32_t index = 0;
            bool equal = true;
            for (Class parameter : parameters) {
                if (api.class_from_type(api.method_get_param(candidate, index++)) != parameter) equal = false;
            }
            if (!equal) continue;
            if (found) throw std::runtime_error(std::string("Ambiguous original signature: ") + name);
            found = candidate;
        }
        if (!found) throw std::runtime_error(std::string("Original method signature differs: ") + name);
        return found;
    }

    Field field(Class owner, const char *name, Class type) {
        const Field found = api.class_get_field_from_name(owner, name);
        if (!found || api.class_from_type(api.field_get_type(found)) != type) {
            throw std::runtime_error(std::string("Original field type differs: ") + name);
        }
        return found;
    }

    Ref call(Method method, Ref instance = nullptr, void **arguments = nullptr) {
        Ref exception = nullptr;
        Ref result = api.runtime_invoke(method, instance, arguments, &exception);
        if (exception) {
            const Class type = api.object_get_class(exception);
            const char *name = type ? api.class_get_name(type) : nullptr;
            throw std::runtime_error(std::string("Original managed ") + (name ? name : "exception") +
                                     " in " + api.method_get_name(method));
        }
        return result;
    }

    template<typename T> T value(Method method, Ref instance = nullptr, void **arguments = nullptr) {
        const Ref result = call(method, instance, arguments);
        const void *data = result ? api.object_unbox(result) : nullptr;
        if (!data) throw std::runtime_error(std::string("Original value unavailable: ") + api.method_get_name(method));
        T copy{};
        std::memcpy(&copy, data, sizeof(copy));
        return copy;
    }

    Ref arrayItem(Ref array, int32_t index) {
        void *args[] = {&index};
        return call(getArrayItem, array, args);
    }

    Ref findObjects(Class clazz) {
        const Ref type = api.type_get_object(api.class_get_type(clazz));
        if (!type) throw std::runtime_error("Original Unity type unavailable");
        void *args[] = {type};
        return call(find, nullptr, args);
    }

    Ref uniqueObject(Class clazz) {
        const Ref array = findObjects(clazz);
        if (!array) return nullptr;
        const auto count = api.array_length(array);
        if (count > 32) throw std::runtime_error("Original scene object search exceeds scope");
        Ref selected = nullptr;
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref item = arrayItem(array, i);
            if (!item) continue;
            if (!api.class_is_assignable_from(clazz, api.object_get_class(item))) {
                throw std::runtime_error("Original Unity scene search returned an unexpected object type");
            }
            void *itemArg[] = {item};
            if (!value<uint8_t>(alive, nullptr, itemArg)) continue;
            if (selected) return nullptr;
            selected = item;
        }
        return selected;
    }

    bool clearStockPauseBlur(Ref frame, int &ended) {
        const Class popupBase = klass("Jigbox.Components", "PopupBase");
        const Class transitionBase = klass("Jigbox.Components", "PopupTransitionBase");
        const Class productTransition = klass("LLAS", "ProductBasicPopupTransition");
        Ref transition = nullptr;
        api.field_get_value(frame, field(popupBase, "transition", transitionBase), &transition);
        if (!transition) return true;
        if (api.object_get_class(transition) != productTransition) return false;

        const Class boolean = klass("System", "Boolean");
        const Class noResult = klass("System", "Void");
        const Class guid = klass("System", "Guid");
        std::array<uint32_t, 4> ownedBlur{};
        uint32_t alignment = 0;
        if (api.class_value_size(guid, &alignment) != sizeof(ownedBlur) || alignment > alignof(decltype(ownedBlur))) {
            throw std::runtime_error("Original popup blur identity differs");
        }
        const Field blurField = field(productTransition, "blurGuid", guid);
        api.field_get_value(transition, blurField, ownedBlur.data());
        uint8_t disabled = 0;
        void *disableArgs[] = {&disabled};
        call(method(productTransition, "set_IsBlurBackground", false, noResult, {boolean}), transition, disableArgs);
        if (ownedBlur == decltype(ownedBlur){}) return true;

        const Class blurManager = klass("LLAS", "FullScreenBlurManager");
        const Ref manager = uniqueObject(blurManager);
        if (!manager) return false;
        uint8_t resumePrevious = 1;
        void *endArgs[] = {ownedBlur.data(), &resumePrevious};
        // Match the frame's normal transition-out cleanup without running its close callbacks.
        call(method(blurManager, "EndBlur", false, noResult, {guid, boolean}), manager, endArgs);
        ownedBlur.fill(0);
        api.field_set_value(transition, blurField, ownedBlur.data());
        ++ended;
        return true;
    }

    int suppressStockPausePopups(int &hiddenCount, int &blurEnded) {
        if (!stockPausePopup) {
            const Class component = klass("UnityEngine", "Component");
            const Class gameObject = klass("UnityEngine", "GameObject");
            const Class boolean = klass("System", "Boolean");
            const Class popup = klass("LLAS.Scene.Live.Mv", "LiveMvPausePopup");
            const Class frame = klass("LLAS", "BasicPopupFrame");
            if (!api.class_is_assignable_from(component, popup) || !api.class_is_assignable_from(component, frame)) {
                throw std::runtime_error("Original MV pause popup is not a Unity component");
            }
            popupFrame = method(component, "GetComponentInParent", false, component, {klass("System", "Type")});
            popupGameObject = method(component, "get_gameObject", false, gameObject);
            setPopupActive = method(gameObject, "SetActive", false, klass("System", "Void"), {boolean});
            isPopupActive = method(gameObject, "get_activeInHierarchy", false, boolean);
            stockPauseFrame = frame;
            stockPausePopup = popup;
        }
        const Ref popups = findObjects(stockPausePopup);
        if (!popups) throw std::runtime_error("Original MV pause popup query unavailable");
        const auto count = api.array_length(popups);
        if (count > 8) throw std::runtime_error("Too many active original MV pause popups");
        if (count == 0) return 0;
        const Ref frameType = api.type_get_object(api.class_get_type(stockPauseFrame));
        if (!frameType) throw std::runtime_error("Original popup frame type is unavailable");
        void *frameArgs[] = {frameType};
        int visible = 0;
        uint8_t hidden = 0;
        void *hideArgs[] = {&hidden};
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref popup = arrayItem(popups, i);
            if (!popup || api.object_get_class(popup) != stockPausePopup) {
                throw std::runtime_error("Unexpected original MV pause popup type");
            }
            // The specific MV content is nested inside the stock frame, which owns its buttons and blur.
            const Ref frame = call(popupFrame, popup, frameArgs);
            if (!frame || !api.class_is_assignable_from(stockPauseFrame, api.object_get_class(frame))) {
                ++visible;
                continue;
            }
            const Ref object = call(popupGameObject, frame);
            if (!object) throw std::runtime_error("Original MV pause popup frame object is unavailable");
            if (value<uint8_t>(isPopupActive, object)) {
                if (!clearStockPauseBlur(frame, blurEnded)) {
                    ++visible;
                    continue;
                }
                call(setPopupActive, object, hideArgs);
                if (value<uint8_t>(isPopupActive, object)) ++visible;
                else ++hiddenCount;
            }
        }
        return visible;
    }

    int32_t getDeck(Ref obj, Field field) {
        NullableDeck value{};
        api.field_get_value(obj, field, &value);
        if (value.hasValue > 1) throw std::runtime_error("Original deck field contains an invalid nullable flag");
        return value.hasValue == 1 ? value.value : 0;
    }

    MvGameState readState(Ref current) {
        const Ref selection = call(liveMv, current);
        if (!selection) return {};
        const Ref record = call(live, current);
        const Ref stageRecord = record ? call(liveStage, record) : nullptr;
        return {value<int64_t>(nonce, selection), value<int32_t>(liveMaster, selection),
                stageRecord ? value<int32_t>(difficulty, stageRecord) : 0,
                value<int32_t>(stage, selection), getDeck(selection, stateDeck)};
    }

    std::u16string_view text(Ref value) {
        const int32_t length = value ? api.string_length(value) : 0;
        const char16_t *contents = length > 0 && length < 64 ? api.string_chars(value) : nullptr;
        return contents ? std::u16string_view(contents, static_cast<size_t>(length)) : std::u16string_view{};
    }

    std::string shortSceneName(Ref value) {
        std::string name;
        for (const char16_t c : text(value)) {
            const bool simple = (c >= u'a' && c <= u'z') || (c >= u'A' && c <= u'Z') ||
                                (c >= u'0' && c <= u'9') || c == u'_' || c == u'-';
            name += simple ? static_cast<char>(c) : '?';
            if (name.size() == 24) break;
        }
        return name.empty() ? "?" : name;
    }

    void appendEngineScenes(std::string &description) {
        const Class engineManager = klass("UnityEngine.SceneManagement", "SceneManager");
        const Class engineScene = klass("UnityEngine.SceneManagement", "Scene");
        const Class integer = klass("System", "Int32"), boolean = klass("System", "Boolean");
        const Class string = klass("System", "String");
        const Method sceneCount = method(engineManager, "get_sceneCount", true, integer);
        const Method getScene = method(engineManager, "GetSceneAt", true, engineScene, {integer});
        const Method sceneName = method(engineScene, "get_name", false, string);
        const Method sceneLoaded = method(engineScene, "get_isLoaded", false, boolean);
        const auto count = value<int32_t>(sceneCount);
        description += " scenes=" + std::to_string(count);
        if (count < 0 || count > 32) return;
        for (int32_t index = 0; index < count && index < 8; ++index) {
            void *arguments[] = {&index};
            const Ref boxed = call(getScene, nullptr, arguments);
            if (!boxed || api.object_get_class(boxed) != engineScene) continue;
            const Ref scene = api.object_unbox(boxed);
            if (!scene) continue;
            const std::string name = shortSceneName(call(sceneName, scene));
            if (description.size() + name.size() + 2 > 320) break;
            description += value<uint8_t>(sceneLoaded, scene) ? "+" : "-";
            description += name;
        }
    }

    void appendMvComponents(std::string &description) {
        const Ref director = uniqueObject(liveDirector);
        const Ref entry = uniqueObject(klass("LLAS.Scene.EntryPoint", "LiveMvScene"));
        const Ref threeD = uniqueObject(klass("LLAS.Scene.Live", "Live3DScene"));
        description += std::string(" entry=") + (entry ? "1" : "0") + " 3D=" + (threeD ? "1" : "0");
        description += director ? " director=1" : " director=0";
        if (director) {
            const Class loaderClass = klass("LLAS.Scene.Live", "LiveAssetLoader");
            const Field loaderField = field(liveDirector, "assetLoader", loaderClass);
            Ref loader = nullptr;
            api.field_get_value(director, loaderField, &loader);
            if (loader) {
                const Method done = method(loaderClass, "get_Done", false, klass("System", "Boolean"));
                const Method stageName = method(loaderClass, "get_StageSceneName", false, klass("System", "String"));
                if (value<uint8_t>(done, loader)) {
                    description += " loader=done stage=" + shortSceneName(call(stageName, loader));
                } else {
                    description += " loader=pending";
                }
            } else {
                description += " loader=missing";
            }
            const Ref timeline = call(getTimeline, director);
            if (timeline) {
                const auto time = value<double>(getTime, timeline);
                description += " timeline=" + std::to_string(value<int32_t>(getPlayState, timeline)) + "/";
                description += std::isfinite(time) ? std::to_string(time).substr(0, 9) : "?";
            } else {
                description += " timeline=missing";
            }
            const Ref music = call(getMusic, director);
            if (music) {
                description += value<uint8_t>(isMusicPlaying, music) ? " music=play/" : " music=wait/";
                description += std::to_string(value<int32_t>(getMusicTime, music));
            } else {
                description += " music=missing";
            }
        }
    }

#include "mv_stage_material_motion.inc"
#include "mv_stage_beam_motion.inc"
#include "mv_stage_clip.inc"

    Ref stageRootForMotion(Ref director, const mv_stage_motion::Motion &motion) {
        const Class assetClass = klass("LLAS.DM.ValueObject", "Live3DAssetVO");
        const Class stageClass = klass("LLAS.DM.ValueObject", "LiveStage3DAssetVO");
        const Class modelClass = klass("LLAS.DM.ValueObject", "StageModelPathVO");
        const Class string = klass("System", "String");
        Ref asset = nullptr;
        api.field_get_value(director, field(liveDirector, "asset", assetClass), &asset);
        const Ref stage = asset ? call(method(assetClass, "get_MainStage", false, stageClass), asset) : nullptr;
        const Ref model = stage ? call(method(stageClass, "get_ModelAsset", false, modelClass), stage) : nullptr;
        const auto key = model ? text(call(method(modelClass, "get_Pavement", false, string), model)) : std::u16string_view{};
        if (key != std::u16string(motion.modelKey.begin(), motion.modelKey.end())) {
            throw std::runtime_error("The loaded stage model does not match the configured stage motion");
        }
        const Class gameObject = klass("UnityEngine", "GameObject"), sceneClass = klass("UnityEngine.SceneManagement", "Scene");
        void *args[] = {api.string_new("ElichikaStageRig")};
        const Ref root = call(method(gameObject, "Find", true, gameObject, {string}), nullptr, args);
        const Ref boxed = root ? call(method(gameObject, "get_scene", false, sceneClass), root) : nullptr;
        const Ref scene = boxed ? api.object_unbox(boxed) : nullptr;
        if (!scene || text(call(method(sceneClass, "get_name", false, string), scene)) !=
                      std::u16string(motion.scene.begin(), motion.scene.end())) {
            throw std::runtime_error("The loaded Unity rig does not belong to the configured stage scene");
        }
        return root;
    }

#ifdef ELICHIKA_NATIVE_MV_BEFORE_MOD_PROOF
    std::string loadedStageMesh(Ref stageName) {
        const Class string = klass("System", "String");
        const Class object = klass("UnityEngine", "Object"), gameObject = klass("UnityEngine", "GameObject");
        const Class component = klass("UnityEngine", "Component");
        const Class filter = klass("UnityEngine", "MeshFilter"), mesh = klass("UnityEngine", "Mesh");
        const Class sceneClass = klass("UnityEngine.SceneManagement", "Scene");
        const auto owner = method(component, "get_gameObject", false, gameObject);
        const auto sceneOf = method(gameObject, "get_scene", false, sceneClass);
        const auto sceneName = method(sceneClass, "get_name", false, string);
        const auto sharedMesh = method(filter, "get_sharedMesh", false, mesh);
        const auto meshName = method(object, "get_name", false, string);
        const Ref filters = findObjects(filter);
        const auto count = filters ? api.array_length(filters) : 0;
        if (count > 512) throw std::runtime_error("Stage MeshFilter enumeration exceeded its scope");
        Ref ground = nullptr;
        Ref groundNode = nullptr;
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref item = arrayItem(filters, index);
            const Ref node = item ? call(owner, item) : nullptr;
            const Ref boxed = node ? call(sceneOf, node) : nullptr;
            const Ref scene = boxed ? api.object_unbox(boxed) : nullptr;
            if (!scene || text(call(sceneName, scene)) != text(stageName)) continue;
            const Ref shared = call(sharedMesh, item);
            if (!shared || text(call(meshName, shared)) != u"ground") continue;
            if (ground) throw std::runtime_error("Loaded stage has an ambiguous ground mesh");
            ground = shared;
            groundNode = node;
        }
        if (!ground) return " stageMeshVertices=0";
        const Class integer = klass("System", "Int32");
        const auto vertexCount = value<int32_t>(method(mesh, "get_vertexCount", false, integer), ground);
        std::string result = " stageMeshVertices=" + std::to_string(vertexCount);
        try {
            const Class renderer = klass("UnityEngine", "Renderer"), material = klass("UnityEngine", "Material");
            const Class texture = klass("UnityEngine", "Texture");
            const Class meshRenderer = klass("UnityEngine", "MeshRenderer");
            void *args[] = {api.type_get_object(api.class_get_type(meshRenderer))};
            const Ref boundRenderer = call(method(gameObject, "GetComponent", false, component,
                                                  {klass("System", "Type")}), groundNode, args);
            const Ref materials = boundRenderer ? call(method(renderer, "get_sharedMaterials", false, material, {}, true),
                                                       boundRenderer) : nullptr;
            const auto slots = materials ? api.array_length(materials) : 0;
            if (slots == 0 || slots > 64) return result;
            const auto mainTexture = method(material, "get_mainTexture", false, texture);
            const auto width = method(texture, "get_width", false, integer);
            std::string widths;
            for (int32_t i = 0; i < static_cast<int32_t>(slots); ++i) {
                const Ref item = arrayItem(materials, i);
                const Ref diffuse = item ? call(mainTexture, item) : nullptr;
                if (i) widths += ',';
                widths += std::to_string(diffuse ? value<int32_t>(width, diffuse) : 0);
            }
            result += " stageMaterialTextureWidths=" + widths;
        } catch (const std::exception &) {
            result += " stageMaterialTextureWidths=unavailable";
        }
        return result;
    }

    std::string loadedComparisonIdentity(Ref director, int32_t asset) {
        const Class boolean = klass("System", "Boolean"), string = klass("System", "String");
        const Class assetClass = klass("LLAS.DM.ValueObject", "Live3DAssetVO");
        const Class timelineClass = klass("LLAS.DM.ValueObject", "LiveTimelineAssetVO");
        const Class pathClass = klass("LLAS.DM.ValueObject", "LiveTimelinePathVO");
        // Unity releases the loader after spawning its scene. The live director
        // keeps the asset used to create that loader and its bound PlayableAsset.
        Ref liveAsset = nullptr;
        api.field_get_value(director, field(liveDirector, "asset", assetClass), &liveAsset);
        const Ref timeline = liveAsset ? call(method(assetClass, "get_Timeline", false, timelineClass), liveAsset) : nullptr;
        const Ref path = timeline ? call(method(timelineClass, "get_Asset", false, pathClass), timeline) : nullptr;
        const auto key = path ? text(call(method(pathClass, "get_Pavement", false, string), path)) : std::u16string_view{};
        const Class playableClass = klass("UnityEngine.Playables", "PlayableDirector");
        const Class playableAsset = klass("UnityEngine.Playables", "PlayableAsset");
        const Ref playable = call(getTimeline, director);
        if (key.empty() || !playable || !call(method(playableClass, "get_playableAsset", false, playableAsset), playable)) {
            throw std::runtime_error("Original MV timeline path or bound asset was unavailable during comparison proof");
        }
        constexpr char digits[] = "0123456789abcdef";
        std::string keyHex;
        for (const char16_t c : key) {
            if (c < 0x21 || c > 0x7e) throw std::runtime_error("Unexpected original MV timeline path encoding");
            keyHex += digits[c >> 4];
            keyHex += digits[c & 15];
        }
        const Class liveSceneClass = klass("LLAS.Scene.Live", "Live3DScene");
        const Ref liveScene = uniqueObject(liveSceneClass);
        Ref name = nullptr;
        if (liveScene) api.field_get_value(liveScene, field(liveSceneClass, "stageSceneName", string), &name);
        if (text(name).empty()) throw std::runtime_error("Original MV stage scene name was unavailable during comparison proof");
        const Class engineManager = klass("UnityEngine.SceneManagement", "SceneManager");
        const Class engineScene = klass("UnityEngine.SceneManagement", "Scene");
        void *args[] = {name};
        const Ref boxed = call(method(engineManager, "GetSceneByName", true, engineScene, {string}), nullptr, args);
        const Ref scene = boxed ? api.object_unbox(boxed) : nullptr;
        if (!scene || !value<uint8_t>(method(engineScene, "get_isLoaded", false, boolean), scene)) {
            throw std::runtime_error("Original MV stage scene was not loaded during comparison proof");
        }
        const std::string sceneName = shortSceneName(name);
        std::string identity = "Original MV loaded content asset=" + std::to_string(asset) +
            " timelineKeyHex=" + keyHex + " stageScene=" + sceneName;
        if (sceneName == "bg0006_01_s1") {
            try {
                identity += loadedStageMesh(name);
            } catch (const std::exception &) {
                identity += " stageMeshVertices=unavailable";
            }
        }
        return identity;
    }
#endif

    void appendTransitionWorker(std::string &description, Ref manager) {
        const Class controllerClass = klass("LLAS", "SceneGroupController");
        const Class workerClass = klass("LLAS", "SceneTransitionWorker");
        const Class boolean = klass("System", "Boolean");
        const Class phase = nested(workerClass, "Phase");
        const Method getPhase = method(sceneManager, "get_CurrentTransitionPhase", false, phase);
        description += " phase=" + std::to_string(value<int32_t>(getPhase, manager));
        Ref controller = nullptr;
        api.field_get_value(manager, field(sceneManager, "sceneGroupController", controllerClass), &controller);
        if (!controller) {
            description += " controller=missing";
            return;
        }
        uint8_t paused = 0;
        api.field_get_value(controller, field(controllerClass, "isPause", boolean), &paused);
        description += paused ? " paused=1" : " paused=0";

        Ref worker = nullptr;
        api.field_get_value(controller, field(controllerClass, "worker", workerClass), &worker);
        if (!worker) {
            description += " worker=missing";
            return;
        }
        const Method isFinished = method(workerClass, "get_IsTransitionFinish", false, boolean);
        description += value<uint8_t>(isFinished, worker) ? " worker=finished" : " worker=running";
        const Class dataClass = klass("LLAS", "TransitionDataBase");
        Ref data = nullptr;
        api.field_get_value(worker, field(workerClass, "transitionData", dataClass), &data);
        if (data) {
            const Method targetId = method(api.object_get_class(data), "get_Id", false,
                                           klass("LLAS.DM.Dbapi", "SceneId"));
            description += " target=" + std::to_string(value<int32_t>(targetId, data));
        } else {
            description += " target=missing";
        }
    }

    void appendTransitionServices(std::string &description) {
        const Class popupClass = klass("LLAS", "PopupManager");
        const Method getPopup = method(popupClass, "get_Instance", true, popupClass);
        if (const Ref popup = call(getPopup)) {
            const Method isOpen = method(popupClass, "IsOpen", false, klass("System", "Boolean"));
            description += value<uint8_t>(isOpen, popup) ? " popup=1" : " popup=0";
        } else {
            description += " popup=missing";
        }
        const Method getScale = method(klass("UnityEngine", "Time"), "get_timeScale", true, klass("System", "Single"));
        const auto scale = value<float>(getScale);
        description += " timeScale=" + (std::isfinite(scale) ? std::to_string(scale).substr(0, 7) : "?");
        const Class loadingClass = klass("LLAS", "LoadingManager");
        if (const Ref loading = uniqueObject(loadingClass)) {
            const Class boolean = klass("System", "Boolean");
            const bool showing = value<uint8_t>(method(loadingClass, "get_IsShowing", false, boolean), loading);
            const bool busy = value<uint8_t>(method(loadingClass, "get_IsBusy", false, boolean), loading);
            description += std::string(" loadingShow/Busy=") + (showing ? "1" : "0") + (busy ? "1" : "0");
        }
    }

    std::string describeMvTransition(Ref manager, bool transitioning) {
        int32_t currentScene = 0;
        std::string description = "MV startup scene=";
        try {
            if (manager) currentScene = value<int32_t>(sceneId, manager);
            description += manager ? std::to_string(currentScene) : "missing";
        } catch (const std::exception &) {
            description += "?";
        }
        description += transitioning ? " transition=1" : " transition=0";
        if (manager) {
            try {
                appendTransitionWorker(description, manager);
            } catch (const std::exception &) {
                description += " workerProbe=?";
            }
            try {
                appendTransitionServices(description);
            } catch (const std::exception &) {
                description += " servicesProbe=?";
            }
        }
        try {
            appendMvComponents(description);
        } catch (const std::exception &) {
            description += " objects=?";
        }
        if (currentScene == mvScene) {
            try {
                const Class quality = klass("LLAS.DM.ValueObject", "LiveQualitySettingVO");
                const Class boolean = klass("System", "Boolean");
                const Method selection = method(klass("LLAS.DM", "LiveMvDM"), "GetLiveQualitySettingVO", true, quality);
                const Ref settings = call(selection);
                if (settings) {
                    description += value<uint8_t>(method(quality, "get_IsQuality3D", false, boolean), settings) ?
                                   " quality3D=1" : " quality3D=0";
                    description += value<uint8_t>(method(quality, "get_MovieLive", false, boolean), settings) ?
                                   " movie=1" : " movie=0";
                }
            } catch (const std::exception &) {
                description += " quality=?";
            }
        }
        try {
            appendEngineScenes(description);
        } catch (const std::exception &) {
            description += " scenes=?";
        }
        return description;
    }

#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
    std::u16string privateEndpoint;

    void configurePrivateEndpoint(uint16_t port) {
        requireLocalEndpoint();
        const Class server = klass("DotUnder", "ServerConfig");
        const Field serverEndpoint = field(server, "ServerEndpoint", klass("System", "String"));
        constexpr uint32_t staticField = 0x10;
        if (!(api.field_get_flags(serverEndpoint) & staticField)) {
            throw std::runtime_error("The original endpoint field is not static");
        }
        api.runtime_class_init(server);
        const std::string endpointText = "http://127.0.0.1:" + std::to_string(port);
        Ref endpointValue = api.string_new(endpointText.c_str());
        if (!endpointValue) throw std::runtime_error("The private preview endpoint could not be constructed");
        api.field_static_set_value(serverEndpoint, endpointValue);
        privateEndpoint.assign(endpointText.begin(), endpointText.end());
        requireLocalEndpoint();
    }
#endif

#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
    bool launcherReady() {
        const Class launcher = klass("LLAS", "Launcher");
        const Field initialized = field(launcher, "isInitialized", klass("System", "Boolean"));
        if (!(api.field_get_flags(initialized) & 0x10)) {
            throw std::runtime_error("Original launcher readiness is not static");
        }
        api.runtime_class_init(launcher);
        uint8_t ready = 0;
        api.field_static_get_value(initialized, &ready);
        return ready != 0;
    }
#endif

    void requireLocalEndpoint() {
        const auto configured = text(call(endpoint));
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
        if (!privateEndpoint.empty()) {
            if (configured != privateEndpoint) throw std::runtime_error("The private preview endpoint was not selected");
            return;
        }
#endif
        if (configured != u"http://localhost:8080" && configured != u"http://localhost:8080/" &&
            configured != u"http://127.0.0.1:8080" && configured != u"http://127.0.0.1:8080/") {
            throw std::runtime_error("Isolated native account requires the original local server endpoint");
        }
    }

    bool retainedLocalAccount(int32_t userId, bool allowed, const AuthorizationKey &key) {
        requireLocalEndpoint();
        const Ref storedId = call(currentUserId);
        if (!storedId) return false;
        if (!allowed || api.object_get_class(storedId) != klass("System", "Int32")) {
            throw std::runtime_error("Isolated native startup requires a fresh application profile");
        }
        const void *idValue = api.object_unbox(storedId);
        int32_t id = 0;
        if (idValue) std::memcpy(&id, idValue, sizeof(id));
        if (id != userId) throw std::runtime_error("The stored original account differs from the private preview");
        const Ref password = call(method(klass("DotUnder", "UserKey"), "GetPW", true, byte, {}, true));
        if (!password || api.array_length(password) != key.size()) {
            throw std::runtime_error("The stored original key differs from the private preview");
        }
        uint8_t different = 0;
        for (int32_t i = 0; i < static_cast<int32_t>(key.size()); ++i) {
            const Ref boxed = arrayItem(password, i);
            const auto *value = boxed && api.object_get_class(boxed) == byte
                    ? static_cast<const uint8_t *>(api.object_unbox(boxed)) : nullptr;
            if (!value) throw std::runtime_error("The stored original key format differs");
            different |= *value ^ key[i];
        }
        if (different) throw std::runtime_error("The stored original key differs from the private preview");
        return true;
    }

    void prepareLocalStartup(int32_t userId, bool allowStored, const AuthorizationKey &key) {
        if (retainedLocalAccount(userId, allowStored, key)) {
            if (value<uint8_t>(isAutomaticPlatformSignIn)) {
                throw std::runtime_error("The retained fixture has automatic Play Games sign-in enabled");
            }
            return;
        }
        if (call(state)) throw std::runtime_error("Isolated native startup requires a fresh application profile");
        if (!value<uint8_t>(isAutomaticPlatformSignIn)) return;
        // Use the original opt-out action for optional Play Games sign-in.
        // Splash will still take its ordinary path to Title and Elichika login.
        call(turnOffAutomaticPlatformSignIn);
        if (value<uint8_t>(isAutomaticPlatformSignIn)) {
            throw std::runtime_error("Original optional platform sign-in remains enabled");
        }
        call(savePreferences);
    }

    Ref makeCompletion() {
        const Ref type = api.type_get_object(api.class_get_type(action));
        const Ref methodInfo = api.method_get_object(completionMethod, nullptr);
        if (!type || !methodInfo) throw std::runtime_error("Original managed completion method unavailable");
        void *completionArgs[] = {type, methodInfo};
        const Ref callback = call(createDelegate, nullptr, completionArgs);
        if (!callback || api.object_get_class(callback) != action) {
            throw std::runtime_error("Original managed completion delegate unavailable");
        }
        return callback;
    }

    bool loginLocal(int32_t userId, int32_t priorCount, AuthorizationKey &key, bool allowStored) {
        const bool retained = retainedLocalAccount(userId, allowStored, key);
        const Ref callback = makeCompletion();
        if (!retained) {
            const Ref managedKey = api.array_new(byte, key.size());
            if (!managedKey) throw std::runtime_error("Original authorization array allocation failed");
            for (int32_t i = 0; i < static_cast<int32_t>(key.size()); ++i) {
                const Ref item = api.value_box(byte, &key[i]);
                if (!item) throw std::runtime_error("Original authorization array element unavailable");
                void *args[] = {item, &i};
                call(setArrayItem, managedKey, args);
            }
            void *credentialArgs[] = {&userId, managedKey};
            call(setIdAndPassword, nullptr, credentialArgs);
        }
        bool useServerCount = !retained;
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
        // The private child publishes the committed count for this exact account.
        // Unity may have been interrupted before saving the last successful login.
        useServerCount = useServerCount || !privateEndpoint.empty();
#endif
        if (useServerCount) {
            void *countArgs[] = {&priorCount};
            call(setAuthCount, nullptr, countArgs);
        }
        erase_key(key);
        void *loginArgs[] = {callback};
        // AuthDM invokes this original, harmless System.Action after installing
        // the real account response and updating its original asset database.
        call(login, nullptr, loginArgs);
        return retained;
    }

    void choosePreviewLanguage() {
        requireLocalEndpoint();
        const Ref languages = call(getLanguages);
        if (!languages || api.array_length(languages) > 12) {
            throw std::runtime_error("Original language list unavailable");
        }
        Ref english = nullptr;
        for (int32_t i = 0; i < static_cast<int32_t>(api.array_length(languages)); ++i) {
            const Ref entry = arrayItem(languages, i);
            if (!entry || text(call(languageCode, entry)) != u"en") continue;
            if (english) throw std::runtime_error("Original English language value is ambiguous");
            english = entry;
        }
        if (!english) throw std::runtime_error("Original English language value unavailable");
        void *arguments[] = {english};
        call(setLanguage, nullptr, arguments);
        call(savePreferences);
    }

    void chooseLabLanguage(Ref manager) {
        choosePreviewLanguage();
        openScene(manager, splashTransitionData, splashCtor, splashId, splashScene);
    }

    void requestPlay(MvBootstrapRequest request) {
        void *liveArgs[] = {&request.liveMaster};
        const Ref source = call(deckSource, nullptr, liveArgs);
        if (!source || value<uint8_t>(is2d, source) || value<uint8_t>(isMovie, source)) {
            throw std::runtime_error("Original selector does not expose a 3D MV for this live");
        }
        const Ref tabs = call(getTabs, nullptr, liveArgs);
        const Ref stages = call(getStages, nullptr, liveArgs);
        if (!tabs || !stages || api.array_length(tabs) > 12 || api.array_length(stages) > 64) {
            throw std::runtime_error("Original deck or stage catalog is unavailable");
        }
        Ref deckTab = nullptr;
        for (int32_t i = 0; i < static_cast<int32_t>(api.array_length(tabs)); ++i) {
            const Ref item = arrayItem(tabs, i);
            if (!item || getDeck(item, tabDeck) != request.deck || value<int32_t>(deckTabLive, item) != request.liveMaster) continue;
            if (deckTab) throw std::runtime_error("Original deck tab is ambiguous");
            deckTab = item;
        }
        bool foundStage = false;
        for (int32_t i = 0; i < static_cast<int32_t>(api.array_length(stages)); ++i) {
            const Ref item = arrayItem(stages, i);
            if (!item || value<int32_t>(stageId, item) != request.stage || value<uint8_t>(stageLocked, item)) continue;
            if (foundStage) throw std::runtime_error("Original selected stage is ambiguous");
            foundStage = true;
        }
        if (!deckTab || !foundStage) throw std::runtime_error("Original game does not offer the requested deck and unlocked stage");
        // This overload invokes its completion delegate after populating the live state.
        // A genuine no-op Action lets the original call complete without starting UI.
        void *args[] = {deckTab, &request.difficulty, &request.stage, makeCompletion()};
        call(play, nullptr, args);
    }

    std::string loadedCostumes(Ref director, int32_t deck) {
        const Class assetClass = klass("LLAS.DM.ValueObject", "Live3DAssetVO");
        const Class memberClass = klass("LLAS.DM.ValueObject", "LiveMember3DAssetVO");
        const Class modelClass = klass("LLAS.DM.ValueObject", "MemberModelPathVO");
        Ref asset = nullptr;
        api.field_get_value(director, field(liveDirector, "asset", assetClass), &asset);
        const Ref members = asset ? call(method(assetClass, "get_Members", false, memberClass, {}, true), asset) : nullptr;
        const auto count = members ? api.array_length(members) : 0;
        if (!count || count > 12) throw std::runtime_error("Original loaded MV cast is unavailable");
        const auto memberId = method(memberClass, "get_MemberMasterId", false, klass("System", "Int32"));
        const auto model = method(memberClass, "get_ModelAsset", false, modelClass);
        const auto nullable = api.class_from_type(api.method_get_return_type(named_method(memberClass, "get_SuitId", 0)));
        uint32_t alignment = 0;
        if (!nullable || std::strcmp(api.class_get_name(nullable), "Nullable`1") ||
            api.class_value_size(nullable, &alignment) != sizeof(NullableDeck)) {
            throw std::runtime_error("Original loaded MV suit layout differs");
        }
        const auto suit = field(memberClass, "<SuitId>k__BackingField", nullable);
        std::string result = ". Original MV costumes deck=" + std::to_string(deck) + " members=";
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref member = arrayItem(members, index);
            if (!member || !call(model, member)) throw std::runtime_error("Original loaded MV member model is unavailable");
            if (index) result += ",";
            result += std::to_string(value<int32_t>(memberId, member)) + ":" + std::to_string(getDeck(member, suit));
        }
        return result;
    }

    void openScene(Ref manager, Class dataClass, Method constructor, Method sceneAccessor, int32_t expected) {
        const Ref data = api.object_new(dataClass);
        if (!data) throw std::runtime_error("Original scene transition data allocation failed");
        call(constructor, data);
        if (value<int32_t>(sceneAccessor, data) != expected) throw std::runtime_error("Original transition destination differs");
        int32_t back = noScene;
        void *args[] = {data, &back};
        call(transition, manager, args);
    }

    PlaybackReading readPlayback(Ref timeline, Ref music) {
        if (!getDuration) {
            const Class musicClass = klass("LLAS.Scene.Live.Components", "LiveMusicMachine");
            const Class playableClass = klass("UnityEngine.Playables", "PlayableDirector");
            const Class durationClass = klass("System", "Double");
            const Class integer = klass("System", "Int32");
            const Class boolean = klass("System", "Boolean");
            const Method duration = method(playableClass, "get_duration", false, durationClass);
            getMusicLength = method(musicClass, "get_MusicLength", false, integer);
            isMusicPaused = method(musicClass, "get_IsPausedMusic", false, boolean);
            getDuration = duration;
        }
        const double timelineDuration = value<double>(getDuration, timeline);
        const double audioDuration = value<int32_t>(getMusicLength, music) / 1000.0;
        const double position = value<double>(getTime, timeline);
        if (!std::isfinite(timelineDuration) || !std::isfinite(position) ||
            timelineDuration <= 0 || audioDuration <= 0 || position < 0) {
            throw std::runtime_error("Original MV playback clocks are unavailable");
        }
        return {position, std::min(timelineDuration, audioDuration), value<int32_t>(getMusicTime, music),
                value<int32_t>(getPlayState, timeline) == playing, value<uint8_t>(isMusicPlaying, music) != 0,
                value<uint8_t>(isMusicPaused, music) != 0};
    }

    bool setPlaybackPaused(bool pause, const PlaybackReading &playback, int32_t &before, int32_t &after) {
        const Class scene = klass("LLAS.Scene.EntryPoint", "LiveMvScene");
        const Ref entry = uniqueObject(scene);
        if (!entry) return false;
        const Class mediatorClass = klass("LLAS.Scene.Live", "LivePauseMediator");
        const Class mediatorState = nested(mediatorClass, "State");
        Ref mediator = nullptr;
        api.field_get_value(entry, field(scene, "pauseMediator", mediatorClass), &mediator);
        if (!mediator) return false;
        const Field stateField = field(mediatorClass, "currentState", mediatorState);
        api.field_get_value(mediator, stateField, &before);
        after = before;
        const int32_t expected = pause ? 2 : 0;
        const bool clocksMatch = playback.timelinePlaying != pause && playback.musicPaused == pause;
        // The stock mediator can still report Paused after the original MV has
        // started both clocks. Only treat the transport as already settled
        // when the real timeline and audio agree with its state.
        if (before == expected && clocksMatch) return true;
        if (before != 0 && before != 2) return false;

        const Class bus = klass("LLAS.MBus.Live", pause ? "PauseMBus" : "ResumeMBus");
        Ref channel = nullptr;
        api.field_get_value(mediator, field(mediatorClass, pause ? "pauseMBus" : "resumeMBus", bus), &channel);
        const Class parent = api.class_get_parent(bus);
        if (!channel || !parent || api.object_get_class(channel) != bus) return false;
        const Class boolean = klass("System", "Boolean");
        const Class noResult = klass("System", "Void");
        const Method dispatch = method(parent, "Dispatch", false, noResult);
        Method broadcast = nullptr;
        if (pause) {
            const Class message = klass("LLAS.MBus.Live", "PauseMessage");
            uint32_t alignment = 0;
            if (api.class_value_size(message, &alignment) != 1) return false;
            field(message, "<IsWaitingTutorialAction>k__BackingField", boolean);
            broadcast = method(parent, "Broadcast", false, noResult, {message});
        } else {
            broadcast = method(parent, "Broadcast", false, noResult);
        }
        const Method setPause = method(klass("LLAS.DM", "LiveGamePauseDM"), "SetPause", true, noResult, {boolean});
        uint8_t paused = pause;
        uint8_t waitingForTutorial = 0;
        void *pauseArgs[] = {&paused};
        void *broadcastArgs[] = {&waitingForTutorial};
        call(setPause, nullptr, pauseArgs);
        // Use the registered receivers directly. The MV manager's separate UI
        // pause request opens the stock game menu.
        call(broadcast, channel, pause ? broadcastArgs : nullptr);
        call(dispatch, channel);
        api.field_get_value(mediator, stateField, &after);
        return after == expected;
    }

    void resumePausedRender(Ref director) {
        const Class camera = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
        const Method getCamera = method(klass("LLAS.Scene.Live", "LiveDirectorBase"), "get_CameraManager", false, camera);
        const Method isPaused = method(camera, "get_IsPause", false, klass("System", "Boolean"));
        const Ref manager = call(getCamera, director);
        if (!manager || api.object_get_class(manager) != camera) {
            throw std::runtime_error("Original paused preview camera manager is unavailable");
        }
        // Preserve the original director/audio pause and let the stock camera
        // manager draw it. Its pause normally blits the retained pause image.
        if (value<uint8_t>(isPaused, manager)) {
            call(method(camera, "Resume", false, klass("System", "Void")), manager);
        }
        if (value<uint8_t>(isPaused, manager)) {
            throw std::runtime_error("Original preview still uses the frozen pause capture");
        }
    }

    bool seekPlayback(Ref director, Ref timeline, Ref music, double seconds, const PlaybackReading &before) {
        if (seconds > before.duration || !before.musicPlaying || before.audioTime < 0) return false;
        const Class actor = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class synchronizerClass = klass("LLAS.Scene.Live", "LiveTimeSynchronizer");
        const Ref synchronizer = call(method(actor, "get_TimeSynchronizer", false, synchronizerClass), director);
        if (!synchronizer) return false;
        const Class playableClass = klass("UnityEngine.Playables", "PlayableDirector");
        const Class musicClass = klass("LLAS.Scene.Live.Components", "LiveMusicMachine");
        const Class boolean = klass("System", "Boolean");
        const Class integer = klass("System", "Int32");
        const Class noResult = klass("System", "Void");
        const Method seek = method(synchronizerClass, "SeekTime", false, noResult, {integer});
        const Method seekMode = method(musicClass, "get_EnableSeekMode", false, boolean);
        const Method setSeekMode = method(musicClass, "set_EnableSeekMode", false, noResult, {boolean});
        const Method resume = method(playableClass, "Resume", false, noResult);
        const Method pause = method(playableClass, "Pause", false, noResult);
        const Method evaluate = method(playableClass, "Evaluate", false, noResult);
        const bool rewind = seconds + 0.001 < before.position;
        const bool wasPaused = !before.timelinePlaying;
        const bool seekWasEnabled = value<uint8_t>(seekMode, music);
        const auto lastMillis = static_cast<int32_t>(before.duration * 1000.0) - 1;
        int32_t milliseconds = std::min(static_cast<int32_t>(std::llround(seconds * 1000.0)), lastMillis);
        if (milliseconds < 0) return false;
        uint8_t enabled = 1;
        uint8_t original = seekWasEnabled;
        void *enableArgs[] = {&enabled};
        void *restoreArgs[] = {&original};
        void *seekArgs[] = {&milliseconds};
        Method stop = nullptr, playTimeline = nullptr, resetComponents = nullptr;
        if (rewind) {
            // Newly built mixers clear remembered clip indices. Reusing the
            // current graph on rewind can leave old no-seek tracks active.
            stop = method(playableClass, "Stop", false, noResult);
            playTimeline = method(playableClass, "Play", false, noResult);
            resetComponents = method(actor, "ResetComponents", false, noResult, {boolean});
        }
        try {
            if (!seekWasEnabled) call(setSeekMode, music, enableArgs);
            if (rewind) {
                uint8_t fullReset = 0;
                void *resetArgs[] = {&fullReset};
                call(stop, timeline);
                call(resetComponents, director, resetArgs);
                call(playTimeline, timeline);
            } else if (wasPaused) {
                // SeekTime requests the stock pause flow when the director is
                // already paused. Temporarily resume only the director.
                call(resume, timeline);
            }
            call(seek, synchronizer, seekArgs);
            if (wasPaused) call(pause, timeline);
            if (wasPaused || rewind) call(evaluate, timeline);
        } catch (...) {
            if (!seekWasEnabled) call(setSeekMode, music, restoreArgs);
            if (wasPaused) call(pause, timeline);
            throw;
        }
        if (!seekWasEnabled) call(setSeekMode, music, restoreArgs);
        const auto observed = readPlayback(timeline, music);
        return observed.timelinePlaying == before.timelinePlaying && observed.musicPaused == before.musicPaused &&
               std::abs(observed.position * 1000.0 - milliseconds) <= 120.0 &&
               std::abs(static_cast<int64_t>(observed.audioTime) - milliseconds) <= 120;
    }

    struct EditableOutput { Ref director = nullptr, track = nullptr; };

    std::pair<EditableOutput, EditableOutput> findEditableOutputs(Ref director, Ref rootTimeline) {
        const Class actor = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class refererClass = klass("LLAS.Scene.Live", "PlayableDirectorReferer");
        const Class playable = klass("UnityEngine.Playables", "PlayableDirector");
        const Class playableAsset = klass("UnityEngine.Playables", "PlayableAsset");
        const Class timelineAsset = klass("UnityEngine.Timeline", "TimelineAsset");
        const Class trackAsset = klass("UnityEngine.Timeline", "TrackAsset");
        const Class integer = klass("System", "Int32");
        const Method asset = method(playable, "get_playableAsset", false, playableAsset);
        const Method trackCount = method(timelineAsset, "get_outputTrackCount", false, integer);
        const Method getTrack = method(timelineAsset, "GetOutputTrack", false, trackAsset, {integer});
        const Method parent = method(trackAsset, "get_parent", false, playableAsset);
        const Method objectName = method(klass("UnityEngine", "Object"), "get_name", false, klass("System", "String"));
        const Ref referer = call(method(actor, "get_DirectorReferer", false, refererClass), director);
        std::array<Ref, 4> layers{rootTimeline};
        if (referer) {
            layers[1] = call(method(refererClass, "get_Motion", false, playable), referer);
            layers[2] = call(method(refererClass, "get_Facial", false, playable), referer);
            layers[3] = call(method(refererClass, "get_Effect", false, playable), referer);
        }
        const Class animationTrack = klass("UnityEngine.Timeline", "AnimationTrack");
        const Class effectTrack = klass("LLAS.Components.Timeline", "CustomControlTrack");
        std::array<Ref, 4> visited{};
        size_t visitedCount = 0;
        EditableOutput cameraOutput{}, floorOutput{};
        bool cameraAmbiguous = false, floorAmbiguous = false;
        for (const Ref layer : layers) {
            const Ref timeline = layer ? call(asset, layer) : nullptr;
            const auto end = visited.begin() + visitedCount;
            if (!timeline || std::find(visited.begin(), end, timeline) != end ||
                !api.class_is_assignable_from(timelineAsset, api.object_get_class(timeline))) continue;
            visited[visitedCount++] = timeline;
            const int32_t count = value<int32_t>(trackCount, timeline);
            if (count < 0 || count > 256) return {};
            for (int32_t i = 0; i < count; ++i) {
                void *args[] = {&i};
                const Ref track = call(getTrack, timeline, args);
                if (!track) continue;
                const Class type = api.object_get_class(track);
                if (type != animationTrack && type != effectTrack) continue;
                const auto n = text(call(objectName, track));
                const bool camera = type == animationTrack && n == u"Camera1";
                const bool floor = type == effectTrack && n == u"Floor";
                if (!camera && !floor) continue;
                const Ref p = call(parent, track);
                if (!p || !api.class_is_assignable_from(trackAsset, api.object_get_class(p))) continue;
                const auto parentName = text(call(objectName, p));
                if (camera && parentName == u"CameraMotion") {
                    cameraAmbiguous |= cameraOutput.track != nullptr;
                    cameraOutput = {layer, track};
                } else if (floor && parentName == u"Control") {
                    const Ref group = call(parent, p);
                    if (group && text(call(objectName, group)) == u"Expert") {
                        const Ref stageEffect = call(parent, group);
                        if (stageEffect && text(call(objectName, stageEffect)) == u"StageEffect") {
                            floorAmbiguous |= floorOutput.track != nullptr;
                            floorOutput = {layer, track};
                        }
                    }
                }
            }
        }
        return {cameraAmbiguous ? EditableOutput{} : cameraOutput, floorAmbiguous ? EditableOutput{} : floorOutput};
    }

#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
#include "mv_floor_scene.inc"
#endif
#include "mv_floor_preview.inc"
#if defined(ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF) || defined(ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY) || defined(ELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
    Ref loadedMvQuality(Ref director, Class quality) {
        Ref settings = nullptr;
        api.field_get_value(director, field(liveDirector, "qualitySetting", quality), &settings);
        return settings;
    }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
#include "mv_floor_quality_proof.inc"
#endif
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
#include "mv_preview_quality.inc"
#endif
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
#include "mv_live_camera_preview.inc"
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF
#include "mv_floor_render_proof.inc"
#endif
#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
#include "mv_camera_clip_proof.inc"
#endif

#ifdef ELICHIKA_NATIVE_MV_EDITED_REPLAY_OBSERVER
    struct ObservedReplayTrack {
        uintptr_t clips = 0;
        double start = -1.0;
        double duration = 0.0;
        bool sameEffectAsset = false;
    };

    ObservedReplayTrack inspectReplayTrack(Ref track, std::u16string_view addedName, bool floor) {
        const Class trackAsset = klass("UnityEngine.Timeline", "TrackAsset");
        const Class clipClass = klass("UnityEngine.Timeline", "TimelineClip");
        const Class string = klass("System", "String");
        const Class unityObject = klass("UnityEngine", "Object");
        const Class real = klass("System", "Double");
        const Ref clips = call(method(trackAsset, "get_clips", false, clipClass, {}, true), track);
        if (!clips) return {};
        const uintptr_t count = api.array_length(clips);
        if (!count || count > 128) return {};
        const Method getName = method(clipClass, "get_displayName", false, string);
        const Method getStart = method(clipClass, "get_start", false, real);
        const Method getDuration = method(clipClass, "get_duration", false, real);
        const Method getAsset = method(clipClass, "get_asset", false, unityObject);
        const Class control = floor ? klass("LLAS.Components.Timeline", "CustomControlClip") : nullptr;
        Ref addedAsset = nullptr, stockAsset = nullptr;
        ObservedReplayTrack found{};
        found.clips = count;
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref clip = arrayItem(clips, i);
            if (!clip) continue;
            const auto name = text(call(getName, clip));
            if (name == addedName) {
                if (found.start >= 0.0) throw std::runtime_error("Original replay edit clip is ambiguous");
                found.start = value<double>(getStart, clip);
                found.duration = value<double>(getDuration, clip);
                if (floor) addedAsset = call(getAsset, clip);
            } else if (floor && name == u"fx_flo_so2035_01" &&
                       std::abs(value<double>(getStart, clip) - 18.316666666666666) < 0.000001) {
                if (stockAsset) throw std::runtime_error("Original replay Floor source clip is ambiguous");
                stockAsset = call(getAsset, clip);
            }
        }
        found.sameEffectAsset = addedAsset && addedAsset == stockAsset && api.object_get_class(addedAsset) == control;
        return found;
    }

    std::optional<std::string> observeEditedReplay(Ref director, Ref rootTimeline, double position) {
        const auto [cameraOutput, floorOutput] = findEditableOutputs(director, rootTimeline);
        const Ref cameraTrack = cameraOutput.track, floorTrack = floorOutput.track;
        const Class actor = klass("LLAS.Scene.Live", "LiveDirectorBase");
        if (!cameraTrack || !floorTrack) return {};
        const auto camera = inspectReplayTrack(cameraTrack, u"Timeline QA", false);
        const auto floor = inspectReplayTrack(floorTrack, u"Floor QA", true);
        const Class managerClass = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
        const Class coreClass = klass("LLAS.Scene.Live.Components", "LiveCoreCamera");
        const Class workClass = klass("LLAS.Scene.Live.Components", "LiveCoreCameraWork");
        const Class unityCamera = klass("UnityEngine", "Camera");
        const Class single = klass("System", "Single");
        const Ref manager = call(method(actor, "get_CameraManager", false, managerClass), director);
        const Ref main = manager ? call(method(managerClass, "get_MainCamera", false, coreClass), manager) : nullptr;
        const Ref work = main ? call(method(coreClass, "get_CameraWork", false, workClass), main) : nullptr;
        const Ref rendered = main ? call(method(coreClass, "get_Camera", false, unityCamera), main) : nullptr;
        if (!work || !rendered || !camera.clips || !floor.clips) return {};
        float authored = 0.0;
        api.field_get_value(work, field(workClass, "clipFov", single), &authored);
        const float renderedFov = value<float>(method(unityCamera, "get_fieldOfView", false, single), rendered);
        if (!std::isfinite(authored) || authored <= 1 || !std::isfinite(renderedFov) || renderedFov <= 1) return {};
        return "Original replay t=" + std::to_string(position) + " cam=" + std::to_string(camera.clips) +
               " added=" + std::to_string(camera.start) + "/" + std::to_string(camera.duration) +
               " clipFov=" + std::to_string(authored) + " cameraFov=" + std::to_string(renderedFov) +
               " floor=" + std::to_string(floor.clips) +
               " added=" + std::to_string(floor.start) + "/" + std::to_string(floor.duration) +
               (floor.sameEffectAsset ? " sameFloorAsset=1" : " sameFloorAsset=0");
    }
#endif
};
}  // namespace

struct MvBootstrap {
    explicit MvBootstrap(MvBootstrapRequest value) : request(value) {}
    ~MvBootstrap() { erase_key(authKey); }
    MvBootstrapRequest request;
    std::thread::id unityThread;
    Clock::time_point phaseStarted{};
    Clock::time_point nextTransitionDiagnostic{};
    int status = MV_BOOTSTRAP_WAITING_FOR_SERVICES;
    int64_t nonceBefore = 0;
    int64_t activeNonce = 0;
    std::string detail = "Waiting for the application-owned UnityMain callback";
    MvPlaybackProgress playback;
    std::mutex playbackMutex;
    MvPlaybackSnapshot playbackSnapshot{};
    std::optional<PlaybackCommand> pendingPlaybackCommand;
    int64_t latestPlaybackRequest = 0;
    Clock::time_point nextPlaybackSample{};
#ifdef ELICHIKA_NATIVE_MV_EDITED_REPLAY_OBSERVER
    bool observedEditedReplay = false;
#endif
    int32_t userId = 0, priorAuthCount = 0;
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
    uint16_t privatePort = 0;
#endif
    bool localStartupPrepared = false, languageRequested = false, authRequested = false;
#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
    bool directAccountAuthenticated = false;
#endif
    bool allowStoredLocalAccount = false;
    bool editorTransport = false;
    AuthorizationKey authKey{};
    std::unique_ptr<Api> api;
    std::unique_ptr<Game> game;
    std::unique_ptr<Game::TimelineClipPreview> floorPreview, cameraClipPreview;
    bool checkedClipPreviews = false;
    int32_t loadedQualityMode = 0, loadedStageControl = -1;
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
    int32_t requestedQuality = 0;
    std::optional<Game::PreviewQuality> previewQuality;

    void restorePreviewQuality() {
        if (!previewQuality) return;
        const bool restored = previewQuality->restore();
        previewQuality.reset();
        if (!restored) throw std::runtime_error("Original preview quality read bindings did not restore");
    }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
    std::optional<Game::FloorQualityProof> floorQuality;

    void restoreFloorQuality() {
        if (!floorQuality) return;
        floorQuality->restore();
        floorQuality.reset();
    }
#endif
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
    std::unique_ptr<Game::CameraPreview> cameraPreview;
    Clock::time_point nextCameraCheck{};
    unsigned cameraCheckAttempts = 0;
    MvFreeCameraSnapshot freeCameraSnapshot{};
    std::optional<FreeCameraCommand> queuedFreeCamera;
    int64_t latestFreeCameraRequest = 0;
    int64_t awaitingFreeCameraFrame = 0;
    Clock::time_point freeCameraDeadline{};
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF
    int floorRenderRevision = 0;
    int floorRenderLastFrame = -1;
    int floorRenderSamples = 0;
    bool floorRenderProbeFailed = false;
#endif
#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
    std::vector<uint8_t> cameraProofBytes;
    std::unique_ptr<Game::CameraClipProof> cameraClipProof;
    bool cameraClipProofFailed = false;
#endif
    std::optional<mv_stage_motion::Motion> stageMotion;
    std::unique_ptr<Game::StageAnimationClip> stageClip;

    void bindStageMotion(Ref director, Ref playable) {
        if (!stageMotion) return;
        const Ref root = game->stageRootForMotion(director, *stageMotion);
        stageClip = std::make_unique<Game::StageAnimationClip>(*game, root, playable, *stageMotion);
        stageMotion.reset();
    }

    void tickStageMotion(void *handle) {
        if (!stageClip || handle != borrowedHandle || !api->thread_current() || api->domain_get() != game->domain) return;
        try {
            if (!stageClip->sample()) throw std::runtime_error("The configured Unity stage rig was unloaded");
        } catch (...) {
            stageClip->close();
            stageClip.reset();
            throw;
        }
#ifdef ELICHIKA_NATIVE_MV_STAGE_RIG_PROOF
        if (stageClip && editorTransport && request.asset == 1203503) observeStageRigProof();
#endif
    }

#ifdef ELICHIKA_NATIVE_MV_STAGE_RIG_PROOF
    unsigned stageRigSamples = 0;

    std::string observeStageBeamProof(double time) {
        auto &motion = *stageClip->beams;
        if (motion.emitters.size() != 1) throw std::runtime_error("Unexpected authored beam fixture shape");
        const auto &emitter = motion.emitters.front();
        const auto meshObject = api->gchandle_get_target(emitter.mesh);
        const auto renderObject = api->gchandle_get_target(emitter.renderer);
        const auto filterObject = api->gchandle_get_target(emitter.filter);
        const auto original = api->gchandle_get_target(emitter.original);
        const Class mesh = game->klass("UnityEngine", "Mesh"), integer = game->klass("System", "Int32");
        const Class object = game->klass("UnityEngine", "Object"), renderer = game->klass("UnityEngine", "Renderer");
        const Class vector = game->klass("UnityEngine", "Vector3");
        const auto readVertices = game->method(mesh, "get_vertices", false, vector, {}, true);
        const auto getVisible = game->method(renderer, "get_enabled", false, game->klass("System", "Boolean"));
        const auto id = game->method(object, "GetInstanceID", false, integer);
        const auto shared = game->method(game->klass("UnityEngine", "MeshFilter"), "get_sharedMesh", false, mesh);
        const int32_t originalId = game->value<int32_t>(id, original);
        const auto snapshot = [&](Method method, size_t bytes) {
            const Ref array = game->call(method, meshObject);
            const auto size = array ? api->array_length(array) : 0;
            if (!size || size > 252) throw std::runtime_error("Unexpected native authored beam vertex channel");
            std::string buffer;
            for (int32_t i = 0; i < static_cast<int32_t>(size); ++i) {
                const Ref value = game->arrayItem(array, i);
                const void *raw = value ? api->object_unbox(value) : nullptr;
                if (!raw) throw std::runtime_error("Native beam vertex channel has no value");
                buffer.append(static_cast<const char *>(raw), bytes);
            }
            return buffer;
        };
        const auto triangles = game->method(mesh, "get_triangles", false, integer, {}, true);
        const auto uv = game->method(mesh, "get_uv", false, game->klass("UnityEngine", "Vector2"), {}, true);
        const auto colors = game->method(mesh, "get_colors32", false, game->klass("UnityEngine", "Color32"), {}, true);
        const auto positions = [&]() { return snapshot(readVertices,sizeof(float) * 3); };
        const auto center = [](const std::string &geometry) {
            std::array<float, 3> value{};
            std::memcpy(value.data(), geometry.data() + sizeof(value) * 6, sizeof(value));
            return value;
        };
        const auto tick = static_cast<int32_t>(std::floor(time * 60.0 + 1e-8));
        const bool lit = tick % 4 < 2;
        bool live = (game->value<uint8_t>(getVisible, renderObject) != 0) == lit;
        if (lit) {
            const double angle = (135.0 + tick * 45.0) * 0.017453292519943295;
            const auto value = center(positions());
            live = live && std::abs(value[0] - 2 * std::cos(angle)) < 0.001 && std::abs(value[1] - 2 * std::sin(angle)) < 0.001;
        }
        motion.sample(0);
        const auto tickZero = positions();
        const auto initial = center(tickZero);
        const auto initialIndices = snapshot(triangles, sizeof(int32_t)), initialUV = snapshot(uv, 2 * sizeof(float));
        const auto initialColor = snapshot(colors, 4);
        motion.sample(1.0 / 60.0);
        const auto tickOne = positions();
        const auto moved = center(tickOne);
        constexpr size_t nearBytes = 9 * sizeof(float), secondGrid = 27 * sizeof(float);
        const bool near = tickZero.substr(0, nearBytes) == tickOne.substr(0, nearBytes) &&
                          tickZero.substr(secondGrid, nearBytes) == tickOne.substr(secondGrid, nearBytes);
        bool depth = true;
        for (size_t i = 2 * sizeof(float); i < tickZero.size(); i += 3 * sizeof(float)) {
            depth &= tickZero.compare(i, sizeof(float), tickOne, i, sizeof(float)) == 0;
        }
        const bool indexStable = initialIndices == snapshot(triangles, sizeof(int32_t));
        const bool uvStable = initialUV == snapshot(uv, 2 * sizeof(float));
        const bool colorStable = initialColor == snapshot(colors, 4);
        const bool fixed = near && depth && indexStable && uvStable && colorStable;
        motion.sample(2.001 / 60.0);
        const bool stopped = game->value<uint8_t>(getVisible, renderObject) == 0;
        motion.close();
        stageClip->beams.reset();
        const Ref restoredMesh = game->call(shared, filterObject);
        const bool restored = restoredMesh && game->value<int32_t>(id, restoredMesh) == originalId &&
            game->value<uint8_t>(getVisible, renderObject);
        return " stageBeam tick0X=" + std::to_string(initial[0]) + " tick0Y=" + std::to_string(initial[1]) +
               " tick1X=" + std::to_string(moved[0]) + " tick1Y=" + std::to_string(moved[1]) +
               " live=" + std::to_string(live) + " stop=" + std::to_string(stopped) +
               " fixed=" + std::to_string(fixed) + " restored=" + std::to_string(restored) +
               " near=" + std::to_string(near) + " depth=" + std::to_string(depth) +
               " index=" + std::to_string(indexStable) + " uv=" + std::to_string(uvStable) + " color=" + std::to_string(colorStable);
    }

    std::string observeStageMaterialProof(Ref rig, double time) {
        const Class component = game->klass("UnityEngine", "Component"), type = game->klass("System", "Type");
        const Class renderer = game->klass("UnityEngine", "Renderer"), meshRenderer = game->klass("UnityEngine", "MeshRenderer");
        const Class material = game->klass("UnityEngine", "Material"), transform = game->klass("UnityEngine", "Transform");
        const Class string = game->klass("System", "String"), object = game->klass("UnityEngine", "Object");
        const auto findChild = game->method(transform, "Find", false, transform, {string});
        const auto getComponent = game->method(component, "GetComponent", false, component, {type});
        const auto shared = game->method(renderer, "get_sharedMaterials", false, material, {}, true);
        const auto rendererType = api->type_get_object(api->class_get_type(meshRenderer));
        const auto slots = [&](const char *path) {
            void *findArgs[] = {api->string_new(path)};
            const Ref joint = game->call(findChild, rig, findArgs);
            void *componentArgs[] = {rendererType};
            const Ref node = joint ? game->call(getComponent, joint, componentArgs) : nullptr;
            return node ? game->call(shared, node) : nullptr;
        };
        const Ref tip = slots("Pivot/Arm/Tip"), pedestal = slots("Pedestal");
        if (!tip || api->array_length(tip) != 2 || !pedestal || api->array_length(pedestal) != 1) {
            throw std::runtime_error("Synthetic stage material witness did not find its expected renderers and slots");
        }
        const Ref adjacent = game->arrayItem(tip, 0), animated = game->arrayItem(tip, 1), sharedAlias = game->arrayItem(pedestal, 0);
        const auto getName = game->method(object, "get_name", false, string);
        if (!adjacent || !animated || !sharedAlias || game->text(game->call(getName, animated)) != u"StageMaterial2" ||
            game->text(game->call(getName, adjacent)) != u"StageMaterial1") {
            throw std::runtime_error("Synthetic stage material witness found different material names");
        }
        const auto getId = game->method(object, "GetInstanceID", false, game->klass("System", "Int32"));
        const bool alias = game->value<int32_t>(getId, animated) == game->value<int32_t>(getId, sharedAlias);
        const auto getColor = game->method(material, "GetColor", false, game->klass("UnityEngine", "Color"), {string});
        const auto getOffset = game->method(material, "GetTextureOffset", false, game->klass("UnityEngine", "Vector2"), {string});
        const auto observe = [&](Ref mat) {
            void *emissive[] = {api->string_new("_EmissiveColor")};
            void *tint[] = {api->string_new("_TintColor")};
            void *texture[] = {api->string_new("_MainTex")};
            const auto emission = game->value<std::array<float, 4>>(getColor, mat, emissive);
            const auto color = game->value<std::array<float, 4>>(getColor, mat, tint);
            const auto offset = game->value<std::array<float, 2>>(getOffset, mat, texture);
            if (emission[1] != 1 || emission[2] != 1 || emission[3] != 1 ||
                color[0] != 1 || color[1] != 1 || color[3] != 1 || offset[1] != 0) {
                throw std::runtime_error("Native stage material sampling changed an unanimated lane");
            }
            return std::array<float, 3>{emission[0], color[2], offset[0]};
        };
        const std::array<float, 3> baseline{1, 1, 0};
        const bool untouched = observe(adjacent) == baseline;
        const auto sample = observe(animated);
        bool restored = false;
        if (stageRigSamples == 2) {
            stageClip->materials->restore();
            restored = observe(animated) == baseline && observe(sharedAlias) == baseline;
        }
        return " stageMaterial time=" + std::to_string(time) + " emissiveR=" + std::to_string(sample[0]) +
               " tintB=" + std::to_string(sample[1]) + " offsetX=" + std::to_string(sample[2]) +
               " adjacent=" + std::to_string(untouched) + " alias=" + std::to_string(alias) +
               " restored=" + std::to_string(restored);
    }

    void observeStageRigProof() {
        try {
            const double time = stageClip->lastTime;
            constexpr double landmarks[]{0.25, 0.65, 1.15};
            if (stageRigSamples >= std::size(landmarks) || time < landmarks[stageRigSamples]) return;
            const Class gameObject = game->klass("UnityEngine", "GameObject"), transform = game->klass("UnityEngine", "Transform");
            const Class vector = game->klass("UnityEngine", "Vector3"), string = game->klass("System", "String");
            const Ref rig = game->call(game->method(gameObject, "get_transform", false, transform), stageClip->object(stageClip->root));
            void *args[] = {game->api.string_new("Pivot/Arm")};
            const Ref arm = game->call(game->method(transform, "Find", false, transform, {string}), rig, args);
            if (!arm) throw std::runtime_error("The authored stage arm did not bind");
            const auto position = game->value<std::array<float, 3>>(game->method(transform, "get_localPosition", false, vector), arm);
            const Class component = game->klass("UnityEngine", "Component"), type = game->klass("System", "Type");
            const Class meshFilter = game->klass("UnityEngine", "MeshFilter"), mesh = game->klass("UnityEngine", "Mesh");
            void *filterArgs[] = {game->api.type_get_object(game->api.class_get_type(meshFilter))};
            const Ref filter = game->call(game->method(component, "GetComponent", false, component, {type}), arm, filterArgs);
            const Ref geometry = filter ? game->call(game->method(meshFilter, "get_sharedMesh", false, mesh), filter) : nullptr;
            const int32_t vertices = geometry ? game->value<int32_t>(game->method(mesh, "get_vertexCount", false,
                                                                              game->klass("System", "Int32")), geometry) : 0;
            detail = "Original stage rig motion sample time=" + std::to_string(time) + " x=" + std::to_string(position[0]) +
                     " vertices=" + std::to_string(vertices);
            if (stageClip->materials) detail += observeStageMaterialProof(rig, time);
            if (stageClip->beams && stageRigSamples == 0) detail += observeStageBeamProof(time);
            ++stageRigSamples;
        } catch (const std::exception &failure) {
            detail = std::string("Original stage rig motion failed: ") + failure.what();
            stageRigSamples = 3;
        }
    }
#endif
    void *borrowedHandle = nullptr;

    void advance(int next, const char *message) {
        status = next;
        detail = message;
        phaseStarted = Clock::now();
    }

    void reportMvTransition(Ref manager, bool transitioning) {
        if (status != MV_BOOTSTRAP_TRANSITION_REQUESTED) return;
        const auto now = Clock::now();
        if (now < nextTransitionDiagnostic) return;
        nextTransitionDiagnostic = now + std::chrono::seconds(4);
        try {
            detail = game->describeMvTransition(manager, transitioning);
        } catch (const std::exception &error) {
            detail = std::string("Original MV scene probe unavailable: ") + error.what();
        }
    }

    void publishPlayback(const std::optional<PlaybackReading> &reading, const std::optional<PlaybackCommand> &command,
                         int result) {
        const std::lock_guard<std::mutex> lock(playbackMutex);
        if (reading) {
            playbackSnapshot.positionSeconds = reading->position;
            playbackSnapshot.durationSeconds = reading->duration;
            playbackSnapshot.ready = reading->musicPlaying;
            playbackSnapshot.playing = reading->timelinePlaying && reading->musicPlaying && !reading->musicPaused;
            playbackSnapshot.editCapabilities = floorPreview && loadedStageControl != 0 ? floorEditCapabilities : 0;
            if (cameraClipPreview) playbackSnapshot.editCapabilities |= 1U << (MV_EDIT_CAMERA_DELETE - 1);
            playbackSnapshot.qualityMode = loadedQualityMode;
            playbackSnapshot.stageControl = loadedStageControl;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
            if (cameraPreview) playbackSnapshot.editCapabilities |= 1U << (MV_EDIT_CAMERA_FOV - 1);
#endif
        } else {
            playbackSnapshot.ready = 0;
            playbackSnapshot.playing = 0;
            playbackSnapshot.editCapabilities = 0;
            playbackSnapshot.qualityMode = 0;
            playbackSnapshot.stageControl = -1;
        }
        // A request stays pending while UnityMain applies it. If the native
        // scene disappeared just before publication, reject any late request.
        if (!reading && !command && pendingPlaybackCommand) {
            playbackSnapshot.completedRequestId = pendingPlaybackCommand->id;
            playbackSnapshot.commandResult = MV_PLAYBACK_REJECTED;
            pendingPlaybackCommand.reset();
        }
        if (command) {
            playbackSnapshot.completedRequestId = command->id;
            playbackSnapshot.commandResult = result;
            pendingPlaybackCommand.reset();
        }
    }

#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
    void checkCamera(Ref director, Ref timeline, Ref manager, Clock::time_point now) {
        if (cameraPreview || now < nextCameraCheck || cameraCheckAttempts >= 8) return;
        ++cameraCheckAttempts;
        nextCameraCheck = now + std::chrono::milliseconds(450);
        try {
            const auto output = game->findEditableOutputs(director, timeline).first;
            if (!output.track) return;
            cameraPreview = std::make_unique<Game::CameraPreview>(*game, director, manager, output);
        } catch (const std::exception &failure) {
            detail = std::string("Original Camera1 preview unavailable: ") + failure.what();
        }
        if (editorTransport && cameraPreview) {
            try {
                auto &camera = *cameraPreview;
                camera.freeCamera = std::make_unique<Game::CameraPreview::FreeCamera>(
                    *game, camera.ref(camera.cameraRef), camera.ref(camera.workRef), camera.cameraClass, camera.workClass);
            } catch (const std::exception &failure) {
                detail = std::string("Original free camera unavailable: ") + failure.what();
            }
        }
    }

    void updateFreeCamera(Ref director, Ref timeline, Ref music, const PlaybackReading &before,
                          const std::optional<FreeCameraCommand> &command, Clock::time_point now) {
        if (!cameraPreview || !cameraPreview->freeCamera) return;
        auto &preview = *cameraPreview;
        auto &camera = *preview.freeCamera;
        MvFreeCameraSnapshot next{};
        {
            const std::lock_guard<std::mutex> lock(playbackMutex);
            next = freeCameraSnapshot;
        }
        const auto priorCompletion = next.completedRequestId;
        std::string failureDetail;
        if (awaitingFreeCameraFrame && camera.renderedRevision == awaitingFreeCameraFrame) {
            next.completedRequestId = awaitingFreeCameraFrame;
            next.commandResult = MV_PLAYBACK_APPLIED;
            awaitingFreeCameraFrame = 0;
            next.active = 1;
        }
        try {
            if (camera.authored) throw std::runtime_error("Original camera pose did not restore between frames");
            if (camera.failed) throw std::runtime_error("Original camera did not render the requested pose");
            if ((camera.requested || (command && command->pose)) && before.musicPaused && !before.timelinePlaying) {
                game->resumePausedRender(director);
                const auto awake = game->readPlayback(timeline, music);
                if (awake.timelinePlaying || !awake.musicPaused || awake.position != before.position ||
                    awake.audioTime != before.audioTime) {
                    throw std::runtime_error("Original free camera wake changed a paused clock");
                }
            }
            if (command) {
                if (!preview.setFreeCamera(director, command->pose, command->id)) {
                    awaitingFreeCameraFrame = 0;
                    next.completedRequestId = command->id;
                    next.commandResult = MV_PLAYBACK_REJECTED;
                } else if (command->pose) {
                    awaitingFreeCameraFrame = command->id;
                    freeCameraDeadline = now + std::chrono::milliseconds(600);
                } else {
                    awaitingFreeCameraFrame = 0;
                    next.completedRequestId = command->id;
                    next.commandResult = MV_PLAYBACK_APPLIED;
                    next.active = 0;
                }
            }
            if (awaitingFreeCameraFrame && now >= freeCameraDeadline) {
                throw std::runtime_error("Original camera did not render the requested pose");
            }
            next.pose = next.active ? camera.rendered : camera.read(preview.ref(preview.cameraRef));
            next.available = normalize_free_camera_pose(next.pose);
            if (!next.available) throw std::runtime_error("Original camera pose is unavailable");
        } catch (const std::exception &failure) {
            preview.setFreeCamera(director, {}, 0);
            const int64_t id = command ? command->id : awaitingFreeCameraFrame;
            if (id) {
                next.completedRequestId = id;
                next.commandResult = MV_PLAYBACK_FAILED;
            }
            awaitingFreeCameraFrame = 0;
            next.active = 0;
            next.available = 0;
            failureDetail = failure.what();
        }
        if (next.completedRequestId != priorCompletion) {
            detail = "Original free camera token=" + std::to_string(next.completedRequestId) +
                " result=" + std::to_string(next.commandResult) + " active=" + std::to_string(next.active) +
                " timelinePlaying=" + std::to_string(before.timelinePlaying) +
                " musicPaused=" + std::to_string(before.musicPaused) + " time=" + std::to_string(before.position) +
                " audioMS=" + std::to_string(before.audioTime);
            if (!failureDetail.empty()) detail += " " + failureDetail;
        } else if (!failureDetail.empty()) {
            detail = "Original free camera unavailable: " + failureDetail;
        }
        const std::lock_guard<std::mutex> lock(playbackMutex);
        freeCameraSnapshot = next;
    }

    void clearFreeCamera(const std::optional<FreeCameraCommand> &command) {
        const std::lock_guard<std::mutex> lock(playbackMutex);
        freeCameraSnapshot.available = 0;
        freeCameraSnapshot.active = 0;
        const int64_t id = queuedFreeCamera ? queuedFreeCamera->id :
            command ? command->id : awaitingFreeCameraFrame;
        if (id) {
            freeCameraSnapshot.completedRequestId = id;
            freeCameraSnapshot.commandResult = MV_PLAYBACK_REJECTED;
        }
        awaitingFreeCameraFrame = 0;
        queuedFreeCamera.reset();
    }
#endif

    int replaceCameraEdits(const PlaybackCommand &command, const PlaybackReading &reading, Ref director) {
        auto deletions = command;
        deletions.editCount = 0;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        auto fov = deletions;
#endif
        for (size_t i = 0; i < command.editCount; ++i) {
            const auto &edit = command.edits[i];
            if (edit.kind == MV_EDIT_CAMERA_DELETE) deletions.edits[deletions.editCount++] = edit;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
            else fov.edits[fov.editCount++] = edit;
#endif
        }
        if (deletions.editCount && !cameraClipPreview) return MV_PLAYBACK_REJECTED;
        std::optional<std::string> structural;
        const bool updateClips = cameraClipPreview && (deletions.editCount || !cameraClipPreview->active.empty());
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        if (fov.editCount && !cameraPreview) return MV_PLAYBACK_REJECTED;
        auto previous = deletions;
        previous.editCount = 0;
        if (updateClips) {
            for (const auto &change : cameraClipPreview->active) previous.edits[previous.editCount++] = change.edit;
        }
#endif
        if (updateClips) {
            if (!reading.timelinePlaying && reading.musicPaused) game->resumePausedRender(director);
            structural = cameraClipPreview->replace(deletions, reading);
            if (!structural) return MV_PLAYBACK_REJECTED;
        }
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        if (cameraPreview && (fov.editCount || cameraPreview->count || !command.editCount)) {
            bool applied;
            try {
                applied = cameraPreview->replace(fov, director);
            } catch (...) {
                if (updateClips) cameraClipPreview->replace(previous, reading);
                throw;
            }
            if (!applied) {
                if (updateClips) cameraClipPreview->replace(previous, reading);
                return MV_PLAYBACK_REJECTED;
            }
            detail = "Original Camera1 preview edits=" + std::to_string(fov.editCount);
            if (!command.editCount && !structural) {
                if (const auto frame = cameraPreview->readFrame()) detail = *frame;
            }
        }
#endif
        if (structural) detail = *structural;
        return MV_PLAYBACK_APPLIED;
    }

    int replacePreviewEdits(const PlaybackCommand &command, const PlaybackReading &reading, Ref director) {
        const bool floorEditsActive = floorPreview && !floorPreview->active.empty();
        const bool cameraEdits = command.editCount && command.edits.front().track == MV_EDIT_CAMERA1;
        bool cameraAvailable = cameraClipPreview != nullptr;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        cameraAvailable |= cameraPreview != nullptr;
#endif
        if (cameraEdits || (!command.editCount && !floorEditsActive && cameraAvailable)) {
            if (floorEditsActive) return MV_PLAYBACK_REJECTED;
            return replaceCameraEdits(command, reading, director);
        }
        if (cameraClipPreview && !cameraClipPreview->active.empty()) return MV_PLAYBACK_REJECTED;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        if (cameraPreview && cameraPreview->count) return MV_PLAYBACK_REJECTED;
#endif
        if (!floorPreview) return command.editCount == 0 ? MV_PLAYBACK_APPLIED : MV_PLAYBACK_REJECTED;
        const auto edited = floorPreview->replace(command, reading);
        if (!edited) return MV_PLAYBACK_REJECTED;
        detail = *edited;
#ifdef ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF
        ++floorRenderRevision;
        floorRenderSamples = 0;
#endif
        return MV_PLAYBACK_APPLIED;
    }

    void tickPlayback(void *handle) {
        tickStageMotion(handle);
        std::optional<PlaybackCommand> command;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        std::optional<FreeCameraCommand> freeCommand;
        const bool originalThread = handle == borrowedHandle && api->thread_current() &&
            api->domain_get() == game->domain;
        if (originalThread && cameraPreview && cameraPreview->freeCamera &&
            (cameraPreview->freeCamera->authored || cameraPreview->freeCamera->requested)) {
            auto &camera = *cameraPreview->freeCamera;
            try {
                camera.finishFrame(cameraPreview->ref(cameraPreview->cameraRef));
            } catch (...) {
                camera.failed = true;
            }
        }
#endif
        {
            const std::lock_guard<std::mutex> lock(playbackMutex);
            command = pendingPlaybackCommand;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
            freeCommand = std::move(queuedFreeCamera);
            queuedFreeCamera.reset();
#endif
        }
        const auto now = Clock::now();
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        if (!freeCommand && !command && now < nextPlaybackSample) return;
#else
        if (!command && now < nextPlaybackSample) return;
#endif
        nextPlaybackSample = now + std::chrono::milliseconds(67);
        std::optional<PlaybackReading> reading;
        int result = MV_PLAYBACK_REJECTED;
        try {
            if (handle == borrowedHandle && api->thread_current() && api->domain_get() == game->domain) {
                const Ref manager = game->uniqueObject(game->sceneManager);
                const Ref currentState = game->call(game->state);
                const MvGameState identity = currentState ? game->readState(currentState) : MvGameState{};
                if (manager && currentState && game->value<int32_t>(game->sceneId, manager) == mvScene &&
                    !game->value<uint8_t>(game->sceneTransitioning, manager) &&
                    game->value<uint8_t>(game->auth) && game->call(game->user, currentState) &&
                    matching_new_state(request, identity, nonceBefore) && identity.nonce == activeNonce) {
                    const Ref director = game->uniqueObject(game->liveDirector);
                    const Ref timeline = director ? game->call(game->getTimeline, director) : nullptr;
                    const Ref music = director ? game->call(game->getMusic, director) : nullptr;
                    if (timeline && music) {
                        const PlaybackReading before = game->readPlayback(timeline, music);
                        reading = before;
                        // Android background/foreground can open the stock modal independently of the toolbar.
                        if (editorTransport && !command && (!before.timelinePlaying || before.musicPaused)) {
                            int hidden = 0;
                            int blurEnded = 0;
                            const int visible = game->suppressStockPausePopups(hidden, blurEnded);
                            if (hidden) detail = "Original stock MV pause popup hidden=" + std::to_string(hidden) +
                                " stockPausePopup=" + std::to_string(visible) +
                                " stockPauseBlurEnded=" + std::to_string(blurEnded);
                        }
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
                        if (before.musicPlaying) checkCamera(director, timeline, manager, now);
                        if (cameraPreview && !command) {
                            if (const auto frame = cameraPreview->readFrame()) detail = *frame;
                        }
#endif
                        if (before.musicPlaying && !checkedClipPreviews) {
                            checkedClipPreviews = true;
                            try {
                                const auto [camera, floor] = game->findEditableOutputs(director, timeline);
                                if (camera.track) {
                                    try {
                                        cameraClipPreview = std::make_unique<Game::TimelineClipPreview>(*game, camera, true);
                                    } catch (const std::exception &failure) {
                                        detail = std::string("Original Camera1 clip preview unavailable: ") + failure.what();
                                    }
                                }
                                if (floor.track) {
                                    floorPreview = std::make_unique<Game::TimelineClipPreview>(*game, floor);
#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
                                    floorPreview->fixtureParticleReplay = request.liveMaster == 12035 && request.asset == 1203503;
#endif
                                }
                            } catch (const std::exception &failure) {
                                detail = std::string("Original timeline clip preview unavailable: ") + failure.what();
                            }
                        }
#ifdef ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF
                        if (floorPreview && !command && !floorRenderProbeFailed && request.liveMaster == 12035 &&
                            request.asset == 1203503 && floorRenderSamples < 72 &&
                            ((before.position >= 21.95 && before.position <= 22.45) ||
                             (before.position >= 18.35 && before.position <= 19.75))) {
                            try {
                                if (const auto sample = game->observeFloorRender(
                                        director, *floorPreview, before, floorRenderRevision, floorRenderLastFrame)) {
                                    detail = *sample;
                                    ++floorRenderSamples;
                                }
                            } catch (const std::exception &error) {
                                floorRenderProbeFailed = true;
                                detail = std::string("Original Floor render probe unavailable: ") + error.what();
                            }
                        }
#endif
#ifdef ELICHIKA_NATIVE_MV_EDITED_REPLAY_OBSERVER
                        if (!observedEditedReplay && request.liveMaster == 12035 && request.asset == 1203503 &&
                            before.position >= 0.35 && before.position <= 1.10) {
                            try {
                                if (const auto observed = game->observeEditedReplay(director, timeline, before.position)) {
                                    detail = *observed;
                                    observedEditedReplay = true;
                                }
                            } catch (const std::exception &failure) {
                                detail = std::string("Original replay observation unavailable: ") + failure.what();
                                observedEditedReplay = true;
                            }
                        }
#endif
#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
                        if (!cameraProofBytes.empty() && !cameraClipProofFailed && before.musicPlaying) {
                            try {
                                if (!cameraClipProof) cameraClipProof = std::make_unique<Game::CameraClipProof>(*game);
                                if (const auto witness = cameraClipProof->tick(director, timeline, before, cameraProofBytes)) {
                                    detail = *witness;
                                }
                            } catch (const std::exception &error) {
                                cameraClipProofFailed = true;
                                detail = std::string("Original temporary camera failed: ") + error.what();
                            }
                        }
#endif
                        if (command && before.musicPlaying) {
                            result = MV_PLAYBACK_FAILED;
                            if (command->command == MV_PLAYBACK_SEEK) {
                                if (command->seconds > before.duration) result = MV_PLAYBACK_REJECTED;
                                else if (game->seekPlayback(director, timeline, music, command->seconds, before)) {
#ifdef ELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF
                                    floorRenderSamples = 0;
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
                                    if (floorPreview && floorPreview->fixtureParticleReplay) {
                                        floorPreview->sampleParticles(before.timelinePlaying);
                                    }
#endif
                                    result = MV_PLAYBACK_APPLIED;
                                }
                                reading = game->readPlayback(timeline, music);
                                detail = "Original seek token=" + std::to_string(command->id) +
                                         " target=" + std::to_string(command->seconds) +
                                         " timeline=" + std::to_string(before.position) + "/" +
                                         std::to_string(reading->position) + " audioMS=" +
                                         std::to_string(before.audioTime) + "/" +
                                         std::to_string(reading->audioTime) + " result=" + std::to_string(result);
                            } else if (command->command == previewEditsCommand) {
                                result = replacePreviewEdits(*command, before, director);
                            } else {
                                const bool pause = command->command == MV_PLAYBACK_PAUSE;
                                int32_t priorMediator = -1, currentMediator = -1;
                                const bool handled = game->setPlaybackPaused(pause, before, priorMediator, currentMediator);
                                int hiddenStockPopups = 0;
                                int endedStockBlur = 0;
                                const int stockPausePopupCount = editorTransport
                                    ? game->suppressStockPausePopups(hiddenStockPopups, endedStockBlur) : -1;
                                reading = game->readPlayback(timeline, music);
                                if (handled && (!editorTransport || stockPausePopupCount == 0) &&
                                    reading->timelinePlaying != pause && reading->musicPaused == pause) {
#if defined(ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV) || defined(ELICHIKA_NATIVE_MV_PAUSED_RENDER_PROOF)
                                    if (pause && request.liveMaster == 12035 && request.asset == 1203503 &&
                                        request.difficulty == 12035301 && request.stage == 1000601 && request.deck == 2) {
                                        const auto settled = *reading;
                                        game->resumePausedRender(director);
                                        reading = game->readPlayback(timeline, music);
                                        if (reading->timelinePlaying || !reading->musicPaused ||
                                            reading->position != settled.position || reading->audioTime != settled.audioTime) {
                                            throw std::runtime_error("Original preview camera wake changed a paused clock");
                                        }
                                    }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
                                    if (floorPreview && !pause && floorPreview->pausedParticles) {
                                        floorPreview->sampleParticles(true);
                                    }
#endif
                                    result = MV_PLAYBACK_APPLIED;
                                }
                                detail = "Original transport token=" + std::to_string(command->id) +
                                         " pause=" + std::to_string(pause) + " mediator=" +
                                         std::to_string(priorMediator) + "/" + std::to_string(currentMediator) +
                                         " timelinePlaying=" + std::to_string(before.timelinePlaying) + "/" +
                                         std::to_string(reading->timelinePlaying) + " musicPlaying=" +
                                         std::to_string(before.musicPlaying) + "/" +
                                         std::to_string(reading->musicPlaying) + " musicPaused=" +
                                         std::to_string(before.musicPaused) + "/" +
                                         std::to_string(reading->musicPaused) + " result=" + std::to_string(result) +
                                         " stockPausePopup=" + std::to_string(stockPausePopupCount) +
                                         " stockPausePopupHidden=" + std::to_string(hiddenStockPopups) +
                                         " stockPauseBlurEnded=" + std::to_string(endedStockBlur);
                            }
                        }
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
                        if (reading->musicPlaying) updateFreeCamera(director, timeline, music, *reading, freeCommand, now);
#endif
                    }
                }
            }
        } catch (const std::exception &failure) {
            if (command) {
                result = MV_PLAYBACK_FAILED;
                detail = failure.what();
            }
            if (!command || command->command != previewEditsCommand) reading.reset();
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
            if (reading && freeCommand) {
                const std::lock_guard<std::mutex> lock(playbackMutex);
                if (!queuedFreeCamera) queuedFreeCamera = freeCommand;
            }
#endif
        }
        if (!reading && handle == borrowedHandle && api->thread_current() && api->domain_get() == game->domain) {
            for (auto *preview : {&floorPreview, &cameraClipPreview}) {
                if (!*preview) continue;
                try {
                    auto &clips = **preview;
                    if (!clips.active.empty()) {
                        const Ref track = clips.object(clips.track);
                        clips.restore(clips.active, track);
                        clips.rebuild(track, nullptr);
                    }
                    preview->reset();
                } catch (const std::exception &failure) {
                    detail = std::string((*preview)->trackName()) + " restoration failed: " + failure.what();
                }
            }
            if (!floorPreview && !cameraClipPreview) checkedClipPreviews = false;
        }
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
        if ((!reading || !reading->musicPlaying) && originalThread) {
            clearFreeCamera(freeCommand);
            cameraPreview.reset();
            cameraCheckAttempts = 0;
        }
#endif
        publishPlayback(reading, command, result);
    }

    void tick(void *handle) {
        if (status == MV_BOOTSTRAP_TIMELINE_ADVANCED) {
            tickPlayback(handle);
            return;
        }
        if (Clock::now() - phaseStarted > std::chrono::seconds(status == MV_BOOTSTRAP_WAITING_FOR_SERVICES ? 240 : 120)) {
            erase_key(authKey);
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
            restorePreviewQuality();
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
            restoreFloorQuality();
#endif
            status = MV_BOOTSTRAP_FAILED;
            detail += " (timed out)";
            return;
        }
        if (!handle) return;
        if (!api) {
            api = std::make_unique<Api>(handle);
            borrowedHandle = handle;
        } else if (handle != borrowedHandle) {
            throw std::runtime_error("Original IL2CPP library changed during startup");
        }
        if (!api->thread_current()) {
            detail = "Waiting for the original managed thread to be attached";
            return;
        }
        const Ref domain = api->domain_get();
        if (!domain) return;
#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
        const bool direct = editorTransport && privatePort != 0;
#else
        constexpr bool direct = false;
#endif
        if (!game) {
            size_t count = 0;
            if (!api->domain_get_assemblies(domain, &count) || count == 0) {
                detail = "Waiting for original managed assemblies";
                return;
            }
            game = std::make_unique<Game>(*api, domain);
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
            if (privatePort) game->configurePrivateEndpoint(privatePort);
#endif
            if (direct) {
                detail = "MV_BOOT phase=begin";
                return;
            }
        }
        if (game->domain != domain) throw std::runtime_error("Original IL2CPP domain changed during startup");
        const Ref manager = game->uniqueObject(game->sceneManager);
        if (!manager) {
            if (status == MV_BOOTSTRAP_TRANSITION_REQUESTED) reportMvTransition(nullptr, false);
            else detail = "Waiting for a unique active original Unity SceneManager";
            return;
        }
        if (userId && !localStartupPrepared) {
            game->prepareLocalStartup(userId, allowStoredLocalAccount, authKey);
            localStartupPrepared = true;
            detail = "Confirmed original optional Play Games sign-in is disabled for isolated local startup";
            return;
        }
        if (!game->value<uint8_t>(game->sceneInitialized, manager)) {
            if (status == MV_BOOTSTRAP_TRANSITION_REQUESTED) reportMvTransition(manager, false);
            else detail = "Waiting for the original Unity SceneManager to finish initialization";
            return;
        }
        const bool transitioning = game->value<uint8_t>(game->sceneTransitioning, manager);
        reportMvTransition(manager, transitioning);
        if (transitioning) return;
        const Ref state = game->call(game->state);
        const int32_t scene = game->value<int32_t>(game->sceneId, manager);
        const bool authenticated = state && game->call(game->user, state) && game->value<uint8_t>(game->auth);
#ifdef ELICHIKA_NATIVE_MV_DIRECT_BOOT
        if (direct && status == MV_BOOTSTRAP_WAITING_FOR_SERVICES) {
            if (!game->launcherReady()) return;
            if (scene != noScene) throw std::runtime_error("MV_BOOT legacy-scene=" + std::to_string(scene));
            if (!languageRequested) {
                game->choosePreviewLanguage();
                languageRequested = true;
                detail = "MV_BOOT phase=services-ready scene=1";
                return;
            }
            if (!authRequested) {
                if (authenticated) throw std::runtime_error("Direct preview unexpectedly found an active account");
                const bool retained = game->loginLocal(userId, priorAuthCount, authKey, allowStoredLocalAccount);
                authRequested = true;
                detail = retained ? "MV_BOOT phase=auth-request Requested original login with the saved private preview account"
                                  : "MV_BOOT phase=auth-request Waiting for the original loopback login and authenticated user model";
                return;
            }
            if (!authenticated) return;
            if (!directAccountAuthenticated) {
                directAccountAuthenticated = true;
                detail = "MV_BOOT phase=authenticated scene=1";
                return;
            }
        }
#endif
        if (userId && !authRequested) {
            if (authenticated) {
                if (!game->retainedLocalAccount(userId, allowStoredLocalAccount, authKey)) {
                    throw std::runtime_error("Isolated native account cannot replace an active application session");
                }
                erase_key(authKey);
                authRequested = true;
                detail = "Verified the original authenticated private preview account";
                return;
            }
            if (scene == languageScene && !languageRequested) {
                if (state || game->call(game->currentUserId)) {
                    throw std::runtime_error("Isolated native account language setup requires a fresh application profile");
                }
                game->chooseLabLanguage(manager);
                languageRequested = true;
                detail = "Selected original English locale and requested its Splash scene";
                return;
            }
            if (scene != titleScene) {
                detail = "Waiting for the original Title scene and startup services (scene " + std::to_string(scene) + ")";
                return;
            }
            if (state) {
                if (!game->retainedLocalAccount(userId, allowStoredLocalAccount, authKey)) {
                    throw std::runtime_error("Isolated native account requires an empty original session");
                }
                detail = "Waiting for the original saved account login";
                return;
            }
            const bool retained = game->loginLocal(userId, priorAuthCount, authKey, allowStoredLocalAccount);
            authRequested = true;
            detail = retained ? "Requested original login with the saved private preview account"
                              : "Waiting for the original loopback login and authenticated user model";
            return;
        }
        if (!authenticated) {
            if (!authRequested) detail = "Waiting for the original session and user model";
            return;
        }
        const MvGameState identity = game->readState(state);
        if (status == MV_BOOTSTRAP_WAITING_FOR_SERVICES) {
            if (scene == mvScene) throw std::runtime_error("A different original MV scene is already active");
            nonceBefore = identity.nonce;
            game->requestPlay(request);
            advance(MV_BOOTSTRAP_PLAY_REQUESTED, direct ? "MV_BOOT phase=play-request Waiting for the original Play RPC and live state"
                                                      : "Waiting for the original Play RPC and live state");
            return;
        }
        if (status == MV_BOOTSTRAP_PLAY_REQUESTED) {
            const bool assetReady = game->call(game->assetState, state) != nullptr;
            const bool commonReady = game->call(game->commonState, state) != nullptr;
            // Stock MV Play clears the rhythm-game LiveState before setting the MV asset state.
            if (!matching_new_state(request, identity, nonceBefore) || !assetReady || !commonReady) {
                detail = std::string("Waiting for original MV state: fresh=") +
                         (identity.nonce > 0 && identity.nonce != nonceBefore ? "yes" : "no") +
                         " song=" + std::to_string(identity.liveMaster) +
                         " difficulty=" + std::to_string(identity.difficulty) +
                         " stage=" + std::to_string(identity.stage) +
                         " deck=" + std::to_string(identity.deck) +
                         " asset/common=" + (assetReady ? "1" : "0") + (commonReady ? "1" : "0");
                return;
            }
            const Ref liveVo = game->call(game->vo);
            if (!liveVo || game->value<int32_t>(game->assetId, liveVo) != request.asset) {
                throw std::runtime_error("Original state resolved to a different MV asset");
            }
            activeNonce = identity.nonce;
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
            if (requestedQuality) {
                previewQuality.emplace(*game, requestedQuality);
                previewQuality->install();
            }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
            if (requestedQuality) throw std::runtime_error("Choose one original preview quality diagnostic");
#endif
            if (request.liveMaster != 12035 || request.difficulty != 12035301 || request.stage != 1000601 ||
                request.asset != 1203503 || request.deck != 2 || !localStartupPrepared || !userId || !authRequested) {
                throw std::runtime_error("Floor quality proof requires the isolated original MV fixture");
            }
            floorQuality.emplace(*game);
            floorQuality->select();
#endif
            game->openScene(manager, game->transitionData, game->transitionCtor, game->transitionId, mvScene);
            advance(MV_BOOTSTRAP_TRANSITION_REQUESTED, "Waiting for advancing original Unity MV timeline and audio clocks");
            return;
        }
        if (!matching_new_state(request, identity, nonceBefore)) return;
        if (identity.nonce != activeNonce) throw std::runtime_error("Original MV nonce changed during the scene transition");
        if (scene != mvScene) return;
        const Ref director = game->uniqueObject(game->liveDirector);
        if (!director) return;
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
        if (previewQuality) {
            const Ref quality = game->loadedMvQuality(director, previewQuality->settings);
            if (!quality) return;
            const bool matched = previewQuality->matches(quality);
            restorePreviewQuality();
            if (!matched) throw std::runtime_error("Original loaded MV did not select the requested preview quality");
        }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
        if (floorQuality) {
            const Ref quality = game->loadedMvQuality(director, floorQuality->settings);
            if (!quality) return;
            floorQuality->verify(quality);
            restoreFloorQuality();
        }
#endif
        const Ref playable = game->call(game->getTimeline, director);
        const Ref music = game->call(game->getMusic, director);
        if (!playable || !music) return;
        if (playback.observe(game->value<int32_t>(game->getPlayState, playable) == playing,
                             game->value<double>(game->getTime, playable),
                             game->value<uint8_t>(game->isMusicPlaying, music),
                             game->value<int32_t>(game->getMusicTime, music))) {
            bindStageMotion(director, playable);
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
            try {
                const Class quality = game->klass("LLAS.DM.ValueObject", "LiveQualitySettingVO");
                const Ref selected = game->loadedMvQuality(director, quality);
                if (selected && game->api.object_get_class(selected) == quality) {
                    loadedQualityMode = game->value<int32_t>(game->method(quality, "get_Quality", false,
                        game->klass("LLAS.DM.Dbapi", "LiveQualityMode")), selected);
                    loadedStageControl = game->value<uint8_t>(game->method(quality, "get_StageControl", false,
                        game->klass("System", "Boolean")), selected);
                }
            } catch (const std::exception &) {
                loadedQualityMode = 0;
                loadedStageControl = -1;
            }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
            advance(MV_BOOTSTRAP_TIMELINE_ADVANCED,
                    "Original PlayableDirector and LiveMusicMachine advanced while playing (High Quality, prior preference restored)");
#else
            advance(MV_BOOTSTRAP_TIMELINE_ADVANCED, "Original PlayableDirector and LiveMusicMachine advanced while playing");
#endif
            if (stageClip) detail += ". Original stage motion bound";
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
            if (requestedQuality) {
                detail += ". Original preview quality " + std::to_string(requestedQuality) + " read bindings restored";
            }
#endif
            if (editorTransport) {
#ifdef ELICHIKA_NATIVE_MV_BEFORE_MOD_PROOF
                try {
                    detail += ". " + game->loadedComparisonIdentity(director, request.asset);
                } catch (const std::exception &failure) {
                    detail += ". Original MV loaded content unavailable: ";
                    detail += failure.what();
                }
#endif
                try {
                    detail += game->loadedCostumes(director, identity.deck);
                } catch (const std::exception &) {
                    detail += ". Original loaded MV costume readback unavailable";
                }
            }
        }
    }
};

extern "C" MvBootstrap *mv_bootstrap_create(MvBootstrapRequest request) {
    if (request.liveMaster <= 0 || request.difficulty <= 0 || request.stage < 0 ||
        (request.deck != 1 && request.deck != 2) || request.asset <= 0) return nullptr;
    try { return new MvBootstrap(request); } catch (...) { return nullptr; }
}

extern "C" int mv_bootstrap_set_editor_transport(MvBootstrap *bootstrap) {
    if (!bootstrap || bootstrap->unityThread != std::thread::id{}) return 0;
    bootstrap->editorTransport = true;
    return 1;
}

extern "C" int mv_bootstrap_set_stage_motion(MvBootstrap *bootstrap, const uint8_t *data, size_t size) {
    if (!bootstrap || !bootstrap->editorTransport || bootstrap->stageMotion || bootstrap->unityThread != std::thread::id{}) return 0;
    try {
        bootstrap->stageMotion = mv_stage_motion::decode(data, size, bootstrap->request.asset);
        return 1;
    } catch (const std::exception &) {
        return 0;
    }
}

#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
extern "C" int mv_bootstrap_set_preview_quality(MvBootstrap *bootstrap, int32_t mode) {
    if (!bootstrap || bootstrap->unityThread != std::thread::id{} || bootstrap->requestedQuality ||
        (mode != 10 && mode != 20 && mode != 30 && mode != 40)) return 0;
    bootstrap->requestedQuality = mode;
    return 1;
}
#endif

extern "C" int mv_bootstrap_set_local_account(MvBootstrap *bootstrap, int32_t userId,
                                              int32_t authorizationCount, const uint8_t *key, size_t keySize) {
    if (!bootstrap || bootstrap->unityThread != std::thread::id{} || bootstrap->userId ||
        userId <= 0 || authorizationCount < 0 || authorizationCount == std::numeric_limits<int32_t>::max() ||
        !key || keySize != bootstrap->authKey.size()) return 0;
    std::memcpy(bootstrap->authKey.data(), key, keySize);
    bootstrap->userId = userId;
    bootstrap->priorAuthCount = authorizationCount;
    return 1;
}

extern "C" int mv_bootstrap_allow_worker_account_reuse(MvBootstrap *bootstrap) {
    if (!bootstrap || bootstrap->unityThread != std::thread::id{} || !bootstrap->userId) return 0;
    bootstrap->allowStoredLocalAccount = true;
    return 1;
}

#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
extern "C" int mv_bootstrap_set_private_profile(MvBootstrap *bootstrap, int32_t port, int32_t userId,
                                                int32_t authorizationCount, const uint8_t *key, size_t keySize) {
    if (port < 1024 || port > 65535 ||
        !mv_bootstrap_set_local_account(bootstrap, userId, authorizationCount, key, keySize)) return 0;
    bootstrap->privatePort = static_cast<uint16_t>(port);
    return 1;
}
#endif

extern "C" int mv_bootstrap_tick(MvBootstrap *bootstrap, void *il2cppHandle) {
    if (!bootstrap) return MV_BOOTSTRAP_FAILED;
    if (bootstrap->unityThread == std::thread::id{}) {
        bootstrap->unityThread = std::this_thread::get_id();
        bootstrap->phaseStarted = Clock::now();
    }
    if (bootstrap->unityThread != std::this_thread::get_id()) return MV_BOOTSTRAP_FAILED;
    if (bootstrap->status == MV_BOOTSTRAP_FAILED) return bootstrap->status;
    try {
        bootstrap->tick(il2cppHandle);
    } catch (const std::exception &failure) {
        erase_key(bootstrap->authKey);
        bootstrap->advance(MV_BOOTSTRAP_FAILED, failure.what());
    } catch (...) {
        erase_key(bootstrap->authKey);
        bootstrap->advance(MV_BOOTSTRAP_FAILED, "Original MV bootstrap ended unexpectedly");
    }
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
    if (bootstrap->status == MV_BOOTSTRAP_FAILED) {
        try {
            bootstrap->restorePreviewQuality();
        } catch (...) {
            bootstrap->detail += " (original preview quality read bindings restoration failed)";
        }
    }
#endif
#ifdef ELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY
    if (bootstrap->status == MV_BOOTSTRAP_FAILED) {
        try {
            bootstrap->restoreFloorQuality();
        } catch (...) {
            bootstrap->detail += " (isolated original quality preference restoration failed)";
        }
    }
#endif
    return bootstrap->status;
}

extern "C" int mv_bootstrap_enqueue_command(MvBootstrap *bootstrap, int command, int64_t requestId, double seconds) {
    if (!bootstrap || requestId <= 0 ||
        (command != MV_PLAYBACK_PAUSE && command != MV_PLAYBACK_RESUME && command != MV_PLAYBACK_SEEK) ||
        (command == MV_PLAYBACK_SEEK && (!std::isfinite(seconds) || seconds < 0))) return 0;
    const std::lock_guard<std::mutex> lock(bootstrap->playbackMutex);
    if (!bootstrap->playbackSnapshot.ready || bootstrap->pendingPlaybackCommand ||
        requestId <= bootstrap->latestPlaybackRequest) return 0;
    bootstrap->latestPlaybackRequest = requestId;
    bootstrap->pendingPlaybackCommand = PlaybackCommand{command, requestId, seconds};
    return 1;
}

#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
extern "C" int mv_bootstrap_set_camera_proof(MvBootstrap *bootstrap, const uint8_t *cab, size_t bytes) {
    if (!bootstrap || bootstrap->unityThread != std::thread::id{} || !bootstrap->cameraProofBytes.empty() ||
        bootstrap->request.liveMaster != 12035 || bootstrap->request.asset != 1203503 ||
        bootstrap->request.difficulty != 12035301 || bootstrap->request.stage != 1000601 || bootstrap->request.deck != 2 ||
        !cab || bytes < 1024 || bytes > 256 * 1024 || std::memcmp(cab, "UnityFS", 8) != 0) return 0;
    try {
        bootstrap->cameraProofBytes.assign(cab, cab + bytes);
        return 1;
    } catch (const std::bad_alloc &) {
        return 0;
    }
}
#endif

extern "C" int mv_bootstrap_enqueue_edits(MvBootstrap *bootstrap, int64_t requestId, const MvTimelineEdit *edits, size_t count) {
    if (!bootstrap || requestId <= 0 || count > MV_TIMELINE_EDIT_LIMIT || (count && !edits)) return 0;
    const std::lock_guard<std::mutex> lock(bootstrap->playbackMutex);
    const auto &state = bootstrap->playbackSnapshot;
    if (!state.ready || bootstrap->pendingPlaybackCommand || requestId <= bootstrap->latestPlaybackRequest) return 0;
    PlaybackCommand command{previewEditsCommand, requestId, 0};
    for (size_t index = 0; index < count; ++index) {
        const auto &edit = edits[index];
        if (edit.kind < MV_EDIT_CAMERA_FOV || edit.kind > MV_EDIT_CAMERA_DELETE ||
            !(state.editCapabilities & (1U << (edit.kind - 1))) ||
            !std::isfinite(edit.sourceStartSeconds) || !std::isfinite(edit.sourceDurationSeconds) ||
            edit.sourceStartSeconds < 0 || edit.sourceDurationSeconds <= 0) return 0;
        const bool camera = edit.kind == MV_EDIT_CAMERA_FOV || edit.kind == MV_EDIT_CAMERA_DELETE;
        if (edit.track != (camera ? MV_EDIT_CAMERA1 : MV_EDIT_EXPERT_FLOOR) || edit.track != edits[0].track) return 0;
        if (edit.kind == MV_EDIT_CAMERA_FOV) {
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
            if (!mv_live_camera::validFov(edit.value) ||
                edit.startSeconds != 0 || edit.durationSeconds != 0) return 0;
#else
            return 0;
#endif
        } else if (edit.kind == MV_EDIT_CAMERA_DELETE) {
            if (edit.value != 0 || edit.startSeconds != 0 || edit.durationSeconds != 0) return 0;
        } else if (edit.kind != MV_EDIT_ASSET_DELETE &&
                   (!std::isfinite(edit.startSeconds) || !std::isfinite(edit.durationSeconds) ||
                    edit.startSeconds < 0 || edit.durationSeconds <= 0)) return 0;
        command.edits[index] = edit;
    }
    command.editCount = count;
    bootstrap->latestPlaybackRequest = requestId;
    bootstrap->pendingPlaybackCommand = command;
    return 1;
}

extern "C" int mv_bootstrap_playback_snapshot(MvBootstrap *bootstrap, MvPlaybackSnapshot *snapshot) {
    if (!bootstrap || !snapshot) return 0;
    const std::lock_guard<std::mutex> lock(bootstrap->playbackMutex);
    *snapshot = bootstrap->playbackSnapshot;
    return 1;
}

extern "C" int mv_bootstrap_enqueue_free_camera(MvBootstrap *bootstrap, int64_t requestId, const MvFreeCameraPose *pose) {
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
    if (!bootstrap || requestId <= 0) return 0;
    FreeCameraCommand command{requestId, {}};
    if (pose) {
        command.pose = *pose;
        if (!normalize_free_camera_pose(*command.pose)) return 0;
    }
    const std::lock_guard<std::mutex> lock(bootstrap->playbackMutex);
    if ((pose && !bootstrap->freeCameraSnapshot.available) || requestId <= bootstrap->latestFreeCameraRequest) return 0;
    bootstrap->latestFreeCameraRequest = requestId;
    bootstrap->queuedFreeCamera = command;
    return 1;
#else
    (void) bootstrap;
    (void) requestId;
    (void) pose;
    return 0;
#endif
}

extern "C" int mv_bootstrap_free_camera_snapshot(MvBootstrap *bootstrap, MvFreeCameraSnapshot *snapshot) {
    if (!bootstrap || !snapshot) return 0;
#ifdef ELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV
    const std::lock_guard<std::mutex> lock(bootstrap->playbackMutex);
    *snapshot = bootstrap->freeCameraSnapshot;
#else
    *snapshot = {};
#endif
    return 1;
}

extern "C" const char *mv_bootstrap_detail(const MvBootstrap *bootstrap) {
    return bootstrap ? bootstrap->detail.c_str() : "Invalid original MV bootstrap request";
}

extern "C" void mv_bootstrap_destroy(MvBootstrap *bootstrap) { delete bootstrap; }
