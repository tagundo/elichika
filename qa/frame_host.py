"""Read a single local Redroid QA slot ring from an isolated shared data volume. No network or ADB connection."""
import hashlib,json,os,stat,struct,subprocess,tempfile,time,shutil
from pathlib import Path
import math
from fractions import Fraction

def require(ok,detail):
    if not ok:raise ValueError(detail)
def probe(mp4):
    meta=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries',
       'stream=codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames,start_time,duration,sample_rate',
       '-of','json',str(mp4)],timeout=200))
    video,=[s for s in meta['streams'] if s['codec_type']=='video']
    audio,=[s for s in meta['streams'] if s['codec_type']=='audio']
    return video,audio
def inspect_export(mp4,plan,fps,dimensions):
    video,audio=probe(mp4)
    length=plan['seconds']
    require(video['codec_name'] in ('h264','hevc') and (video['width'],video['height'])==tuple(dimensions)
            and Fraction(video['avg_frame_rate'])==fps and type(fps)==int and 1<=fps<=120,'wrong export format')
    count=int(video['nb_read_frames'])
    counts={math.ceil(length*fps),math.ceil(round(length*1000)*fps/1000)}
    require(count in counts and abs(float(video['duration'])-length)<=1/fps+.001,'wrong video length')
    require(audio['codec_name']=='aac' and int(audio['sample_rate']) in (44100,48000)
            and abs(float(audio['duration'])-length)<.060 and abs(float(video['start_time']))<=.001
            and abs(float(audio['start_time'])-float(video['start_time']))<.055,'wrong audio clock')
    # Inspect decoded presentation timestamps, including B-frame order. Average frame rate alone misses skips.
    raw=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'frame=best_effort_timestamp_time','-of','json',str(mp4)],timeout=200)
    ts=[float(x['best_effort_timestamp_time']) for x in json.loads(raw)['frames']]
    require(len(ts)==count and all(abs(t-i/fps)<=.001 for i,t in enumerate(ts)),'uneven frame times')
    return dict(count=count,possibleCounts=sorted(counts),fps=fps,video=video,audio=audio)

def opened(p,write=False):
    fd=os.open(p, (os.O_WRONLY if write else os.O_RDONLY)|os.O_NOFOLLOW|os.O_NONBLOCK)
    st=os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
        os.close(fd)
        raise ValueError('non-private spool file')
    return os.fdopen(fd,'wb' if write else 'rb')
def wait_signal(path,secs,session=None):
    deadline=time.monotonic()+secs
    while not path.exists():
        if session is not None and not session.exists():raise InterruptedError('export cancelled')
        if time.monotonic()>=deadline:raise TimeoutError('no frame from local QA device')
        time.sleep(.003)
def check_index(kind,index,count,v,a,yuv,ch):
    if kind==0:require(index==v and count==yuv,'invalid video sequence')
    elif kind==1:require(index==a and 0<count<=4096*ch*2 and count%(ch*2)==0,'invalid PCM sequence')
    else:require(kind==2 and index==count==0,'invalid end marker')
def mux(base,wait=120):
    folder=Path(base).resolve(strict=True)/'.sifac-local-qa'
    meta=folder/'config'
    wait_signal(meta,wait)
    require(folder.resolve()==folder and folder.is_dir(),'wrong QA folder')
    with opened(meta) as f:spec=f.read(200)
    require(len(spec)<200 and spec.startswith(b'QAMV1 '),'QA protocol')
    w,h,rate,bitrate,frames,sr,ch,ab,samples=map(int,spec.split()[1:])
    require(w%2==h%2==0 and 16<=w<=4096 and 16<=h<=4096 and w*h<=4096*2160
            and rate in (30,60) and 1<=frames<=rate*900 and 100000<=bitrate<=100000000
            and sr in (44100,48000) and ch in (1,2) and 16000<=ab<=512000
            and samples==(frames*sr+rate-1)//rate,'unsupported audio or video config')
    yuv=w*h*3//2
    paths=[folder/x for x in ('result','ack')]
    # Keep both original file handles. A cancelled export must never receive a subsequent job's bytes.
    with opened(paths[0],True) as output,opened(paths[1],True) as ack,tempfile.TemporaryDirectory() as d:
        root=Path(d)
        require(all(os.fstat(f.fileno()).st_size==0 for f in (output,ack)),'nonempty return file')
        video,pcm,movie=root/'video.mp4',root/'sound.pcm',root/'mux.mp4'
        ff=['ffmpeg','-hide_banner','-v','error','-nostdin','-n']
        encoder=subprocess.Popen(ff+['-f','rawvideo','-pixel_format','yuv420p','-video_size',f'{w}x{h}',
            '-framerate',str(rate),'-i','pipe:0','-an','-c:v','libx264','-threads','2','-preset','veryfast',
            '-b:v',str(bitrate),'-pix_fmt','yuv420p','-colorspace','bt709','-color_range','tv','-color_trc','bt709',
            '-color_primaries','bt709',str(video)],stdin=subprocess.PIPE)
        v=a=seq=0
        digest=hashlib.sha256()
        try:
            with pcm.open('xb') as sound:
                while True:
                    p=folder/('slot'+str(seq%3))
                    wait_signal(p,60,meta)
                    with opened(p) as stream:
                        order,kind,index,n=struct.unpack('>QBQI',stream.read(21))
                        require(order==seq,'slot skipped or replayed')
                        check_index(kind,index,n,v,a,yuv,ch)
                        data=stream.read(n+1)
                        require(len(data)==n,'partial packet')
                    if kind==0:
                        require(v<frames,'too many frames')
                        encoder.stdin.write(data)
                        v+=1
                    elif kind==1:
                        a+=n//(ch*2)
                        require(a<=samples,'extra samples')
                        sound.write(data)
                    digest.update(data)
                    require(os.path.samestat(os.fstat(ack.fileno()),paths[1].stat(follow_symlinks=False)),'changed session')
                    p.unlink()
                    seq+=1
                    if kind==2:break
            require((v,a)==(frames,samples),'incomplete stream')
            encoder.stdin.close()
            require(encoder.wait(timeout=45)==0,'H.264 failed')
        finally:
            if encoder.poll() is None:
                encoder.kill()
                encoder.wait()
            if not encoder.stdin.closed:encoder.stdin.close()
        subprocess.run(ff+['-i',str(video),'-f','s16le','-ar',str(sr),'-ac',str(ch),'-i',str(pcm),
                         '-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a',str(ab),
                         '-movflags','+faststart',str(movie)],timeout=75,check=True)
        check=inspect_export(movie,dict(seconds=frames/rate),rate,(w,h))
        require(check['count']==frames and check['video']['codec_name']=='h264' and
                int(check['audio']['sample_rate'])==sr,'wrong result')
        with movie.open('rb') as f:
            sha=hashlib.file_digest(f,'sha256')
            f.seek(0)
            shutil.copyfileobj(f,output,1<<20)
        output.flush()
        os.fsync(output.fileno())
        ack.write(struct.pack('>Q',movie.stat().st_size)+sha.digest())
        ack.flush()
        return dict(frames=v,samples=a,rate=rate,width=w,height=h,pcmRate=sr,channels=ch,
                    bytes=movie.stat().st_size,sha256=sha.hexdigest(),source=digest.hexdigest())
