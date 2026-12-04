#define ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE 1

#define ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE 1
#define ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE 1

#include "mv_bootstrap.h"
#include "mv_flow.h"

#include <array>
#include <chrono>
#include <cstring>
#include <dlfcn.h>
#include <initializer_list>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>

namespace {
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
    Class (*class_get_nested_types)(Class, void **);
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
    Class (*class_get_declaring_type)(Class);
    uint32_t (*gchandle_new)(Ref, bool);
    Ref (*gchandle_get_target)(uint32_t);
    void (*gchandle_free)(uint32_t);
#endif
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
#ifdef ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE
    void (*field_set_value)(Ref, Field, void *);
    void (*field_set_value_object)(Ref, Field, Ref);
#endif
    Ref (*type_get_object)(Meta);
    Ref (*method_get_object)(Method, Class);
    uintptr_t (*array_length)(Ref);
    Ref (*array_new)(Class, uintptr_t);
    Ref (*value_box)(Class, void *);
    const char16_t *(*string_chars)(Ref);
    int32_t (*string_length)(Ref);
    Ref (*object_new)(Class);
    Class (*object_get_class)(Ref);
    void *(*object_unbox)(Ref);
    Ref (*runtime_invoke)(Method, Ref, void **, Ref *);
    Ref (*thread_current)();

    explicit Api(void *handle) {
#define EXPORT(name) name = reinterpret_cast<decltype(name)>(dlsym(handle, "il2cpp_" #name)); \
    if (!name) throw std::runtime_error("Original IL2CPP export unavailable: " #name)
        EXPORT(domain_get);
        EXPORT(domain_get_assemblies);
        EXPORT(assembly_get_image);
        EXPORT(class_from_name);
        EXPORT(class_from_type);
        EXPORT(class_get_nested_types);
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
        EXPORT(class_get_declaring_type);
        EXPORT(gchandle_new);
        EXPORT(gchandle_get_target);
        EXPORT(gchandle_free);
#endif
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
#ifdef ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE
        EXPORT(field_set_value);
        EXPORT(field_set_value_object);
#endif
        EXPORT(type_get_object);
        EXPORT(method_get_object);
        EXPORT(array_length);
        EXPORT(array_new);
        EXPORT(value_box);
        EXPORT(string_chars);
        EXPORT(string_length);
        EXPORT(object_new);
        EXPORT(object_get_class);
        EXPORT(object_unbox);
        EXPORT(runtime_invoke);
        EXPORT(thread_current);
#undef EXPORT
    }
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
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
    uint32_t transitionTraceHandle = 0;
#endif
#ifdef ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE
    bool simpleLoadingPopupCloseRequested = false;
#endif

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

    Ref uniqueObject(Class clazz) {
        const Ref type = api.type_get_object(api.class_get_type(clazz));
        if (!type) throw std::runtime_error("Original Unity type unavailable");
        void *args[] = {type};
        const Ref array = call(find, nullptr, args);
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
        const Class coroutineClass = klass("UnityEngine", "Coroutine");
        Ref outAnimation = nullptr;
        api.field_get_value(controller, field(controllerClass, "outAnimationCoroutine", coroutineClass), &outAnimation);
        description += outAnimation ? " outAnim=1" : " outAnim=0";

        Ref worker = nullptr;
        api.field_get_value(controller, field(controllerClass, "worker", workerClass), &worker);
        if (!worker) {
            description += " worker=missing";
            return;
        }
        const Method isFinished = method(workerClass, "get_IsTransitionFinish", false, boolean);
        description += value<uint8_t>(isFinished, worker) ? " worker=finished" : " worker=running";
        uint8_t working = 0;
        int32_t loadingType = -1;
        api.field_get_value(worker, field(workerClass, "hasWorkSequence", boolean), &working);
        api.field_get_value(worker, field(workerClass, "loadingType", klass("LLAS", "LoadingType")), &loadingType);
        description += working ? " work=1" : " work=0";
        description += " loadType=" + std::to_string(loadingType);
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
            const Class elementClass = nested(loadingClass, "LoadingElement");
            const Method hasElement = method(loadingClass, "HasShowElement", false, boolean, {elementClass});
            unsigned int activeElements = 0;
            for (int32_t element : {0, 1, 2, 5, 8}) {
                void *arguments[] = {&element};
                if (value<uint8_t>(hasElement, loading, arguments)) activeElements |= 1u << element;
            }
            description += " loadElements=" + std::to_string(activeElements);
            const Class type = klass("System", "Type");
            const Ref controllerType = api.type_get_object(api.class_get_type(klass("LLAS", "SceneGroupController")));
            if (controllerType) {
                const Method owned = method(loadingClass, "IsShowingLoading", false, boolean, {type});
                void *arguments[] = {controllerType};
                description += value<uint8_t>(owned, loading, arguments) ? " controllerLoad=1" : " controllerLoad=0";
            }
        }
    }

    void appendSceneDmReadback(std::string &description) {
        const Class stateClass = klass("DotUnder", "StateObject");
        const Class sceneStateClass = klass("DotUnder", "SceneState");
        const Ref stateObject = call(state);
        const Ref sceneState = stateObject ?
                               call(method(stateClass, "get_SceneState", false, sceneStateClass), stateObject) : nullptr;
        description += " dmScene=";
        if (!sceneState) {
            description += "missing";
            return;
        }
        const Method currentId = method(sceneStateClass, "get_CurrentSceneId", false, klass("LLAS.DM.Dbapi", "SceneId"));
        description += std::to_string(value<int32_t>(currentId, sceneState));
    }

    void appendTitleAnimator(std::string &description) {
        const Class titleClass = klass("LLAS.Scene.EntryPoint", "TitleScene");
        const Ref title = uniqueObject(titleClass);
        if (!title) {
            description += " titleAnim=missing";
            return;
        }
        const Class sceneRootClass = klass("LLAS", "SceneRootBase");
        const Method enabled = method(sceneRootClass, "get_EnableExecuterAnimation", false, klass("System", "Boolean"));
        description += value<uint8_t>(enabled, title) ? " titleAnim=on" : " titleAnim=off";
    }

#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
    static constexpr size_t coroutineTraceLimit = 240;

    std::string_view fixedCoroutineName(Class clazz) {
        const char *metadataName = api.class_get_name(clazz);
        if (!metadataName) return "?";
        const std::string_view name = metadataName;
        const Class declaring = api.class_get_declaring_type(clazz);
        const char *metadataOwner = declaring ? api.class_get_name(declaring) : nullptr;
        const std::string_view owner = metadataOwner ? metadataOwner : "";
        if (owner == "CoroutineExtensions" && name == "<Flatten>d__0") return "Flatten";
        if (owner == "SceneGroupController") {
            if (name == "<StartTransitionSequence>d__20") return "Sequence";
            if (name == "<Out>d__22") return "Controller.Out";
            if (name == "<In>d__21") return "Controller.In";
            if (name == "<StartDMProcess>d__23") return "StartDMProcess";
            if (name == "<ChangeScene>d__25") return "ChangeScene";
        }
        if (owner == "SceneTransitionWorker") {
            if (name == "<Work>d__18") return "Work";
            if (name == "<StartTransition>d__17") return "Worker";
        }
        if (owner == "SceneGroup") {
            if (name == "<Out>d__22") return "SceneGroup.Out";
            if (name == "<SaveDM>d__25") return "SceneGroup.SaveDM";
        }
        if (owner == "SceneBase" && (name == "<SaveDM>d__17" || name == "<SaveDM>d__18")) return "SceneBase.SaveDM";
        if (owner == "SceneRootBase" && name == "<Out>d__14") return "SceneRoot.Out";
        if (owner == "SceneTransitionAnimatorExecuter" && name == "<OutCoroutine>d__14") return "Animator.Out";
        if (owner == "LoadingManager") {
            if (name == "<ShowAsCoroutine>d__16`1" || name == "<ShowAsCoroutine>d__23") return "LoadingManager.Show";
            if (name == "<ShowElement>d__28") return "LoadingManager.ShowElement";
            if (name == "<HideAsCoroutine>d__24") return "LoadingManager.Hide";
        }
        if (owner == "LoadingScene" && name == "<Show>d__25") return "LoadingScene.Show";
        if (owner == "FlattenCoroutine" && name == "<WaitYieldInstruction>d__7") return "WaitYieldInstruction";
        if (owner == "LiveMvScene" && name == "<OnEnter>d__16") return "LiveMv.OnEnter";
        if (name == "ParallelCoroutine" || name == "Coroutine" || name == "AsyncOperation" ||
            name == "WaitWhile" || name == "WaitUntil" || name == "WaitForSeconds" || name == "WaitForEndOfFrame") {
            return name;
        }
        return "?";
    }

    Ref readCoroutineReference(Ref instance, Class owner, const char *name, Class expected) {
        Ref result = nullptr;
        api.field_get_value(instance, field(owner, name, expected), &result);
        if (result && !api.class_is_assignable_from(expected, api.object_get_class(result))) {
            throw std::runtime_error("Original coroutine child differs from its declared type");
        }
        return result;
    }

    void appendCoroutineBranch(std::string &trace, Ref node, unsigned int depth) {
        if (!node || depth >= 7 || trace.size() >= coroutineTraceLimit) return;
        const Class clazz = api.object_get_class(node);
        if (!clazz) return;
        const std::string_view name = fixedCoroutineName(clazz);
        trace += name;
        if (name == "?") return;
        const Class integer = klass("System", "Int32");
        const Class enumerator = klass("System.Collections", "IEnumerator");
        const Field stateField = api.class_get_field_from_name(clazz, "<>1__state");
        if (stateField && api.class_from_type(api.field_get_type(stateField)) == integer) {
            int32_t stateValue = 0;
            api.field_get_value(node, stateField, &stateValue);
            trace += ":" + std::to_string(stateValue);
        }
        if (name == "Flatten") {
            const Field field = api.class_get_field_from_name(clazz, "<stack>5__2");
            if (!field) return;
            const Class stackClass = api.class_from_type(api.field_get_type(field));
            if (!stackClass || std::strcmp(api.class_get_name(stackClass), "Stack`1")) return;
            const Ref stack = readCoroutineReference(node, clazz, "<stack>5__2", stackClass);
            if (!stack) return;
            const auto count = value<int32_t>(method(stackClass, "get_Count", false, integer), stack);
            if (count < 1 || count > 24) return;
            const Field storageField = api.class_get_field_from_name(stackClass, "_array");
            if (!storageField) return;
            const Class storageClass = api.class_from_type(api.field_get_type(storageField));
            if (!storageClass || api.class_get_rank(storageClass) != 1 ||
                api.class_get_element_class(storageClass) != enumerator) return;
            const Ref storage = readCoroutineReference(stack, stackClass, "_array", storageClass);
            if (!storage || api.array_length(storage) < static_cast<uintptr_t>(count)) return;
            trace += "[";
            for (int32_t i = 0; i < count && i < 5 && trace.size() < coroutineTraceLimit; ++i) {
                if (i) trace += ">";
                appendCoroutineBranch(trace, arrayItem(storage, count - i - 1), depth + 1);
            }
            trace += count > 5 ? "+]" : "]";
            return;
        }
        if (name == "ParallelCoroutine" && clazz == klass("LLAS", "ParallelCoroutine")) {
            const Field field = api.class_get_field_from_name(clazz, "coroutines");
            if (!field) return;
            const Class listClass = api.class_from_type(api.field_get_type(field));
            if (!listClass || std::strcmp(api.class_get_name(listClass), "List`1")) return;
            const Ref list = readCoroutineReference(node, clazz, "coroutines", listClass);
            if (!list) return;
            const auto count = value<int32_t>(method(listClass, "get_Count", false, integer), list);
            if (count < 1 || count > 8) return;
            const Class wrapperClass = klass("LLAS", "FlattenCoroutine");
            const Method get = method(listClass, "get_Item", false, wrapperClass, {integer});
            trace += "{";
            for (int32_t i = 0; i < count && i < 4 && trace.size() < coroutineTraceLimit; ++i) {
                if (i) trace += ",";
                void *arguments[] = {&i};
                const Ref wrapper = call(get, list, arguments);
                if (!wrapper || api.object_get_class(wrapper) != wrapperClass) continue;
                const Ref pending = readCoroutineReference(wrapper, wrapperClass, "yieldInstructionCoroutine", enumerator);
                if (pending) {
                    trace += "pending:";
                    appendCoroutineBranch(trace, pending, depth + 1);
                    trace += "/";
                }
                appendCoroutineBranch(trace, readCoroutineReference(wrapper, wrapperClass, "main", enumerator), depth + 1);
            }
            trace += count > 4 ? "+}" : "}";
            return;
        }
        if (name == "WaitYieldInstruction") {
            const Ref yield = readCoroutineReference(node, clazz, "yieldInstruction", klass("UnityEngine", "YieldInstruction"));
            if (yield) {
                trace += "/";
                appendCoroutineBranch(trace, yield, depth + 1);
            }
            return;
        }
        if (stateField && name != "Sequence" && name != "Worker" && name != "Work") {
            const Ref current = readCoroutineReference(node, clazz, "<>2__current", klass("System", "Object"));
            if (current) {
                trace += "/";
                appendCoroutineBranch(trace, current, depth + 1);
            }
        }
    }

    void appendCoroutineTrace(std::string &description) {
        if (!transitionTraceHandle) return;
        const Ref rooted = api.gchandle_get_target(transitionTraceHandle);
        if (!rooted) return;
        std::string trace;
        try {
            appendCoroutineBranch(trace, rooted, 0);
        } catch (const std::exception &) {
            trace += "?";
        }
        description += " coTrace=" + trace.substr(0, coroutineTraceLimit);
    }

    void releaseCoroutineTrace() {
        if (!transitionTraceHandle) return;
        api.gchandle_free(transitionTraceHandle);
        transitionTraceHandle = 0;
    }
#endif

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
            try {
                appendSceneDmReadback(description);
            } catch (const std::exception &) {
                description += " dmScene=?";
            }
            if (currentScene == titleScene) {
                try {
                    appendTitleAnimator(description);
                } catch (const std::exception &) {
                    description += " titleAnim=?";
                }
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
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
        try {
            appendCoroutineTrace(description);
        } catch (const std::exception &) {
            description += " coTrace=?";
        }
#endif
        return description;
    }

    void requireLocalEndpoint() {
        const auto configured = text(call(endpoint));
        if (configured != u"http://localhost:8080" && configured != u"http://localhost:8080/" &&
            configured != u"http://127.0.0.1:8080" && configured != u"http://127.0.0.1:8080/") {
            throw std::runtime_error("Isolated native account requires the original local server endpoint");
        }
    }

    void prepareLocalStartup() {
        requireLocalEndpoint();
        if (call(state) || call(currentUserId)) {
            throw std::runtime_error("Isolated native startup requires a fresh application profile");
        }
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

    void loginLocal(int32_t userId, int32_t priorCount, AuthorizationKey &key) {
        requireLocalEndpoint();
        if (call(currentUserId)) throw std::runtime_error("Isolated native account requires a fresh application profile");
        const Ref callback = makeCompletion();
        const Ref managedKey = api.array_new(byte, key.size());
        if (!managedKey) throw std::runtime_error("Original authorization array allocation failed");
        for (int32_t i = 0; i < static_cast<int32_t>(key.size()); ++i) {
            const Ref item = api.value_box(byte, &key[i]);
            if (!item) throw std::runtime_error("Original authorization array element unavailable");
            void *args[] = {item, &i};
            call(setArrayItem, managedKey, args);
        }
        erase_key(key);
        void *credentialArgs[] = {&userId, managedKey};
        call(setIdAndPassword, nullptr, credentialArgs);
        void *countArgs[] = {&priorCount};
        call(setAuthCount, nullptr, countArgs);
        void *loginArgs[] = {callback};
        // AuthDM invokes this original, harmless System.Action after installing
        // the real account response and updating its original asset database.
        call(login, nullptr, loginArgs);
    }

    void chooseLabLanguage(Ref manager) {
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

#ifdef ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE
    Ref makeSceneCompletion(Ref manager, Ref sceneGroup, Ref data) {
        const Class groupClass = klass("LLAS", "SceneGroup");
        const Class dataBase = klass("LLAS", "TransitionDataBase");
        const Class sceneEnum = klass("LLAS.DM.Dbapi", "SceneId");
        const Class voidType = klass("System", "Void");
        const Method getStack = named_method(groupClass, "get_OverlaySceneStack", 0);
        const Class stackClass = api.class_from_type(api.method_get_return_type(getStack));
        if (!stackClass || std::strcmp(api.class_get_name(stackClass), "Stack`1") != 0) {
            throw std::runtime_error("Original scene group stack type differs");
        }
        const Ref stack = call(method(groupClass, "get_OverlaySceneStack", false, stackClass), sceneGroup);
        if (!stack || api.object_get_class(stack) != stackClass) {
            throw std::runtime_error("Original Title scene stack unavailable");
        }
        const Ref snapshot = call(method(stackClass, "ToArray", false, dataBase, {}, true), stack);
        if (!snapshot || api.array_length(snapshot) != 1) {
            throw std::runtime_error("Original Title scene stack must contain only its active scene");
        }
        const Ref title = arrayItem(snapshot, 0);
        if (!title || !api.class_is_assignable_from(dataBase, api.object_get_class(title)) ||
            value<int32_t>(method(api.object_get_class(title), "get_Id", false, sceneEnum), title) != titleScene) {
            throw std::runtime_error("Original Title scene stack identity differs");
        }

        // Bind the native TransitionScene success handler to its exact stock captured arguments.
        const Class closureClass = nested(sceneManager, "<>c__DisplayClass19_0");
        const Ref closure = api.object_new(closureClass);
        if (!closure) throw std::runtime_error("Original scene completion storage unavailable");
        call(method(closureClass, ".ctor", false, voidType), closure);
        int32_t back = noScene;
        api.field_set_value_object(closure, field(closureClass, "<>4__this", sceneManager), manager);
        api.field_set_value_object(closure, field(closureClass, "prevOverlayStack", api.object_get_class(snapshot)), snapshot);
        api.field_set_value(closure, field(closureClass, "backTo", sceneEnum), &back);
        api.field_set_value_object(closure, field(closureClass, "nextData", dataBase), data);

        const Method handler = method(closureClass, "<TransitionScene>g__OnSuccess|0", false, voidType);
        const Ref reflection = api.method_get_object(handler, closureClass);
        const Ref actionType = api.type_get_object(api.class_get_type(action));
        if (!reflection || !actionType) throw std::runtime_error("Original scene completion method unavailable");
        const Class delegate = klass("System", "Delegate");
        const Method create = method(delegate, "CreateDelegate", true, delegate,
                                     {klass("System", "Type"), klass("System", "Object"),
                                      klass("System.Reflection", "MethodInfo")});
        void *arguments[] = {actionType, closure, reflection};
        const Ref callback = call(create, nullptr, arguments);
        if (!callback || api.object_get_class(callback) != action) {
            throw std::runtime_error("Original scene completion delegate unavailable");
        }
        return callback;
    }

    bool openSimpleFixtureScene(Ref manager, std::string &detail) {
        requireLocalEndpoint();
        const Class boolean = klass("System", "Boolean");
        const Class sceneEnum = klass("LLAS.DM.Dbapi", "SceneId");
        const Class controllerClass = klass("LLAS", "SceneGroupController");
        const Class groupClass = klass("LLAS", "SceneGroup");
        const Class workerClass = klass("LLAS", "SceneTransitionWorker");
        if (!value<uint8_t>(auth) || value<int32_t>(sceneId, manager) != titleScene ||
            value<uint8_t>(sceneTransitioning, manager)) {
            throw std::runtime_error("Original simple loading requires an authenticated, idle Title scene");
        }
        Ref controller = nullptr;
        api.field_get_value(manager, field(sceneManager, "sceneGroupController", controllerClass), &controller);
        if (!controller) throw std::runtime_error("Original scene group controller unavailable");
        Ref worker = nullptr;
        api.field_get_value(controller, field(controllerClass, "worker", workerClass), &worker);
        const Method overlaid = method(controllerClass, "get_IsOverlaid", false, boolean);
        if (worker || value<uint8_t>(overlaid, controller)) {
            throw std::runtime_error("Original scene already has a transition or overlay");
        }
        const Class popupClass = klass("LLAS", "PopupManager");
        const Ref popup = call(method(popupClass, "get_Instance", true, popupClass));
        if (!popup) {
            detail = "Waiting for the original scene popup service";
            return false;
        }
        const bool popupOpen = value<uint8_t>(method(popupClass, "IsOpen", false, boolean), popup);
        if (popupOpen) {
            if (!simpleLoadingPopupCloseRequested) {
                const Method close = method(popupClass, "CloseAll", false, klass("System", "Void"));
                call(close, popup);
                simpleLoadingPopupCloseRequested = true;
            }
            detail = "Waiting for the original scene popup transitions to finish";
            return false;
        }
        int32_t target = mvScene;
        void *targetArg[] = {&target};
        const Method unlocked = method(klass("LLAS.DM", "SceneUnlockDM"), "HasUnlockedScene", true, boolean, {sceneEnum});
        const Method tutorial = method(klass("LLAS.DM", "TutorialDM"), "HasForceTransitionPhase", true, boolean, {sceneEnum});
        if (!value<uint8_t>(unlocked, nullptr, targetArg) || value<uint8_t>(tutorial, nullptr, targetArg)) {
            throw std::runtime_error("Original MV scene is locked or a tutorial transition is required");
        }

        Ref sceneGroup = nullptr;
        api.field_get_value(controller, field(controllerClass, "currentSceneGroup", groupClass), &sceneGroup);
        if (!sceneGroup) throw std::runtime_error("Original Title scene group unavailable");
        const Ref data = api.object_new(transitionData);
        if (!data) throw std::runtime_error("Original MV scene transition data allocation failed");
        call(transitionCtor, data);
        if (value<int32_t>(transitionId, data) != mvScene) throw std::runtime_error("Original MV scene destination differs");
        const Ref callback = makeSceneCompletion(manager, sceneGroup, data);

        // The stock black fade avoids song-information artwork. The stock worker still
        // handles leaving Title, loading the MV scene, entering it and firing its callback.
        const Class enumerator = klass("System.Collections", "IEnumerator");
        const Class dataBase = klass("LLAS", "TransitionDataBase");
        const Class loadingClass = klass("LLAS", "LoadingType");
        const Class modeClass = klass("LLAS", "SceneTransitionMode");
        const Method sequence = method(controllerClass, "StartTransitionSequence", false, enumerator,
                                       {loadingClass, sceneEnum, dataBase, modeClass, action});
        const Method flatten = method(klass("LLAS", "CoroutineExtensions"), "Flatten", true, enumerator, {enumerator});
        const Method start = method(klass("UnityEngine", "MonoBehaviour"), "StartCoroutine", false,
                                    klass("UnityEngine", "Coroutine"), {enumerator});
        int32_t loadingType = 7;  // GuardedFullScreenSolidBlack
        int32_t from = titleScene;
        int32_t mode = 0;  // SceneTransitionMode.Default
        void *sequenceArgs[] = {&loadingType, &from, data, &mode, callback};
        const Ref workerSequence = call(sequence, controller, sequenceArgs);
        if (!workerSequence) throw std::runtime_error("Original scene worker sequence unavailable");
        void *flattenArgs[] = {workerSequence};
        const Ref flattened = call(flatten, nullptr, flattenArgs);
        if (!flattened) throw std::runtime_error("Original scene worker coroutine unavailable");
        void *startArgs[] = {flattened};
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
        transitionTraceHandle = api.gchandle_new(flattened, false);
#endif
        if (!call(start, manager, startArgs)) throw std::runtime_error("Original scene worker coroutine failed to start");
        return true;
    }
#endif

    void openScene(Ref manager, Class dataClass, Method constructor, Method sceneAccessor, int32_t expected) {
        const Ref data = api.object_new(dataClass);
        if (!data) throw std::runtime_error("Original scene transition data allocation failed");
        call(constructor, data);
        if (value<int32_t>(sceneAccessor, data) != expected) throw std::runtime_error("Original transition destination differs");
        int32_t back = noScene;
        void *args[] = {data, &back};
        call(transition, manager, args);
    }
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
    int32_t userId = 0, priorAuthCount = 0;
    bool localStartupPrepared = false, languageRequested = false, authRequested = false;
    AuthorizationKey authKey{};
    std::unique_ptr<Api> api;
    std::unique_ptr<Game> game;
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

    void tick(void *handle) {
        if (Clock::now() - phaseStarted > std::chrono::seconds(status == MV_BOOTSTRAP_WAITING_FOR_SERVICES ? 240 : 120)) {
            erase_key(authKey);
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
        if (!game) {
            size_t count = 0;
            if (!api->domain_get_assemblies(domain, &count) || count == 0) {
                detail = "Waiting for original managed assemblies";
                return;
            }
            game = std::make_unique<Game>(*api, domain);
        }
        if (game->domain != domain) throw std::runtime_error("Original IL2CPP domain changed during startup");
        const Ref manager = game->uniqueObject(game->sceneManager);
        if (!manager) {
            if (status == MV_BOOTSTRAP_TRANSITION_REQUESTED) reportMvTransition(nullptr, false);
            else detail = "Waiting for a unique active original Unity SceneManager";
            return;
        }
        if (userId && !localStartupPrepared) {
            game->prepareLocalStartup();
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
        if (userId && !authRequested) {
            if (authenticated) throw std::runtime_error("Isolated native account cannot replace an active application session");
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
            if (state) throw std::runtime_error("Isolated native account requires an empty original session");
            game->loginLocal(userId, priorAuthCount, authKey);
            authRequested = true;
            detail = "Waiting for the original loopback login and authenticated user model";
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
            advance(MV_BOOTSTRAP_PLAY_REQUESTED, "Waiting for the original Play RPC and live state");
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
#ifdef ELICHIKA_NATIVE_MV_SIMPLE_LOADING_FIXTURE
            if (!userId || request.liveMaster != 12035 || request.difficulty != 12035301 ||
                request.stage != 1000601 || request.deck != 2 || request.asset != 1203503) {
                throw std::runtime_error("Original simple loading probe requires the fixed isolated MV fixture");
            }
            if (!game->openSimpleFixtureScene(manager, detail)) return;
#else
            game->openScene(manager, game->transitionData, game->transitionCtor, game->transitionId, mvScene);
#endif
            advance(MV_BOOTSTRAP_TRANSITION_REQUESTED, "Waiting for advancing original Unity MV timeline and audio clocks");
            return;
        }
        if (!matching_new_state(request, identity, nonceBefore)) return;
        if (identity.nonce != activeNonce) throw std::runtime_error("Original MV nonce changed during the scene transition");
        if (scene != mvScene) return;
        const Ref director = game->uniqueObject(game->liveDirector);
        if (!director) return;
        const Ref playable = game->call(game->getTimeline, director);
        const Ref music = game->call(game->getMusic, director);
        if (!playable || !music) return;
        if (playback.observe(game->value<int32_t>(game->getPlayState, playable) == playing,
                             game->value<double>(game->getTime, playable),
                             game->value<uint8_t>(game->isMusicPlaying, music),
                             game->value<int32_t>(game->getMusicTime, music))) {
            advance(MV_BOOTSTRAP_TIMELINE_ADVANCED, "Original PlayableDirector and LiveMusicMachine advanced while playing");
        }
    }
};

extern "C" MvBootstrap *mv_bootstrap_create(MvBootstrapRequest request) {
    if (request.liveMaster <= 0 || request.difficulty <= 0 || request.stage < 0 ||
        (request.deck != 1 && request.deck != 2) || request.asset <= 0) return nullptr;
    try { return new MvBootstrap(request); } catch (...) { return nullptr; }
}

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

extern "C" int mv_bootstrap_tick(MvBootstrap *bootstrap, void *il2cppHandle) {
    if (!bootstrap) return MV_BOOTSTRAP_FAILED;
    if (bootstrap->unityThread == std::thread::id{}) {
        bootstrap->unityThread = std::this_thread::get_id();
        bootstrap->phaseStarted = Clock::now();
    }
    if (bootstrap->unityThread != std::this_thread::get_id()) return MV_BOOTSTRAP_FAILED;
    if (bootstrap->status == MV_BOOTSTRAP_FAILED || bootstrap->status == MV_BOOTSTRAP_TIMELINE_ADVANCED) return bootstrap->status;
    try {
        bootstrap->tick(il2cppHandle);
    } catch (const std::exception &failure) {
        erase_key(bootstrap->authKey);
        bootstrap->advance(MV_BOOTSTRAP_FAILED, failure.what());
    } catch (...) {
        erase_key(bootstrap->authKey);
        bootstrap->advance(MV_BOOTSTRAP_FAILED, "Original MV bootstrap ended unexpectedly");
    }
#ifdef ELICHIKA_NATIVE_MV_COROUTINE_TRACE_FIXTURE
    if ((bootstrap->status == MV_BOOTSTRAP_FAILED || bootstrap->status == MV_BOOTSTRAP_TIMELINE_ADVANCED) &&
        bootstrap->game) {
        bootstrap->game->releaseCoroutineTrace();
    }
#endif
    return bootstrap->status;
}

extern "C" const char *mv_bootstrap_detail(const MvBootstrap *bootstrap) {
    return bootstrap ? bootstrap->detail.c_str() : "Invalid original MV bootstrap request";
}

extern "C" void mv_bootstrap_destroy(MvBootstrap *bootstrap) { delete bootstrap; }
