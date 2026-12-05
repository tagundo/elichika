    bool memberRibbonHasSkinWeight(Ref actor, Ref joint, Class gameObject, Class transform, Class component) {
        const Class type = klass("System", "Type"), boolean = klass("System", "Boolean");
        const Class integer = klass("System", "Int32"), scalar = klass("System", "Single");
        const Class object = klass("UnityEngine", "Object"), string = klass("System", "String");
        const Class skin = klass("UnityEngine", "SkinnedMeshRenderer"), renderer = klass("UnityEngine", "Renderer");
        const Class mesh = klass("UnityEngine", "Mesh"), material = klass("UnityEngine", "Material");
        const Class boneWeight = klass("UnityEngine", "BoneWeight");
        const Method descendants = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Method getObject = method(component, "get_gameObject", false, gameObject);
        const Method active = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method enabled = method(renderer, "get_enabled", false, boolean);
        const Method visible = method(renderer, "get_isVisible", false, boolean);
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getName = method(object, "get_name", false, string);
        const Method bones = method(skin, "get_bones", false, transform, {}, true);
        const Method sharedMesh = method(skin, "get_sharedMesh", false, mesh);
        const Method weights = method(mesh, "get_boneWeights", false, boneWeight, {}, true);
        const Method vertices = method(mesh, "get_vertexCount", false, integer);
        const std::array<Field, 4> weightFields{field(boneWeight, "m_Weight0", scalar),
            field(boneWeight, "m_Weight1", scalar), field(boneWeight, "m_Weight2", scalar),
            field(boneWeight, "m_Weight3", scalar)};
        const std::array<Field, 4> indexFields{field(boneWeight, "m_BoneIndex0", integer),
            field(boneWeight, "m_BoneIndex1", integer), field(boneWeight, "m_BoneIndex2", integer),
            field(boneWeight, "m_BoneIndex3", integer)};
        uint8_t inactive = 0;
        void *query[] = {api.type_get_object(api.class_get_type(skin)), &inactive};
        const Ref draws = call(descendants, actor, query);
        const auto drawCount = draws ? api.array_length(draws) : 0;
        if (drawCount > 128) return false;
        for (int32_t drawIndex = 0; drawIndex < static_cast<int32_t>(drawCount); ++drawIndex) {
            const Ref draw = arrayItem(draws, drawIndex);
            const Ref owner = draw ? call(getObject, draw) : nullptr;
            if (!owner || !value<uint8_t>(active, owner) || !value<uint8_t>(enabled, draw) ||
                !value<uint8_t>(visible, draw)) continue;
            const Ref bonesArray = call(bones, draw);
            const auto boneCount = bonesArray ? api.array_length(bonesArray) : 0;
            if (!boneCount || boneCount > 512) continue;
            int32_t jointIndex = -1;
            for (int32_t j = 0; j < static_cast<int32_t>(boneCount); ++j) {
                if (arrayItem(bonesArray, j) == joint) { jointIndex = j; break; }
            }
            if (jointIndex < 0) continue;
            const Ref materials = call(getMaterials, draw);
            const auto materialCount = materials ? api.array_length(materials) : 0;
            if (!materialCount || materialCount > 64) continue;
            bool microphone = false;
            for (int32_t j = 0; j < static_cast<int32_t>(materialCount); ++j) {
                const Ref entry = arrayItem(materials, j);
                const auto name = entry ? text(call(getName, entry)) : std::u16string_view{};
                if (name == u"nicomic_mt" || name == u"nicomic_mt (Instance)" ||
                    name == u"nicomic_fur_mt" || name == u"nicomic_fur_mt (Instance)") {
                    microphone = true;
                    break;
                }
            }
            if (!microphone) continue;
            const Ref geometry = call(sharedMesh, draw);
            if (!geometry) continue;
            const int32_t vertexCount = value<int32_t>(vertices, geometry);
            const Ref vertexWeights = call(weights, geometry);
            if (!vertexWeights || vertexCount < 1 || vertexCount > 20000 ||
                api.array_length(vertexWeights) != static_cast<uintptr_t>(vertexCount)) continue;
            for (int32_t vertex = 0; vertex < vertexCount; ++vertex) {
                const Ref record = arrayItem(vertexWeights, vertex);
                if (!record || api.object_get_class(record) != boneWeight) continue;
                for (size_t lane = 0; lane < weightFields.size(); ++lane) {
                    int32_t index = -1;
                    api.field_get_value(record, indexFields[lane], &index);
                    if (index != jointIndex) continue;
                    float weight = 0;
                    api.field_get_value(record, weightFields[lane], &weight);
                    if (std::isfinite(weight) && weight > 0.000001f && weight <= 1.00001f) return true;
                }
            }
        }
        return false;
    }

    std::string observeMemberRibbon(Ref socket, Ref root, Ref actor, int32_t assetId, int32_t memberId,
                                    const std::string &key, double seconds, unsigned &weightProbeCount,
                                    bool &weighted) {
        const Class vector = klass("UnityEngine", "Vector3"), quaternion = klass("UnityEngine", "Quaternion");
        const Class transform = klass("UnityEngine", "Transform"), string = klass("System", "String");
        using Point = std::array<float, 3>;
        using Rotation = std::array<float, 4>;
        uint32_t alignment = 0;
        if (api.class_value_size(vector, &alignment) != sizeof(Point) || alignment > alignof(Point) ||
            api.class_value_size(quaternion, &alignment) != sizeof(Rotation) || alignment > alignof(Rotation)) {
            throw std::runtime_error("Original ribbon transform ABI differs");
        }
        const Method find = method(transform, "Find", false, transform, {string});
        const Method parent = method(transform, "get_parent", false, transform);
        const Method position = method(transform, "get_position", false, vector);
        const Method localRotation = method(transform, "get_localRotation", false, quaternion);
        const Method inverse = method(transform, "InverseTransformPoint", false, vector, {vector});
        constexpr char ribbonPath[] = "kakuseiki_ctrl/kakuseiki_move/kaku_bon/kaku_bon_DM_00_00_start/"
                                      "kaku_bon_DM_03_00_start/kaku_bon_DM_03_01/kaku_bon_DM_03_02";
        void *query[] = {api.string_new(ribbonPath)};
        const Ref tip = call(find, root, query);
        if (!tip || call(parent, root) != socket || !actor) return {};
        auto point = value<Point>(position, tip);
        void *pointArgs[] = {&point};
        const auto inProp = value<Point>(inverse, root, pointArgs);
        const auto inHand = value<Point>(inverse, socket, pointArgs);
        const auto q = value<Rotation>(localRotation, tip);
        const auto units = [](const auto &values, double scale) {
            std::string result;
            for (const auto lane : values) {
                if (!std::isfinite(lane) || std::abs(lane) > 1000) {
                    throw std::runtime_error("Original ribbon position is invalid");
                }
                if (!result.empty()) result += ',';
                result += std::to_string(std::lround(lane * scale));
            }
            return result;
        };
        if (!weighted && weightProbeCount < 3) {
            ++weightProbeCount;
            try {
                weighted = memberRibbonHasSkinWeight(actor, tip, klass("UnityEngine", "GameObject"), transform,
                                                      klass("UnityEngine", "Component"));
            } catch (const std::exception &) {
                // Geometry/pose diagnostics remain available even when a mesh cannot expose its weights.
            }
        }
        return "Original member ribbon asset=" + std::to_string(assetId) + " member=" + std::to_string(memberId) +
            " keyHex=" + key + " timeMS=" + std::to_string(std::lround(seconds * 1000.)) +
            " prop1e5=" + units(inProp, 100000.) + " hand1e5=" + units(inHand, 100000.) +
            " handWorldMM=" + units(value<Point>(position, socket), 1000.) +
            " tipLocalQ1e5=" + units(q, 100000.) + " weighted=" + std::to_string(weighted);
    }
