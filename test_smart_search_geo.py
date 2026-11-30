"""Offline, stdlib-only geography and spatial seed contracts."""
import copy
import unittest


def raw(**changes):
    obj = dict(id='123', fullAddress='Москва, Ёлочная улица, 1', ratingData={},
               coordinates=[37.5, 55.7], compositeAddress={'street': 'Ёлочная улица'})
    obj.update(changes)
    return obj


def row(i=123, street='Ёлочная улица', coordinates=None):
    return dict(id=str(i), address=f'Москва, {street}, 1', street=street,
                coordinates=[37.5, 55.7] if coordinates is None else coordinates,
                source_url=f'https://maps.example/org/{i}', checked_at='2026-10-22')


class GeographyTests(unittest.TestCase):
    def test_exact_identity_and_raw_coordinates(self):
        from smart_search import geography_by_identity
        obj = raw()
        before = copy.deepcopy(obj)
        self.assertEqual(geography_by_identity(iter([obj])), {
            ('123', obj['fullAddress']): {'coordinates': [37.5, 55.7], 'street': 'Ёлочная улица'}})
        self.assertEqual(obj, before)

    def test_only_valid_ssr_evidence_is_accepted(self):
        from smart_search import geography_by_identity
        invalid = [None, {}, raw(id=True), raw(id='12x'), raw(fullAddress=None),
                   raw(ratingData=[]), raw(coordinates=None), raw(coordinates='37,55')]
        for coords in ([True, 55], [37, False], [181, 55], [37, 91],
                       [float('nan'), 55], [37, float('inf')], [37], [37, 55, 1],
                       {'lon': 37, 'lat': 55}, ['37', 55], [10**1000, 55]):
            invalid.append(raw(coordinates=coords))
        for obj in invalid:
            with self.subTest(obj=repr(obj)[:100]):
                self.assertEqual(geography_by_identity([obj]), {})
        obj = raw(id=None, businessId=456, coordinates=(-180, 90))
        self.assertEqual(geography_by_identity([obj])[('456', obj['fullAddress'])]['coordinates'], [-180.0, 90.0])
        obj = raw(coordinates=None, displayCoordinates=[37, 55], region={'id': 213})
        self.assertEqual(geography_by_identity([obj]), {})

    def test_street_requires_safe_word_bounded_address_evidence(self):
        from smart_search import geography_by_identity
        for street in (None, '', '   ', 'Ленина', 'Ёлочная улица\n', 'x' * 121,
                       'https://example.org', 'www.example.org', 'Ёлочная\u200b улица'):
            with self.subTest(street=street):
                self.assertEqual(geography_by_identity([raw(compositeAddress={'street': street})]), {})
        for composite in (None, {}, [], 'Ёлочная улица'):
            self.assertEqual(geography_by_identity([raw(compositeAddress=composite)]), {})
        obj = raw(fullAddress='Москва, ЕЛОЧНАЯ-улица, 1')
        self.assertTrue(geography_by_identity([obj]))
        self.assertFalse(geography_by_identity([raw(fullAddress='Москва, Новоёлочная улица, 1')]))
        self.assertFalse(geography_by_identity([raw(fullAddress='Москва, Ёлочная улицами, 1')]))

    def test_street_punctuation_is_not_mistaken_for_url(self):
        from smart_search import geography_by_identity
        obj = raw(fullAddress='Москва, ул Ленина, 1', compositeAddress={'street': 'ул.Ленина'})
        self.assertTrue(geography_by_identity([obj]))
        for street in ('https://example.org', '//example.org', 'www.example.org', 'example.org', 'сайт.рф'):
            obj = raw(fullAddress=f'Москва, {street}, 1', compositeAddress={'street': street})
            self.assertEqual(geography_by_identity([obj]), {})


class SpreadTests(unittest.TestCase):
    def test_spatial_selection_preserves_real_row_provenance(self):
        from smart_search import spread_refinements
        rows = [row(i, f'Ближняя улица {i}', [37 + i * .00001, 55]) for i in range(5)]
        rows += [row(i + 5, f'Дальняя улица {i}', coords) for i, coords in enumerate(
            ([38.7434, 55], [37.5387, 55.9511], [35.5895, 55.5878],
             [35.5895, 54.4122], [37.5387, 54.0489]))]
        before = copy.deepcopy(rows)
        seeds = spread_refinements(iter(rows))
        self.assertEqual(len(seeds), 5)
        self.assertEqual({s['org_id'] for s in seeds}, {'5', '6', '7', '8', '9'})
        for seed in seeds:
            original = next(r for r in rows if r['id'] == seed['org_id'])
            self.assertEqual(seed, dict(org_id=original['id'], address=original['address'],
                refinement=original['street'], coordinates=original['coordinates'],
                source_url=original['source_url'], checked_at=original['checked_at'],
                strategy='spatially_spread'))
        self.assertEqual(rows, before)
        self.assertEqual(seeds, spread_refinements(rows))
        seeds[0]['coordinates'][0] = 0
        self.assertEqual(rows, before)

    def test_invalid_rows_and_normalized_duplicate_streets_are_excluded(self):
        from smart_search import spread_refinements
        good = row()
        duplicate = row(124, 'елочная-УЛИЦА')
        invalid = [None, {}, dict(good, coordinates=[True, 55]),
                   dict(good, coordinates=[37, float('nan')]),
                   dict(good, coordinates=[181, 55]), dict(good, coordinates='37,55'),
                   dict(good, street='Несуществующая улица'), dict(good, street='улиц'),
                   dict(good, id='not-id'), dict(good, street='Ёлочная улица\n')]
        for key in ('source_url', 'checked_at', 'address', 'street', 'id', 'coordinates'):
            invalid.append({k: v for k, v in good.items() if k != key})
        result = spread_refinements(invalid + [good, duplicate])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['org_id'], good['id'])

    def test_limit_is_bounded_and_invalid_types_fail_closed(self):
        from smart_search import spread_refinements
        rows = [row(i, f'Улица {i}') for i in range(8)]
        for limit, count in ((1, 1), (3, 3), (5, 5), (999, 5), (0, 0), (-1, 0),
                             (True, 0), (False, 0), ('5', 0), (2.5, 0), (None, 0), ([], 0)):
            with self.subTest(limit=limit):
                self.assertEqual(len(spread_refinements(rows, limit)), count)
        self.assertEqual(spread_refinements([]), [])

    def test_exact_farthest_centroid_then_max_min_order(self):
        from smart_search import spread_refinements
        rows = [row(i, f'Улица {i}', [lon, 0]) for i, lon in enumerate((-10, 10, 0, -1, 1))]
        self.assertEqual([s['org_id'] for s in spread_refinements(rows)], ['0', '1', '2', '3', '4'])

    def test_identical_coordinate_ties_follow_input_order(self):
        from smart_search import spread_refinements
        rows = [row(i, f'Улица {i}', [180, -90]) for i in range(7)]
        self.assertEqual([s['org_id'] for s in spread_refinements(rows)], ['0', '1', '2', '3', '4'])

    def test_dateline_neighbors_are_near_on_sphere(self):
        from smart_search import spread_refinements
        rows = [row(i, f'Улица {i}', [lon, 0]) for i, lon in enumerate((179, -179, 170, 0))]
        self.assertEqual(spread_refinements(rows, 1)[0]['org_id'], '3')

    def test_all_bad_coordinate_shapes_are_rechecked(self):
        from smart_search import spread_refinements
        for coords in (None, {}, '37,55', [37], [37, 55, 1], [True, 55], [37, False],
                       [181, 55], [37, -91], [float('nan'), 55], [37, float('inf')], ['37', 55]):
            with self.subTest(coords=coords):
                self.assertEqual(spread_refinements([dict(row(), coordinates=coords)]), [])


if __name__ == '__main__':
    unittest.main()
