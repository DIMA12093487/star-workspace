# Тестовые точки на manual-карточке (РепуСтар): 5 вымышленных филиалов с разными
# рейтингами для проверки рассылки. Ключи точек — point_key + '#N'; сервер и
# список рассылки должны принимать точечные ключи как ту же карточку.
import json
import tempfile
import unittest
from pathlib import Path

from lead_workspace import LeadWorkspace


class ManualTestPointsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.workspace=LeadWorkspace(Path(self.tmp.name)/'lead-workspace.sqlite3')
        lead=self.workspace.create_manual(dict(
            name='РепуСтар — тест',
            channels={'vk':['https://vk.ru/hauntaholix']},
        ))
        self.lead_id=lead['id']
        self.point_key=lead['point_key']

    def tearDown(self):
        self.tmp.cleanup()

    def lead(self):
        return self.workspace.get(self.lead_id)

    def test_add_points_creates_occurrences_with_ratings(self):
        points=[dict(rating=4.7,reviews=4),dict(rating=3.5,reviews=40),dict(rating=4.1,reviews=11),
                dict(rating=3.1,reviews=134),dict(rating=4.5,reviews=20)]
        self.workspace.add_manual_test_points(self.lead_id,points)
        lead=self.lead()
        occurrences=lead['occurrences']
        self.assertEqual(len(occurrences),6)  # базовая + 5 точек
        ratings=[occ['facts'].get('rating') for occ in occurrences[1:]]
        self.assertEqual(ratings,[4.7,3.5,4.1,3.1,4.5])
        reviews=[occ['facts'].get('reviews') for occ in occurrences[1:]]
        self.assertEqual(reviews,[4,40,11,134,20])

    def test_point_keys_are_unique_suffixes(self):
        points=[dict(rating=4.7,reviews=4),dict(rating=3.5,reviews=40)]
        self.workspace.add_manual_test_points(self.lead_id,points)
        lead=self.lead()
        keys=[occ['facts'].get('key') for occ in lead['occurrences']]
        self.assertEqual(len(set(keys)),len(keys))
        for n in (2,3):
            self.assertIn(f'{self.point_key}#{n}',keys)

    def test_unknown_lead_rejected(self):
        with self.assertRaises(KeyError):
            self.workspace.add_manual_test_points('нет-такого', [dict(rating=4.7,reviews=4)])

    def test_point_key_matches(self):
        from lead_workspace import point_key_matches
        self.assertTrue(point_key_matches('manual:repustar-test','manual:repustar-test'))
        self.assertTrue(point_key_matches('manual:repustar-test','manual:repustar-test#3'))
        self.assertFalse(point_key_matches('manual:repustar-test','manual:repustar-testX'))
        self.assertFalse(point_key_matches('manual:repustar-test',None))

    def test_point_names_are_distinguishable(self):
        self.workspace.add_manual_test_points(self.lead_id,[dict(rating=4.7,reviews=4)])
        lead=self.lead()
        self.assertEqual(lead['occurrences'][1]['facts'].get('name'),'РепуСтар — тест 2')

    def test_points_keep_test_flag_and_channels(self):
        self.workspace.add_manual_test_points(self.lead_id,[dict(rating=4.7,reviews=4)])
        lead=self.lead()
        facts=lead['occurrences'][1]['facts']
        self.assertTrue(facts.get('is_test'))
        self.assertEqual(facts.get('vk'),['https://vk.ru/hauntaholix'])


if __name__=='__main__':
    unittest.main()
