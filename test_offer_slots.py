"""Тесты движка слотов персональных офферов (offer_slots.render_template)."""
import datetime as dt
import unittest

from offer_slots import render_template


def facts():
    return {
        'name': 'РепуСтар',
        'city': 'Москва',
        'category': 'мебель',
        'website': 'https://repustar.pro',
        'vk': 'https://vk.ru/repustar',
        'telegram': '',
        'whatsapp': '',
        'points': [
            {'address': 'ул. Ленина, 5', 'rating': 4.6, 'reviews': 120},
            {'address': 'пр. Мира, 12', 'rating': 2.9, 'reviews': 40},
            {'address': 'ул. Полевая, 3', 'rating': 3.2, 'reviews': 11},
            {'address': 'ш. Энтузиастов, 8', 'rating': 4.1, 'reviews': 7},
        ],
    }


class Slots(unittest.TestCase):
    def test_company_slots(self):
        out = render_template('Привет, [название] из [город], ниша [ниша]', facts())
        self.assertEqual(out, 'Привет, РепуСтар из Москва, ниша мебель')

    def test_points_count(self):
        self.assertEqual(render_template('[точек] точек', facts()), '4 точек')

    def test_main_point(self):
        out = render_template('[адрес] — [рейтинг], [отзывы] отз.', facts())
        self.assertEqual(out, 'ул. Ленина, 5 — 4.6, 120 отз.')

    def test_worst_and_best(self):
        out = render_template('худшая: [худшая]; лучшая: [лучшей]', facts())
        self.assertEqual(out, 'худшая: пр. Мира, 12 — 2.9; лучшая: ул. Ленина, 5 — 4.6')

    def test_bad_points_threshold_default(self):
        out = render_template('проблемы: [плохие]', facts())
        self.assertEqual(out, 'проблемы: пр. Мира, 12 — 2.9, ул. Полевая, 3 — 3.2')

    def test_bad_points_threshold_custom(self):
        out = render_template('проблемы: [плохие]', facts(), threshold=4.2)
        self.assertEqual(out, 'проблемы: пр. Мира, 12 — 2.9, ул. Полевая, 3 — 3.2, ш. Энтузиастов, 8 — 4.1')

    def test_bad_points_limit_n(self):
        out = render_template('топ-1: [плохие 1]', facts())
        self.assertEqual(out, 'топ-1: пр. Мира, 12 — 2.9')

    def test_contacts(self):
        out = render_template('сайт: [сайт], vk: [vk], tg: [telegram]', facts())
        self.assertEqual(out, 'сайт: https://repustar.pro, vk: https://vk.ru/repustar, tg:')

    def test_date_slot(self):
        out = render_template('на [дата]', facts(), today=dt.datetime(2026, 12, 5))
        self.assertEqual(out, 'на 05.12.2026')

    def test_unknown_slot_kept(self):
        out = render_template('видно [конкуренты] тут', facts())
        self.assertEqual(out, 'видно [конкуренты] тут')

    def test_missing_data_slot_removed_and_cleaned(self):
        f = facts()
        f['website'] = ''
        f['points'] = [{'address': 'ул. Ленина, 5', 'rating': 4.6, 'reviews': 120}]
        out = render_template('Заглянул на [сайт] , увидел [плохие] точки', f)
        self.assertEqual(out, 'Заглянул на, увидел точки')

    def test_no_bad_points_when_all_good(self):
        f = facts()
        f['points'] = [{'address': 'ул. Ленина, 5', 'rating': 4.8, 'reviews': 10}]
        self.assertEqual(render_template('минусы: [плохие]', f), 'минусы:')

    def test_point_without_address_shows_rating_only(self):
        f = facts()
        f['points'] = [{'address': '', 'rating': 2.9, 'reviews': 4}]
        self.assertEqual(render_template('слабое место: [худшая]', f), 'слабое место: 2.9')


if __name__ == '__main__':
    unittest.main()
