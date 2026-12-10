#ifndef ANDROID_MV_MEMBER_LIGHTING_H
#define ANDROID_MV_MEMBER_LIGHTING_H

// The V5 original editor attaches the active stage's shader to the existing
// AS/Member materials. The standalone live director uses the same carrier
// and leaves each original material object in its renderer and controller.
namespace member_lighting {

using diffusion::Retained;
constexpr char carrier_path[] = "ElichikaStageRig/ElichikaPerformerLighting";
constexpr char stage_shader_prefix[] = "Elichika/Member/stage_";
constexpr size_t max_members = 12;
constexpr size_t max_materials = 512;

enum class Status { pending, absent, ready, rejected };

struct {
    Method components, model_transform, parent, name, id, enabled, shared, mesh, shader, supported;
    Method property_to_id, has_property, find_pass, set_shader, keywords, set_keywords;
    Method queue, set_queue, texture, members, initialized, parts, animator;
    void *renderer_type = nullptr;
    void *mesh_renderer = nullptr;
    void *mesh_filter_type = nullptr;
    bool attempted = false;
    bool available = false;
} api;

struct Slot {
    Retained material, original_shader, original_keywords;
    int32_t texture_id = 0, queue = 0;
    bool changed = false;
    uint16_t members = 0; // Bit i: models[i] draws this material on its body.
};
static_assert(max_members <= 16, "Slot::members has one bit per member");

struct {
    Retained owner, stage, shader;
    Retained models[max_members];
    Slot slots[max_materials];
    size_t count = 0;
    uint16_t skipped = 0; // Bit i: models[i] keeps the game's own materials.
    double refresh_after = 0;
    Status status = Status::pending;
    char light_key[32]{};
} session;

struct ScopedRef : Retained {
    ScopedRef() = default;
    ScopedRef(const ScopedRef &) = delete;
    ScopedRef &operator=(const ScopedRef &) = delete;
    ~ScopedRef() { reset(); }
};

bool bind() {
    if (api.attempted) return api.available;
    api.attempted = true;
    void *object = klass("UnityEngine", "Object"), *go = klass("UnityEngine", "GameObject");
    void *renderer = klass("UnityEngine", "Renderer"), *filter = klass("UnityEngine", "MeshFilter");
    void *transform = klass("UnityEngine", "Transform"), *material = klass("UnityEngine", "Material");
    void *shader = klass("UnityEngine", "Shader");
    void *manager = klass("LLAS.Scene.Live.Components", "LiveCoreMemberManager");
    void *member = klass("LLAS.Components.Members", "CommonCoreMember");
    void *parts = klass("LLAS.Components.Members", "BodyPartManager");
    api.mesh_renderer = klass("UnityEngine", "MeshRenderer");
    if (!renderer || !filter || !api.mesh_renderer) return false;
    api.renderer_type = e.type_get_object(e.class_get_type(renderer));
    api.mesh_filter_type = e.type_get_object(e.class_get_type(filter));
    if (!api.renderer_type || !api.mesh_filter_type) return false;
    const char *component[] = {"System.Type", "System.Boolean"};
    const char *integer[] = {"System.Int32"}, *string[] = {"System.String"};
    const char *shader_param[] = {"UnityEngine.Shader"}, *strings[] = {"System.String[]"};
    api.available =
        method(&api.components, go, "GetComponentsInChildren", false, "UnityEngine.Component[]", 2, component) &&
        method(&api.model_transform, go, "get_transform", false, "UnityEngine.Transform", 0) &&
        method(&api.parent, transform, "get_parent", false, "UnityEngine.Transform", 0) &&
        method(&api.name, object, "get_name", false, "System.String", 0) &&
        method(&api.id, object, "GetInstanceID", false, "System.Int32", 0) &&
        method(&api.enabled, renderer, "get_enabled", false, "System.Boolean", 0) &&
        method(&api.shared, renderer, "get_sharedMaterials", false, "UnityEngine.Material[]", 0) &&
        method(&api.mesh, filter, "get_sharedMesh", false, "UnityEngine.Mesh", 0) &&
        method(&api.shader, material, "get_shader", false, "UnityEngine.Shader", 0) &&
        method(&api.supported, shader, "get_isSupported", false, "System.Boolean", 0) &&
        method(&api.property_to_id, shader, "PropertyToID", true, "System.Int32", 1, string) &&
        method(&api.has_property, material, "HasProperty", false, "System.Boolean", 1, integer) &&
        method(&api.find_pass, material, "FindPass", false, "System.Int32", 1, string) &&
        method(&api.set_shader, material, "set_shader", false, "System.Void", 1, shader_param) &&
        method(&api.keywords, material, "get_shaderKeywords", false, "System.String[]", 0) &&
        method(&api.set_keywords, material, "set_shaderKeywords", false, "System.Void", 1, strings) &&
        method(&api.queue, material, "get_renderQueue", false, "System.Int32", 0) &&
        method(&api.set_queue, material, "set_renderQueue", false, "System.Void", 1, integer) &&
        method(&api.texture, material, "get_mainTexture", false, "UnityEngine.Texture", 0) &&
        method(&api.members, manager, "get_Members", false, "LLAS.Scene.Live.Components.LiveCoreMember[]", 0) &&
        method(&api.initialized, member, "get_IsInitialized", false, "System.Boolean", 0) &&
        method(&api.parts, member, "get_BodyParts", false, "LLAS.Components.Members.BodyPartManager", 0) &&
        method(&api.animator, parts, "get_Animator", false, "UnityEngine.Animator", 0);
    return api.available;
}

bool name_of(void *object, char *name, size_t capacity) {
    return managed_string(reference(api.name, object), name, capacity);
}

// The marker is resolved only under the active director's native stage model.
// The V5 wrapper encodes a numeric MV asset id and 16 source-light hex digits.
bool light_key(const char *name, char *output, size_t capacity) {
    size_t prefix = sizeof(stage_shader_prefix) - 1;
    if (strncmp(name, stage_shader_prefix, prefix)) return false;
    const char *asset = name + prefix;
    const char *end = asset;
    while (*end >= '0' && *end <= '9') ++end;
    size_t length = strlen(end);
    if (end == asset || end - asset > 10 || *end != '_' || length < 17 || length >= capacity) return false;
    const char *digest = end + 1;
    for (size_t i = 0; i < 16; ++i)
        if (!(digest[i] >= '0' && digest[i] <= '9') && !(digest[i] >= 'a' && digest[i] <= 'f')) return false;
    if (strcmp(digest + 16, "_balanced") && strcmp(digest + 16, "_tone_balanced")) return false;
    snprintf(output, capacity, "%s", end);
    return true;
}

void *components(void *object, void *type) {
    uint8_t include_inactive = 1;
    void *args[] = {type, &include_inactive};
    return reference(api.components, object, args);
}

bool carrier_shader(void *marker) {
    if (!bind()) return false;
    void *go = reference(m.component_gameobject, marker);
    if (!alive(go)) return false;
    ScopedRef draws, filters, materials;
    void *renderers = components(go, api.renderer_type);
    if (length(renderers, 1) != 1 || !draws.retain(renderers)) return false;
    void *draw = element(renderers, 0);
    uint8_t enabled = 1;
    if (!alive(draw) || e.object_get_class(draw) != api.mesh_renderer || reference(m.component_gameobject, draw) != go ||
        !value(api.enabled, draw, &enabled) || enabled) return false;
    void *geometry = components(go, api.mesh_filter_type);
    uint32_t filters_count = length(geometry, 1);
    if (!geometry || filters_count > 1 || !filters.retain(geometry)) return false;
    if (filters_count) {
        Result mesh = invoke(api.mesh, element(geometry, 0));
        if (!mesh.ok || mesh.value) return false;
    }
    void *array = reference(api.shared, draw);
    if (length(array, 1) != 1 || !materials.retain(array)) return false;
    void *material = element(array, 0);
    char name[128];
    if (!alive(material) || !name_of(material, name, sizeof(name)) || strcmp(name, "ElichikaPerformerLighting")) return false;
    void *shader = reference(api.shader, material);
    uint8_t supported = 0;
    if (!alive(shader) || !value(api.supported, shader, &supported) || !supported ||
        !name_of(shader, name, sizeof(name)) || !light_key(name, session.light_key, sizeof(session.light_key))) return false;
    for (const char *property : {"_MainTex", "_TintColor", "_AmbientColor", "_RimlightColor", "_RimglightIntensity",
                                 "_CheekIntensity", "_MatcapTex", "_EmissiveTex"}) {
        void *args[] = {e.string_new(property)};
        int32_t id = 0;
        uint8_t exists = 0;
        void *id_args[] = {&id};
        if (!args[0] || !value(api.property_to_id, nullptr, &id, args) ||
            !value(api.has_property, material, &exists, id_args) || !exists) return false;
    }
    for (const char *pass : {"MAIN", "OUTLINE", "DEPTH"}) {
        void *args[] = {e.string_new(pass)};
        int32_t index = -1;
        if (!args[0] || !value(api.find_pass, material, &index, args) || index < 0) return false;
    }
    return session.shader.retain(shader);
}

bool same_keywords(void *left, void *right) {
    const uint32_t count = length(left, 128);
    if (!left || !right || count > 128 || length(right, 128) != count) return false;
    if (left == right) return true;
    bool visited[128]{};
    for (uint32_t i = 0; i < count; ++i) {
        void *a = element(left, i);
        if (!a) return false;
        const int32_t n = e.string_length(a);
        const uint16_t *text = e.string_chars(a);
        if (n < 0 || !text) return false;
        bool matched = false;
        for (uint32_t j = 0; j < count; ++j) {
            void *b = element(right, j);
            if (visited[j] || !b || e.string_length(b) != n) continue;
            const uint16_t *other = e.string_chars(b);
            if (!other || memcmp(text, other, static_cast<size_t>(n) * sizeof(*text))) continue;
            visited[j] = matched = true;
            break;
        }
        if (!matched) return false;
    }
    return true;
}

bool restore_state(const Slot &slot, void *material) {
    int32_t current = 0, desired = slot.queue;
    void *queue_args[] = {&desired};
    if (!value(api.queue, material, &current) ||
        (current != desired && (!invoke_void(api.set_queue, material, queue_args) ||
         !value(api.queue, material, &current) || current != desired))) return false;
    void *keywords = slot.original_keywords.get();
    if (same_keywords(keywords, reference(api.keywords, material))) return true;
    void *args[] = {keywords};
    return keywords && invoke_void(api.set_keywords, material, args) &&
        same_keywords(keywords, reference(api.keywords, material));
}

bool texture_id(void *material, int32_t *id) {
    Result texture = invoke(api.texture, material);
    *id = 0;
    return texture.ok && (!texture.value || value(api.id, texture.value, id));
}

// Puts the game's shader, render queue and keywords back on a changed material.
// A failed restore stays marked changed, so update() and clear_slots() try it
// again.
bool restore(Slot &slot) {
    void *material = slot.material.get(), *stock = slot.original_shader.get();
    if (slot.changed && alive(material) && alive(stock) && reference(api.shader, material) == session.shader.get()) {
        void *args[] = {stock};
        if (!invoke_void(api.set_shader, material, args) || !restore_state(slot, material)) return false;
    }
    slot.changed = false;
    return true;
}

void clear_slots() {
    bool restored = true;
    while (session.count) {
        Slot &slot = session.slots[--session.count];
        if (!restore(slot)) restored = false;
        slot.material.reset();
        slot.original_shader.reset();
        slot.original_keywords.reset();
        slot.changed = false;
        slot.members = 0;
    }
    for (auto &model : session.models) model.reset();
    session.skipped = 0;
    if (!restored)
        __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Could not restore all original MV performer shaders");
}

// Leaves these members exactly as the game drew them and undoes any material
// already changed for them. A material that one of them shares with another
// performer takes that performer along, so no member is left half-lit.
void skip(uint16_t members, const char *reason) {
    bool restored = true;
    uint16_t pending = static_cast<uint16_t>(members & ~session.skipped);
    while (pending) {
        for (size_t i = 0; i < max_members; ++i)
            if (pending & (1u << i))
                __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV",
                                    "Original MV stage performer lighting skipped member %zu: %s", i, reason);
        session.skipped = static_cast<uint16_t>(session.skipped | pending);
        uint16_t shared = 0;
        for (size_t i = 0; i < session.count; ++i) {
            Slot &slot = session.slots[i];
            if (!(slot.members & pending)) continue;
            shared = static_cast<uint16_t>(shared | slot.members);
            if (!restore(slot)) restored = false;
        }
        pending = static_cast<uint16_t>(shared & ~session.skipped);
        reason = "it shares a material with a skipped member";
    }
    if (!restored)
        __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Could not restore all original MV performer shaders");
}

void clear() {
    clear_slots();
    session.shader.reset();
    session.stage.reset();
    session.owner.reset();
    session.status = Status::pending;
    session.refresh_after = 0;
    session.light_key[0] = '\0';
}

enum class Added { ok, full, failed };

Added add(void *material, void *shader, uint16_t member) {
    for (size_t i = 0; i < session.count; ++i)
        if (session.slots[i].material.get() == material) {
            session.slots[i].members = static_cast<uint16_t>(session.slots[i].members | member);
            return Added::ok;
        }
    if (session.count == max_materials) return Added::full;
    Slot &slot = session.slots[session.count++];
    slot.members = member;
    // The material itself is recorded first, so a later member that draws it
    // joins this slot even when the rest of it cannot be recorded.
    if (!slot.material.retain(material)) return Added::failed;
    void *keywords = reference(api.keywords, material);
    return keywords && length(keywords, 128) <= 128 && slot.original_keywords.retain(keywords) &&
        slot.original_shader.retain(shader) &&
        value(api.queue, material, &slot.queue) && texture_id(material, &slot.texture_id) ? Added::ok : Added::failed;
}

bool apply(Slot &slot) {
    void *material = slot.material.get(), *replacement = session.shader.get();
    if (!alive(material) || reference(api.shader, material) != slot.original_shader.get()) return false;
    slot.changed = true;
    void *args[] = {replacement};
    int32_t texture = 0;
    return invoke_void(api.set_shader, material, args) && restore_state(slot, material) &&
        reference(api.shader, material) == replacement && texture_id(material, &texture) && texture == slot.texture_id;
}

bool models_for(void *live, void *(&models)[max_members]) {
    void *manager = reference(m.member_manager, live);
    void *cast = reference(api.members, manager);
    ScopedRef cast_root;
    uint32_t count = length(cast, max_members);
    if (!count || count > max_members || !cast_root.retain(cast)) return false;
    size_t used = 0;
    for (uint32_t i = 0; i < count; ++i) {
        void *member = element(cast, i);
        if (!member) continue;
        uint8_t initialized = 0;
        if (!alive(member) || !value(api.initialized, member, &initialized) || !initialized) return false;
        void *body = reference(api.parts, member);
        void *animation = reference(api.animator, body);
        models[i] = reference(m.component_gameobject, animation);
        if (!alive(models[i])) return false;
        ++used;
    }
    return used != 0;
}

bool attached_prop(void *draw, void *model_transform, bool *attached) {
    *attached = false;
    void *parent = reference(diffusion::api.transform, draw);
    for (unsigned depth = 0; parent && parent != model_transform && depth < 64; ++depth) {
        char name[128];
        if (name_of(parent, name, sizeof(name)) && !strcmp(name, "ElichikaHandProp")) {
            *attached = true;
            return true;
        }
        parent = reference(api.parent, parent);
    }
    return parent == model_transform;
}

// A member whose materials cannot all be lit keeps the game's own materials.
// Every other member is lit as before, in the same material order, unless it
// draws a material that a skipped member or a hand prop also draws.
void collect(void *const (&models)[max_members]) {
    // Materials that must keep their shader, and the members that draw them:
    // hand-prop materials, and materials of a skipped member that have no
    // slot of their own. A slot holding one of them is not lit.
    void *kept[max_materials]{};
    uint16_t kept_members[max_materials]{};
    bool kept_prop[max_materials]{};
    size_t kept_count = 0;
    // Set when a material some member draws is not known at all. Any other
    // member could draw it too, so nobody is lit for this cast.
    bool unknown = false;
    auto keep = [&](void *material, uint16_t member, bool prop) {
        if (unknown) return true; // Nobody is lit anyway.
        for (size_t k = 0; k < kept_count; ++k)
            if (kept[k] == material && kept_prop[k] == prop) {
                kept_members[k] = static_cast<uint16_t>(kept_members[k] | member);
                return true;
            }
        if (kept_count == max_materials) {
            unknown = true;
            return false;
        }
        kept[kept_count] = material;
        kept_members[kept_count] = member;
        kept_prop[kept_count++] = prop;
        return true;
    };
    for (size_t index = 0; index < max_members; ++index) {
        void *model = models[index];
        if (!model) continue;
        const uint16_t member = static_cast<uint16_t>(1u << index);
        void *model_transform = reference(api.model_transform, model);
        ScopedRef draw_root;
        void *draws = components(model, api.renderer_type);
        uint32_t draw_count = length(draws, max_materials);
        const bool placed = alive(model_transform);
        if (!draws || draw_count > max_materials || !draw_root.retain(draws)) {
            unknown = true;
            skip(member, "its renderers could not be read");
            continue;
        }
        const char *problem = !placed ? "its model could not be read"
                            : draw_count > 256 ? "it has more renderers than can be checked" : nullptr;
        bool compatible = false;
        for (uint32_t i = 0; i < draw_count; ++i) {
            void *draw = element(draws, i);
            if (!alive(draw)) continue;
            ScopedRef material_root;
            void *materials = reference(api.shared, draw);
            uint32_t count = length(materials, max_materials);
            if (!materials || count > max_materials || !material_root.retain(materials)) {
                unknown = true;
                if (!problem) problem = "a renderer's materials could not be read";
                continue;
            }
            bool prop = false;
            // A renderer that cannot be checked is not lit, but every material
            // it draws is noted, so a member drawing one of them is not lit.
            if (!placed || i >= 256 || count > 64 || !attached_prop(draw, model_transform, &prop)) {
                if (!problem) problem = count > 64 ? "a renderer has more materials than can be checked"
                                                   : "a renderer's place in the model could not be read";
                for (uint32_t j = 0; j < count; ++j)
                    if (void *material = element(materials, j)) keep(material, member, false);
                continue;
            }
            for (uint32_t j = 0; j < count; ++j) {
                void *material = element(materials, j);
                if (!alive(material)) continue;
                void *shader = reference(api.shader, material);
                char name[128];
                if (!alive(shader) || !name_of(shader, name, sizeof(name))) continue;
                if (strcmp(name, "AS/Member")) {
                    // Earlier exports already ship a per-costume version of
                    // this exact light profile. Its material is already lit.
                    size_t n = strlen(name), key = strlen(session.light_key);
                    if (!prop && n > key && !strncmp(name, "Elichika/Member/", 16) &&
                        !strcmp(name + n - key, session.light_key)) compatible = true;
                    continue;
                }
                if (prop) {
                    if (!keep(material, member, true) && !problem)
                        problem = "it has more hand-prop materials than can be checked";
                    continue;
                }
                const Added added = add(material, shader, member);
                if (added == Added::ok) {
                    compatible = true;
                    continue;
                }
                if (!problem)
                    problem = added == Added::full ? "the performer material limit is reached"
                                                   : "one of its materials could not be recorded";
                // A full table records no new material, so only a failed slot
                // can lack the material a later member would have to match.
                if (added == Added::failed) keep(material, member, false);
            }
        }
        if (problem || !compatible) skip(member, problem ? problem : "no material uses AS/Member or this stage's light");
    }
    if (unknown) {
        uint16_t everyone = 0;
        for (size_t i = 0; i < max_members; ++i)
            if (models[i]) everyone = static_cast<uint16_t>(everyone | (1u << i));
        skip(everyone, "another member's materials could not all be read");
    }
    // A member scanned later can share a material with a member skipped earlier.
    for (size_t i = 0; i < session.count; ++i)
        if (session.slots[i].members & session.skipped)
            skip(session.slots[i].members, "it shares a material with a skipped member");
    // Lighting a body material that a hand prop or a skipped member also draws
    // would light that too. A slot that is not lit anyway changes nothing.
    for (size_t i = 0; i < session.count; ++i) {
        void *material = session.slots[i].material.get();
        for (size_t j = 0; material && j < kept_count; ++j)
            if (kept[j] == material && !(session.slots[i].members & session.skipped))
                skip(static_cast<uint16_t>(session.slots[i].members | kept_members[j]),
                     kept_prop[j] && !(kept_members[j] & session.skipped)
                         ? "a hand prop shares a material with a performer body"
                         : "it shares a material with a skipped member");
    }
}

Status reject() {
    clear_slots();
    session.status = Status::rejected;
    __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original MV stage performer lighting could not bind");
    return session.status;
}

Status update(void *live, void *stage, bool force = false) {
    if (region != 1) return Status::absent;
    if (!stage) {
        if (session.owner.handle) clear();
        return Status::pending;
    }
    if (live != session.owner.get() || stage != session.stage.get()) {
        clear();
        if (!session.owner.retain(live) || !session.stage.retain(stage)) return reject();
        void *root_transform = reference(diffusion::api.transform, stage);
        void *args[] = {e.string_new(carrier_path)};
        Result marker = alive(root_transform) && args[0] ? invoke(diffusion::api.transform_find, root_transform, args) : Result{};
        if (!marker.ok) return reject();
        if (!marker.value) return session.status = Status::absent;
        if (!alive(marker.value) || !carrier_shader(marker.value)) return reject();
    }
    if (session.status == Status::absent || session.status == Status::rejected) return session.status;
    double time = now();
    if (!force && time < session.refresh_after) return session.status;
    session.refresh_after = time + .5;
    void *models[max_members]{};
    if (!models_for(live, models)) return Status::pending;
    bool current = session.status == Status::ready;
    for (size_t i = 0; current && i < max_members; ++i) current = models[i] == session.models[i].get();
    if (current && !force) {
        // A skipped member's material whose game shader could not be put
        // back is tried again, so that member does not stay half-lit.
        for (size_t i = 0; i < session.count; ++i)
            if (session.slots[i].changed && (session.slots[i].members & session.skipped)) restore(session.slots[i]);
        return Status::ready;
    }
    // A costume prefab can be replaced under the same live director. Only
    // re-scan renderer materials when the actual model identities change.
    clear_slots();
    for (size_t i = 0; i < max_members; ++i)
        if (models[i] && !session.models[i].retain(models[i])) {
            // Without the identities the cast cannot be compared; nothing is
            // changed yet. Try again at the next refresh instead of latching.
            clear_slots();
            __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original MV stage performer lighting could not retain the cast");
            return session.status = Status::pending;
        }
    collect(models);
    for (size_t i = 0; i < session.count; ++i) {
        Slot &slot = session.slots[i];
        if (!(slot.members & session.skipped) && !apply(slot))
            skip(slot.members, "the stage shader could not be applied to one of its materials");
    }
    // Counts the materials that carry the stage shader now, including one a
    // skipped member could not get back yet.
    size_t lit = 0;
    for (size_t i = 0; i < session.count; ++i) lit += session.slots[i].changed;
    session.status = Status::ready;
    __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original MV stage performer lighting bound to %zu materials",
                        lit);
    return session.status;
}

void sweep() {
    if (session.owner.handle && (!alive(session.owner.get()) || !alive(session.stage.get()))) clear();
}

} // namespace member_lighting
#endif
