"""TESTONLY offline fixtures. Never write to production .runtime."""
import unittest
from unittest.mock import patch
import public_sources as ps


class PublicSourcesTests(unittest.TestCase):
    def test_official_directory_counts_unique_moscow_cards_only(self):
        card = '''<div class="offices_card offices_card--active"><div class="offices_card__content"><div class="offices_card__name"><a class="offices_card__link" href="/offices/moscow/clinic.php?ID=123">TESTONLY</a></div><div class="offices_card__address"><span>г. Москва, TESTONLY</span></div></div></div>'''
        other = card.replace('/moscow/', '/krasnogorsk/').replace('г. Москва', 'г. Красногорск')
        result = ps.analyze_page('invitro_moscow', card + card + other)
        self.assertEqual(result['status'], 'available_directory')
        self.assertEqual(result['observed_office_links'], 1)
        self.assertEqual(result['duplicate_office_cards'], 1)
        self.assertEqual(result['out_of_scope_cards'], 1)
        self.assertEqual(result['sample_urls'], ['https://www.invitro.ru/offices/moscow/clinic.php?ID=123'])

    def test_museum_is_not_success_even_http_200(self):
        result = ps.analyze_page('2gis_moscow', '<title>2ГИС</title>2ГИС советует обновить браузер https://d-assets.2gis.ru/museum/museum.js')
        self.assertEqual(result['status'], 'browser_gate')
        self.assertEqual(result['observed_office_links'], 0)

    def test_unknown_schema_not_healthy(self):
        self.assertEqual(ps.analyze_page('invitro_moscow', '<title>TESTONLY</title>')['status'], 'no_verified_directory')

    def test_external_links_and_wrong_address_not_counted(self):
        page = '''<div class="offices_card"><a href="https://evil.invalid/offices/moscow/clinic.php?ID=1" class="offices_card__link">TESTONLY</a><div class="offices_card__address">г. Москва</div></div><div class="offices_card"><a href="/offices/moscow/clinic.php?ID=2" class="offices_card__link">TESTONLY</a><div class="offices_card__address">г. Химки</div></div>'''
        r = ps.analyze_page('invitro_moscow', page)
        self.assertEqual(r['observed_office_links'], 0)
        self.assertEqual(r['out_of_scope_cards'], 2)

    def test_exception_is_not_empty_success_or_raw_secret(self):
        def fail(url):
            raise RuntimeError('TESTONLY_SECRET')
        r = ps.diagnose(source_ids=['2gis_moscow'], fetch=fail)
        self.assertEqual(r['counts']['errors'], 1)
        self.assertEqual(r['counts']['available_directories'], 0)
        self.assertNotIn('TESTONLY_SECRET', str(r))
        self.assertEqual(r['leads_emitted'], 0)
        self.assertFalse(r['discovery_enabled'])

    def test_default_sources_are_bounded_and_all_accounted_for(self):
        r = ps.diagnose(fetch=lambda url: '<title>TESTONLY</title>')
        self.assertEqual(r['counts']['requested'], 4)
        self.assertEqual(r['counts']['checked'], 4)
        self.assertEqual(r['counts']['errors'], 4)
        self.assertNotIn('results', r)

    def test_invalid_sources_and_runtime_paths_rejected_before_fetch(self):
        for kwargs in [dict(source_ids=['bad']), dict(source_ids=['2gis_moscow'] * 2), dict(evidence_dir='.runtime/public-sources-TESTONLY')]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ps.diagnose(fetch=lambda url: self.fail('must not fetch'), **kwargs)

    def test_sample_urls_are_capped_without_truncating_counts(self):
        page = ''.join('<div class="offices_card"><a class="offices_card__link" href="/offices/moscow/clinic.php?ID=%s">TESTONLY</a><div class="offices_card__address">г. Москва</div></div>' % n for n in range(1, 8))
        r = ps.analyze_page('invitro_moscow', page)
        self.assertEqual(r['observed_office_links'], 7)
        self.assertEqual(len(r['sample_urls']), 3)

    def test_no_live_network_without_explicit_evidence(self):
        with self.assertRaises(ValueError):
            ps.diagnose()

    def test_source_specific_http_failure_classification(self):
        def fail(url):
            raise RuntimeError('Публичный HTTP статус 401')
        r = ps.diagnose(source_ids=['smclinic'], fetch=fail)
        self.assertEqual(r['sources'][0]['status'], 'http_error')
        self.assertEqual(r['sources'][0]['http_status'], 401)


if __name__ == '__main__':
    unittest.main()
