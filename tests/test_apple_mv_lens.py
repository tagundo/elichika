"""Run the native lens controller against a deterministic camera without an Apple device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "ios/native"
PLAYER = ROOT / "sifas-client/ios/native"


class EditorLens(unittest.TestCase):
    def test_camera(self):
        for name in ["EditorLens", "EditorShots", "EditorFovPins", "EditorPlayback"]:
            relative = "SIFASMV" + name + ".hpp"
            self.assertEqual((HOST / relative).read_bytes(), (PLAYER / relative).read_bytes())
        # The dictionary parser is Objective-C. Exercise all code up to that point,
        # including the production timing, identity, ownership and restore logic.
        code = (HOST / "SIFASMVEditorLens.hpp").read_text().split("bool replace(id items", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            for region in ["GL", "JP"]:
                source = Path(tmp) / "camera.cpp"
                source.write_text(STUB + code + "}\n" + TEST)
                binary = ROOT / "tests" / ("." + Path(tmp).name + "-camera")
                try:
                    subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-I", HOST,
                                    "-DSIFAS_MV_" + region, source, "-o", binary], check=True)
                    subprocess.run([binary], check=True)
                finally:
                    binary.unlink(missing_ok=True)


STUB = r"""
#include <cassert>
#include <cstdlib>
#include <initializer_list>
#include <cmath>
#include <cstring>
#include <cstdint>
using std::isfinite;
struct Entry { uintptr_t address; const char *preimage; };
bool preimageMatches(Entry e){return e.address && strlen(e.preimage)==64;}
template<class T> T native(uintptr_t);
int objects[10];
void *director=objects, *cam=objects+1, *worker=objects+2;
int session=1, sessionDirector=5, sessionState=7, scene=7, visibility=1, SIFASMVEditorVisible=1;
bool opening=false, active=false;
enum class QueueNavigationPhase { Idle, Loading };
struct { QueueNavigationPhase phase; } queueNavigation;
bool queueReadyForBindings(){return true;}
bool queueOnUnityThread(){return true;}
int queueDirectorIdentity(){return 5;}
int queueLiveStateId(){return scene;}
struct { int camera_manager=1, core_camera=2, timeline=3, music_machine=4, time_get=5; } m;
struct Field { int offset; };
struct { Field camera_list,loading,finished; } f;
void *reference(int n,void*){return n==2 ? cam : objects+n+2;}
template<class T> T load(void* obj,int){if constexpr(sizeof(T)==1) return 0; else return obj==worker ? cam : director;}
unsigned length(void*,int){return 1;}
void *element(void*,int){return director;}
bool alive(void *obj){return obj!=nullptr;}
double currentTime;
bool value(int,void*,double *out){*out=currentTime;return true;}
unsigned roots;
uint32_t root(void *obj){++roots;return obj==cam ? 1 : 2;}
void release(uint32_t *h){if(*h){--roots;*h=0;}}
struct { void *gchandle_get_target(unsigned h){return h==1?cam:worker;} } e;
"""

TEST = r"""
int projection=lens::kImplicit;
bool orthographic, physicalCamera;
float fov=40, stock=40;
lens::Matrix matrix{};
void *core(void*,const void*){return director;}
void *owner(void*,const void*){return worker;}
bool yes(void*,const void*){return true;}
bool ortho(void*,const void*){return orthographic;}
bool physical(void*,const void*){return physicalCamera;}
void correct(void *obj,const void*){assert(obj==worker); fov=stock;}
float read(void*,const void*){return fov;}
void write(void *obj,float angle,const void*){assert(obj==cam);fov=angle;}
void getMatrix(void*,lens::Matrix *out,const void*){
    if(projection==lens::kImplicit) matrix.m[0]=matrix.m[5]=1/tanf(fov*3.14159265f/360);
    *out=matrix;
}
void setMatrix(void*,lens::Matrix *p,const void*){projection=lens::kExplicit;matrix=*p;}
int mode(void*,const void*){return projection;}
void reset(void*,const void*){projection=lens::kImplicit;}
template<class T> T native(uintptr_t a){
#define MAP(name,fn) if(a==lens::name.address)return reinterpret_cast<T>(fn)
    MAP(main,core); MAP(work,owner); MAP(correct,correct); MAP(enabled,yes);
    MAP(ortho,ortho); MAP(physical,physical); MAP(readFov,read); MAP(writeFov,write);
    MAP(readMatrix,getMatrix); MAP(writeMatrix,setMatrix); MAP(mode,mode); MAP(reset,reset);
    std::abort();
}
int main(){
    assert(lens::supported());
    EditorShots shots{};
    assert(!shots.add(1,2,NAN,10) && !shots.add(1,2,180,10) && !shots.add(-1,2,35,10));
    assert(!shots.add(1,0,30,10) && !shots.add(1,INFINITY,30,10));
    for(int i=0;i<8;++i) assert(shots.add(i,1,50,10));
    assert(!shots.add(8,1,60,10));
    assert(lens::edits.add(1,4,55,10) && lens::edits.add(5,1,65,10));
    assert(!lens::edits.add(4,1.5,80,10));
    currentTime=.999; lens::tick(); assert(!roots && fov==40);
    currentTime=1; lens::tick(); assert(roots==2 && fov==55);
    // A later stock animation update must not undo the visible preview.
    float scale=matrix.m[5]; stock=43; correct(worker,nullptr);
    lens::tick(); assert(matrix.m[5]==scale && projection==lens::kExplicit);
    currentTime=5; lens::tick(); assert(roots==2 && fov==65 && matrix.m[5]<scale);
    currentTime=6; lens::tick(); assert(!roots && fov==43 && projection==lens::kImplicit);
    currentTime=2; lens::tick(); scene++; lens::tick(); assert(!roots && fov==43);
    scene--; lens::tick(); visibility=0; lens::tick(); assert(!roots && fov==43);
    visibility=1; lens::tick(); active=true; lens::tick(); assert(!roots && fov==43);
    active=false; orthographic=true; lens::tick(); assert(!roots);
    orthographic=false; physicalCamera=true; lens::tick(); assert(!roots);
    physicalCamera=false; projection=lens::kExplicit; lens::tick(); assert(!roots);
    projection=lens::kImplicit; lens::tick(); assert(roots==2);
    matrix.m[5]=99; lens::clear(); assert(!roots && projection==lens::kExplicit && matrix.m[5]==99);
    projection=lens::kImplicit; assert(lens::edits.add(0,4,60,10));
    lens::tick(); stock=38; lens::clear(); lens::tick(); assert(fov==38 && !roots && !lens::edits.count);
}
"""
