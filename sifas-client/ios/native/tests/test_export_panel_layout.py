"""Exercise the UIKit panel's sizing math on a host without a UIKit runtime."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class ExportPanel(unittest.TestCase):
    def test_resizing(self):
        text = (Path(__file__).resolve().parents[1] / 'SIFASMVExportSession.mm').read_text()
        start = text.index('static CGFloat ELMVSheetWidth(')
        end = text.index('- (instancetype)initWithPresenter:', start)
        layout = text[start:end].replace('- (void)layoutSubviews {', 'void layoutSubviews() {')
        layout = layout.replace('[super layoutSubviews];', '')
        panel = text[end:text.index('- (void)dealloc',end)]
        self.assertNotIn('preferredWidth', panel)
        self.assertIn('scroll.frameLayoutGuide.widthAnchor constant:-32', panel)
        self.assertIn('[self.sheet addSubview:self.sheetClose]',panel)
        self.assertIn('[self.sheet addSubview:scroll]',panel)
        self.assertIn('self.sheetClose addTarget:self action:@selector(close)',panel)
        code = """
#include <algorithm>
#include <cassert>
#include <cmath>
using CGFloat=double;
#define MAX std::max
#define MIN std::min
struct CGRect { double x,y,w,h; };
struct Insets { double left,top,right,bottom; };
CGRect CGRectMake(double x,double y,double w,double h){return {x,y,w,h};}
CGRect UIEdgeInsetsInsetRect(CGRect r,Insets i){
    return {r.x+i.left,r.y+i.top,r.w-i.left-i.right,r.h-i.top-i.bottom};
}
double CGRectGetWidth(CGRect r){return r.w;}
double CGRectGetHeight(CGRect r){return r.h;}
double CGRectGetMidX(CGRect r){return r.x+r.w/2;}
double CGRectGetMinY(CGRect r){return r.y;}
struct View {CGRect frame;};
struct Panel{CGRect bounds;Insets safeAreaInsets;View sheet,sheetTitle,sheetClose,scroll;} self;
""" + layout + """
int main(){
    for (int w : {1874,1024,844,568,430,390,375,320,1920,700,0,1874}){
        for(int pad : {0,1}){
            self.bounds={0,0,double(w),w>500?390.:810.};
            self.safeAreaInsets=pad&&w>500?Insets{50,12,28,20}:Insets{0,0,0,0};
            layoutSubviews();
            auto a=self.sheet.frame,b=self.scroll.frame;
            auto safe=UIEdgeInsetsInsetRect(self.bounds,self.safeAreaInsets);
            assert(std::abs(CGRectGetMidX(a)-CGRectGetMidX(safe))<.01);
            assert(a.x>=safe.x && a.x+a.w<=safe.x+safe.w+.01);
            assert(a.y>=safe.y && a.y+a.h<=safe.y+safe.h+.01);
            assert(b.w==a.w && b.y+b.h==a.h && b.y>=self.sheetClose.frame.h);
            if(w>=844)assert(b.w==680 && b.w-32==648);
            if(w>=320)assert(b.w-32>=262 && self.sheetClose.frame.w==88);
            if(w==0)assert(b.w==0);
        }
    }
}
"""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'export-panel'
            subprocess.run(['c++','-std=c++17','-x','c++','-','-o',exe], input=code,text=True,check=True)
            subprocess.run([exe],check=True)
