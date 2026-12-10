    struct TimelineClipPreview {
        // A detached TimelineClip is still used for restoration, so keep it
        // rooted while Unity owns and collects the managed timeline.
        struct Clip {
            uint32_t handle;
            double start;
            double duration;
        };
        struct Change {
            MvTimelineEdit edit;
            size_t source;
            uint32_t clone = 0;
        };

        Game &game;
        const bool camera;
        const Class trackClass, clipClass, assetClass;
        const Method getClips, getStart, getDuration, getAsset, getParent, setParent, setStart, setDuration;
        const Method createClip, getClipIn, setClipIn, getSpeed, setSpeed, sortClips, invalidate;
        const Method stop, play, pause, setTime, evaluate;
        uint32_t track = 0, director = 0;
        std::vector<Clip> baseline;
        std::vector<Change> active;
#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
        std::unique_ptr<FloorScene> particleScene;
        bool pausedParticles = false;
        bool fixtureParticleReplay = false;
#endif

        TimelineClipPreview(Game &g, const EditableOutput &output, bool cameraTrack = false)
            : game(g), camera(cameraTrack),
              trackClass(g.klass("UnityEngine.Timeline", "TrackAsset")),
              clipClass(g.klass("UnityEngine.Timeline", "TimelineClip")),
              assetClass(camera ? g.klass("UnityEngine.Timeline", "AnimationPlayableAsset")
                                : g.klass("LLAS.Components.Timeline", "CustomControlClip")),
              getClips(g.method(trackClass, "get_clips", false, clipClass, {}, true)),
              getStart(clipMoveMethod("get_start")),
              getDuration(clipMoveMethod("get_duration")),
              getAsset(g.method(clipClass, "get_asset", false, g.klass("UnityEngine", "Object"))),
              getParent(g.method(clipClass, "get_parentTrack", false, trackClass)),
              setParent(g.method(clipClass, "set_parentTrack", false, noResult(), {trackClass})),
              setStart(clipMoveMethod("set_start", true)),
              setDuration(clipMoveMethod("set_duration", true)),
              createClip(g.method(trackClass, "CreateClipFromAsset", false, clipClass, {g.klass("UnityEngine", "ScriptableObject")})),
              getClipIn(clipMoveMethod("get_clipIn")),
              setClipIn(clipMoveMethod("set_clipIn", true)),
              getSpeed(clipMoveMethod("get_timeScale")),
              setSpeed(clipMoveMethod("set_timeScale", true)),
              sortClips(g.method(trackClass, "SortClips", false, noResult())),
              invalidate(g.method(trackClass, "Invalidate", false, noResult())),
              stop(directorMethod("Stop")),
              play(directorMethod("Play")),
              pause(directorMethod("Pause")),
              setTime(directorMethod("set_time", true)),
              evaluate(directorMethod("Evaluate")) {
            const Ref clips = g.call(getClips, output.track);
            const auto count = clips ? g.api.array_length(clips) : 0;
            if (!count || count > (camera ? 256U : 128U)) fail(" clip count is unsupported");
            baseline.reserve(count);
            active.reserve(MV_TIMELINE_EDIT_LIMIT);
            try {
                track = hold(output.track);
                director = hold(output.director);
                for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
                    const Ref clip = g.arrayItem(clips, index);
                    const Ref asset = clip ? g.call(getAsset, clip) : nullptr;
                    if (!asset || g.api.object_get_class(asset) != assetClass || g.call(getParent, clip) != output.track) {
                        fail(" has an unsupported clip asset");
                    }
                    const double start = g.value<double>(getStart, clip), duration = g.value<double>(getDuration, clip);
                    if (!std::isfinite(start) || !std::isfinite(duration) || duration <= 0) {
                        fail(" has an invalid event span");
                    }
                    baseline.push_back({hold(clip), start, duration});
                }
            } catch (...) {
                release();
                throw;
            }
        }

        ~TimelineClipPreview() { release(); }

        const char *trackName() const { return camera ? "Original Camera1 clip" : "Original Floor"; }

        [[noreturn]] void fail(const char *message) const { throw std::runtime_error(std::string(trackName()) + message); }

        static bool deletion(int kind) { return kind == MV_EDIT_ASSET_DELETE || kind == MV_EDIT_CAMERA_DELETE; }

        Class noResult() { return game.klass("System", "Void"); }
        Class real() { return game.klass("System", "Double"); }

        Method clipMoveMethod(const char *name, bool setter = false) {
            return setter ? game.method(clipClass, name, false, noResult(), {real()})
                          : game.method(clipClass, name, false, real());
        }

        Method directorMethod(const char *name, bool setter = false) {
            const Class playable = game.klass("UnityEngine.Playables", "PlayableDirector");
            return setter ? game.method(playable, name, false, noResult(), {real()})
                          : game.method(playable, name, false, noResult());
        }

        uint32_t hold(Ref object) {
            const auto handle = game.api.gchandle_new(object, false);
            if (!handle) fail(" object could not be retained");
            return handle;
        }

        Ref object(uint32_t handle) {
            const Ref reference = handle ? game.api.gchandle_get_target(handle) : nullptr;
            if (!reference) fail(" object is no longer available");
            return reference;
        }

        void release() {
            for (auto &change : active) freeClone(change);
            for (const auto &clip : baseline) game.api.gchandle_free(clip.handle);
            if (director) game.api.gchandle_free(director);
            if (track) game.api.gchandle_free(track);
        }

        void freeClone(Change &change) {
            if (change.clone) game.api.gchandle_free(change.clone);
            change.clone = 0;
        }

        static bool sameTime(double a, double b) { return std::abs(a - b) <= 0.00001; }

        std::optional<std::vector<Change>> plan(const PlaybackCommand &command, double duration) {
            std::vector<Change> planned;
            planned.reserve(command.editCount);
            for (size_t i = 0; i < command.editCount; ++i) {
                const auto &edit = command.edits[i];
                if (!deletion(edit.kind) && edit.startSeconds + edit.durationSeconds > duration) return {};
                size_t source = baseline.size();
                for (size_t index = 0; index < baseline.size(); ++index) {
                    if (!sameTime(edit.sourceStartSeconds, baseline[index].start) ||
                        !sameTime(edit.sourceDurationSeconds, baseline[index].duration)) continue;
                    if (source != baseline.size()) return {};
                    source = index;
                }
                if (source == baseline.size() || std::any_of(planned.begin(), planned.end(), [&](const Change &other) {
                        return other.source == source && edit.kind != MV_EDIT_ASSET_CLONE && other.edit.kind != MV_EDIT_ASSET_CLONE;
                    })) return {};
                planned.push_back({edit, source});
            }
            return planned;
        }

        void setNumber(Method method, Ref instance, double number) {
            void *args[] = {&number};
            game.call(method, instance, args);
        }

        void setSpan(Ref clip, double start, double duration) {
            setNumber(setStart, clip, start);
            setNumber(setDuration, clip, duration);
        }

        void attach(Ref clip, Ref parent) {
            void *args[] = {parent};
            game.call(setParent, clip, args);
            if (game.call(getParent, clip) != parent) {
                fail(" parent did not change");
            }
        }

        void apply(Change &change, Ref parent) {
            const Ref source = object(baseline[change.source].handle);
            switch (change.edit.kind) {
                case MV_EDIT_ASSET_RETIME:
                    setSpan(source, change.edit.startSeconds, change.edit.durationSeconds);
                    break;
                case MV_EDIT_ASSET_DELETE:
                case MV_EDIT_CAMERA_DELETE:
                    attach(source, nullptr);
                    break;
                case MV_EDIT_ASSET_CLONE: {
                    const Ref asset = game.call(getAsset, source);
                    void *args[] = {asset};
                    const Ref clone = game.call(createClip, parent, args);
                    if (!clone) throw std::runtime_error("Original Floor did not create a clip");
                    if (!change.clone) change.clone = hold(clone);
                    if (game.call(getAsset, clone) != asset || game.call(getParent, clone) != parent) {
                        throw std::runtime_error("Original Floor clone changed its bound effect");
                    }
                    setNumber(setClipIn, clone, game.value<double>(getClipIn, source));
                    setNumber(setSpeed, clone, game.value<double>(getSpeed, source));
                    setSpan(clone, change.edit.startSeconds, change.edit.durationSeconds);
                    break;
                }
            }
        }

        void restore(Change &change, Ref parent) {
            const auto &original = baseline[change.source];
            switch (change.edit.kind) {
                case MV_EDIT_ASSET_RETIME:
                    setSpan(object(original.handle), original.start, original.duration);
                    break;
                case MV_EDIT_ASSET_DELETE:
                case MV_EDIT_CAMERA_DELETE:
                    attach(object(original.handle), parent);
                    break;
                case MV_EDIT_ASSET_CLONE:
                    if (change.clone) {
                        attach(object(change.clone), nullptr);
                        freeClone(change);
                    }
                    break;
            }
        }

        void restore(std::vector<Change> &changes, Ref parent) {
            for (auto edit = changes.rbegin(); edit != changes.rend(); ++edit) restore(*edit, parent);
            changes.clear();
        }

#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
        void sampleParticles(bool playingNow) {
            const Ref owningDirector = object(director);
            const Ref floorTrack = object(track);
            const double time = game.value<double>(game.getTime, owningDirector);
            const Ref clips = game.call(getClips, floorTrack);
            const auto count = clips ? game.api.array_length(clips) : 0;
            if (count > 136 || !std::isfinite(time)) throw std::runtime_error("Original Floor particle time is unavailable");
            std::vector<Ref> expected;
            for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
                const Ref clip = game.arrayItem(clips, index);
                if (!clip) continue;
                const double start = game.value<double>(getStart, clip), duration = game.value<double>(getDuration, clip);
                if (time >= start && time < start + duration) expected.push_back(clip);
            }
            if (!particleScene) particleScene = std::make_unique<FloorScene>(game);
            particleScene->sample(owningDirector, floorTrack, getParent, expected, playingNow);
            pausedParticles = !playingNow && !expected.empty();
        }
#endif

        void rebuild(Ref parent, const PlaybackReading *before) {
            game.call(sortClips, parent);
            game.call(invalidate, parent);
            if (!before) return;
            // The original director rebuilds its graph when played from Stop.
            // The untouched original CRI clock remains the time authority.
            const Ref timeline = object(director);
            const bool wasPlaying = game.value<int32_t>(game.getPlayState, timeline) == playing;
            const double time = camera ? game.value<double>(game.getTime, timeline) : before->position;
            game.call(stop, timeline);
            game.call(play, timeline);
            setNumber(setTime, timeline, time);
            game.call(evaluate, timeline);
            if (!wasPlaying) game.call(pause, timeline);
#ifdef ELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY
            if (fixtureParticleReplay) sampleParticles(before->timelinePlaying);
#endif
        }

        std::string verify(Ref parent, const std::vector<Change> &changes) {
            size_t expected = baseline.size();
            for (const auto &change : changes) {
                const Ref source = object(baseline[change.source].handle);
                if (deletion(change.edit.kind)) {
                    if (game.call(getParent, source)) fail(" delete did not persist");
                    --expected;
                    continue;
                }
                const Ref edited = change.clone ? object(change.clone) : source;
                if (game.call(getParent, edited) != parent ||
                    !sameTime(game.value<double>(getStart, edited), change.edit.startSeconds) ||
                    !sameTime(game.value<double>(getDuration, edited), change.edit.durationSeconds)) {
                    fail(" edit was not read back");
                }
                if (change.clone) ++expected;
            }
            const Ref clips = game.call(getClips, parent);
            if (!clips || game.api.array_length(clips) != expected) {
                fail(" changed an unexpected number of clips");
            }
            if (changes.empty()) {
                for (const auto &clip : baseline) {
                    const Ref original = object(clip.handle);
                    if (game.call(getParent, original) != parent ||
                        !sameTime(game.value<double>(getStart, original), clip.start) ||
                        !sameTime(game.value<double>(getDuration, original), clip.duration)) {
                        fail(" did not restore its baseline");
                    }
                }
            }
            std::string details = std::string(trackName()) + " preview edits=" + std::to_string(changes.size()) +
                                  " clipCount=" + std::to_string(expected);
            for (const auto &change : changes) {
                details += " kind=" + std::to_string(change.edit.kind);
                const auto &source = baseline[change.source];
                details += " source=" + std::to_string(source.start) + "/" + std::to_string(source.duration);
                if (!deletion(change.edit.kind)) {
                    const Ref edited = change.clone ? object(change.clone) : object(source.handle);
                    details += " result=" + std::to_string(game.value<double>(getStart, edited)) + "/" +
                               std::to_string(game.value<double>(getDuration, edited));
                }
            }
            return details;
        }

        std::optional<std::string> replace(const PlaybackCommand &command, const PlaybackReading &before) {
            auto next = plan(command, before.duration);
            if (!next) return {};
            const Ref parent = object(track);
            const auto previous = active;
            try {
                restore(active, parent);
                for (const auto &change : *next) {
                    active.push_back(change);
                    apply(active.back(), parent);
                }
                rebuild(parent, &before);
                return verify(parent, active);
            } catch (...) {
                // Limit recovery to this track. If the original engine rejects
                // a mutation, put back the accepted previous preview.
                restore(active, parent);
                for (auto change : previous) {
                    change.clone = 0;
                    active.push_back(change);
                    apply(active.back(), parent);
                }
                rebuild(parent, &before);
                throw;
            }
        }
    };
