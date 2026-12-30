// Exercise the Apple data tables without the Unity process or renderer.
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <iterator>
#include <limits>
#include "../render/d88/mv_brow.h"
#include "../render/d88/mv_glint.h"
#define MV_CONTACT_BLOB SIFAC_RENDER_DIR "data/mv_contact.bin"
#include "../render/d88/mv_contact.h"

template<class Row, size_t N> void verify(const Row (&rows)[N]) {
    // Missing songs, first and last rows, repeated IDs and gaps.
    for(int live=92999;live<=95000;++live) {
        auto *expected=rows;
        while(expected!=std::end(rows)&&expected->live<live)++expected;
        assert(mvrows::first(rows,live)==expected);
    }
}

static void contacts() {
    using namespace mvcontact;
    mvrows::Selection<count> picked;
    const int one=scale(1,1,1);
    assert(one>=0);
    auto check=[&](int song){
        picked.select(windows,song);
        auto *entry=picked.begin();
        for(size_t k=0;k<count;++k)if(windows[k].live==song) {
            assert(entry!=picked.end() && *entry==k);
            ++entry;
        }
        assert(entry==picked.end());
    };
    for(size_t k=0;k<count;++k) {
        const Window &w=windows[k];
        check(w.live);check(w.live);check(0);check(w.live);
        double from=std::max(0,w.first),last=w.first+w.size-1;
        Q a{},b{};
        for(double t:{from-1,from,from+.25,last,last+1}){
            const auto f=frame(k,t,one,one);
            for(int j=0;j<12;++j) {
                bool valid=f.sample(j,a,b);
                assert(valid==inside(w,w.live,t));
                if(valid)assert(std::isfinite(dot(a,a)) && std::isfinite(dot(b,b)));
            }
            assert(!f.sample(-1,a,b)&&!f.sample(12,a,b));
        }
        assert(!frame(count,from,one,one).sample(0,a,b));
        assert(!frame(k,from,-1,one).sample(0,a,b));
        assert(!frame(k,NAN,one,one).sample(0,a,b));
    }
}

static void clearance() {
    using namespace mvbrow;
    Point faces[]={{0,.007f,0},{0,.002f,0},{0,.003f,0},
                   {0,.007f,0},{0,.004f,0},{.005f,.008f,0}};
    unsigned char brows[]={1,0,0}, lids[]={0,1,1};
    Clearance gap;
    assert(measure(gap,3,faces,faces,2,brows,lids)==1);
    for(float fall:{-.0001f,-.01f,0.f,.01f}) {
        Point motion[]={{0,fall,.002f},{},{}};
        assert(guard(gap,faces,motion)==1);
        const float gain=fall<0 ? std::min(1.f,(.007f-.004f-.0015f)/-fall) : 1.f;
        assert(motion[0].y==gain*fall && motion[0].z==gain*.002f);
    }
    assert(measure(gap,3,faces,faces,0,brows,lids)==-1);
    assert(measure(gap,3,faces,faces,2,brows,brows)==-2);
    faces[4].y=std::numeric_limits<float>::infinity();
    assert(measure(gap,3,faces,faces,2,brows,lids)==-4);
    faces[0].x=faces[3].x=1;
    assert(measure(gap,3,faces,faces,2,brows,lids)==-5);
}

int main() {
    verify(mvbrow::lanes);verify(mvbrow::plainCues);
    verify(mvglint::lids);verify(mvglint::cues);
    contacts();clearance();
    std::printf("PASS: 4 sorted tables, 2002 song IDs, %zu unsorted contact windows, shared brow clearance\n",mvcontact::count);
}
