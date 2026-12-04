    // Private replay witness. Invoke after the original director has rendered
    // at the requested time. Capture the Unity SurfaceView pixels separately.
    struct ObservedFloorParticles {
        bool active = false;
        int32_t systems = 0, emitting = 0, particles = 0;
        int32_t eligibleRenderers = 0, eligibleParticles = 0;
    };

    ObservedFloorParticles observeOriginalFloorParticles(Ref mainCamera, Ref absoluteRootName) {
        const Class gameObject = klass("UnityEngine", "GameObject");
        const Class component = klass("UnityEngine", "Component");
        const Class particle = klass("UnityEngine", "ParticleSystem");
        const Class particleRenderer = klass("UnityEngine", "ParticleSystemRenderer");
        const Class renderer = klass("UnityEngine", "Renderer");
        const Class camera = klass("UnityEngine", "Camera");
        const Class integer = klass("System", "Int32");
        const Class boolean = klass("System", "Boolean");
        const Class type = klass("System", "Type");
        const Class string = klass("System", "String");
        const Method findByName = method(gameObject, "Find", true, gameObject, {string});
        const Method getChildren = method(gameObject, "GetComponentsInChildren", false, component, {type}, true);
        const Method getEmitting = method(particle, "get_isEmitting", false, boolean);
        const Method getCount = method(particle, "get_particleCount", false, integer);
        const Method getComponent = method(component, "GetComponent", false, component, {type});
        const Method getGameObject = method(component, "get_gameObject", false, gameObject);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getLayer = method(gameObject, "get_layer", false, integer);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getCullingMask = method(camera, "get_cullingMask", false, integer);
        if (!mainCamera || api.object_get_class(mainCamera) != camera) {
            throw std::runtime_error("Original Floor observer has no main camera");
        }
        if (!absoluteRootName || api.object_get_class(absoluteRootName) != string ||
                text(absoluteRootName) != u"/fx_flo_so2035_01 [Timeline]") {
            throw std::runtime_error("Original Floor observer has no exact root name");
        }
        const auto cameraMask = static_cast<uint32_t>(value<int32_t>(getCullingMask, mainCamera));
        void *nameArgs[] = {absoluteRootName};
        const Ref root = call(findByName, nullptr, nameArgs);
        if (!root || !value<uint8_t>(getActive, root)) return {};

        void *particleArgs[] = {api.type_get_object(api.class_get_type(particle))};
        const Ref systems = call(getChildren, root, particleArgs);
        const auto count = systems ? api.array_length(systems) : 0;
        if (!count || count > 24) throw std::runtime_error("Original Floor particle hierarchy is unexpected");
        ObservedFloorParticles observation{true, static_cast<int32_t>(count), 0, 0, 0, 0};
        void *rendererArgs[] = {api.type_get_object(api.class_get_type(particleRenderer))};
        for (int32_t i = 0; i < observation.systems; ++i) {
            const Ref item = arrayItem(systems, i);
            if (!item || api.object_get_class(item) != particle) throw std::runtime_error("Original Floor particle type differs");
            const auto particles = value<int32_t>(getCount, item);
            if (particles < 0 || particles > 1000000) throw std::runtime_error("Invalid original Floor particle count");
            observation.emitting += value<uint8_t>(getEmitting, item) != 0;
            observation.particles += particles;
            const Ref display = call(getComponent, item, rendererArgs);
            if (!display || api.object_get_class(display) != particleRenderer) {
                throw std::runtime_error("Original Floor particle renderer is missing");
            }
            const Ref node = call(getGameObject, display);
            if (!node) throw std::runtime_error("Original Floor particle renderer lacks a GameObject");
            const auto layer = value<int32_t>(getLayer, node);
            if (layer < 0 || layer > 31) throw std::runtime_error("Invalid original Floor renderer layer");
            // isVisible is Unity's visibility flag across cameras. Main-camera
            // layer eligibility is an additional check, not proof of a draw.
            if ((cameraMask & (uint32_t{1} << layer)) && value<uint8_t>(getActive, node) &&
                value<uint8_t>(getEnabled, display) && value<uint8_t>(getVisible, display)) {
                ++observation.eligibleRenderers;
                observation.eligibleParticles += particles;
            }
        }
        return observation;
    }

    std::optional<std::string> observeFloorRender(Ref actor, TimelineClipPreview &floor, const PlaybackReading &reading,
                                                  int revision, int &lastFrame) {
        const Class integer = klass("System", "Int32");
        const int frame = value<int32_t>(method(klass("UnityEngine", "Time"), "get_frameCount", true, integer));
        if (frame <= lastFrame) return {};
        lastFrame = frame;
        const Class directorBase = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class cameraManager = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
        const Class coreCamera = klass("LLAS.Scene.Live.Components", "LiveCoreCamera");
        const Class rendererCamera = klass("UnityEngine", "Camera");
        const Class gameObject = klass("UnityEngine", "GameObject");
        const Class unityObject = klass("UnityEngine", "Object");
        const Class string = klass("System", "String");
        const Ref manager = call(method(directorBase, "get_CameraManager", false, cameraManager), actor);
        const Ref main = manager ? call(method(cameraManager, "get_MainCamera", false, coreCamera), manager) : nullptr;
        const Ref camera = main ? call(method(coreCamera, "get_Camera", false, rendererCamera), main) : nullptr;
        const Ref owner = floor.object(floor.director);
        const double time = value<double>(getTime, owner);
        if (!std::isfinite(time)) throw std::runtime_error("Original Floor effect director clock is unavailable");

        const Class controlAsset = klass("LLAS.Components.Timeline", "CustomControlAsset");
        const Field prefab = field(controlAsset, "prefabGameObject", gameObject);
        const Method name = method(unityObject, "get_name", false, string);
        const Ref clips = call(floor.getClips, floor.object(floor.track));
        const auto count = clips ? api.array_length(clips) : 0;
        if (count > 136) throw std::runtime_error("Original Floor render probe clip count is unexpected");
        int expected = 0;
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref clip = arrayItem(clips, index);
            const Ref asset = clip ? call(floor.getAsset, clip) : nullptr;
            if (!asset || api.object_get_class(asset) != floor.controlClass) continue;
            const double start = value<double>(floor.getStart, clip);
            const double duration = value<double>(floor.getDuration, clip);
            if (time < start || time >= start + duration) continue;
            Ref instance = nullptr;
            api.field_get_value(asset, prefab, &instance);
            if (instance && text(call(name, instance)) == u"fx_flo_so2035_01") ++expected;
        }
        const auto result = observeOriginalFloorParticles(camera, api.string_new("/fx_flo_so2035_01 [Timeline]"));
        const Class boolean = klass("System", "Boolean");
        const Class qualityClass = klass("LLAS.DM.ValueObject", "LiveQualitySettingVO");
        const Class qualityMode = klass("LLAS.DM.Dbapi", "LiveQualityMode");
        const Ref quality = loadedMvQuality(actor, qualityClass);
        const int selectedQuality = quality ? value<int32_t>(method(qualityClass, "get_Quality", false, qualityMode), quality) : -1;
        const int stageControl = quality ? value<uint8_t>(method(qualityClass, "get_StageControl", false, boolean), quality) : -1;
        const int stageOverlay = quality ? value<uint8_t>(method(qualityClass, "get_StageOverlayEffect", false, boolean), quality) : -1;
        const int cameraPaused = manager ? value<uint8_t>(method(cameraManager, "get_IsPause", false, boolean), manager) : -1;
        const Class behaviour = klass("UnityEngine", "Behaviour");
        const int cameraDraws = camera ? value<uint8_t>(method(behaviour, "get_isActiveAndEnabled", false, boolean), camera) : -1;
        const Class asset = klass("UnityEngine.Playables", "PlayableAsset");
        const Method getParent = method(floor.trackClass, "get_parent", false, asset);
        const Method isMuted = method(floor.trackClass, "get_muted", false, boolean);
        int muted = 0;
        Ref node = floor.object(floor.track);
        for (unsigned depth = 0; depth < 5 && node && api.class_is_assignable_from(floor.trackClass, api.object_get_class(node)); ++depth) {
            if (value<uint8_t>(isMuted, node)) muted |= 1U << depth;
            node = call(getParent, node);
        }
        return "Original Floor render frame=" + std::to_string(frame) + " revision=" + std::to_string(revision) +
               " root=" + std::to_string(reading.position) + " owner=" + std::to_string(time) +
               " expected=" + std::to_string(expected) + " active=" + std::to_string(result.active) +
               " systems=" + std::to_string(result.systems) + " emitting=" + std::to_string(result.emitting) +
               " particles=" + std::to_string(result.particles) + " visible=" + std::to_string(result.eligibleRenderers) +
               " visibleParticles=" + std::to_string(result.eligibleParticles) + " quality=" + std::to_string(selectedQuality) +
               " stage=" + std::to_string(stageControl) + " overlay=" + std::to_string(stageOverlay) +
               " mutedLayers=" + std::to_string(muted) + " cameraPaused=" + std::to_string(cameraPaused) +
               " cameraDraws=" + std::to_string(cameraDraws) + " timelinePlaying=" +
               std::to_string(reading.timelinePlaying) + " musicPaused=" + std::to_string(reading.musicPaused) +
               " audioMS=" + std::to_string(reading.audioTime);
    }
