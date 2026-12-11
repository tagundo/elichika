#ifndef ANDROID_MV_SOURCE_DOF_H
#define ANDROID_MV_SOURCE_DOF_H

// Included in diffusion's Unity-thread namespace after its managed blit helpers.
namespace dof {

bool bind_depth_api() {
    if (api.depth_attempted) return api.depth_supported;
    api.depth_attempted = true;
    void *camera = klass("UnityEngine", "Camera"), *shader = klass("UnityEngine", "Shader");
    void *system = klass("UnityEngine", "SystemInfo");
    // The stock Android GL IL2CPP metadata strips usesReversedZBuffer.
    // Unity's OpenGLES3 device uses forward depth. Other APIs still need
    // the engine's explicit depth-direction property.
    if (!method(&api.reversed_depth, system, "get_usesReversedZBuffer", true, "System.Boolean", 0) &&
        !method(&api.graphics_device_type, system, "get_graphicsDeviceType", true,
                "UnityEngine.Rendering.GraphicsDeviceType", 0)) return false;
    const char *integer[] = {"System.Int32"}, *string[] = {"System.String"};
    if (!method(&api.depth_mode, camera, "get_depthTextureMode", false, "UnityEngine.DepthTextureMode", 0) ||
        !method(&api.orthographic, camera, "get_orthographic", false, "System.Boolean", 0) ||
        !method(&api.near_clip, camera, "get_nearClipPlane", false, "System.Single", 0) ||
        !method(&api.far_clip, camera, "get_farClipPlane", false, "System.Single", 0) ||
        !method(&api.depth_property_id, shader, "PropertyToID", true, "System.Int32", 1, string) ||
        !method(&api.global_depth, shader, "GetGlobalTexture", true, "UnityEngine.Texture", 1, integer) ||
        !method(&api.rt_format, klass("UnityEngine", "RenderTexture"), "get_format",
                false, "UnityEngine.RenderTextureFormat", 0)) return false;
    void *name[] = {e.string_new("_CameraDepthTexture")};
    api.depth_supported = name[0] && value(api.depth_property_id, nullptr, &api.depth_property, name);
    return api.depth_supported;
}

bool reversed_depth(uint8_t *reversed) {
    if (api.reversed_depth.info) return value(api.reversed_depth, nullptr, reversed);
    constexpr int32_t open_gles_3 = 11; // UnityEngine.Rendering.GraphicsDeviceType.OpenGLES3
    int32_t graphics_device = -1;
    if (!value(api.graphics_device_type, nullptr, &graphics_device) || graphics_device != open_gles_3) return false;
    *reversed = 0;
    return true;
}

bool projection(void *camera, float mode, Vector *values) {
    int32_t depth_mode = 0;
    uint8_t ortho = 0, reversed = 0;
    float near = 0, far = 0;
    if (!bind_depth_api() || !alive(camera) ||
        !value(api.depth_mode, camera, &depth_mode) || (depth_mode & 1) == 0 ||
        !value(api.orthographic, camera, &ortho) || ortho ||
        !value(api.near_clip, camera, &near) || !value(api.far_clip, camera, &far) ||
        !within(near, 0.00001f, 1000) || !within(far, near + 0.01f, 100000) ||
        !reversed_depth(&reversed)) return false;
    *values = {near, far, static_cast<float>(reversed), mode};
    return true;
}

void *main_depth(int32_t width, int32_t height) {
    if (!bind_depth_api()) return nullptr;
    void *args[] = {&api.depth_property};
    void *texture = reference(api.global_depth, nullptr, args);
    int32_t actual_width = 0, actual_height = 0, format = 0;
    uint8_t created = 0;
    if (!alive(texture) || !value(api.rt_format, texture, &format) || format != 1 ||
        !value(m.rt_created, texture, &created) || !created ||
        !value(m.texture_width, texture, &actual_width) || actual_width != width ||
        !value(m.texture_height, texture, &actual_height) || actual_height != height) return nullptr;
    return texture;
}

bool set_texture(void *material, const char *property, void *texture) {
    void *args[] = {e.string_new(property), texture};
    return args[0] && invoke_void(api.set_texture, material, args);
}

bool rt_id(void *texture, RenderTargetIdentifier *target) {
    void *args[] = {texture};
    return value(m.target_identifier, nullptr, target, args);
}

bool update_projection(DepthPasses &passes, const Vector &projection) {
    const Vector &current = passes.projection;
    if (current.x == projection.x && current.y == projection.y &&
        current.z == projection.z && current.w == projection.w) return true;
    if (!set_vector(passes.material[3].get(), dof_camera_params, projection)) return false;
    passes.projection = projection;
    return true;
}

bool animated() {
    return session.dof_child[0].handle || session.dof_child[1].handle || session.dof_child[2].handle;
}

bool blur_valid(const Vector &blur) {
    return within(blur.x, -100000, 100000) && (blur.y == 0 || blur.y == 1) && blur.z == 0 && blur.w == 0;
}

bool update_ranges(DepthPasses &passes) {
    // An absent child keeps the authored value. A child that cannot be read
    // or carries an unusable value keeps the value already in this copy.
    Vector next[3] = {passes.range[0], passes.range[1], passes.range[2]};
    bool rejected = false;
    for (size_t index = 0; index < 3; ++index) {
        void *child = session.dof_child[index].get();
        if (!child) continue;
        Position position{};
        if (!alive(child) || !value(api.local_position, child, &position)) { rejected = true; continue; }
        const Vector read{position.x, position.y, position.z, 0};
        if (index < 2 ? range_valid(read) : blur_valid(read)) next[index] = read;
        else rejected = true;
    }
    if (!ranges_ordered(next[0], next[1])) {
        next[0] = passes.range[0];
        next[1] = passes.range[1];
        rejected = true;
    }
    if (rejected && !session.dof_rejection_logged) {
        session.dof_rejection_logged = true;
        __android_log_print(ANDROID_LOG_WARN, "SIFAS-MV", "Original SIFAC depth-of-field frame value rejected; kept the previous one");
    }
    const char *const properties[] = {dof_near, dof_far, dof_blur_control};
    for (size_t index = 0; index < 3; ++index) {
        const Vector &current = passes.range[index], &wanted = next[index];
        if (current.x == wanted.x && current.y == wanted.y && current.z == wanted.z && current.w == wanted.w) continue;
        if (!set_vector(passes.material[3].get(), properties[index], wanted)) return false;
        passes.range[index] = wanted;
    }
    return true;
}

bool valid(const DepthPasses &passes) {
    uint8_t created = 0;
    if (!value(m.rt_created, passes.output.get(), &created) || !created) return false;
    for (const auto &target : passes.target)
        if (!value(m.rt_created, target.get(), &created) || !created) return false;
    for (const auto &material : passes.material)
        if (!alive(material.get())) return false;
    return true;
}

bool record(void *buffer, void *source, int32_t width, int32_t height, DepthPasses &passes) {
    if (width < 4 || height < 4 || !clone_materials(passes.material, session.authored_dof)) return false;
    for (size_t index = 0; index < 3; ++index) passes.range[index] = session.dof_authored[index];
    const int32_t down_width = width / 4, down_height = height / 4;
    RenderTargetIdentifier targets[3]{}, output{};
    const Vector reciprocal{1.f / down_width, 1.f / down_height, 0, 0};
    for (size_t pass = 0; pass < 3; ++pass) {
        if (!create_target(passes.target[pass], down_width, down_height, 2, 1) ||
            !rt_id(passes.target[pass].get(), &targets[pass]) ||
            !set_vector(passes.material[pass].get(), dof_step, reciprocal)) return false;
    }
    if (!create_target(passes.output, width, height, 2, 1) || !rt_id(passes.output.get(), &output) ||
        !set_texture(passes.material[3].get(), dof_blur, passes.target[2].get())) return false;

    return blit(buffer, source, targets[0], passes.material[0].get()) &&
        blit(buffer, passes.target[0].get(), targets[1], passes.material[1].get()) &&
        blit(buffer, passes.target[1].get(), targets[2], passes.material[2].get()) &&
        blit(buffer, source, output, passes.material[3].get());
}

bool prepare_capture(int32_t width, int32_t height) {
    if (!bind_depth_api()) return false;
    void *source = export_passes.dof.material[3].get(), *copy = e.object_new(api.material_copy.owner);
    void *material_args[] = {source};
    void *command = e.object_new(api.command_create.owner);
    // Raw device depth is close to one in a distant forward-Z scene. An
    // RGBAHalf copy visibly bands and shifts the original far focus ramp.
    if (!create_target(export_passes.depth_snapshot, width, height, 14, 1, 0) ||
        !export_passes.depth_copy.retain(copy) || !invoke_void(api.material_copy, copy, material_args) ||
        !alive(copy) || !set_vector(copy, dof_camera_params, {0, 0, 0, 3}) ||
        !export_passes.depth_commands.retain(command) || !invoke_void(api.command_create, command) ||
        !set_texture(source, dof_depth, export_passes.depth_snapshot.get())) return false;
    export_passes.width = width;
    export_passes.height = height;
    return true;
}

bool capture_depth(bool split) {
    if (!export_passes.dof.output.get()) return true;
    if (!valid(export_passes.dof) || !update_ranges(export_passes.dof)) return false;
    if (animated() && export_passes.frames % 60 == 0) {
        // Sparse device evidence of the animated values this MP4 frame uses.
        const Vector *range = export_passes.dof.range;
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV",
                            "Original SIFAC depth of field MP4 frame %llu near %.9g %.9g %.9g far %.9g %.9g %.9g blur %.9g %.9g",
                            static_cast<unsigned long long>(export_passes.frames), range[0].x, range[0].y, range[0].z,
                            range[1].x, range[1].y, range[1].z, range[2].x, range[2].y);
    }
    void *composite = export_passes.dof.material[3].get();
    void *snapshot = export_passes.depth_snapshot.get(), *buffer = export_passes.depth_commands.get();
    uint8_t created = 0;
    if (!value(m.rt_created, snapshot, &created) || !created) return false;
    void *manager = reference(m.camera_manager, session.owner.get());
    void *camera = reference(m.core_camera, reference(api.main_camera, manager));
    Vector projection_args{};
    if (split || !projection(camera, 2.f, &projection_args))
        return set_vector(composite, dof_camera_params, {});
    void *depth = main_depth(export_passes.width, export_passes.height);
    if (!depth) return set_vector(composite, dof_camera_params, {});

    // Run while only the regular scene cameras have rendered. The compositor
    // manually renders the final overlay camera after this call.
    RenderTargetIdentifier destination{};
    void *execute[] = {buffer};
    Result previous = invoke(m.rt_active_get, nullptr);
    if (!previous.ok) return false;
    const bool copied = rt_id(snapshot, &destination) && invoke_void(m.command_clear, buffer) &&
        blit(buffer, depth, destination, export_passes.depth_copy.get()) &&
        invoke_void(api.execute_commands, nullptr, execute);
    void *restore[] = {previous.value};
    const bool restored = invoke_void(m.rt_active_set, nullptr, restore);
    if (!copied || !restored || !set_vector(composite, dof_camera_params, projection_args)) return false;
    ++export_passes.depth_frames;
    return true;
}

void release_capture() {
    if (void *buffer = export_passes.depth_commands.get()) invoke_void(api.command_dispose, buffer);
    export_passes.depth_commands.reset();
    destroy(export_passes.depth_snapshot);
    destroy(export_passes.depth_copy);
    if (export_passes.dof.output.get()) {
        __android_log_print(ANDROID_LOG_INFO, "SIFAS-MV", "Original SIFAC depth of field ran on %llu / %llu MP4 frames",
                            static_cast<unsigned long long>(export_passes.depth_frames),
                            static_cast<unsigned long long>(export_passes.frames));
    }
    export_passes.depth_frames = 0;
    release_depth(export_passes.dof);
}

} // namespace dof
#endif
