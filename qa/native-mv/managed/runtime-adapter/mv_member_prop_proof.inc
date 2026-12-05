    // Observe the instance merged by LiveCoreMember.Initialize into the
    // actual member, never the separately loaded ske_ prefab.
    std::optional<std::string> observeMemberProp(Ref director, int32_t assetId, double seconds) {
        const Class boolean = klass("System", "Boolean"), integer = klass("System", "Int32");
        const Class string = klass("System", "String"), type = klass("System", "Type");
        const Class uobject = klass("UnityEngine", "Object"), component = klass("UnityEngine", "Component");
        const Class gameObject = klass("UnityEngine", "GameObject"), transform = klass("UnityEngine", "Transform");
        const Class animator = klass("UnityEngine", "Animator"), vector = klass("UnityEngine", "Vector3");
        const Class asset = klass("LLAS.DM.ValueObject", "Live3DAssetVO");
        const Class propAsset = klass("LLAS.DM.ValueObject", "LivePropSkeletonAssetVO");
        const Class propPath = klass("LLAS.DM.ValueObject", "LivePropSkeletonPathVO");
        Ref active = nullptr;
        api.field_get_value(director, field(liveDirector, "asset", asset), &active);
        const Ref prop = active ? call(method(asset, "get_LivePropSkeleton", false, propAsset), active) : nullptr;
        const Ref source = prop ? call(method(propAsset, "get_Asset", false, propPath), prop) : nullptr;
        const auto key = source ? text(call(method(propPath, "get_Pavement", false, string), source)) : std::u16string_view{};
        if (key.empty()) return assetId == 9300001 ? std::optional<std::string>("Original prop inventory assetPath=0") : std::nullopt;
        std::string propertyKeyHex;
        constexpr char hex[] = "0123456789abcdef";
        for (const char16_t character : key) {
            if (character < 0x21 || character > 0x7e) return {};
            propertyKeyHex += hex[character >> 4];
            propertyKeyHex += hex[character & 15];
        }

        const Class directorBase = klass("LLAS.Scene.Live", "LiveDirectorBase");
        const Class membersClass = klass("LLAS.Scene.Live.Components", "LiveCoreMemberManager");
        const Class memberClass = klass("LLAS.Scene.Live.Components", "LiveCoreMember");
        const Class memberBase = klass("LLAS.Components.Members", "CommonCoreMember");
        const Class memberInfo = klass("LLAS.Components.Members", "MemberInfo");
        const Class bodyParts = klass("LLAS.Components.Members", "BodyPartManager");
        const Ref manager = call(method(directorBase, "get_MemberManager", false, membersClass), director);
        const Ref members = manager ? call(method(membersClass, "get_Members", false, memberClass, {}, true), manager) : nullptr;
        const auto membersCount = members ? api.array_length(members) : 0;
        if (!membersCount || membersCount > 12) return {};

        const auto getBodyParts = method(memberBase, "get_BodyParts", false, bodyParts);
        const auto getMember = method(memberClass, "get_MemberInfo", false, memberInfo);
        const auto getMemberId = method(memberInfo, "get_MasterId", false, integer);
        const auto getAnimator = method(bodyParts, "get_Animator", false, animator);
        const auto getTransform = method(component, "get_transform", false, transform);
        const auto getGameTransform = method(gameObject, "get_transform", false, transform);
        const auto getGame = method(component, "get_gameObject", false, gameObject);
        const auto findChild = method(transform, "Find", false, transform, {string});
        const auto parent = method(transform, "get_parent", false, transform);
        const auto name = method(uobject, "get_name", false, string);
        const auto getPosition = method(transform, "get_position", false, vector);
        const std::array<Method, 2> hands{method(bodyParts, "get_LeftHand", false, gameObject),
                                          method(bodyParts, "get_RightHand", false, gameObject)};

        for (int32_t index = 0; index < static_cast<int32_t>(membersCount); ++index) {
            const Ref member = arrayItem(members, index);
            if (!member || api.object_get_class(member) != memberClass) continue;
            const Ref body = call(getBodyParts, member);
            const Ref boundAnimator = body ? call(getAnimator, body) : nullptr;
            const Ref model = boundAnimator ? call(getTransform, boundAnimator) : nullptr;
            if (!model) continue;
            for (const Method hand : hands) {
                const Ref handObject = call(hand, body);
                const Ref socket = handObject ? call(getGameTransform, handObject) : nullptr;
                if (!socket) continue;
                void *args[] = {api.string_new("ElichikaHandProp")};
                const Ref propRoot = call(findChild, socket, args);
                if (!propRoot || call(parent, propRoot) != socket) continue;
                const std::string path = memberPropPath(socket, model, parent, name);
                const Ref info = call(getMember, member);
                const int32_t memberId = info ? value<int32_t>(getMemberId, info) : 0;
                if (path.empty() || !memberId) throw std::runtime_error("Original member prop has no live body socket");
                uint32_t alignment = 0;
                using Position = std::array<float, 3>;
                if (api.class_value_size(vector, &alignment) != sizeof(Position) || alignment > alignof(Position)) {
                    throw std::runtime_error("Original member hand position ABI differs");
                }
                const Position position = value<Position>(getPosition, socket);
                std::string handMm;
                for (const auto lane : position) {
                    if (!std::isfinite(lane) || std::abs(lane) > 10000.) {
                        throw std::runtime_error("Original member hand position is invalid");
                    }
                    if (!handMm.empty()) handMm += ',';
                    handMm += std::to_string(std::lround(lane * 1000.));
                }
                const Ref rootObject = call(getGame, propRoot);
                if (!rootObject) throw std::runtime_error("Original member prop root lacks a GameObject");
                const std::string identity = "asset=" + std::to_string(assetId) + " member=" + std::to_string(memberId) +
                    " keyHex=" + propertyKeyHex + " timeMS=" + std::to_string(std::lround(seconds * 1000.)) +
                    " handMM=" + handMm + " socket=" + path;
                if (assetId == 9300001) {
                    const Ref actorObject = call(getGame, boundAnimator);
                    if (actorObject) return memberPropInventory(actorObject, rootObject, propRoot);
                }
                const auto drawRecords = memberPropDraws(rootObject, propRoot, gameObject, transform, component, type, integer, boolean);
                if (drawRecords.empty()) return {};
                return "Original member prop " + identity + " draws=" + drawRecords;
            }
            if (assetId == 9300001 && memberIdForPropInfo(member, getMember, getMemberId) == 9) {
                const Ref actorObject = call(getGame, boundAnimator);
                if (actorObject) return memberPropInventory(actorObject, nullptr, nullptr);
            }
        }
        if (assetId == 9300001) return "Original prop inventory actor=0";
        return {};
    }

    int32_t memberIdForPropInfo(Ref member, Method getMember, Method getMemberId) {
        const Ref info = call(getMember, member);
        return info ? value<int32_t>(getMemberId, info) : 0;
    }

    std::string memberPropPath(Ref node, Ref owner, Method parent, Method name) {
        std::string path;
        for (unsigned depth = 0; node && depth < 32; ++depth) {
            if (node == owner) return path;
            const auto segment = text(call(name, node));
            if (segment.empty() || segment == u"." || segment == u"..") return {};
            std::string part;
            for (const auto ch : segment) {
                if (!((ch >= u'A' && ch <= u'Z') || (ch >= u'a' && ch <= u'z') ||
                      (ch >= u'0' && ch <= u'9') || ch == u'_' || ch == u'-' || ch == u'.')) return {};
                part += static_cast<char>(ch);
            }
            path = path.empty() ? part : part + "/" + path;
            if (path.size() > 160) return {};
            node = call(parent, node);
        }
        return {};
    }

    std::string memberPropInventory(Ref actor, Ref attachObject, Ref attachTransform) {
        const Class integer = klass("System", "Int32"), unsignedInt = klass("System", "UInt32");
        const Class boolean = klass("System", "Boolean"), string = klass("System", "String");
        const Class type = klass("System", "Type"), object = klass("UnityEngine", "Object");
        const Class gameObject = klass("UnityEngine", "GameObject"), component = klass("UnityEngine", "Component");
        const Class transform = klass("UnityEngine", "Transform"), renderer = klass("UnityEngine", "Renderer");
        const Class skin = klass("UnityEngine", "SkinnedMeshRenderer"), mesh = klass("UnityEngine", "Mesh");
        const Class material = klass("UnityEngine", "Material"), texture = klass("UnityEngine", "Texture");
        const Method draws = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Method getName = method(object, "get_name", false, string);
        const Method getGame = method(component, "get_gameObject", false, gameObject);
        const Method getTransform = method(component, "get_transform", false, transform);
        const Method getParent = method(transform, "get_parent", false, transform);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getLayer = method(gameObject, "get_layer", false, integer);
        const Method materials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getTexture = method(material, "get_mainTexture", false, texture);
        const Method getSkin = method(skin, "get_sharedMesh", false, mesh);
        const Method getBones = method(skin, "get_bones", false, transform, {}, true);
        const Method getVertices = method(mesh, "get_vertexCount", false, integer);
        const Method getSubmeshes = method(mesh, "get_subMeshCount", false, integer);
        const Method getIndices = method(mesh, "GetIndexCount", false, unsignedInt, {integer});
        uint8_t inactive = 1;
        void *args[] = {api.type_get_object(api.class_get_type(renderer)), &inactive};
        const Ref objects = call(draws, actor, args);
        const auto count = objects ? api.array_length(objects) : 0;
        if (count > 128) throw std::runtime_error("Unexpected live member renderer inventory.");
        unsigned handDraws = 0, candidateSlots = 0;
        std::string slots;
        const auto attached = [&](Ref node) {
            for (unsigned depth = 0; attachTransform && node && depth < 32; ++depth) {
                if (node == attachTransform) return true;
                node = call(getParent, node);
            }
            return false;
        };
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref draw = arrayItem(objects, index);
            if (!draw) continue;
            const Ref owner = call(getGame, draw);
            if (!owner) continue;
            const bool hand = attached(call(getTransform, draw));
            handDraws += hand;
            const bool isSkin = api.object_get_class(draw) == skin;
            const Ref shared = isSkin ? call(getSkin, draw) : nullptr;
            const Ref surfaces = call(materials, draw);
            const auto count = surfaces ? api.array_length(surfaces) : 0;
            const int32_t parts = shared ? value<int32_t>(getSubmeshes, shared) : 0;
            if (count > 64 || parts > 64) continue;
            for (int32_t slot = 0; slot < static_cast<int32_t>(count); ++slot) {
                const Ref surface = arrayItem(surfaces, slot);
                if (!surface) continue;
                const auto name = text(call(getName, surface));
                int material = name.find(u"nicomic_fur_mt") == 0 ? 1 : name.find(u"nicomic_mt") == 0 ? 2 : 0;
                const Ref image = call(getTexture, surface);
                if (!material && image) {
                    const auto textureName = text(call(getName, image));
                    material = textureName == u"StageTexture0" ? 3 : textureName == u"StageTexture1" ? 4 : 0;
                }
                if (!material && !hand) continue;
                ++candidateSlots;
                if (slots.size() > 235) continue;
                unsigned bones = 0;
                const Ref joints = isSkin ? call(getBones, draw) : nullptr;
                const auto jointCount = joints ? api.array_length(joints) : 0;
                for (int32_t bone = 0; jointCount <= 512 && bone < static_cast<int32_t>(jointCount); ++bone) {
                    bones += attached(arrayItem(joints, bone));
                }
                void *indexArgs[] = {&slot};
                const auto indices = shared && slot < parts ? value<uint32_t>(getIndices, shared, indexArgs) : 0;
                if (!slots.empty()) slots += ',';
                slots += std::to_string(material) + ":" + std::to_string(hand) + ":" + std::to_string(isSkin) +
                    ":" + std::to_string(value<uint8_t>(getActive, owner) != 0) + ":" +
                    std::to_string(value<uint8_t>(getEnabled, draw) != 0) + ":" +
                    std::to_string(value<uint8_t>(getVisible, draw) != 0) + ":" +
                    std::to_string(value<int32_t>(getLayer, owner)) + ":" + std::to_string(bones) + ":" +
                    std::to_string(shared ? value<int32_t>(getVertices, shared) : 0) + ":" + std::to_string(indices);
            }
        }
        return "Original prop inventory attached=" + std::to_string(attachObject != nullptr) +
            " rootActive=" + std::to_string(attachObject && value<uint8_t>(getActive, attachObject)) +
            " handDraws=" + std::to_string(handDraws) + " matchingSlots=" + std::to_string(candidateSlots) +
            " slots=" + slots;
    }

    std::string memberPropDraws(Ref root, Ref propRoot, Class gameObject, Class transform, Class component, Class type,
                               Class integer, Class boolean) {
        const Class renderer = klass("UnityEngine", "Renderer"), skinned = klass("UnityEngine", "SkinnedMeshRenderer");
        const Class meshFilter = klass("UnityEngine", "MeshFilter"), rigid = klass("UnityEngine", "MeshRenderer");
        const Class mesh = klass("UnityEngine", "Mesh"), material = klass("UnityEngine", "Material");
        const Class texture = klass("UnityEngine", "Texture"), indexType = klass("System", "UInt32");
        const Method vertexCount = method(mesh, "get_vertexCount", false, integer);
        const Method subMeshCount = method(mesh, "get_subMeshCount", false, integer);
        const Method indexCount = method(mesh, "GetIndexCount", false, indexType, {integer});
        const Method getGame = method(component, "get_gameObject", false, gameObject);
        const Method getTransform = method(component, "get_transform", false, transform);
        const Method parent = method(transform, "get_parent", false, transform);
        const Method name = method(klass("UnityEngine", "Object"), "get_name", false, klass("System", "String"));
        const Method bones = method(skinned, "get_bones", false, transform, {}, true);
        const Method rootBone = method(skinned, "get_rootBone", false, transform);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method getTexture = method(material, "get_mainTexture", false, texture);
        const Method width = method(texture, "get_width", false, integer), height = method(texture, "get_height", false, integer);
        uint8_t includeInactive = 1;
        void *query[] = {api.type_get_object(api.class_get_type(renderer)), &includeInactive};
        const auto descendants = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Ref objects = call(descendants, root, query);
        const auto count = objects ? api.array_length(objects) : 0;
        if (!count || count > 16) return {};
        std::map<std::string, std::string> records;
        for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
            const Ref draw = arrayItem(objects, index);
            if (!draw) throw std::runtime_error("Original member prop renderer is missing");
            const Class drawType = api.object_get_class(draw);
            const Ref object = call(getGame, draw);
            const Ref node = call(getTransform, draw);
            const std::string path = memberPropPath(node, propRoot, parent, name);
            if (!object || path.empty() || records.count(path)) throw std::runtime_error("Original member prop renderer path differs");

            Ref shared = nullptr;
            uintptr_t joints = 0;
            if (drawType == skinned) {
                shared = call(method(skinned, "get_sharedMesh", false, mesh), draw);
                const Ref skin = call(bones, draw);
                joints = skin ? api.array_length(skin) : 0;
                if (!joints || joints > 512 || call(rootBone, draw) != propRoot) {
                    throw std::runtime_error("Original member prop skin has no live roots");
                }
                for (int32_t bone = 0; bone < static_cast<int32_t>(joints); ++bone) {
                    if (memberPropPath(arrayItem(skin, bone), propRoot, parent, name).empty()) {
                        throw std::runtime_error("Original member prop skin joint is outside its live hierarchy");
                    }
                }
            } else if (drawType == rigid) {
                void *filterArgs[] = {api.type_get_object(api.class_get_type(meshFilter))};
                const Ref filter = call(method(component, "GetComponent", false, component, {type}), draw, filterArgs);
                shared = filter ? call(method(meshFilter, "get_sharedMesh", false, mesh), filter) : nullptr;
            }
            const Ref surfaces = call(getMaterials, draw);
            const auto slots = surfaces ? api.array_length(surfaces) : 0;
            const auto vertices = shared ? value<int32_t>(vertexCount, shared) : 0;
            if (!slots || slots > 16 || vertices < 1 || vertices > 200000 ||
                value<int32_t>(subMeshCount, shared) != static_cast<int32_t>(slots)) {
                throw std::runtime_error("Original member prop mesh/material binding differs");
            }
            std::string sizes;
            uint64_t indices = 0;
            for (int32_t slot = 0; slot < static_cast<int32_t>(slots); ++slot) {
                void *slotArgs[] = {&slot};
                indices += value<uint32_t>(indexCount, shared, slotArgs);
                const Ref item = arrayItem(surfaces, slot);
                const Ref image = item ? call(getTexture, item) : nullptr;
                const auto w = image ? value<int32_t>(width, image) : 0, h = image ? value<int32_t>(height, image) : 0;
                if (w < 1 || h < 1 || w > 8192 || h > 8192) throw std::runtime_error("Original member prop texture is unavailable");
                if (!sizes.empty()) sizes += '+';
                sizes += std::to_string(w) + "x" + std::to_string(h);
            }
            if (!indices || indices % 3 || indices / 3 > 300000) {
                throw std::runtime_error("Original member prop mesh indices differ");
            }
            const bool enabled = value<uint8_t>(getActive, object) && value<uint8_t>(getEnabled, draw);
            const bool visible = value<uint8_t>(getVisible, draw);
            records.emplace(path, std::to_string(vertices) + ":" + std::to_string(indices / 3) + ":" +
                                  std::to_string(joints) + ":" + std::to_string(enabled) + ":" +
                                  std::to_string(visible) + ":" + sizes);
        }
        std::string result;
        for (const auto &[path, data] : records) {
            if (!result.empty()) result += ',';
            result += path + ":" + data;
        }
        return result.size() <= 240 ? result : std::string{};
    }
