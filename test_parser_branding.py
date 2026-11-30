"""Offline branding regression; no accounts or network."""
from pathlib import Path
import re
import unittest

class ParserBranding(unittest.TestCase):
    def test_main_header_and_browser_title_use_exact_requested_name(self):
        html=(Path(__file__).resolve().parent/'web/simple-parser.html').read_text(encoding='utf-8')
        self.assertEqual(re.search(r'<title>(.*?)</title>',html).group(1),'Я. Карты Парсер · Star WorkSpace')
        self.assertEqual(re.search(r'<h1>(.*?)</h1>',html).group(1),'Я. Карты Парсер')

if __name__=='__main__':unittest.main()
