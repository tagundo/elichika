    // Time.frameCount measures Unity's player loop, independently of presentation.
    struct FpsProbe {
        struct Sample {
            Clock::time_point time;
            int32_t frame, target, vsync, quality;
            double directorTime;
        };

        Game &game;
        Method getFrame, getTarget, getVsync;
        Class qualityClass = nullptr;
        Method getQuality = nullptr;
        std::optional<Sample> first;

        explicit FpsProbe(Game &g) : game(g) {
            const Class integer = game.klass("System", "Int32");
            getFrame = game.method(game.klass("UnityEngine", "Time"), "get_frameCount", true, integer);
            getTarget = game.method(game.klass("UnityEngine", "Application"), "get_targetFrameRate", true, integer);
            getVsync = game.method(game.klass("UnityEngine", "QualitySettings"), "get_vSyncCount", true, integer);
            try {
                qualityClass = game.klass("LLAS.DM.ValueObject", "LiveQualitySettingVO");
                getQuality = game.method(qualityClass, "get_Quality", false, game.klass("LLAS.DM.Dbapi", "LiveQualityMode"));
            } catch (const std::exception &) {
                // Producer timing remains available when the stock quality binding differs.
            }
        }

        int32_t quality(Ref director) {
            if (!getQuality) return -1;
            try {
                const Ref settings = game.loadedMvQuality(director, qualityClass);
                if (settings && game.api.object_get_class(settings) == qualityClass) {
                    return game.value<int32_t>(getQuality, settings);
                }
            } catch (const std::exception &) {
                getQuality = nullptr;
            }
            return -1;
        }

        void sample(Ref director, const PlaybackReading &reading) {
            const auto now = Clock::now();
            if (first && now - first->time < std::chrono::seconds(2)) return;
            const Sample current{now, game.value<int32_t>(getFrame), game.value<int32_t>(getTarget),
                                 game.value<int32_t>(getVsync), quality(director), reading.position};
            if (first && current.frame > first->frame && current.directorTime > first->directorTime &&
                current.target == first->target && current.vsync == first->vsync && current.quality == first->quality) {
                const auto ns = [](Clock::time_point time) {
                    return static_cast<long long>(
                        std::chrono::duration_cast<std::chrono::nanoseconds>(time.time_since_epoch()).count());
                };
                __android_log_print(ANDROID_LOG_INFO, "ElichikaNativeMV",
                    "MV_FPS unity startNs=%lld endNs=%lld startFrame=%d endFrame=%d targetFps=%d vsync=%d "
                    "qualityMode=%d director=%.6f/%.6f",
                    ns(first->time), ns(current.time), first->frame, current.frame, current.target, current.vsync,
                    current.quality, first->directorTime, current.directorTime);
            }
            first = current;
        }
    };
