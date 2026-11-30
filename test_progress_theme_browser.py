"""Regression: provider branding must not recolor shared progress bars."""
import io
import unittest
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent

class ProgressTheme(unittest.TestCase):
    def test_progress_fill_is_shared_blue_for_every_provider(self):
        styles = '\n'.join((ROOT / 'web' / name).read_text(encoding='utf-8') for name in ('simple-parser.css', 'leads-workspace.css'))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            try:
                page = browser.new_page(viewport={'width':640,'height':200}, device_scale_factor=1)
                for provider in ('google','yandex','2gis'):
                    page.set_content(f'<style>{styles}</style><body data-provider="{provider}"><progress value="50" max="100" style="position:fixed;left:20px;top:20px;width:400px;height:20px;appearance:none;margin:0"></progress></body>')
                    page.wait_for_timeout(100)
                    image = Image.open(io.BytesIO(page.locator('progress').screenshot())).convert('RGB')
                    color = image.getpixel((50,10))
                    self.assertEqual(color, (120,183,255), (provider,color))
            finally:
                browser.close()

if __name__ == '__main__':
    unittest.main()
