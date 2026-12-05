    std::string observeMemberOrigin(Ref rig, Class transform, Method getParent) {
        const auto vector = klass("UnityEngine", "Vector3"), quaternion = klass("UnityEngine", "Quaternion");
        uint32_t vectorAlignment = 0, quaternionAlignment = 0;
        using Vector = std::array<float, 3>;
        using Quaternion = std::array<float, 4>;
        if (api.class_value_size(vector, &vectorAlignment) != sizeof(Vector) || vectorAlignment > alignof(Vector) ||
            api.class_value_size(quaternion, &quaternionAlignment) != sizeof(Quaternion) ||
            quaternionAlignment > alignof(Quaternion)) throw std::runtime_error("Unexpected original member pose ABI");
        const auto string = klass("System", "String");
        const Method getPosition = method(transform, "get_position", false, vector);
        const Method getRotation = method(transform, "get_rotation", false, quaternion);
        const Method getScale = method(transform, "get_lossyScale", false, vector);
        const Method getLocal = method(transform, "get_localPosition", false, vector);
        const Method getLocalRotation = method(transform, "get_localRotation", false, quaternion);
        const Method find = method(transform, "Find", false, transform, {string});
        void *args[] = {api.string_new("Reference/Move/Hips_Position")};
        const Ref hips = call(find, rig, args), parent = call(getParent, rig);
        const auto units = [](const auto &values, double multiplier) {
            std::string result;
            for (const auto value : values) {
                if (!std::isfinite(value) || std::abs(value) > 10000) {
                    throw std::runtime_error("Invalid original member origin");
                }
                if (!result.empty()) result += ',';
                result += std::to_string(std::lround(value * multiplier));
            }
            return result;
        };
        std::string result = " rootMM=" + units(value<Vector>(getPosition, rig), 1000.) +
            " rootQ1e4=" + units(value<Quaternion>(getRotation, rig), 10000.) +
            " rootScale1e3=" + units(value<Vector>(getScale, rig), 1000.);
        if (parent) {
            result += " parentMM=" + units(value<Vector>(getPosition, parent), 1000.) +
                " parentQ1e4=" + units(value<Quaternion>(getRotation, parent), 10000.);
        } else {
            result += " parent=none";
        }
        if (hips) {
            result += " hipsLocalMM=" + units(value<Vector>(getLocal, hips), 1000.) +
                " hipsWorldMM=" + units(value<Vector>(getPosition, hips), 1000.) +
                " hipsQ1e4=" + units(value<Quaternion>(getLocalRotation, hips), 10000.);
        } else {
            result += " hips=missing";
        }
        return result;
    }

    // Inspect the instantiated member and meshes during ordinary Android MV playback.
    // Renderer visibility and the MV camera layer mask are supporting draw evidence.
    std::string observeMemberSkins(Ref director, int32_t deck, double seconds, int32_t focusMember) {
        const Class integer = klass("System", "Int32"), unsignedInt = klass("System", "UInt32");
        const Class boolean = klass("System", "Boolean"), string = klass("System", "String");
        const Class type = klass("System", "Type"), object = klass("UnityEngine", "Object");
        const Class component = klass("UnityEngine", "Component"), gameObject = klass("UnityEngine", "GameObject");
        const Class transform = klass("UnityEngine", "Transform"), animator = klass("UnityEngine", "Animator");
        const Class renderer = klass("UnityEngine", "Renderer"), skin = klass("UnityEngine", "SkinnedMeshRenderer");
        const Class mesh = klass("UnityEngine", "Mesh"), material = klass("UnityEngine", "Material");
        const Class camera = klass("UnityEngine", "Camera"), directorBase = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class memberManager = klass("LLAS.Scene.Live.Components", "LiveCoreMemberManager");
        const Class member = klass("LLAS.Scene.Live.Components", "LiveCoreMember");
        const Class memberBase = klass("LLAS.Components.Members", "CommonCoreMember");
        const Class memberInfo = klass("LLAS.Components.Members", "MemberInfo");
        const Class bodyParts = klass("LLAS.Components.Members", "BodyPartManager");
        const Class cameraManager = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
        const Class coreCamera = klass("LLAS.Scene.Live.Components", "LiveCoreCamera");

        const Ref manager = call(method(directorBase, "get_MemberManager", false, memberManager), director);
        const Ref members = manager
            ? call(method(memberManager, "get_Members", false, member, {}, true), manager) : nullptr;
        const auto count = members ? api.array_length(members) : 0;
        if (!count || count > 12) throw std::runtime_error("Original MV actor array unavailable");
        const Ref cameras = call(method(directorBase, "get_CameraManager", false, cameraManager), director);
        const Ref main = cameras ? call(method(cameraManager, "get_MainCamera", false, coreCamera), cameras) : nullptr;
        const Ref nativeCamera = main ? call(method(coreCamera, "get_Camera", false, camera), main) : nullptr;
        const Method cullingMask = method(camera, "get_cullingMask", false, integer);
        const auto mask = nativeCamera ? static_cast<uint32_t>(value<int32_t>(cullingMask, nativeCamera)) : 0;
        const Ref activeCameras = call(method(camera, "get_allCameras", true, camera, {}, true), nullptr);
        const auto cameraCount = activeCameras ? api.array_length(activeCameras) : 0;
        if (cameraCount > 24) throw std::runtime_error("Unexpected original camera count");
        uint32_t activeCameraMask = 0;
        for (int32_t i = 0; i < static_cast<int32_t>(cameraCount); ++i) {
            const Ref frameCamera = arrayItem(activeCameras, i);
            if (frameCamera) activeCameraMask |= static_cast<uint32_t>(value<int32_t>(cullingMask, frameCamera));
        }

        const Method getInfo = method(member, "get_MemberInfo", false, memberInfo);
        const Method getId = method(memberInfo, "get_MasterId", false, integer);
        const Method getInitialized = method(memberBase, "get_IsInitialized", false, boolean);
        const Method getParts = method(memberBase, "get_BodyParts", false, bodyParts);
        const Method getAnimator = method(bodyParts, "get_Animator", false, animator);
        const Method getGame = method(component, "get_gameObject", false, gameObject);
        const Method getTransform = method(component, "get_transform", false, transform);
        const Method getParent = method(transform, "get_parent", false, transform);
        const Method getName = method(object, "get_name", false, string);
        const Method getDraws = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Method getMesh = method(skin, "get_sharedMesh", false, mesh);
        const Method getBones = method(skin, "get_bones", false, transform, {}, true);
        const Method getVertices = method(mesh, "get_vertexCount", false, integer);
        const Method getSubmeshes = method(mesh, "get_subMeshCount", false, integer);
        const Method getIndices = method(mesh, "GetIndexCount", false, unsignedInt, {integer});
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getLayer = method(gameObject, "get_layer", false, integer);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        uint8_t includeInactive = 1;
        void *query[] = {api.type_get_object(api.class_get_type(skin)), &includeInactive};

        unsigned initialized = 0, animated = 0, loadedSkins = 0, visibleSkins = 0;
        int32_t firstMember = 0;
        bool observedInitialized = false;
        Ref firstRig = nullptr;
        int32_t firstBodyLayer = -1;
        struct SkinSummary {
            uint64_t vertices = 0, indices = 0, bones = 0;
            unsigned materials = 0, visible = 0, active = 0, enabled = 0, unityVisible = 0, cameraLayer = 0;
        };
        std::array<SkinSummary, 3> first{};
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref actor = arrayItem(members, index);
            if (!actor || api.object_get_class(actor) != member) continue;
            const bool actorInitialized = value<uint8_t>(getInitialized, actor) != 0;
            initialized += actorInitialized;
            const Ref info = call(getInfo, actor);
            const int32_t actorId = info ? value<int32_t>(getId, info) : 0;
            const bool observed = focusMember ? actorId == focusMember : !index;
            if (observed) {
                firstMember = actorId;
                observedInitialized = actorInitialized;
            }
            const Ref parts = call(getParts, actor);
            const Ref rig = parts ? call(getAnimator, parts) : nullptr;
            const Ref rigTransform = rig ? call(getTransform, rig) : nullptr;
            const Ref rigObject = rig ? call(getGame, rig) : nullptr;
            if (!rigObject || !rigTransform) continue;
            ++animated;
            if (observed) firstRig = rigTransform;
            const Ref draws = call(getDraws, rigObject, query);
            const auto drawCount = draws ? api.array_length(draws) : 0;
            if (drawCount > 128) throw std::runtime_error("Too many original member skin renderers");
            for (int32_t i = 0; i < static_cast<int32_t>(drawCount); ++i) {
                const Ref draw = arrayItem(draws, i);
                if (!draw || api.object_get_class(draw) != skin) continue;
                Ref cursor = call(getTransform, draw);
                bool owned = false;
                for (unsigned depth = 0; cursor && depth < 32; ++depth) {
                    if (cursor == rigTransform) {
                        owned = true;
                        break;
                    }
                    if (text(call(getName, cursor)) == u"ElichikaHandProp") break;
                    cursor = call(getParent, cursor);
                }
                if (!owned) continue;
                const Ref shared = call(getMesh, draw);
                const Ref owner = call(getGame, draw);
                if (!shared || !owner) continue;
                const auto vertices = value<int32_t>(getVertices, shared);
                const auto submeshes = value<int32_t>(getSubmeshes, shared);
                if (vertices < 1 || vertices > 1000000 || submeshes < 1 || submeshes > 64) continue;
                ++loadedSkins;
                const auto layer = value<int32_t>(getLayer, owner);
                const bool cameraLayer = layer >= 0 && layer < 32 && (mask & (uint32_t{1} << layer));
                const bool active = value<uint8_t>(getActive, owner);
                const bool enabled = value<uint8_t>(getEnabled, draw);
                const bool unityVisible = value<uint8_t>(getVisible, draw);
                const bool visible = active && enabled && unityVisible && cameraLayer;
                visibleSkins += visible;
                if (!observed) continue;
                const auto name = text(call(getName, shared));
                const int kind = name == u"Body" ? 0 : name == u"Hair" ? 1 : name == u"Face" ? 2 : -1;
                if (kind < 0) continue;
                auto &summary = first[kind];
                summary.vertices += vertices;
                const Ref bones = call(getBones, draw), materials = call(getMaterials, draw);
                summary.bones += bones ? api.array_length(bones) : 0;
                const auto materialCount = materials ? api.array_length(materials) : 0;
                for (int32_t slot = 0; slot < submeshes; ++slot) {
                    void *args[] = {&slot};
                    summary.indices += value<uint32_t>(getIndices, shared, args);
                    if (static_cast<uintptr_t>(slot) < materialCount && arrayItem(materials, slot)) {
                        ++summary.materials;
                    }
                }
                summary.visible += visible;
                summary.active += active;
                summary.enabled += enabled;
                summary.unityVisible += unityVisible;
                summary.cameraLayer += cameraLayer;
                if (!kind) firstBodyLayer = layer;
            }
        }
        std::string result = "Original member skins deck=" + std::to_string(deck) +
            " timeMS=" + std::to_string(std::lround(seconds * 1000.)) + " actors=" + std::to_string(count) +
            " initialized=" + std::to_string(initialized) + " animated=" + std::to_string(animated) +
            " skins=" + std::to_string(loadedSkins) + " cameraVisible=" + std::to_string(visibleSkins) +
            " firstMember=" + std::to_string(firstMember);
        constexpr std::array<const char *, 3> partNames{" body=", " hair=", " face="};
        for (size_t i = 0; i < first.size(); ++i) {
            const auto &skinSummary = first[i];
            result += partNames[i] + std::to_string(skinSummary.vertices) + "/" + std::to_string(skinSummary.indices) +
                "/" + std::to_string(skinSummary.bones) + "/" + std::to_string(skinSummary.materials) +
                "/" + std::to_string(skinSummary.visible);
        }
        const auto &body = first[0];
        result += " bodyFlags=" + std::to_string(body.active) + "/" + std::to_string(body.enabled) +
            "/" + std::to_string(body.unityVisible) + "/" + std::to_string(body.cameraLayer) +
            " bodyLayer=" + std::to_string(firstBodyLayer) + " cameraMask=" + std::to_string(mask);
        result += " activeCameraMask=" + std::to_string(activeCameraMask) +
            " activeCameras=" + std::to_string(cameraCount) + " focusedInitialized=" +
            std::to_string(observedInitialized);
        if (firstRig) {
            try {
                result += observeMemberOrigin(firstRig, transform, getParent);
            } catch (const std::exception &) {
                result += " origin=unavailable";
            }
        }
        return result;
    }
