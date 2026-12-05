    // Observe the instance merged by LiveCoreMember.Initialize into the
    // actual member, never the separately loaded ske_ prefab.
    std::optional<std::string> observeMemberProp(Ref director, int32_t assetId, double seconds
#ifdef ELICHIKA_NATIVE_MV_MEMBER_RIBBON_PROOF
                                                  , unsigned *weightProbeCount = nullptr, bool *weighted = nullptr
#endif
    ) {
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
        if (key.empty()) return {};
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
#ifdef ELICHIKA_NATIVE_MV_MEMBER_RIBBON_PROOF
                if (weightProbeCount && weighted) {
                    auto ribbon = observeMemberRibbon(socket, propRoot, call(getGame, boundAnimator), assetId,
                                                      memberId, propertyKeyHex, seconds, *weightProbeCount, *weighted);
                    if (ribbon.empty()) return {};
                    return ribbon;
                }
#endif
                const Ref rootObject = call(getGame, propRoot);
                if (!rootObject) throw std::runtime_error("Original member prop root lacks a GameObject");
                const std::string identity = "asset=" + std::to_string(assetId) + " member=" + std::to_string(memberId) +
                    " keyHex=" + propertyKeyHex + " timeMS=" + std::to_string(std::lround(seconds * 1000.)) +
                    " handMM=" + handMm + " socket=" + path;
                if (assetId == 9300001) {
                    const Ref actorObject = call(getGame, boundAnimator);
                    const auto merged = actorObject ? memberPropMergedDraws(actorObject, propRoot, gameObject, component,
                                                                            transform, type, boolean, integer) : "";
                    if (!merged.empty()) return "Original merged member prop " + identity + " materials=" + merged;
                }
                const auto drawRecords = memberPropDraws(rootObject, propRoot, gameObject, transform, component, type, integer, boolean);
                if (drawRecords.empty()) return {};
                return "Original member prop " + identity + " draws=" + drawRecords;
            }
        }
        return {};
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

    std::string memberPropMergedDraws(Ref actor, Ref propRoot, Class gameObject, Class component,
                                      Class transform, Class type, Class boolean, Class integer) {
        // QA witnesses for the two known material slots of the registered 0540 prop.
        const Class skinned = klass("UnityEngine", "SkinnedMeshRenderer"), renderer = klass("UnityEngine", "Renderer");
        const Class mesh = klass("UnityEngine", "Mesh"), material = klass("UnityEngine", "Material");
        const Class texture = klass("UnityEngine", "Texture"), indexType = klass("System", "UInt32");
        const Class string = klass("System", "String"), object = klass("UnityEngine", "Object");
        const Method getDraws = method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
        const Method getGame = method(component, "get_gameObject", false, gameObject);
        const Method getActive = method(gameObject, "get_activeInHierarchy", false, boolean);
        const Method getEnabled = method(renderer, "get_enabled", false, boolean);
        const Method getVisible = method(renderer, "get_isVisible", false, boolean);
        const Method getMaterials = method(renderer, "get_sharedMaterials", false, material, {}, true);
        const Method mainTexture = method(material, "get_mainTexture", false, texture);
        const Method getWidth = method(texture, "get_width", false, integer);
        const Method getHeight = method(texture, "get_height", false, integer);
        const Method getName = method(object, "get_name", false, string);
        const Method getParent = method(transform, "get_parent", false, transform);
        const Method getBones = method(skinned, "get_bones", false, transform, {}, true);
        const Method getMesh = method(skinned, "get_sharedMesh", false, mesh);
        const Method vertices = method(mesh, "get_vertexCount", false, integer);
        const Method submeshes = method(mesh, "get_subMeshCount", false, integer);
        const Method indices = method(mesh, "GetIndexCount", false, indexType, {integer});
        uint8_t includeInactive = 1;
        void *args[] = {api.type_get_object(api.class_get_type(skinned)), &includeInactive};
        const Ref draws = call(getDraws, actor, args);
        const auto count = draws ? api.array_length(draws) : 0;
        if (!count || count > 128) return {};
        constexpr std::array<std::u16string_view, 2> names{u"nicomic_fur_mt", u"nicomic_mt"};
        constexpr std::array<const char *, 2> keys{"nicomic_fur_mt", "nicomic_mt"};
        std::array<std::string, 2> observed{};
        for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
            const Ref draw = arrayItem(draws, i);
            const Ref owner = draw ? call(getGame, draw) : nullptr;
            if (!owner || !value<uint8_t>(getActive, owner) || !value<uint8_t>(getEnabled, draw)) continue;
            const Ref surfaces = call(getMaterials, draw), geometry = call(getMesh, draw);
            if (!surfaces || !geometry) continue;
            const auto surfaceCount = api.array_length(surfaces);
            const auto parts = value<int32_t>(submeshes, geometry);
            if (surfaceCount > 64 || parts < 1 || parts > 64) continue;
            for (int32_t slot = 0; slot < parts && static_cast<uintptr_t>(slot) < surfaceCount; ++slot) {
                const Ref surface = arrayItem(surfaces, slot);
                if (!surface) continue;
                auto name = text(call(getName, surface));
                constexpr std::u16string_view suffix = u" (Instance)";
                if (name.size() > suffix.size() && name.substr(name.size() - suffix.size()) == suffix) {
                    name.remove_suffix(suffix.size());
                }
                const auto match = std::find(names.begin(), names.end(), name);
                if (match == names.end()) continue;
                const size_t index = static_cast<size_t>(match - names.begin());
                const Ref bitmap = call(mainTexture, surface), joints = call(getBones, draw);
                const auto jointCount = joints ? api.array_length(joints) : 0;
                if (!bitmap || !jointCount || jointCount > 512) continue;
                unsigned propBones = 0;
                for (int32_t bone = 0; bone < static_cast<int32_t>(jointCount); ++bone) {
                    Ref at = arrayItem(joints, bone);
                    for (unsigned depth = 0; at && depth < 32; ++depth) {
                        if (at == propRoot) {
                            ++propBones;
                            break;
                        }
                        at = call(getParent, at);
                    }
                }
                if (!propBones) continue;
                if (!observed[index].empty()) observed[index] += ',';
                void *indexArgs[] = {&slot};
                observed[index] += std::string(keys[index]) + ":" +
                    std::to_string(value<uint32_t>(indices, geometry, indexArgs)) + ":" +
                    std::to_string(value<int32_t>(vertices, geometry)) + ":" + std::to_string(propBones) + ":" +
                    std::to_string(value<uint8_t>(getVisible, draw) != 0) + ":" +
                    std::to_string(value<int32_t>(getWidth, bitmap)) + "x" +
                    std::to_string(value<int32_t>(getHeight, bitmap));
            }
        }
        if (observed[0].empty() || observed[1].empty()) return {};
        return observed[0] + "," + observed[1];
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
