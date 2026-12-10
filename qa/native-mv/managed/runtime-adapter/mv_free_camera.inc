        struct FreeCamera {
            using Position = std::array<float, 3>;
            using Rotation = std::array<float, 4>;

            struct AuthoredView {
                Position localPosition;
                Rotation localRotation;
                float verticalFov;
            };

            Game &game;
            Method getTransform, getPosition, getRotation, getLocalPosition, getLocalRotation;
            Method setPose, setLocalPosition, setLocalRotation, getFov, setFov;
            std::optional<AuthoredView> authored;
            std::optional<MvFreeCameraPose> requested;
            MvFreeCameraPose rendered{};
            int64_t revision = 0, renderedRevision = 0;
            unsigned framesWithoutPose = 0;
            bool wrotePose = false;
            bool failed = false;

            FreeCamera(Game &g, Ref camera, Ref work, Class cameraClass, Class workClass) : game(g) {
                const auto corrector = g.klass("LLAS.Scene.Live.Components", "CameraAspectCorrector");
                Ref aspect = nullptr, target = nullptr;
                g.api.field_get_value(work, g.field(workClass, "aspectCorrector", corrector), &aspect);
                if (aspect) g.api.field_get_value(aspect, g.field(corrector, "target", cameraClass), &target);
                if (target != camera) throw std::runtime_error("Original camera aspect correction is unavailable");
                const auto component = g.klass("UnityEngine", "Component");
                const auto transform = g.klass("UnityEngine", "Transform");
                const auto vector = g.klass("UnityEngine", "Vector3");
                const auto quaternion = g.klass("UnityEngine", "Quaternion");
                const auto single = g.klass("System", "Single");
                const auto noResult = g.klass("System", "Void");
                uint32_t alignment = 0;
                if (g.api.class_value_size(vector, &alignment) != sizeof(Position) || alignment != alignof(Position) ||
                    g.api.class_value_size(quaternion, &alignment) != sizeof(Rotation) || alignment != alignof(Rotation)) {
                    throw std::runtime_error("Original camera pose ABI differs");
                }
                getTransform = g.method(component, "get_transform", false, transform);
                getPosition = g.method(transform, "get_position", false, vector);
                getRotation = g.method(transform, "get_rotation", false, quaternion);
                getLocalPosition = g.method(transform, "get_localPosition", false, vector);
                getLocalRotation = g.method(transform, "get_localRotation", false, quaternion);
                setPose = g.method(transform, "SetPositionAndRotation", false, noResult, {vector, quaternion});
                setLocalPosition = g.method(transform, "set_localPosition", false, noResult, {vector});
                setLocalRotation = g.method(transform, "set_localRotation", false, noResult, {quaternion});
                getFov = g.method(cameraClass, "get_fieldOfView", false, single);
                setFov = g.method(cameraClass, "set_fieldOfView", false, noResult, {single});
                read(camera);
            }

            MvFreeCameraPose read(Ref camera) {
                const Ref transform = game.call(getTransform, camera);
                if (!transform) throw std::runtime_error("Original camera transform is unavailable");
                const auto position = game.value<Position>(getPosition, transform);
                const auto rotation = game.value<Rotation>(getRotation, transform);
                return {{position[0], position[1], position[2]},
                        {rotation[0], rotation[1], rotation[2], rotation[3]},
                        game.value<float>(getFov, camera)};
            }

            void apply(Ref camera, float &degrees) {
                if (!requested || failed) return;
                const Ref transform = game.call(getTransform, camera);
                if (!transform) throw std::runtime_error("Original camera transform is unavailable");
                if (!authored) {
                    authored = AuthoredView{game.value<Position>(getLocalPosition, transform),
                                            game.value<Rotation>(getLocalRotation, transform), degrees};
                }
                void *args[] = {requested->position, requested->rotation};
                game.call(setPose, transform, args);
                degrees = requested->verticalFov;
                wrotePose = true;
            }

            void finishFrame(Ref camera) {
                if (requested) {
                    if (wrotePose) framesWithoutPose = 0;
                    else if (++framesWithoutPose >= 24) failed = true;
                }
                if (!authored) return;
                void *cameraArg[] = {camera};
                if (game.value<uint8_t>(game.alive, nullptr, cameraArg)) {
                    // Sample the actual render camera after stock LateUpdate. Restore the
                    // authored local pose before Unity evaluates the next animation frame.
                    if (wrotePose && requested && renderedRevision != revision) {
                        try {
                            rendered = read(camera);
                            const auto &wanted = *requested;
                            float rotationDot = 0;
                            for (size_t i = 0; i < 4; ++i) rotationDot += rendered.rotation[i] * wanted.rotation[i];
                            const bool positionMatches = std::equal(std::begin(rendered.position),
                                std::end(rendered.position), std::begin(wanted.position),
                                [](float a, float b) { return std::abs(a - b) < 0.002f; });
                            failed = !positionMatches || !std::isfinite(rotationDot) || std::abs(rotationDot) < 0.999f ||
                                !std::isfinite(rendered.verticalFov) ||
                                std::abs(rendered.verticalFov - wanted.verticalFov) > 0.01f;
                            if (!failed) renderedRevision = revision;
                        } catch (...) {
                            failed = true;
                        }
                    }
                    const Ref transform = game.call(getTransform, camera);
                    if (!transform) throw std::runtime_error("Original camera transform is unavailable");
                    void *positionArgs[] = {authored->localPosition.data()};
                    void *rotationArgs[] = {authored->localRotation.data()};
                    void *fovArgs[] = {&authored->verticalFov};
                    game.call(setLocalPosition, transform, positionArgs);
                    game.call(setLocalRotation, transform, rotationArgs);
                    game.call(setFov, camera, fovArgs);
                }
                authored.reset();
                wrotePose = false;
            }
        };
