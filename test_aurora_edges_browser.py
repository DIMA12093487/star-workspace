"""Real-shell aurora overscan regression. Fixture APIs, never production writes."""
import unittest
from pathlib import Path
import test_ice_blue_theme_browser as theme
ROOT=Path(__file__).resolve().parent
class AuroraEdges(theme.IceBlueTheme):
    def setUp(self):
        theme.STAGE=ROOT/'web/leads-workspace.css'
        theme.EVIDENCE=ROOT/'.staging/aurora-edges/evidence'
        super().setUp()
    def test_aurora_covers_all_edges_through_entire_motion(self):
        p=self.p;p.goto(self.url+'#/connections?provider=whatsapp');p.locator('.aw-card').first.wait_for()
        report=[]
        for width,height in [(320,850),(390,844),(1280,473),(1440,1000),(2560,1440)]:
            p.set_viewport_size({'width':width,'height':height})
            for moment in (0,3000,6000,9000,12000,18000,24000):
                p.evaluate('(t)=>document.getAnimations().forEach(a=>{a.pause();a.currentTime=t})',moment)
                for pseudo in ('::before','::after'):
                    result=p.locator('body').evaluate('''(e,pseudo)=>{
                        const s=getComputedStyle(e,pseudo),w=parseFloat(s.width),h=parseFloat(s.height),l=parseFloat(s.left),t=parseFloat(s.top);
                        const [ox,oy]=s.transformOrigin.split(' ').map(parseFloat);
                        const inverse=new DOMMatrix().translate(l+ox,t+oy).multiply(new DOMMatrix(s.transform)).translate(-ox,-oy).inverse();
                        const corners=[[0,0],[innerWidth,0],[0,innerHeight],[innerWidth,innerHeight]].map(([x,y])=>new DOMPoint(x,y).matrixTransform(inverse));
                        return {covers:corners.every(p=>p.x>=0&&p.y>=0&&p.x<=w&&p.y<=h),pointer:s.pointerEvents,mask:s.maskImage,z:s.zIndex};
                    }''',pseudo)
                    self.assertTrue(result['covers'],(width,height,moment,pseudo,result))
                    self.assertEqual(result['pointer'],'none');self.assertEqual(result['z'],'-1');self.assertNotEqual(result['mask'],'none')
                self.assertTrue(p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            p.screenshot(path=str(theme.EVIDENCE/f'connections-{width}.png'))
            report.append((width,height))
        p.emulate_media(reduced_motion='reduce')
        for pseudo in ('::before','::after'):self.assertEqual(self.style('body',pseudo)['animationName'],'none')
        p.emulate_media(media='print')
        for pseudo in ('::before','::after'):self.assertEqual(p.locator('body').evaluate('(e,p)=>getComputedStyle(e,p).display',pseudo),'none')
        self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
        print('Aurora viewport/motion coverage:',report)
if __name__=='__main__':unittest.main()
