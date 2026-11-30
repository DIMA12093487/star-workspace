"""TESTONLY complete three-tab dedup contract; no live Google calls."""
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
import maps_reader as maps

HISTORY_ROOT = 'C:/Users/coolf/tguserbot/.private/new-call-leads'
REQUIRED = (
    '20261018-192043/selected.json',
    '20261019-161417/selected.json',
    '20261020-2315-accessible20/selected.json',
    '20261020-local-franchise/selected.json',
)


class HistoryAvailabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, relative, name):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([{'name': name}]), encoding='utf-8')
        return path

    def default_read(self, **kwargs):
        # Redirect only the fixed business root; never touch operational JSON.
        with patch.object(maps.p, 'Path', side_effect=lambda value: self.root if str(value) == HISTORY_ROOT else Path(value)):
            return maps.p.known_from_selected_history(**kwargs)

    def test_missing_root_is_unavailable(self):
        with self.assertRaises(maps.p.Unavailable):
            maps.p.known_from_selected_history(self.root / 'missing')

    def test_default_missing_one_known_batch_is_not_replaced_by_extra(self):
        for i, relative in enumerate(REQUIRED[:-1]):
            self.write(relative, f'TESTONLY required {i}')
        self.write('TESTONLY-extra/selected.json', 'TESTONLY extra')
        with self.assertRaises(maps.p.Unavailable):
            self.default_read()

    def test_default_all_required_and_future_extra_are_joined(self):
        for i, relative in enumerate(REQUIRED):
            self.write(relative, f'TESTONLY required {i}')
        self.write('TESTONLY-extra/selected.json', 'TESTONLY extra')
        self.assertEqual(self.default_read(), {'name:testonly extra'} | {f'name:testonly required {i}' for i in range(4)})

    def test_custom_root_requires_explicit_safe_paths(self):
        self.write('TESTONLY/selected.json', 'TESTONLY issued')
        self.assertIn('name:testonly issued', maps.p.known_from_selected_history(self.root, required_paths=['TESTONLY/selected.json']))
        for bad in ('../selected.json', '/selected.json', 'C:/selected.json', 'TESTONLY/../selected.json', 'TESTONLY\\selected.json', ''):
            with self.subTest(bad=bad), self.assertRaises(maps.p.Unavailable):
                maps.p.known_from_selected_history(self.root, required_paths=[bad])

    def test_production_required_identity_cannot_be_disabled(self):
        self.write('TESTONLY-extra/selected.json', 'TESTONLY extra')
        with self.assertRaises(maps.p.Unavailable):
            self.default_read(required_paths=[])
        with self.assertRaises(maps.p.Unavailable):
            self.default_read(root=HISTORY_ROOT, required_paths=[])

    def test_invalid_additional_json_and_read_failure_are_unavailable(self):
        self.write('TESTONLY/selected.json', 'TESTONLY issued')
        extra = self.write('TESTONLY-extra/selected.json', 'TESTONLY extra')
        extra.write_text('{bad', encoding='utf-8')
        with self.assertRaises(maps.p.Unavailable):
            maps.p.known_from_selected_history(self.root, required_paths=['TESTONLY/selected.json'])
        extra.write_text('[]', encoding='utf-8')
        original = Path.read_text
        def read(path, *args, **kwargs):
            if path == extra:
                raise PermissionError('TESTONLY unreadable batch')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', read), self.assertRaises(maps.p.Unavailable):
            maps.p.known_from_selected_history(self.root, required_paths=['TESTONLY/selected.json'])

    def test_incomplete_directory_scan_is_unavailable(self):
        self.write('TESTONLY/selected.json', 'TESTONLY issued')
        def walk(root, onerror):
            yield str(root / 'TESTONLY'), [], ['selected.json']
            onerror(PermissionError('TESTONLY unreadable directory'))
        with patch.object(maps.p.os, 'walk', walk), self.assertRaises(maps.p.Unavailable):
            maps.p.known_from_selected_history(self.root, required_paths=['TESTONLY/selected.json'])


class DedupScopeTests(unittest.TestCase):
    def test_all_three_tabs_are_required_and_joined_by_headers(self):
        names = ['Заказчики', 'Резерв', 'Архив']
        ranges = [{'range': f"'{name}'!A1:C2", 'values': [
            ['Название', 'Сайт', 'Ссылка ЯК'],
            [f'TESTONLY {name}', f'https://testonly-{i}.example/', f'https://yandex.ru/maps/org/{100+i}/']
        ]} for i, name in enumerate(names)]
        result = maps.p.known_from_value_ranges(ranges)
        for i, name in enumerate(names):
            self.assertIn('name:' + maps.p.norm('TESTONLY ' + name), result)
            self.assertIn('org:' + str(100+i), result)
        for invalid in (ranges[:1], ranges[:2], [ranges[0], ranges[0], ranges[2]], None):
            with self.subTest(invalid=invalid), self.assertRaises(maps.p.Unavailable):
                maps.p.known_from_value_ranges(invalid)
    def test_previous_selected_batches_are_deduplicated_even_when_not_in_sheets(self):
        import tempfile, json
        from pathlib import Path
        with tempfile.TemporaryDirectory(dir='C:/Users/coolf/AppData/Local/hermes/cache/scratch') as tmp:
            root = Path(tmp)
            (root / 'TESTONLY').mkdir()
            path = root / 'TESTONLY/selected.json'
            path.write_text(json.dumps([{'name': 'TESTONLY issued', 'site': 'https://testonly.example/'}]), encoding='utf-8')
            result = maps.p.known_from_selected_history(root, required_paths=['TESTONLY/selected.json'])
            self.assertIn('name:testonly issued', result)
            self.assertIn('site:testonly.example', result)
            path.write_text('{bad', encoding='utf-8')
            with self.assertRaises(maps.p.Unavailable):
                maps.p.known_from_selected_history(root, required_paths=['TESTONLY/selected.json'])


if __name__ == '__main__':
    unittest.main()
