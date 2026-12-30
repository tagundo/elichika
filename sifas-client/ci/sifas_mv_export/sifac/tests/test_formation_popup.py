"""Test the actual Apple formation visibility logic with a fake Unity popup manager."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

RENDER = Path(__file__).resolve().parents[1] / 'render'


class FormationPopup(unittest.TestCase):
    def test_gl_and_jp(self):
        for suffix in ('', '_jp'):
            profile = json.loads((RENDER / f'sifac_ios_profile{suffix}.json').read_text())
            methods = [(m['name'], m['is_static'], m['return_type'], m['parameter_types'])
                       for m in profile['methods'] if m['owner'] == 'LLAS.PopupManager']
            self.assertCountEqual(methods, [('get_Instance', True, 'LLAS.PopupManager', []),
                                            ('IsOpen', False, 'System.Boolean', [])])

    def test_visibility_and_input(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        source = (RENDER / 'sifac_stage_choice.h').read_text()
        start = source.index('static bool popupCovered()')
        body = source[start:source.index('struct Screen {', start)]
        program = """
#include <cassert>
#include <cstdint>
struct Method {};
bool bindOK=false, available=true, readable=true, popup=false;
int polls=0;
void *klass(const char*,const char*) { return &popup; }
bool method(Method*,void*,const char*,bool,const char*,int) { return bindOK; }
void *reference(Method,void*) { ++polls;return available?&popup:nullptr; }
bool value(Method,void*,uint8_t *out) { *out=popup;return readable; }
""" + body + """
int main(){
    FormationOverlay ui;
    const int stage=9011, missing=4;
    assert(!ui.update(0,0,0) && !polls);
    assert(!ui.update(stage,0,0)); // failed binding
    bindOK=true;
    assert(ui.update(stage,missing,0) && ui.stage==stage && ui.missing==missing);
    assert(!ui.update(stage,missing,.01));
    popup=true;
    assert(popupCovered()); // queued tap
    assert(ui.update(stage,missing,.02) && !ui.stage && !ui.missing);
    assert(!ui.update(stage,missing,.03));
    assert(!ui.update(stage,missing,1));
    popup=false;
    assert(ui.update(stage,missing,1.01) && ui.stage==stage && ui.missing==missing);
    popup=true;
    assert(ui.update(stage,missing,1.02) && !ui.stage && !ui.missing);
    popup=false;
    assert(ui.update(stage,0,1.03) && ui.stage==stage && !ui.missing);
    available=false;
    assert(ui.update(stage,0,1.04) && !ui.stage);
    available=true;readable=false;
    assert(!ui.update(stage,0,1.05));
    readable=true;
    assert(ui.update(0,missing,1.06) && ui.missing);
    popup=true;
    assert(ui.update(0,missing,1.07) && !ui.missing);
    popup=false;
    int old=polls;
    assert(!ui.update(0,0,1.08) && old==polls);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'popup'
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Werror', '-x', 'c++', '-', '-o', exe],
                           input=program, text=True, check=True)
            subprocess.run([exe], check=True)
