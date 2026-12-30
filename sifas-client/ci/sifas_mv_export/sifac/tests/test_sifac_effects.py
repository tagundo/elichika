"""The camera and performer effects of the D88 renderer: lens blur, diffusion, member
light, eye glint, brows, hand contact, foot and floor shadows, near clip.

Private inputs, besides those of test_sifac_render.py (a check without its input is skipped):

    SIFAC_FACES=<folder of face_dump.py>        real faces, for brows and winks
    SIFAC_D88=<ci/sifas_mv_export/android of D88>   compares with D88's own headers
    SIFAC_STAGE_BODY=<plain Android bundle of the stage in SIFAC_PICTURE, st003 by default>
    SIFAC_METAL_TOOLS=<folder of metal_compare.py>  the repository's tests/ by default
    SIFAC_ALL_SONGS=1                           every song instead of one per effect
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_sifac_render import CXX, DATA, RENDER, RUNTIME, SCENES, SIFAC, build  # noqa: E402

FACES, D88, STAGE_BODY = (os.environ.get(name) for name in ('SIFAC_FACES', 'SIFAC_D88', 'SIFAC_STAGE_BODY'))
TOOLS = Path(os.environ.get('SIFAC_METAL_TOOLS') or SIFAC.parents[3] / 'tests')
# Winks and contact, winks, brows, contact, near clip, glint without and with eye roll.
SONGS = [('st001', 150), ('st001', 450), ('st003', 170), ('st015', 360), ('st110', 1310), ('st109', 1510), ('st112', 1340), ('st102', 1380)]
FOUND = ('blur', 'near', 'glint', 'primary', 'roll', 'brow', 'wink', 'contact', 'feet off', 'floor shadow')

# Lines of ours that D88 does not have, and lines of D88 that ours does not have.
# Tables that moved to ../data, and #include lines, are left out.
OURS = r'''
    constexpr unsigned count=4; // SifasMvFrameCameras::split_count, absent from one iOS tree
        // StageMist rebuilds _ZBufferParams from near and far. Its Metal programs
        // (sifac_metal_shaders.py) do so for reversed depth, the GLES ones for 0..1.
        if(clip.z!=1)return reject(18);
        member_lighting::ScopedRef items;
    // The screen as LiveCoreCamera.SetRenderTextures names it in this image: SetRenderTarget((int)-1).
        !value(m.screen_identifier, nullptr, &screen, for_screen) || !value(m.builtin_identifier, nullptr, &current, for_current) ||
        width < 2 || height < 2 || width > 16384 || height > 16384) { return false; }
    constexpr int32_t metal = 16;       // GraphicsDeviceType.Metal; Unity's Metal device uses reversed depth
    if (!value(api.graphics_device_type, nullptr, &graphics_device) ||
        (graphics_device != open_gles_3 && graphics_device != metal)) return false;
    *reversed = graphics_device == metal;
// known: the song time sifac_ios_cues.inc has read in this same LateUpdate, if it did.
Clock read_clock(void *manager,const double *known=nullptr){
    if(known)seconds=*known;
    if((!known && !value(m.time_get,reference(m.timeline,director),&seconds)) || !isfinite(seconds))return {0,0,"timeline"};
        if(standby())diffusion::destroy(copy);
        else copy.reset();     // still on a live renderer
    sifac_mobile::Map payload;   // D88 embeds its GLES bank here; see sifac_bank_file.h
        if(!e.new_array || !payload.size ||
        if(!byte||!v||!uniforms.retain(e.new_array(v,144))||!bytes.retain(e.new_array(byte,payload.size))||
        memcpy(static_cast<char*>(bytes.get())+32,payload.data,payload.size);
        payload.clear();
    Method initialized{},scene{},transition{},fetch{},get{},set{},decode{},hierarchy{};
        // Get answers from the installed master and runs its own class initializer.
        const char *id[]={"System.Int32"};
        void *row=klass("LLAS.DM.Dbapi","Live3dAssetMaster/Row");
            method(&initialized,manager,"get_Initialized",false,"System.Boolean",0) &&
            method(&fetch,klass("LLAS.DM.Dbapi","Live3dAssetMaster"),"Get",true,"LLAS.DM.Dbapi.Live3dAssetMaster/Row",1,id) &&
        return out&&instance(out,known(raw))&&alive(out)?out:nullptr;
            next=INFINITY;  // the pinned tables stay what they are
            __android_log_print(ANDROID_LOG_WARN,"SIFAS-MV","No stage pictures: this image does not have the pinned song list");
    int scene=0;uint8_t moving=1,ready=0;
    // The other two throw until the title screen has built the scene stack.
    if(!value(api.initialized,manager.get(),&ready)||!ready||
       !value(api.scene,manager.get(),&scene)||!value(api.transition,manager.get(),&moving)||moving||
#if defined(__APPLE__)
asm(".pushsection __TEXT,__const\n"
    ".balign 16\n.private_extern _mv_contact_data\n.globl _mv_contact_data\n"
    "_mv_contact_data:\n.incbin \"" MV_CONTACT_BLOB "\"\n.popsection\n");
#else
'''.strip('\n').split('\n')
THEIRS = r'''
    constexpr unsigned count=SifasMvFrameCameras::split_count;
        if(clip.z!=0)return reject(18);
        Retained items;
        !value(m.builtin_identifier, nullptr, &screen, for_screen) || !value(m.builtin_identifier, nullptr, &current, for_current) ||
        width < 2 || height < 2 || width > 4096 || height > 4096) { return false; }
    if (!value(api.graphics_device_type, nullptr, &graphics_device) || graphics_device != open_gles_3) return false;
    *reversed = 0;
Clock read_clock(void *manager){
    if(!value(m.time_get,reference(m.timeline,director),&seconds) || !isfinite(seconds))return {0,0,"timeline"};
        standby();
        diffusion::destroy(copy);
static const unsigned char payload[] =
;
        if(!e.new_array ||
        if(!byte||!v||!uniforms.retain(e.new_array(v,144))||!bytes.retain(e.new_array(byte,sizeof(payload)-1))||
        memcpy(static_cast<char*>(bytes.get())+32,payload,sizeof(payload)-1);
    Method scene{},transition{},fetch{},get{},set{},decode{},hierarchy{};
        void *row=nullptr;
            queue::CheckStage::lookup("Live3dAssetMaster",&fetch,&row) &&
        return out&&e.class_is_assignable_from(raw,e.object_get_class(out))&&alive(out)?out:nullptr;
    // The regular selector appears before the first LiveDirector.Update.
    // Use the same Unity thread and readiness checks as cold-start queue selection.
    if(!runtime_ready){
        if(!e.thread_current()||!e.domain_get()||!init_runtime()){next=now()+.75;return;}
            next=now()+3.;
            __android_log_print(ANDROID_LOG_WARN,"SIFAS-MV","Stage preview binding pending");
    int scene=0;uint8_t moving=1;
    if(!value(api.scene,manager.get(),&scene)||!value(api.transition,manager.get(),&moving)||moving||
'''.strip('\n').split('\n')


def d88_text(name):
    """The D88 text of one of our files. The song list is a part of its client's main source."""
    if name != 'android_stage_preview.inc':
        return (Path(D88) / name).read_text()
    text = (Path(D88) / 'android_mv_game_bindings.cpp').read_text()
    end = '} // namespace stage_preview\n'
    return text[text.index('// The original difficulty widget'):text.index(end) + len(end)]


def songs():
    """[(scene, song)] of the installed runtime."""
    if not os.environ.get('SIFAC_ALL_SONGS'):
        return [(Path(SCENES) / f'{stage}.scene', song) for stage, song in SONGS]
    data = (Path(RUNTIME) / 'client.idx').read_bytes()
    every = sorted(struct.unpack_from('<2I', data, at)[1] for at in range(16, len(data), 272) if struct.unpack_from('<I', data, at)[0] == 1)
    scenes = sorted(Path(SCENES).glob('st[0-9][0-9][0-9].scene'))
    groups = [([path for path in scenes if (path.stem >= 'st100') == newer], [song for song in every if (song >= 1000) == newer]) for newer in (False, True)]
    return [(stages[i % len(stages)], song) for stages, group in groups for i, song in enumerate(group)]


@unittest.skipUnless(D88, 'SIFAC_D88 is not set')
class Origin(unittest.TestCase):
    def test_only_the_known_lines_differ(self):
        ours, theirs = [], []
        for path in sorted((RENDER / 'd88').iterdir()):
            text = path.read_text().replace('!=game_region', '!=1')       # D88 is for the Global game only
            mine, other = text.splitlines(), d88_text(path.name).splitlines()
            tables = set()
            for name in re.findall(r'^#include "\.\./data/(\S+)"', text, re.M):
                if DATA:
                    tables.update((RENDER / 'data' / name).read_text().splitlines())
            a, b = set(mine), set(other)
            ours += [line for line in mine if line not in b and not line.startswith('#include')]
            missing = [line for line in other if line not in a and line not in tables and not line.startswith(('#include', '"\\x'))]
            theirs += missing if DATA else [line for line in missing if line in THEIRS]
        self.assertEqual(ours, OURS)
        self.assertEqual(theirs, THEIRS)


@unittest.skipUnless(CXX, 'no C++ compiler')
@unittest.skipUnless(DATA, 'render/data is missing: run render/build_data.py')
@unittest.skipUnless(RUNTIME and SCENES, 'SIFAC_RUNTIME and SIFAC_SCENES are not set')
class Effects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.program = cls.folder / 'render_test'
        build(cls.program)

    def run_all(self, jobs):
        """Output of every command line, two at a time."""
        def one(job):
            return subprocess.run(list(map(str, job)), text=True, errors='replace', capture_output=True, timeout=900)
        with ThreadPoolExecutor(2) as pool:
            for job, result in zip(jobs, pool.map(one, jobs)):
                self.assertEqual(result.returncode, 0, (' '.join(map(str, job[1:])) + result.stdout[-3000:] + result.stderr)[-6000:])
                yield result.stdout

    def test_playback_and_mp4(self):
        """Each moment looks the same played, paused, sought, in a second run and in an MP4, and leaves nothing behind."""
        totals = dict.fromkeys(FOUND, 0)
        runs = songs()
        for text in self.run_all([(self.program, 'effects', RUNTIME, *run, *([FACES] if FACES else [])) for run in runs]):
            numbers = [int(n) for n in re.findall(r'\d+', text.split(' alike; ')[1])]
            for name, number in zip(FOUND, numbers):
                totals[name] += number
        for name, number in totals.items():
            if FACES or name not in ('brow', 'wink'):       # a made-up face is refused, as it should be
                self.assertGreater(number, 0, name)
        print(f'{len(runs)} songs: {totals}', file=sys.stderr)

    @unittest.skipUnless(D88, 'SIFAC_D88 is not set')
    def test_every_value_is_the_one_of_d88(self):
        original = self.folder / 'original'
        for part in ('render', 'tests'):
            shutil.copytree(SIFAC / part, original / part, ignore=lambda *_: ['data'], dirs_exist_ok=True)
        for path in SIFAC.glob('sifac_*'):
            shutil.copy(path, original)
        (original / 'render/data').symlink_to(RENDER / 'data')
        (original / 'd88').symlink_to(SIFAC / 'd88')
        for path in (original / 'render/d88').iterdir():
            # These take what only our build has: the time already read, the bank file and the pinned calls.
            if path.name not in ('android_sifac_clock.inc', 'android_sifac_screen.inc', 'android_stage_preview.inc'):
                shutil.copy(Path(D88) / path.name, path)
        program = self.folder / 'd88_test'
        build(program, original, '-w', '-DSIFAC_DEVICE=11', '-include', Path(D88) / 'mv_capture_camera.h',
              '-iquote', HERE, '-I', RENDER / 'data', '-I', SIFAC / 'd88')
        runs = [(which, 'trace', RUNTIME, *run, *([FACES] if FACES else [])) for run in songs() for which in (self.program, program)]
        texts, lines = self.run_all(runs), 0
        for run in runs[::2]:
            ours, theirs = next(texts).splitlines(), next(texts).splitlines()
            lines += len(ours)
            self.assertGreater(len(ours), 1000)
            self.assertEqual(len(ours), len(theirs), run[-2])
            for a, b in zip(ours, theirs):
                self.assertEqual(a, b, run[-2])
        print(f'{len(runs) // 2} songs, {lines} equal lines', file=sys.stderr)

    def test_the_picture_on_metal(self):
        """Playback and MP4 on Metal draw the picture of D88's GLES passes."""
        if not STAGE_BODY or not (TOOLS / 'metal_compare.py').is_file():
            self.skipTest('SIFAC_STAGE_BODY is not set or metal_compare.py is missing')
        if not (importlib.util.find_spec('UnityPy') and shutil.which('glslangValidator') and shutil.which('spirv-cross')):
            self.skipTest('UnityPy, glslangValidator or spirv-cross is missing')
        import effect_picture
        other = self.folder / 'gles_test'
        build(other, SIFAC, '-w', '-DSIFAC_DEVICE=11')
        stage, song, seconds = os.environ.get('SIFAC_PICTURE', 'st003 170 40').split()
        metal, gles = self.run_all([(which, 'passes', RUNTIME, Path(SCENES) / f'{stage}.scene', song, seconds) for which in (self.program, other)])
        # The recorded passes are the same but for the depth direction.
        changed = [(a, b) for a, b in zip(metal.splitlines(), gles.splitlines()) if a != b]
        self.assertEqual({re.sub(r' (\S+) (\S+) 1 ([12]) 0 0$', r' \1 \2 0 \3 0 0', a) for a, _ in changed}, {b for _, b in changed})
        self.assertTrue(changed and all(a.startswith('value _SifacDofCamera ') for a, _ in changed))
        self.assertEqual(metal.count('\npass '), gles.count('\npass '))
        program, _names = effect_picture.build(TOOLS, STAGE_BODY, self.folder)
        want = effect_picture.draw(program, gles, 'gl', 'normal')
        have = effect_picture.draw(program, metal, 'metal', 'reversed')
        self.assertEqual(want['screen'], want['mp4'])
        self.assertEqual(have, want)
        # The comparison sees a wrong depth direction.
        self.assertNotEqual(effect_picture.draw(program, gles, 'metal', 'reversed'), want)


if __name__ == '__main__':
    unittest.main()
