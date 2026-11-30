"""Offline URL contract: Russian Yandex cards, unchanged third parties."""
import unittest
from unittest.mock import patch
from contextlib import nullcontext
from urllib.parse import urlparse,parse_qs
import maps_reader as m


class YandexLanguageTests(unittest.TestCase):
    def test_search_and_redirect_domains_request_russian(self):
        for domain in ('yandex.ru','yandex.com'):
            reader=m.SafeHTTP()
            with patch.object(reader,'_hop',side_effect=lambda url,*args:(None,url)),patch.object(m._MAPS_PACING,'slot',side_effect=lambda *args:nullcontext()):
                result=reader.get('https://'+domain+'/maps/213/moscow/search/x/?page=2&lang=en&text=a%26b')
            query=parse_qs(urlparse(result).query)
            self.assertEqual(query['lang'],['ru'])
            self.assertEqual(query['page'],['2'])
            self.assertEqual(query['text'],['a&b'])

    def test_official_business_website_is_unchanged(self):
        reader=m.SafeHTTP();url='https://example.com/contacts?lang=en&x=1'
        with patch.object(reader,'_hop',side_effect=lambda url,*args:(None,url)):
            self.assertEqual(reader.get(url),url)


if __name__=='__main__':unittest.main()
