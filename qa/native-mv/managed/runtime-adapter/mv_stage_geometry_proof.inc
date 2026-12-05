    std::string observeStageGeometry(Ref director, Ref root, double seconds) {
        const Class component = klass("UnityEngine", "Component"), object = klass("UnityEngine", "Object");
        const Class gameObject = klass("UnityEngine", "GameObject"), mesh = klass("UnityEngine", "Mesh");
        const Class renderer = klass("UnityEngine", "Renderer"), meshRenderer = klass("UnityEngine", "MeshRenderer");
        const Class skinned = klass("UnityEngine", "SkinnedMeshRenderer"), filter = klass("UnityEngine", "MeshFilter");
        const Class material = klass("UnityEngine", "Material"), camera = klass("UnityEngine", "Camera");
        const Class integer = klass("System", "Int32"), boolean = klass("System", "Boolean"), type = klass("System", "Type");
        if (!root || api.object_get_class(root) != gameObject) throw std::runtime_error("Missing live stage rig");

        const Class directorBase = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class cameraManager = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
        const Class coreCamera = klass("LLAS.Scene.Live.Components", "LiveCoreCamera");
        const Ref manager = call(method(directorBase, "get_CameraManager", false, cameraManager), director);
        const Ref main = manager ? call(method(cameraManager, "get_MainCamera", false, coreCamera), manager) : nullptr;
        const Ref nativeCamera = main ? call(method(coreCamera, "get_Camera", false, camera), main) : nullptr;
        if (!nativeCamera) throw std::runtime_error("Missing live stage camera");
        const auto cameraMask = static_cast<uint32_t>(value<int32_t>(method(camera, "get_cullingMask", false, integer),
                                                                     nativeCamera));
        const auto frame = value<int32_t>(method(klass("UnityEngine", "Time"), "get_frameCount", true, integer));

        const Method getChildren = method(gameObject, "GetComponentsInChildren", false, component,
                                          {type, boolean}, true);
        const Method getGameObject = method(component, "get_gameObject", false, gameObject);
        const Method getComponent = method(component, "GetComponent", false, component, {type});
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getLayer = method(gameObject, "get_layer", false, integer);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getMesh = method(filter, "get_sharedMesh", false, mesh);
        const Method getSkinMesh = method(skinned, "get_sharedMesh", false, mesh);
        const Method getMeshId = method(object, "GetInstanceID", false, integer);
        const Method getVertices = method(mesh, "get_vertexCount", false, integer);
        const Method getSubmeshes = method(mesh, "get_subMeshCount", false, integer);
        uint8_t includeInactive = 1;
        void *rendererArgs[] = {api.type_get_object(api.class_get_type(renderer)), &includeInactive};
        void *filterArgs[] = {api.type_get_object(api.class_get_type(filter))};
        const Ref renderers = call(getChildren, root, rendererArgs);
        const auto count = renderers ? api.array_length(renderers) : 0;
        if (!count || count > 512) throw std::runtime_error("Unexpected stage renderer count");

        std::set<int32_t> meshIds;
        uint64_t vertices = 0, uniqueVertices = 0;
        int32_t instances = 0, draws = 0, boundDraws = 0, enabledDraws = 0, visibleDraws = 0;
        int32_t cameraLayerDraws = 0, visibleCameraLayerDraws = 0;
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref display = arrayItem(renderers, i);
            if (!display) throw std::runtime_error("Missing live stage renderer");
            const Class displayType = api.object_get_class(display);
            Ref shared = nullptr;
            if (displayType == meshRenderer) {
                const Ref meshFilter = call(getComponent, display, filterArgs);
                if (meshFilter) shared = call(getMesh, meshFilter);
            } else if (displayType == skinned) {
                shared = call(getSkinMesh, display);
            } else {
                continue;
            }
            const auto vertexCount = shared ? value<int32_t>(getVertices, shared) : 0;
            const auto submeshes = shared ? value<int32_t>(getSubmeshes, shared) : 0;
            if (vertexCount < 1 || vertexCount > 1000000 || submeshes < 1 || submeshes > 64) {
                throw std::runtime_error("Unexpected live stage mesh");
            }
            const auto id = value<int32_t>(getMeshId, shared);
            if (meshIds.insert(id).second) uniqueVertices += vertexCount;
            ++instances;
            vertices += vertexCount;
            draws += submeshes;
            const Ref surfaces = call(getMaterials, display);
            const auto slots = surfaces ? api.array_length(surfaces) : 0;
            for (int32_t slot = 0; slot < submeshes && static_cast<uintptr_t>(slot) < slots; ++slot) {
                if (arrayItem(surfaces, slot)) ++boundDraws;
            }
            const Ref node = call(getGameObject, display);
            if (!node) throw std::runtime_error("Missing live stage renderer object");
            if (!value<uint8_t>(getActive, node) || !value<uint8_t>(getEnabled, display)) continue;
            enabledDraws += submeshes;
            const auto layer = value<int32_t>(getLayer, node);
            if (layer < 0 || layer > 31) throw std::runtime_error("Invalid live stage renderer layer");
            const bool cameraLayer = cameraMask & (uint32_t{1} << layer);
            if (cameraLayer) cameraLayerDraws += submeshes;
            if (value<uint8_t>(getVisible, display)) {
                visibleDraws += submeshes;
                if (cameraLayer) visibleCameraLayerDraws += submeshes;
            }
        }
        // Render visibility can include other cameras. The current MV camera
        // layer mask adds eligibility, while submission and pixels need separate evidence.
        return "Original stage geometry frame=" + std::to_string(frame) + " time=" + std::to_string(seconds) +
            " uniqueMeshes=" + std::to_string(meshIds.size()) + " uniqueVertices=" + std::to_string(uniqueVertices) +
            " meshInstances=" + std::to_string(instances) + " vertices=" + std::to_string(vertices) +
            " draws=" + std::to_string(draws) + " boundDraws=" + std::to_string(boundDraws) +
            " enabledDraws=" + std::to_string(enabledDraws) + " visibleDraws=" + std::to_string(visibleDraws) +
            " cameraLayerDraws=" + std::to_string(cameraLayerDraws) +
            " visibleCameraLayerDraws=" + std::to_string(visibleCameraLayerDraws);
    }

    std::string observeStageShafts(Ref root, double seconds, bool depthEnabled) {
        const Class boolean = klass("System", "Boolean"), type = klass("System", "Type");
        const Class component = klass("UnityEngine", "Component"), renderer = klass("UnityEngine", "Renderer");
        const Class material = klass("UnityEngine", "Material"), shader = klass("UnityEngine", "Shader");
        const Class gameObject = klass("UnityEngine", "GameObject"), string = klass("System", "String");
        const Class integer = klass("System", "Int32");
        const Method getChildren = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Method getGameObject = method(component, "get_gameObject", false, gameObject);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getShader = method(material, "get_shader", false, shader);
        const Method getName = method(klass("UnityEngine", "Object"), "get_name", false, string);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getAlpha = method(material, "GetFloat", false, klass("System", "Single"), {integer});
        const Method propertyToId = method(shader, "PropertyToID", true, integer, {string});
        uint8_t includeInactive = 1;
        void *rendererArgs[] = {api.type_get_object(api.class_get_type(renderer)), &includeInactive};
        void *nameArgs[] = {api.string_new(mv_stage_motion::materialProperties[mv_stage_motion::shaftAlphaGroup])};
        auto alphaId = value<int32_t>(propertyToId, nullptr, nameArgs);
        void *alphaArgs[] = {&alphaId};
        const Ref renderers = call(getChildren, root, rendererArgs);
        const auto count = renderers ? api.array_length(renderers) : 0;
        if (!count || count > 512) throw std::runtime_error("Unexpected original stage renderer count");
        unsigned draws = 0, enabled = 0, visible = 0, alphaOff = 0, alphaOn = 0;
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref draw = arrayItem(renderers, i);
            const Ref slots = draw ? call(getMaterials, draw) : nullptr;
            const auto size = slots ? api.array_length(slots) : 0;
            if (size > 64) throw std::runtime_error("Unexpected original stage material slot count");
            for (int32_t slot = 0; slot < static_cast<int32_t>(size); ++slot) {
                const Ref surface = arrayItem(slots, slot);
                const Ref bound = surface ? call(getShader, surface) : nullptr;
                if (!bound || text(call(getName, bound)) != u"Elichika/StageShaft") continue;
                ++draws;
                const Ref owner = call(getGameObject, draw);
                enabled += owner && value<uint8_t>(getActive, owner) && value<uint8_t>(getEnabled, draw);
                visible += value<uint8_t>(getVisible, draw) != 0;
                const auto alpha = value<float>(getAlpha, surface, alphaArgs);
                alphaOff += alpha == 0.f;
                alphaOn += alpha == 1.f;
            }
        }
        return "Original stage shafts time=" + std::to_string(seconds) + " depth=" + std::to_string(depthEnabled) +
            " draws=" + std::to_string(draws) + " enabled=" + std::to_string(enabled) +
            " visible=" + std::to_string(visible) + " alphaOff=" + std::to_string(alphaOff) +
            " alphaOn=" + std::to_string(alphaOn);
    }
