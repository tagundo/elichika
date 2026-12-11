#ifndef ANDROID_MV_SOURCE_DIFFUSION_H
#define ANDROID_MV_SOURCE_DIFFUSION_H

// Included by android_mv_game_bindings.cpp. Work here is confined to the
// Unity thread and to a drawless carrier in the live main stage's own rig.
namespace diffusion {

constexpr char carrier_path[] = "ElichikaStageRig/ElichikaSifacDiffusion";
constexpr const char *pass_names[] = {"Downsample", "FilterX", "FilterY", "Composite"};
constexpr char material_prefix[] = "ElichikaSifacDiffusion_";
constexpr char shader_prefix[] = "Hidden/Elichika/SifacDiffusion/";
constexpr char command_name[] = "Elichika SIFAC diffusion";
constexpr char export_command_name[] = "Elichika SIFAC diffusion (MP4)";
constexpr char main_texture[] = "_MainTex";
constexpr char downsample_step[] = "_SifacDownsampleStep";
constexpr char filter_step[] = "_SifacDiffusionStep";
constexpr char source_step[] = "_SifacDiffusionStepScale";
constexpr char blur_texture[] = "_SifacBlurred";
constexpr char source_tone[] = "_SifacDiffusionTone";
constexpr char source_exponent[] = "_SifacDiffusionExponent";
constexpr char dof_path[] = "ElichikaStageRig/ElichikaSifacDepthOfField";
constexpr char dof_material_prefix[] = "ElichikaSifacDepthOfField_";
constexpr char dof_shader_prefix[] = "Hidden/Elichika/SifacDepthOfField/";
constexpr char dof_step[] = "_SifacDofStep";
constexpr char dof_blur[] = "_SifacDofBlurred";
constexpr char dof_depth[] = "_SifacDofDepth";
constexpr char dof_camera_params[] = "_SifacDofCamera";
constexpr char dof_near[] = "_SifacDofNear";
constexpr char dof_far[] = "_SifacDofFar";
// Optional per-frame SIFAC DoF: direct children of the DoF marker that the
// stage Timeline animates. Near/Far localPosition = (start, end, rate); Blur
// localPosition = (op112 value, op135/136 flag, 0), forwarded only when the
// authored composite declares dof_blur_control.
constexpr const char *dof_children[] = {"Near", "Far", "Blur"};
constexpr char dof_blur_control[] = "_SifacDofBlur";
constexpr int32_t after_everything = 20;
constexpr int32_t camera_target = -1;
constexpr int32_t current_active = 1;

struct Vector {
    float x, y, z, w;
};
struct Position {
    float x, y, z;
};
struct Retained {
    uint32_t handle = 0;
    void *get() const { return handle ? e.gchandle_get_target(handle) : nullptr; }
    bool retain(void *object) { release(&handle); handle = root(object); return handle != 0; }
    void reset() { release(&handle); }
};
struct DepthPasses {
    Retained material[4], target[3], output;
    Vector projection{};
    Vector range[3]{}; // Near, Far and Blur currently held by material[3]
};
struct Bindings {
    Method main_stage, stage_model, transform, transform_find;
    Method get_component, active_object, renderer_enabled, shared_materials, object_name;
    Method material_copy, material_shader, shader_supported, material_pass_count;
    Method has_property, get_vector, get_float, set_vector, set_texture;
    Method main_camera, split_screen, command_create, command_dispose, command_set_name;
    Method command_effect, add_commands, remove_commands, texture_filter, texture_wrap;
    Field list_items, list_size, command_pointer, director_ready;
    void *renderer_type = nullptr, *mesh_filter_type = nullptr;
    bool discovery_attempted = false, discovery_supported = false;
    bool renderer_attempted = false, renderer_supported = false;
    Method material_hide_flags, execute_commands;
    Method depth_mode, orthographic, near_clip, far_clip, reversed_depth, graphics_device_type;
    Method depth_property_id, global_depth, rt_format;
    int32_t depth_property = 0;
    bool depth_attempted = false, depth_supported = false;
    Method local_position;
    bool position_attempted = false, position_supported = false;
} api;
enum class CarrierStatus { waiting, absent, rejected, ready };
struct Session {
    Retained owner, stage, model, carrier, camera, source, stock_commands, commands;
    Retained material[4], target[3];
    float step_scale = 0;
    int32_t width = 0, height = 0;
    uint64_t surface = 0;
    double retry_after = 0;
    CarrierStatus carrier_status = CarrierStatus::waiting;
    bool attached = false;
    Retained authored[4], dof_carrier, authored_dof[4];
    DepthPasses dof;
    double depth_retry_after = 0;
    Retained dof_child[3];     // animated Near, Far and Blur; empty when absent
    Vector dof_authored[3]{};  // the authored composite's own values
    bool dof_rejection_logged = false;
} session;
struct ExportPasses {
    Retained commands, material[4], target[3], output;
    uint64_t frames = 0, depth_frames = 0;
    DepthPasses dof;
    Retained depth_snapshot, depth_copy, depth_commands;
    int32_t width = 0, height = 0;
} export_passes;

// Original editor binds only this Unity camera subset. Standalone already
// resolves the same members through its export runtime bootstrap.
bool editor_camera_api() {
    void *ld = klass("LLAS.Scene.Live", "LiveDirectorBase");
    void *cm = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
    void *core = klass("LLAS.Scene.Live.Components", "LiveCoreCamera");
    void *music = klass("LLAS.Scene.Live.Components", "LiveMusicMachine");
    void *quality = klass("LLAS.DM.ValueObject", "LiveQualitySettingVO");
    void *object = klass("UnityEngine", "Object"), *camera = klass("UnityEngine", "Camera");
    void *texture = klass("UnityEngine", "Texture"), *render = klass("UnityEngine", "RenderTexture");
    void *component = klass("UnityEngine", "Component");
    void *commands = klass("UnityEngine.Rendering", "CommandBuffer");
    void *identifier = klass("UnityEngine.Rendering", "RenderTargetIdentifier");
    if (!e.string_new || !identifier) return false;
    uint32_t alignment = 0;
    if (e.class_value_size(identifier, &alignment) != sizeof(RenderTargetIdentifier)) return false;
    const char *uobj[] = {"UnityEngine.Object"}, *tex[] = {"UnityEngine.Texture"};
    const char *target[] = {"UnityEngine.Rendering.RenderTargetIdentifier"};
    const char *builtin[] = {"UnityEngine.Rendering.BuiltinRenderTextureType"};
    const char *event[] = {"UnityEngine.Rendering.CameraEvent"};
    const char *ctor[] = {"System.Int32", "System.Int32", "System.Int32", "UnityEngine.RenderTextureFormat",
                          "UnityEngine.RenderTextureReadWrite"};
    return method(&m.alive, object, "op_Implicit", true, "System.Boolean", 1, uobj) &&
        method(&m.destroy, object, "Destroy", true, "System.Void", 1, uobj) &&
        method(&m.camera_manager, ld, "get_CameraManager", false, "LLAS.Scene.Live.Components.LiveCoreCameraManager", 0) &&
        method(&m.stage_manager, ld, "get_StageManager", false, "LLAS.Scene.Live.Components.LiveCoreStageManager", 0) &&
        method(&m.music_machine, ld, "get_MusicMachine", false, "LLAS.Scene.Live.Components.LiveMusicMachine", 0) &&
        method(&m.core_camera, core, "get_Camera", false, "UnityEngine.Camera", 0) &&
        method(&m.quality_post_effect, quality, "get_PostEffect", false, "System.Boolean", 0) &&
        method(&m.component_gameobject, component, "get_gameObject", false, "UnityEngine.GameObject", 0) &&
        method(&m.camera_target, camera, "get_targetTexture", false, "UnityEngine.RenderTexture", 0) &&
        method(&m.camera_commands, camera, "GetCommandBuffers", false, "UnityEngine.Rendering.CommandBuffer[]", 1, event) &&
        method(&m.command_clear, commands, "Clear", false, "System.Void", 0) &&
        method(&m.command_target, commands, "SetRenderTarget", false, "System.Void", 1, target) &&
        method(&m.target_identifier, identifier, "op_Implicit", true, "UnityEngine.Rendering.RenderTargetIdentifier", 1, tex) &&
        method(&m.builtin_identifier, identifier, "op_Implicit", true, "UnityEngine.Rendering.RenderTargetIdentifier", 1, builtin) &&
        method(&m.texture_width, texture, "get_width", false, "System.Int32", 0) &&
        method(&m.texture_height, texture, "get_height", false, "System.Int32", 0) &&
        method(&m.rt_constructor, render, ".ctor", false, "System.Void", 5, ctor) &&
        method(&m.rt_create, render, "Create", false, "System.Boolean", 0) &&
        method(&m.rt_created, render, "IsCreated", false, "System.Boolean", 0) &&
        field(&f.loading, music, "isLoading", "System.Boolean", 1) &&
        field(&f.length, music, "<MusicLength>k__BackingField", "System.Int32", 4) &&
        field(&f.camera_buffers[0], cm, "beforePostprocessingBuffer", "UnityEngine.RenderTexture", 8) &&
        field(&f.camera_buffers[1], cm, "afterPostprocessingBuffer", "UnityEngine.RenderTexture", 8) &&
        field(&f.camera_live_blur, cm, "isLiveEndBlur", "System.Boolean", 1) &&
        field(&f.camera_skill_pause, cm, "isSkillCutinPause", "System.Boolean", 1) &&
        field(&f.core_command_buffers, core, "commandBuffers", nullptr, 8) &&
        field(&f.core_quality, core, "liveQualitySetting", "LLAS.DM.ValueObject.LiveQualitySettingVO", 8);
}

bool discovery_api() {
    if (api.discovery_attempted) return api.discovery_supported;
    api.discovery_attempted = true;
    if (!e.string_new) return false;
    void *director_class = klass("LLAS.Scene.Live", "LiveDirectorBase");
    void *manager = klass("LLAS.Scene.Live.Components", "LiveCoreStageManager");
    void *stage = klass("LLAS.Scene.Live.Components", "LiveCoreStage");
    void *component = klass("UnityEngine", "Component");
    void *transform = klass("UnityEngine", "Transform");
    const char *string[] = {"System.String"};
    api.discovery_supported =
        field(&api.director_ready, director_class, "isInitialized", "System.Boolean", 1) &&
        method(&api.main_stage, manager, "get_MainStage", false, "LLAS.Scene.Live.Components.LiveCoreStage", 0) &&
        method(&api.stage_model, stage, "get_StageModel", false, "LLAS.Scene.Live.Components.LiveCoreStageModel", 0) &&
        method(&api.transform, component, "get_transform", false, "UnityEngine.Transform", 0) &&
        method(&api.transform_find, transform, "Find", false, "UnityEngine.Transform", 1, string);
    return api.discovery_supported;
}

bool renderer_api() {
    if (api.renderer_attempted) return api.renderer_supported;
    api.renderer_attempted = true;
    void *go = klass("UnityEngine", "GameObject"), *obj = klass("UnityEngine", "Object");
    void *renderer = klass("UnityEngine", "Renderer"), *texture = klass("UnityEngine", "Texture");
    void *mat = klass("UnityEngine", "Material"), *shader = klass("UnityEngine", "Shader");
    void *manager = klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
    void *camera = klass("UnityEngine", "Camera"), *command = klass("UnityEngine.Rendering", "CommandBuffer");
    void *mesh_renderer = klass("UnityEngine", "MeshRenderer"), *mesh_filter = klass("UnityEngine", "MeshFilter");
    if (!mesh_renderer || !mesh_filter) return false;
    api.renderer_type = e.type_get_object(e.class_get_type(mesh_renderer));
    api.mesh_filter_type = e.type_get_object(e.class_get_type(mesh_filter));
    if (!api.renderer_type || !api.mesh_filter_type) return false;
    const char *type[] = {"System.Type"}, *str[] = {"System.String"}, *matarg[] = {"UnityEngine.Material"};
    const char *vector[] = {"System.String", "UnityEngine.Vector4"};
    const char *tex[] = {"System.String", "UnityEngine.Texture"};
    const char *which[] = {"UnityEngine.Rendering.CameraEvent", "UnityEngine.Rendering.CommandBuffer"};
    const char *blit[] = {"UnityEngine.Texture", "UnityEngine.Rendering.RenderTargetIdentifier",
                          "UnityEngine.Material", "System.Int32"};
    const char *filter[] = {"UnityEngine.FilterMode"}, *wrap[] = {"UnityEngine.TextureWrapMode"};
    const char *hide_flags[] = {"UnityEngine.HideFlags"};
    method(&api.material_hide_flags, obj, "set_hideFlags", false, "System.Void", 1, hide_flags);
    api.renderer_supported =
        field(&api.command_pointer, command, "m_Ptr", "System.IntPtr", sizeof(uintptr_t)) &&
        method(&api.get_component, go, "GetComponent", false, "UnityEngine.Component", 1, type) &&
        method(&api.active_object, go, "get_activeInHierarchy", false, "System.Boolean", 0) &&
        method(&api.renderer_enabled, renderer, "get_enabled", false, "System.Boolean", 0) &&
        method(&api.shared_materials, renderer, "get_sharedMaterials", false, "UnityEngine.Material[]", 0) &&
        method(&api.object_name, obj, "get_name", false, "System.String", 0) &&
        method(&api.material_copy, mat, ".ctor", false, "System.Void", 1, matarg) &&
        method(&api.material_shader, mat, "get_shader", false, "UnityEngine.Shader", 0) &&
        method(&api.shader_supported, shader, "get_isSupported", false, "System.Boolean", 0) &&
        method(&api.material_pass_count, mat, "get_passCount", false, "System.Int32", 0) &&
        method(&api.has_property, mat, "HasProperty", false, "System.Boolean", 1, str) &&
        method(&api.get_vector, mat, "GetVector", false, "UnityEngine.Vector4", 1, str) &&
        method(&api.get_float, mat, "GetFloat", false, "System.Single", 1, str) &&
        method(&api.set_vector, mat, "SetVector", false, "System.Void", 2, vector) &&
        method(&api.set_texture, mat, "SetTexture", false, "System.Void", 2, tex) &&
        method(&api.main_camera, manager, "get_MainCamera", false, "LLAS.Scene.Live.Components.LiveCoreCamera", 0) &&
        method(&api.split_screen, manager, "get_IsSplitScreenEnabled", false, "System.Boolean", 0) &&
        method(&api.command_create, command, ".ctor", false, "System.Void", 0) &&
        method(&api.command_dispose, command, "Dispose", false, "System.Void", 0) &&
        method(&api.command_set_name, command, "set_name", false, "System.Void", 1, str) &&
        method(&api.command_effect, command, "Blit", false, "System.Void", 4, blit) &&
        method(&api.add_commands, camera, "AddCommandBuffer", false, "System.Void", 2, which) &&
        method(&api.remove_commands, camera, "RemoveCommandBuffer", false, "System.Void", 2, which) &&
        method(&api.texture_filter, texture, "set_filterMode", false, "System.Void", 1, filter) &&
        method(&api.texture_wrap, texture, "set_wrapMode", false, "System.Void", 1, wrap);
    return api.renderer_supported;
}

void destroy(Retained &object) {
    if (alive(object.get())) {
        void *args[] = {object.get()};
        // Unity's deferred Destroy keeps queued draws valid through the current frame.
        invoke_void(m.destroy, nullptr, args);
    }
    object.reset();
}

void release_depth(DepthPasses &passes) {
    for (auto &texture : passes.target) destroy(texture);
    for (auto &material : passes.material) destroy(material);
    destroy(passes.output);
    passes.projection = {};
    for (auto &range : passes.range) range = {};
}

bool stop_rendering() {
    void *buffer = session.commands.get(), *camera = session.camera.get();
    if (session.attached && alive(camera)) {
        int32_t event = after_everything;
        void *args[] = {&event, buffer};
        if (!invoke_void(api.remove_commands, camera, args)) {
            // Silence only our own buffer if removal fails. Retain its resources
            // and try detaching again before reconfiguration or offline export.
            invoke_void(m.command_clear, buffer);
            session.width = session.height = 0;
            return false;
        }
    }
    session.attached = false;
    if (buffer) invoke_void(api.command_dispose, buffer);
    session.commands.reset();
    session.stock_commands.reset();
    session.source.reset();
    session.camera.reset();
    for (auto &texture : session.target) destroy(texture);
    for (auto &material : session.material) destroy(material);
    release_depth(session.dof);
    session.width = session.height = 0;
    return true;
}

bool clear_stage() {
    if (!stop_rendering()) return false;
    for (auto &material : session.authored) material.reset();
    for (auto &material : session.authored_dof) material.reset();
    for (auto &child : session.dof_child) child.reset();
    for (auto &range : session.dof_authored) range = {};
    session.dof_rejection_logged = false;
    session.dof_carrier.reset();
    session.depth_retry_after = 0;
    session.carrier.reset();
    session.model.reset();
    session.stage.reset();
    session.owner.reset();
    session.step_scale = 0;
    session.retry_after = 0;
    session.carrier_status = CarrierStatus::waiting;
    return true;
}

bool named(void *object, const char *prefix, const char *suffix) {
    char actual[128], expected[128];
    if (!managed_string(reference(api.object_name, object), actual, sizeof(actual))) return false;
    snprintf(expected, sizeof(expected), "%s%s", prefix, suffix);
    return !strcmp(actual, expected);
}

bool property(void *material, const char *name) {
    uint8_t has = 0;
    void *args[] = {e.string_new(name)};
    return args[0] && value(api.has_property, material, &has, args) && has;
}

bool validated_material(void *material, size_t pass, bool depth) {
    if (!alive(material) || !named(material, depth ? dof_material_prefix : material_prefix, pass_names[pass])) return false;
    void *shader = reference(api.material_shader, material);
    uint8_t supported = 0;
    int32_t pass_count = 0;
    if (!alive(shader) || !named(shader, depth ? dof_shader_prefix : shader_prefix, pass_names[pass]) ||
            !value(api.shader_supported, shader, &supported) || !supported ||
            !value(api.material_pass_count, material, &pass_count) || pass_count != 1 ||
            !property(material, main_texture)) return false;
    if (depth) {
        if (pass < 3) return property(material, dof_step);
        return property(material, dof_blur) && property(material, dof_depth) &&
            property(material, dof_camera_params) && property(material, dof_near) && property(material, dof_far);
    }
    if (pass == 0) return property(material, downsample_step);
    if (pass < 3) return property(material, filter_step) && property(material, source_step);
    return property(material, blur_texture) && property(material, source_tone) && property(material, source_exponent);
}

bool within(float number, float lower, float upper) {
    return isfinite(number) && number >= lower && number <= upper;
}

bool read_controls(void *filter_x, void *filter_y, void *composite, bool *enabled) {
    void *step[] = {e.string_new(source_step)}, *tone[] = {e.string_new(source_tone)};
    void *exponent[] = {e.string_new(source_exponent)};
    float x = 0, y = 0, power = 0;
    Vector color{};
    if (!step[0] || !tone[0] || !exponent[0] || !value(api.get_float, filter_x, &x, step) ||
        !value(api.get_float, filter_y, &y, step) || !value(api.get_vector, composite, &color, tone) ||
        !value(api.get_float, composite, &power, exponent) || !within(x, 0, 64) || x != y ||
        !within(power, 0.0001f, 64) || !within(color.x, 0, 1) || !within(color.y, 0, 1) ||
        !within(color.z, 0, 1) || !within(color.w, 0, 1)) return false;
    *enabled = color.w > 0;
    session.step_scale = x;
    return true;
}

bool range_valid(const Vector &range) {
    return within(range.x, 0, 100000) && within(range.y, range.x, 100000) && within(range.z, 0, 1) &&
        range.w == 0 && (range.z == 0 || range.y - range.x >= 0.0001f);
}

bool ranges_ordered(const Vector &near, const Vector &far) {
    return near.z == 0 || far.z == 0 || near.y <= far.x;
}

bool position_api() {
    if (api.position_attempted) return api.position_supported;
    api.position_attempted = true;
    api.position_supported = method(&api.local_position, klass("UnityEngine", "Transform"), "get_localPosition",
                                    false, "UnityEngine.Vector3", 0);
    return api.position_supported;
}

void depth_children(void *marker, void *composite) {
    // Cache the optional animated children once per stage. Without them the
    // authored material ranges stay in force for the whole song.
    int found[3] = {};
    for (auto &child : session.dof_child) child.reset();
    for (size_t index = 0; index < 3; ++index) {
        void *args[] = {e.string_new(dof_children[index])};
        Result child = args[0] ? invoke(api.transform_find, marker, args) : Result{};
        if (!child.ok || !alive(child.value)) continue;
        if (index == 2) {
            // The current composite has no Blur input. Forward Blur only to a
            // composite that declares a control for it.
            void *blur[] = {e.string_new(dof_blur_control)};
            if (!blur[0] || !property(composite, dof_blur_control) ||
                    !value(api.get_vector, composite, &session.dof_authored[2], blur)) continue;
        }
        if (!position_api()) {
            __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original SIFAC depth-of-field children cannot be read");
            return;
        }
        found[index] = session.dof_child[index].retain(child.value);
    }
    if (found[0] || found[1] || found[2])
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC depth of field follows animated near %d far %d blur %d",
                            found[0], found[1], found[2]);
}

bool depth_controls(void *composite) {
    Vector near{}, far{};
    void *near_args[] = {e.string_new(dof_near)}, *far_args[] = {e.string_new(dof_far)};
    if (!near_args[0] || !far_args[0] || !value(api.get_vector, composite, &near, near_args) ||
        !value(api.get_vector, composite, &far, far_args) || !range_valid(near) || !range_valid(far)) return false;
    session.dof_authored[0] = near;
    session.dof_authored[1] = far;
    // An animated Near or Far child may open a focus ramp later in the song,
    // so its authored first state may have both rates at zero.
    const bool animated = session.dof_child[0].handle || session.dof_child[1].handle;
    return (animated || near.z > 0 || far.z > 0) && ranges_ordered(near, far);
}

bool load_carrier(void *transform, bool *enabled, bool depth = false) {
    if (!renderer_api()) return false;
    void *carrier = reference(m.component_gameobject, transform);
    uint8_t active_object = 0, drawing = 1;
    if (!alive(carrier) || !value(api.active_object, carrier, &active_object) || !active_object) return false;
    void *renderer_args[] = {api.renderer_type}, *filter_args[] = {api.mesh_filter_type};
    auto filter = invoke(api.get_component, carrier, filter_args);
    void *renderer = reference(api.get_component, carrier, renderer_args);
    if (!filter.ok || filter.value || !alive(renderer) || !value(api.renderer_enabled, renderer, &drawing) || drawing) return false;
    Retained material_array;
    void *array = reference(api.shared_materials, renderer);
    if (length(array, 4) != 4 || !material_array.retain(array)) return false;
    bool valid = true;
    for (size_t pass = 0; valid && pass < 4; ++pass) valid = validated_material(element(array, pass), pass, depth);
    if (valid && depth) {
        depth_children(transform, element(array, 3));
        valid = depth_controls(element(array, 3));
        *enabled = valid;
    } else if (valid) {
        valid = read_controls(element(array, 1), element(array, 2), element(array, 3), enabled);
    }
    if (valid && !*enabled) { material_array.reset(); return true; }
    auto &materials = depth ? session.authored_dof : session.authored;
    auto &root = depth ? session.dof_carrier : session.carrier;
    for (size_t pass = 0; valid && pass < 4; ++pass) valid = materials[pass].retain(element(array, pass));
    material_array.reset();
    valid = valid && root.retain(carrier);
    if (!valid) for (auto &material : materials) material.reset();
    if (!valid && depth) for (auto &child : session.dof_child) child.reset();
    return valid;
}

bool clone_materials(Retained (&material)[4], Retained (&authored)[4] = session.authored) {
    // Unity can unload native Material objects across a viewport rebind. The
    // stage owns the originals. Each render attachment owns its private copies.
    for (size_t pass = 0; pass < 4; ++pass) {
        void *source = authored[pass].get();
        if (!alive(source)) return false;
        void *copy = e.object_new(api.material_copy.owner), *args[] = {source};
        if (!material[pass].retain(copy) || !invoke_void(api.material_copy, copy, args) || !alive(copy)) return false;
        int32_t keep = 32; // UnityEngine.HideFlags.DontUnloadUnusedAsset
        void *flags[] = {&keep};
        if (api.material_hide_flags.info) invoke_void(api.material_hide_flags, copy, flags);
    }
    return true;
}

void *stock_buffer(void *core) {
    if (!field_object(core, f.core_command_buffers)) return nullptr;
    void *list = load<void *>(core, f.core_command_buffers.offset);
    if (!list) return nullptr;
    if (!api.list_items.owner || !field_object(list, api.list_items)) {
        void *type = e.object_get_class(list);
        if (!field(&api.list_items, type, "_items", nullptr, 8) ||
            !field(&api.list_size, type, "_size", "System.Int32", 4)) return nullptr;
    }
    if (load<int32_t>(list, api.list_size.offset) != 1) return nullptr;
    void *items = load<void *>(list, api.list_items.offset);
    uint32_t count = length(items, UINT32_MAX - 1);
    return count != UINT32_MAX && count ? element(items, 0) : nullptr;
}

uintptr_t command_handle(void *buffer) {
    if (!buffer || !field_object(buffer, api.command_pointer)) return 0;
    return load<uintptr_t>(buffer, api.command_pointer.offset);
}

bool expected_order(void *camera, void *original, void *appended = nullptr) {
    int32_t event = after_everything;
    void *args[] = {&event};
    void *list = reference(m.camera_commands, camera, args);
    if (length(list, 2) != (appended ? 2u : 1u)) return false;
    const uintptr_t stock_handle = command_handle(original);
    if (!stock_handle || command_handle(element(list, 0)) != stock_handle) return false;
    if (!appended) return true;
    const uintptr_t effect_handle = command_handle(appended);
    return effect_handle && stock_handle != effect_handle && command_handle(element(list, 1)) == effect_handle;
}

bool set_vector(void *material, const char *name, Vector vector) {
    void *args[] = {e.string_new(name), &vector};
    return args[0] && invoke_void(api.set_vector, material, args);
}

bool create_target(Retained &retained, int32_t width, int32_t height, int32_t format, int32_t read_write,
                   int32_t filter_mode = 1) {
    int32_t depth = 0, clamp = 1;
    void *ctor[] = {&width, &height, &depth, &format, &read_write};
    void *filter[] = {&filter_mode}, *wrap[] = {&clamp};
    void *texture = e.object_new(m.rt_constructor.owner);
    uint8_t created = 0;
    return retained.retain(texture) && invoke_void(m.rt_constructor, texture, ctor) &&
        invoke_void(api.texture_filter, texture, filter) && invoke_void(api.texture_wrap, texture, wrap) &&
        value(m.rt_create, texture, &created) && created;
}

bool blit(void *buffer, void *texture, RenderTargetIdentifier &destination, void *material) {
    int32_t pass = 0;
    void *args[] = {texture, &destination, material, &pass};
    return invoke_void(api.command_effect, buffer, args);
}

#include "android_mv_source_dof.h"

bool record_passes(Retained &commands, Retained (&material)[4], Retained (&target)[3],
                   void *source, int32_t width, int32_t height, RenderTargetIdentifier &output,
                   RenderTargetIdentifier *screen, const char *label, DepthPasses *depth = nullptr) {
    if (width < 2 || height < 2 || !clone_materials(material)) return false;
    int32_t half_width = width / 2, half_height = height / 2;
    RenderTargetIdentifier destinations[3]{};
    for (size_t index = 0; index < 3; ++index) {
        // Linear RGBA half-float keeps highlights and alpha through the filters.
        if (!create_target(target[index], half_width, half_height, 2, 1)) return false;
        void *args[] = {target[index].get()};
        if (!value(m.target_identifier, nullptr, &destinations[index], args)) return false;
    }
    Vector gaussian{session.step_scale / width, session.step_scale / height, 0, 0};
    if (!set_vector(material[0].get(), downsample_step, {1.f / half_width, 1.f / half_height, 0, 0}) ||
        !set_vector(material[1].get(), filter_step, gaussian) ||
        !set_vector(material[2].get(), filter_step, gaussian)) return false;
    void *blur_args[] = {e.string_new(blur_texture), target[2].get()};
    if (!blur_args[0] || !invoke_void(api.set_texture, material[3].get(), blur_args)) return false;
    void *buffer = e.object_new(api.command_create.owner);
    if (!commands.retain(buffer) || !invoke_void(api.command_create, buffer)) return false;
    void *name[] = {e.string_new(label)}, *select[] = {screen};
    if (!name[0] || !invoke_void(api.command_set_name, buffer, name)) return false;
    if (depth) {
        if (!dof::record(buffer, source, width, height, *depth)) return false;
        source = depth->output.get();
    }
    return blit(buffer, source, destinations[0], material[0].get()) &&
        blit(buffer, target[0].get(), destinations[1], material[1].get()) &&
        blit(buffer, target[1].get(), destinations[2], material[2].get()) &&
        (!screen || invoke_void(m.command_target, buffer, select)) &&
        blit(buffer, source, output, material[3].get());
}

bool attach(void *camera, void *source, void *original, int32_t width, int32_t height, uint64_t current_surface,
            const Vector *projection) {
    RenderTargetIdentifier screen{}, current{};
    int32_t screen_target = camera_target, active_target = current_active;
    void *for_screen[] = {&screen_target}, *for_current[] = {&active_target};
    if (!expected_order(camera, original) ||
        !value(m.builtin_identifier, nullptr, &screen, for_screen) || !value(m.builtin_identifier, nullptr, &current, for_current) ||
        !record_passes(session.commands, session.material, session.target, source, width, height, current, &screen,
                       command_name, projection ? &session.dof : nullptr) ||
        !session.camera.retain(camera) || !session.source.retain(source) || !session.stock_commands.retain(original) ||
        (projection && (!dof::update_projection(session.dof, *projection) || !dof::update_ranges(session.dof))))
        return false;
    int32_t event = after_everything;
    void *buffer = session.commands.get();
    void *args[] = {&event, buffer};
    // Keep the stock camera's own commands and pause overlay untouched. Check
    // the actual order after adding our independent AfterEverything buffer.
    session.attached = true;
    if (!invoke_void(api.add_commands, camera, args) || !expected_order(camera, original, buffer)) return false;
    session.width = width;
    session.height = height;
    session.surface = current_surface;
    if (projection)
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC depth of field attached %dx%d -> %dx%d",
                            width, height, width / 4, height / 4);
    __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC diffusion attached %dx%d -> %dx%d",
                        width, height, width / 2, height / 2);
    return true;
}

CarrierStatus prepare_stage(void *live) {
    if (region != 1 && region != 2) return CarrierStatus::absent;
    if (!discovery_api()) return CarrierStatus::rejected;
    if (!alive(live) || !field_object(live, api.director_ready)) return CarrierStatus::waiting;
    if (!load<uint8_t>(live, api.director_ready.offset)) {
        if (session.owner.get() == live) clear_stage();
        return CarrierStatus::waiting;
    }
    void *manager = reference(m.stage_manager, live);
    void *stage = reference(api.main_stage, manager);
    void *model = reference(api.stage_model, stage);
    if (!alive(stage) || !alive(model)) { clear_stage(); return CarrierStatus::waiting; }
    if (session.owner.get() != live || session.stage.get() != stage || session.model.get() != model) {
        if (!clear_stage() || !session.owner.retain(live) || !session.stage.retain(stage) || !session.model.retain(model))
            return CarrierStatus::rejected;
    }
    if (session.carrier_status != CarrierStatus::waiting) return session.carrier_status;
    void *machine = reference(m.music_machine, live);
    if (!alive(machine) || load<uint8_t>(machine, f.loading.offset) || load<int32_t>(machine, f.length.offset) <= 0)
        return CarrierStatus::waiting;
    void *root_transform = reference(api.transform, model), *args[] = {e.string_new(carrier_path)};
    Result marker = alive(root_transform) && args[0] ? invoke(api.transform_find, root_transform, args) : Result{};
    bool enabled = false;
    if (!marker.ok || (marker.value && (!alive(marker.value) || !load_carrier(marker.value, &enabled)))) {
        session.carrier_status = CarrierStatus::rejected;
        __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original SIFAC diffusion carrier rejected");
    } else {
        session.carrier_status = enabled ? CarrierStatus::ready : CarrierStatus::absent;
        if (enabled) {
            void *depth_args[] = {e.string_new(dof_path)};
            Result depth = depth_args[0] ? invoke(api.transform_find, root_transform, depth_args) : Result{};
            bool has_depth = false;
            if (depth.ok && depth.value && (!alive(depth.value) || !load_carrier(depth.value, &has_depth, true)))
                __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original SIFAC depth-of-field carrier rejected");
        }
    }
    return session.carrier_status;
}

void *prepared_model(void *live) {
    return session.owner.get() == live && session.carrier_status != CarrierStatus::waiting ? session.model.get() : nullptr;
}

bool prepare_export(void *live, void *source, int32_t width, int32_t height) {
    CarrierStatus status = prepare_stage(live);
    if (status == CarrierStatus::absent) return true;
    if (status != CarrierStatus::ready) return false;
    const char *buffer[] = {"UnityEngine.Rendering.CommandBuffer"};
    if (!api.execute_commands.info &&
        !method(&api.execute_commands, klass("UnityEngine", "Graphics"), "ExecuteCommandBuffer", true, "System.Void", 1, buffer)) return false;
    // Match the final stock compositor's color space. The composite samples
    // that texture and writes a separate full-size, depthless target.
    if (!create_target(export_passes.output, width, height, 0, 0)) return false;
    RenderTargetIdentifier destination{};
    void *output[] = {export_passes.output.get()};
    if (!value(m.target_identifier, nullptr, &destination, output) ||
        !record_passes(export_passes.commands, export_passes.material, export_passes.target,
                       source, width, height, destination, nullptr, export_command_name,
                       session.dof_carrier.get() ? &export_passes.dof : nullptr)) return false;
    if (export_passes.dof.output.get()) {
        if (!dof::prepare_capture(width, height)) return false;
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC depth of field prepared for MP4 %dx%d -> %dx%d",
                            width, height, width / 4, height / 4);
    }
    __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC diffusion prepared for MP4 %dx%d -> %dx%d",
                        width, height, width / 2, height / 2);
    return true;
}

bool apply_export(void **source) {
    void *buffer = export_passes.commands.get();
    if (!buffer) return true;
    uint8_t created = 0;
    for (const auto &target : export_passes.target)
        if (!value(m.rt_created, target.get(), &created) || !created) return false;
    for (const auto &material : export_passes.material)
        if (!alive(material.get())) return false;
    void *output = export_passes.output.get(), *args[] = {buffer};
    if (!value(m.rt_created, output, &created) || !created ||
        !invoke_void(api.execute_commands, nullptr, args)) return false;
    *source = output;
    ++export_passes.frames;
    return true;
}

void release_export() {
    if (void *buffer = export_passes.commands.get()) invoke_void(api.command_dispose, buffer);
    export_passes.commands.reset();
    dof::release_capture();
    destroy(export_passes.output);
    for (auto &target : export_passes.target) destroy(target);
    for (auto &material : export_passes.material) destroy(material);
    if (export_passes.frames)
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC diffusion ran on %llu MP4 frames",
                            static_cast<unsigned long long>(export_passes.frames));
    export_passes.frames = 0;
}

void update(void *live) {
    if (prepare_stage(live) != CarrierStatus::ready) return;
    uint8_t visible = 0;
    if (!alive(session.carrier.get()) || !value(api.active_object, session.carrier.get(), &visible) || !visible) {
        stop_rendering(); return;
    }
    void *cameras = reference(m.camera_manager, live);
    uint8_t split = 1, post = 0;
    if (!alive(cameras) || !value(api.split_screen, cameras, &split) || split ||
        load<uint8_t>(cameras, f.camera_live_blur.offset) || load<uint8_t>(cameras, f.camera_skill_pause.offset)) {
        stop_rendering(); return;
    }
    void *core = reference(api.main_camera, cameras), *camera = reference(m.core_camera, core);
    if (!alive(camera) || !field_object(core, f.core_quality) ||
        !value(m.quality_post_effect, load<void *>(core, f.core_quality.offset), &post)) { stop_rendering(); return; }
    void *source = load<void *>(cameras, f.camera_buffers[post ? 1 : 0].offset), *original = stock_buffer(core);
    Result destination = invoke(m.camera_target, camera);
    uint8_t created = 0;
    int32_t width = 0, height = 0;
    if (!original || !destination.ok || destination.value || !alive(source) ||
        !value(m.rt_created, source, &created) || !created ||
        !value(m.texture_width, source, &width) || !value(m.texture_height, source, &height) ||
        width < 2 || height < 2 || width > 4096 || height > 4096) { stop_rendering(); return; }
    const bool depth_active = session.dof.output.get() != nullptr;
    const uint64_t current_surface = surface_revision.load();
    const bool same_binding = session.attached && session.surface == current_surface && session.camera.get() == camera &&
        session.source.get() == source && session.stock_commands.get() == original &&
        session.width == width && session.height == height;
    Vector projection = session.dof.projection;
    bool use_depth = depth_active;
    if (alive(session.dof_carrier.get())) {
        // Observe the existing Unity depth attachment after setup and quality
        // changes without reflecting costly depth metadata for every frame.
        const double current_time = now();
        if (!same_binding || current_time >= session.depth_retry_after) {
            use_depth = dof::projection(camera, 1.f, &projection) && dof::main_depth(width, height);
            session.depth_retry_after = current_time + (use_depth ? 0.5 : 1.);
        }
    } else {
        use_depth = false;
    }
    if (same_binding && use_depth == depth_active) {
        bool buffers_valid = true;
        for (const auto &target : session.target)
            buffers_valid = buffers_valid && value(m.rt_created, target.get(), &created) && created;
        for (const auto &material : session.material) buffers_valid = buffers_valid && alive(material.get());
        if (use_depth) buffers_valid = buffers_valid && dof::valid(session.dof) &&
            dof::update_projection(session.dof, projection) && dof::update_ranges(session.dof);
        if (buffers_valid) return;
    }
    if (!stop_rendering() || now() < session.retry_after) return;
    if (attach(camera, source, original, width, height, current_surface, use_depth ? &projection : nullptr)) return;
    if (use_depth && stop_rendering()) {
        __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original SIFAC depth of field could not attach to the main camera");
        session.depth_retry_after = now() + 2.;
        if (attach(camera, source, original, width, height, current_surface, nullptr)) return;
    }
    stop_rendering();
    session.retry_after = now() + 1;
}

void late_update() {
    // Unity writes Timeline-animated transforms after every Update callback.
    // Read them again here so this frame's camera pass uses this frame's ranges.
    if (!dof::animated() || !session.attached || !session.dof.output.get()) return;
    if (alive(session.dof.material[3].get())) dof::update_ranges(session.dof);
}

void sweep() {
    // Destroyed Unity objects can leave their managed references alive until
    // the next player loop. Retire our resources before a later scene plays.
    if (session.owner.handle && (!alive(session.owner.get()) || !alive(session.stage.get()) ||
        (session.carrier_status == CarrierStatus::ready && !alive(session.carrier.get())))) clear_stage();
}

} // namespace diffusion
#endif
