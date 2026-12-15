package org.example.frameprobe;

import java.io.*;
import java.nio.*;
import java.util.Arrays;
import java.util.concurrent.*;

// Test-only source. Each frame has an 8-bit counter at the top and a stripe at the bottom.
public final class SyntheticProducer {
    static final String AVC = "video/avc";
    static final class Config {
        final int width, height, fps, videoFrames, sampleRate, audioFrames;
        final int videoBitrate=5000000, channels=2, audioBitrate=160000;
        final String mime=AVC;
        Config(int mode) {
            if (mode != 1 && mode != 2) throw new IllegalArgumentException();
            width=mode==1?1280:1920;
            height=mode==1?720:1080;
            fps=mode==1?30:60;
            videoFrames=mode==1?60:61;
            sampleRate=mode==1?48000:44100;
            audioFrames=(videoFrames*sampleRate+fps-1)/fps;
        }
    }
    static final class Packet {
        final boolean audio;
        final long index;
        final int count;
        final byte[] bytes;
        Packet(boolean a, int i, int n, byte[] b) {
            audio=a; index=i; count=n; bytes=b;
        }
    }
    final File output, partial;
    final Config config;
    private final boolean combining=false;
    private boolean muxesAudio() { return true; }
    private final Object guard=new Object();
    private boolean finishing;
    private volatile boolean cancelled;
    private final ArrayBlockingQueue<Packet> queue=new ArrayBlockingQueue<>(3);
    private final ArrayBlockingQueue<byte[]> videoPool=new ArrayBlockingQueue<>(3);
    private final ArrayBlockingQueue<byte[]> audioPool=new ArrayBlockingQueue<>(3);

    SyntheticProducer(File base, int mode) throws IOException {
        config=new Config(mode);
        if (!base.mkdir()) throw new IOException("Expected a fresh directory");
        output=new File(base,"probe.mp4");
        partial=new File(base,"probe.partial");
        for (int i=0; i<3; i++) {
            videoPool.add(new byte[config.width*config.height*3/2]);
            audioPool.add(new byte[4096*config.channels*2]);
        }
    }
    private void checkCancelled() throws IOException {
        if (cancelled) throw new IOException("Cancelled");
    }
    void run() throws Exception {
        FutureTask<Void> worker=new FutureTask<>(()->{ handoff(); return null; });
        Thread sender=new Thread(worker,"slot-writer");
        sender.setDaemon(true);
        sender.start();
        try {
            int w=config.width, h=config.height, sample=0, sr=config.sampleRate;
            for(int f=0; f<config.videoFrames; f++) {
                byte[] b=videoPool.poll(35,TimeUnit.SECONDS);
                if (b==null) throw new IOException("No video buffer");
                Arrays.fill(b,(byte)128);
                for (int bit=0; bit<8; bit++)
                    for (int y=0; y<64; y++)
                        Arrays.fill(b,y*w+bit*64,y*w+bit*64+64,(byte)((f&(1<<bit))!=0?216:32));
                Arrays.fill(b,w*(h-32),w*h,(byte)176);
                submit(new Packet(false,f,b.length,b));
                int end=((f+1)*sr+config.fps-1)/config.fps;
                byte[] a=audioPool.poll(35,TimeUnit.SECONDS);
                if (a==null) throw new IOException("No PCM buffer");
                ByteBuffer pcm=ByteBuffer.wrap(a).order(ByteOrder.LITTLE_ENDIAN);
                for (int i=sample; i<end; i++) {
                    short v=(short)(i<sr/4?0:14000*Math.sin(i*Math.PI*2*880/sr));
                    for(int c=0; c<config.channels; c++) pcm.putShort(v);
                }
                submit(new Packet(true,sample,pcm.position(),a));
                sample=end;
            }
            synchronized (guard) { finishing=true; }
            worker.get(150,TimeUnit.SECONDS);
            if (!partial.renameTo(output)) throw new IOException("Publish failed");
        } catch (Exception e) {
            cancelled=true;
            if (worker.isDone()) worker.get();
            worker.cancel(true);
            throw e;
        }
    }
    private void submit(Packet p) throws Exception {
        if (!queue.offer(p,35,TimeUnit.SECONDS)) throw new IOException("Queue timeout");
    }
    public static void main(String[] args) throws Exception {
        new SyntheticProducer(new File(args[0]),Integer.parseInt(args[1])).run();
    }
    // Disposable Redroid lab only. No sockets or public storage. The app owns every file in this directory.
    private void waitUntil(java.util.function.BooleanSupplier ready, long milliseconds) throws Exception {
        long start=System.nanoTime();
        while(!ready.getAsBoolean()) {
            checkCancelled();
            if(TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-start)>=milliseconds)
                throw new IOException("Local QA encoder did not respond");
            Thread.sleep(4);
        }
        checkCancelled();
    }
    private void handoff() throws Exception {
        if(!muxesAudio() || combining || !AVC.equals(config.mime) || (config.fps!=30 && config.fps!=60))
            throw new IOException("Local QA requires a single H.264 clip with sound at 30 or 60 FPS");
        File dir=new File(output.getParentFile(),".sifac-local-qa");
        if(!dir.mkdir()) throw new IOException("No fresh local encoder folder");
        File done=new File(dir,"ack"), movie=new File(dir,"result"), ready=new File(dir,"config");
        File temp=new File(dir,"writing");
        long sent=0;
        try {
            if(!movie.createNewFile() || !done.createNewFile()) throw new IOException("Could not reserve encoder files");
            String spec="QAMV1 "+config.width+" "+config.height+" "+config.fps+" "+config.videoBitrate+" "+
                config.videoFrames+" "+config.sampleRate+" "+config.channels+" "+config.audioBitrate+" "+config.audioFrames+"\n";
            try (FileOutputStream os=new FileOutputStream(temp)) {
                os.write(spec.getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            }
            if(!temp.renameTo(ready)) throw new IOException("Configuration handoff failed");
            for(;;) {
                checkCancelled();
                File slot=new File(dir,"slot"+(sent%3));
                waitUntil(()->!slot.exists(),30000);
                Packet p=queue.poll(5,TimeUnit.MILLISECONDS);
                if(p==null) {
                    synchronized(guard){ if(!finishing || !queue.isEmpty()) continue; }
                }
                try(java.io.DataOutputStream os=new java.io.DataOutputStream(new FileOutputStream(temp))) {
                    os.writeLong(sent);
                    os.writeByte(p==null?2:(p.audio?1:0));
                    os.writeLong(p==null?0:p.index);
                    os.writeInt(p==null?0:p.count);
                    if(p!=null) os.write(p.bytes,0,p.count);
                } finally {
                    if(p!=null) (p.audio?audioPool:videoPool).add(p.bytes);
                }
                if(!temp.renameTo(slot)) throw new IOException("Frame handoff failed");
                sent++;
                if(p==null) break;
            }
            waitUntil(()->done.length()==40,120000);
            byte[] expected=new byte[32];
            try(java.io.DataInputStream in=new java.io.DataInputStream(new java.io.FileInputStream(done))) {
                if(in.readLong()!=movie.length() || movie.length()<512) throw new IOException("Wrong MP4 length");
                in.readFully(expected);
            }
            java.security.MessageDigest hash=java.security.MessageDigest.getInstance("SHA-256");
            try(java.io.InputStream in=new java.io.FileInputStream(movie)) {
                byte[] buf=new byte[65536];
                for(int count;(count=in.read(buf))!=-1;) {checkCancelled(); hash.update(buf,0,count);}
            }
            if(!java.security.MessageDigest.isEqual(expected,hash.digest()) || !movie.renameTo(partial))
                throw new IOException("Bad local encoder result");
        } finally {
            for(String leaf:new String[]{"config","writing","ack","result","slot0","slot1","slot2"}) new File(dir,leaf).delete();
            dir.delete();
        }
    }
}
