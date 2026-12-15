package org.example.frameprobe;

import android.app.Activity;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.os.Bundle;
import android.util.Log;
import java.io.File;
import java.io.IOException;

public final class MainActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        final int mode=getIntent().getIntExtra("mode",0);
        new Thread(()->{
            try {
                File base=new File(getFilesDir(),"case"+mode);
                SyntheticProducer producer=new SyntheticProducer(base,mode);
                producer.run();
                verify(producer);
                if (!new File(base,"verified").createNewFile()) throw new IOException();
                Log.i("FrameProbe","verified case "+mode);
            } catch (Exception e) {
                Log.e("FrameProbe","probe failed",e);
            }
        },"pattern").start();
    }

    private static void verify(SyntheticProducer p) throws Exception {
        MediaExtractor extractor=new MediaExtractor();
        try {
            extractor.setDataSource(p.output.getAbsolutePath());
            int video=-1, audio=-1;
            SyntheticProducer.Config c=p.config;
            for (int i=0; i<extractor.getTrackCount(); i++) {
                MediaFormat f=extractor.getTrackFormat(i);
                String mime=f.getString(MediaFormat.KEY_MIME);
                if ("video/avc".equals(mime) && f.getInteger(MediaFormat.KEY_WIDTH)==c.width &&
                        f.getInteger(MediaFormat.KEY_HEIGHT)==c.height) video=i;
                if ("audio/mp4a-latm".equals(mime) && f.getInteger(MediaFormat.KEY_SAMPLE_RATE)==c.sampleRate &&
                        f.getInteger(MediaFormat.KEY_CHANNEL_COUNT)==c.channels) audio=i;
            }
            if (video<0 || audio<0 || extractor.getTrackCount()!=2) throw new IOException("Track layout");
            extractor.selectTrack(video);
            extractor.selectTrack(audio);
            int frames=0, chunks=0;
            while (extractor.getSampleTrackIndex()>=0) {
                if (extractor.getSampleTrackIndex()==video) frames++; else chunks++;
                if (!extractor.advance()) break;
            }
            if (frames!=c.videoFrames || chunks==0) throw new IOException("Missing samples");
        } finally { extractor.release(); }
    }
}
