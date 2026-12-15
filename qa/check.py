"""Check the returned clip locally. Only numeric measurements are reported."""
import sys
import hashlib
import json
import subprocess
import time
from pathlib import Path

import numpy as np
from frame_host import mux, require, wait_signal

base = Path(sys.argv[1])
mode = int(sys.argv[2])
expected = {1:(1280,720,30,48000,60), 2:(1920,1080,60,44100,61)}
w,h,fps,sr,frames = expected[mode]
start = time.monotonic()
result = mux(base, wait=40)
elapsed = time.monotonic() - start
require(tuple(result[k] for k in ('width','height','rate','pcmRate','frames')) == expected[mode]
        and result['channels']==2, 'wrong test case')
path = base/'probe.mp4'
wait_signal(path, 20)
with path.open('rb') as stream:
    require(hashlib.file_digest(stream,'sha256').hexdigest()==result['sha256'],'return checksum')
if sys.argv[3]=='android':
    wait_signal(base/'verified', 20)
else:
    require(sys.argv[3]=='desktop','unknown platform')
require(not (base/'.sifac-local-qa').exists(), 'spool left behind')
ff = ['ffmpeg','-v','error','-threads','1','-filter_threads','1','-i',str(path)]
grid = np.frombuffer(subprocess.check_output(ff+['-an','-vf','scale=160:90','-pix_fmt','gray',
                     '-f','rawvideo','-'],timeout=60),dtype=np.uint8).reshape(-1,90,160)
got = [sum(int(f[round(32*90/h),round((i*64+32)*160/w)]>120)<<i for i in range(8)) for f in grid]
require(got==list(range(frames)) and bool((grid[:,-2,:].mean(axis=1)>150).all()),'frame order or orientation')
tone = np.frombuffer(subprocess.check_output(ff+['-vn','-f','s16le','-'],timeout=60),dtype='<i2').reshape(-1,2)
onsets = [int(np.flatnonzero(np.abs(channel)>2000)[0])-sr//4 for channel in tone.T]
require(max(map(abs,onsets))<256 and result['samples']<=len(tone)<result['samples']+1024,'audio timing')
print(json.dumps(dict(case=mode, frames=len(grid), fps=fps, width=w, height=h, rate=sr,
                      samples=result['samples'], onset_error=onsets, bytes=result['bytes'],
                      mux_ms=round(elapsed*1000), android_readback=int(sys.argv[3]=='android'))))
