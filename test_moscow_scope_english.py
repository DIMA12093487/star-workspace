"""Offline regression for public Yandex English city components."""
import unittest
from moscow_scope import is_in_scope


class EnglishMoscowScope(unittest.TestCase):
    def test_actual_saved_rejections_are_moscow(self):
        for address in ('Moscow, Suschyovskaya Street, 12с1','Moscow, Arbat Street, 10','Russia, Moscow, Kutuzovsky Avenue, 24'):
            with self.subTest(address=address):self.assertTrue(is_in_scope(address,'Москва',False))

    def test_region_requires_explicit_switch_and_city_component(self):
        self.assertFalse(is_in_scope('Moscow Oblast, Khimki, Sovetskaya Street, 1','Москва',False))
        self.assertTrue(is_in_scope('Moscow Oblast, Khimki, Sovetskaya Street, 1','Москва',True))
        for address in ('Moscow Street, New York, 1','New Moscow, 1','Saint Petersburg, Moskovsky Avenue, 1'):
            self.assertFalse(is_in_scope(address,'Москва',True))


if __name__=='__main__':unittest.main()
