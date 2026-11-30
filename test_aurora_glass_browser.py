"""Aurora/glass real-shell regression; all writes blocked, no live search."""
import unittest
from pathlib import Path
import test_ice_blue_theme_browser as theme

ROOT = Path(__file__).resolve().parent


class AuroraGlass(theme.IceBlueTheme):
    def setUp(self):
        theme.STAGE = ROOT / '.staging/aurora-glass/web/leads-workspace.css'
        theme.EVIDENCE = ROOT / '.staging/aurora-glass/evidence'
        super().setUp()

    def test_01_unified_dark_blue_palette_every_provider_and_shell(self):
        p = self.p
        for route, surface in [('', '#settings'), ('#/mailings', '.lw-filters'), ('#/connections', '.aw-card')]:
            p.goto(self.url + route)
            p.locator(surface).first.wait_for()
            self.assertEqual(self.style(surface)['backgroundColor'], 'rgba(16, 29, 48, 0.76)')
            self.assertIn('blur(16px)', p.locator(surface).first.evaluate('e=>getComputedStyle(e).backdropFilter'))
            self.assertEqual(self.style(surface)['transform'], 'none')
            for pseudo, seconds in [('::before', '18s'), ('::after', '25s')]:
                state = self.style('body', pseudo)
                self.assertEqual(state['animationDuration'], seconds)
                self.assertEqual(state['pointerEvents'], 'none')
                self.assertEqual(p.locator('body').evaluate('(e,p)=>getComputedStyle(e,p).animationIterationCount', pseudo), 'infinite')
            # Advance CSS animations rather than sleeping through the full loop.
            p.evaluate('document.getAnimations().forEach(a=>a.pause())')
            p.evaluate('document.getAnimations().forEach(a=>a.currentTime=0)')
            first = self.style('body', '::before')['transform']
            p.evaluate('document.getAnimations().forEach(a=>a.currentTime=6000)')
            self.assertNotEqual(first, self.style('body', '::before')['transform'])
            p.evaluate('document.getAnimations().forEach(a=>a.currentTime=18000)')
            self.assertEqual(first, self.style('body', '::before')['transform'])
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])


if __name__ == '__main__':
    unittest.main()
