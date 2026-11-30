"""Offline tests: real saved DOM; synthetic fixtures explicitly labelled below."""
import unittest
from pathlib import Path
import importlib.util

ROOT = Path(__file__).resolve().parent
CAPTURE = ROOT / '.runtime/evidence/2gis-manual-1794184362225225600'

class CaptureTests(unittest.TestCase):
    def test_fresh_observed_pagination_and_default_branch_minimum(self):
        import dgis_reader as d
        html = (CAPTURE/'fresh-search.html').read_text(encoding='utf8')
        self.assertEqual(len(d.parse_search(html)), 12)
        seeds = d.search_urls(settings())
        links = [d.urljoin(d.BASE, a['href']) for a in d.document(html).select('a[href]') if '/page/' in a['href']]
        self.assertEqual(len(links), 6)
        self.assertTrue(all(d.search_url_allowed(u, seeds) for u in links))
        self.assertFalse(d.search_url_allowed(seeds[0]+'/page/0', seeds))
        row = d.parse_detail((CAPTURE/'detail-1.html').read_text(encoding='utf8'), d.firm('/moscow/firm/4504128908747713'))
        self.assertEqual(row['branches_observed_min'], 1)
        self.assertFalse(row['branches_exact'])
        for kw, reason in [(dict(branches_enabled=True), None), (dict(branches_enabled=True, branches_min=2), 'branch_count_unverified'), (dict(hide_networks=True), 'branch_count_unverified'), (dict(branches_enabled=True, branches_max=1), 'branch_count_unverified')]:
            with self.subTest(kw=kw): self.assertEqual(d.rejection(row, settings(**kw)), reason)

    def test_real_capture_exact_ids_and_written_reviews(self):
        self.assertIsNotNone(importlib.util.find_spec('dgis_reader'), '2GIS reader not implemented')
        import dgis_reader as d
        rows = d.parse_search((CAPTURE / 'search-1.html').read_text(encoding='utf8'))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]['key'], '2gis:4504128908747713')
        self.assertEqual(rows[0]['rating'], 4.8)
        self.assertEqual(rows[0]['ratings_count'], 841)
        self.assertIsNone(rows[0]['reviews'])
        row = d.parse_detail((CAPTURE / 'detail-1.html').read_text(encoding='utf8'), rows[0])
        self.assertEqual(row['name'], 'Hoff')
        self.assertEqual(row['rating'], 4.8)
        self.assertEqual(row['reviews'], 629)
        self.assertEqual(row['ratings_count'], 841)
        self.assertIn('info@hoff.ru', row['emails'])
        self.assertIn('https://t.me/hoff_inspiration', row['telegram'])
        self.assertEqual(row['phones'], [])
        self.assertIsNone(row['branches'])
        self.assertEqual(row['branches_total'], 26)
        self.assertIn('Москва', row['address'])
        self.assertNotIn('org_id', row)

# Synthetic fixtures below test contracts, not evidence of live availability.
def settings(**kw):
    import maps_reader as m
    return m.validate_settings(dict(city='Москва', query='Мебель', limit=2,
        rating_enabled=False, reviews_enabled=False, branches_enabled=False,
        site_enabled=False) | kw)

class FilterTests(unittest.TestCase):
    def test_domain_labelled_official_sites_are_not_lost_or_replaced_by_secondary(self):
        import dgis_reader as d
        # Synthetic markup; domain captions observed on public Maria 2GIS page.
        html = synthetic_detail(1).replace('</div></div>', '</div><a href="https://marya.ru/">marya.ru</a><a href="https://chelyabinsk.marya.ru/">chelyabinsk.marya.ru</a></div>')
        self.assertEqual(d.parse_detail(html, d.firm('/moscow/firm/1'))['site'], 'https://marya.ru/')
        for caption, destination, expected in (
            ('www.example.org', 'https://www.example.org/contact', 'https://www.example.org/contact'),
            ('https://example.org/', 'https://example.org/', 'https://example.org/'),
            ('example.org', 'https://unrelated.example/', None),
            ('vk.ru', 'https://vk.ru/business', None),
            ('youtube.com', 'https://youtube.com/user/business', None),
            ('2gis.ru', 'https://2gis.ru/moscow/firm/1', None),
            ('example.org', 'javascript:alert(1)', None)):
            with self.subTest(caption=caption, destination=destination):
                markup=synthetic_detail(1).replace('</div></div>', '</div><a href="'+destination+'">'+caption+'</a></div>')
                self.assertEqual(d.parse_detail(markup, d.firm('/moscow/firm/1'))['site'], expected)

    def test_redirect_domain_caption_and_explicit_primary_site_survive(self):
        import base64
        import dgis_reader as d
        target='https://marya.example/'
        encoded=base64.b64encode((target+'\nTESTONLY').encode()).decode()
        redirected='https://link.2gis.ru/1.0/'+encoded
        for first in ('<a href="'+redirected+'">marya.example</a>', '<a href="'+target+'">Перейти на сайт</a>'):
            with self.subTest(first=first):
                html=synthetic_detail(1).replace('</div></div>','</div>'+first+'<a href="https://secondary.marya.example/">secondary.marya.example</a></div>')
                self.assertEqual(d.parse_detail(html,d.firm('/moscow/firm/1'))['site'],target)

    def test_missing_reviews_and_zero_rating_are_unknown(self):
        import dgis_reader as d
        html = synthetic_detail(1, rating='0').replace('/tab/reviews', '').replace('Отзывы 10', 'Главная')
        row = d.parse_detail(html, d.firm('/moscow/firm/1'))
        self.assertIsNone(row['reviews'])
        self.assertIsNone(row['rating'])
        self.assertIsNone(d.rejection(row, settings()))
        self.assertEqual(d.rejection(row, settings(rating_enabled=True, include_unrated=True)), 'rating_unknown')

    def test_separate_website_enrichment_and_early_site_rejection(self):
        import dgis_reader as d
        import threading
        calls = []
        detail = synthetic_detail(1).replace('</div></div>', '</div><a href="https://example.org">Сайт</a><a href="mailto:old@example.org">Email</a></div>')
        def site(url):
            calls.append(url)
            return '<a href="mailto:new@example.org">Email</a><a href="tel:+74951234567">Phone</a><a href="/contact">Контакты</a>'
        reader = d.Reader(fetch=lambda u: synthetic_search([1]) if '/search/' in u else detail, website_fetch=site)
        result = reader.run(settings(limit=1, phone_required=True), lambda e: None, threading.Event())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['results'][0]['emails'], ['new@example.org', 'old@example.org'])
        self.assertEqual(result['results'][0]['phones'], ['+74951234567'])
        self.assertLessEqual(len(calls), 3)
        calls.clear()
        result = reader.run(settings(site_enabled=True, site_mode='without'), lambda e: None, threading.Event())
        self.assertEqual(calls, [])
        self.assertEqual(result['summary']['rejection_counts'], {'site_filter': 1})

    def test_main_identity_without_any_tab_and_reject_review_canonical(self):
        import dgis_reader as d
        import re
        html = re.sub(r'<a href="/moscow/firm/1/tab/reviews">.*?</a>', '', synthetic_detail(1))
        row = d.parse_detail(html, d.firm('/moscow/firm/1'))
        self.assertIsNone(row['reviews'])
        html = synthetic_detail(1).replace('href="https://2gis.ru/moscow/firm/1"', 'href="https://2gis.ru/moscow/firm/1/tab/reviews"')
        with self.assertRaises(d.m.p.Unavailable): d.parse_detail(html, d.firm('/moscow/firm/1'))

    def test_cancel_during_enrichment_keeps_valid_checkpoint(self):
        import dgis_reader as d
        import threading
        cancel = threading.Event()
        html = synthetic_detail(1).replace('</div></div>', '</div><a href="https://example.org">Сайт</a></div>')
        def site(url):
            cancel.set()
            return '<a href="/contact">Контакты</a>'
        reader = d.Reader(fetch=lambda u: synthetic_search([1]) if '/search/' in u else html, website_fetch=site)
        result = reader.run(settings(limit=1), lambda e: None, cancel)
        self.assertEqual(result['status'], 'cancelled')
        cancel.clear()
        d.Reader._validate_resume(result['checkpoint'], settings(limit=1), d.search_urls(settings(limit=1)))

    def test_strict_unknown_and_any_all(self):
        import dgis_reader as d
        self.assertTrue(hasattr(d, 'rejection'), 'strict filters missing')
        row = dict(address='Москва, улица Тестовая, 1', rating=None, reviews=None,
                   branches=None, site=None, phones=[], emails=[], telegram=[], whatsapp=[], vk=[])
        s = settings()
        self.assertIsNone(d.rejection(row, s))
        s.update(rating_enabled=True, include_unrated=True)
        self.assertEqual(d.rejection(row, s), 'rating_unknown')
        s.update(reviews_enabled=True, weak_match='any')
        row['reviews'] = 0
        self.assertIsNone(d.rejection(row, s))
        s['weak_match'] = 'all'
        self.assertEqual(d.rejection(row, s), 'rating_unknown')
        s.update(rating_enabled=False, reviews_enabled=False, branches_enabled=True)
        self.assertEqual(d.rejection(row, s), 'branch_count_unverified')
        s.update(branches_enabled=False, email_required=True, telegram_required=True)
        row['emails'] = ['public@example.org']
        self.assertIsNone(d.rejection(row, s))
        s['message_match'] = 'all'
        self.assertEqual(d.rejection(row, s), 'message_contacts_filter')
        s.update(email_required=False, telegram_required=False, site_enabled=True, site_mode='with')
        self.assertEqual(d.rejection(row, s), 'site_filter')
        s.update(site_enabled=False, phone_required=True)
        self.assertEqual(d.rejection(row, s), 'phone_required')

def synthetic_search(ids, next_link=''):
    return ''.join(f'<div class="_1kf6gff"><a href="/moscow/firm/{i}">Firm {i}</a></div>' for i in ids) + next_link


def synthetic_detail(i, rating='4.8', reviews='10'):
    return f'''<link rel="canonical" href="https://2gis.ru/moscow/firm/{i}">
    <div class="_18lzknl"><div><h1>Firm {i}</h1><div class="_y10azs">{rating}</div><div class="_jspzdm">(99)</div></div>
    <a href="/moscow/firm/{i}/tab/reviews">Отзывы {reviews}</a>
    <a href="/moscow/geo/123">Тестовая улица, 1</a><div class="_1p8iqzw">Москва, 123456</div></div>'''


class ReaderTests(unittest.TestCase):
    def test_target_dedup_cancel_resume(self):
        import dgis_reader as d
        import threading
        self.assertTrue(hasattr(d, 'Reader'), 'reader contract missing')
        calls = []
        def fetch(url):
            calls.append(url)
            if '/search/' in url:
                return synthetic_search([1, 2, 3, 4, 4])
            return synthetic_detail(url.rsplit('/', 1)[-1])
        cancel = threading.Event()
        def callback(event):
            if event['progress']['accepted'] == 1:
                cancel.set()
        reader = d.Reader(local_known=lambda: {'2gis:1'}, fetch=fetch)
        first = reader.run(settings(), callback, cancel)
        self.assertEqual(first['status'], 'cancelled')
        self.assertEqual(len(first['checkpoint']['pending']), 2)
        self.assertEqual(first['progress']['discovered'], 4)
        cancel.clear()
        second = reader.run(settings(), lambda e: None, cancel, first['checkpoint'])
        self.assertEqual(second['status'], 'completed')
        self.assertEqual([r['key'] for r in second['results']], ['2gis:2', '2gis:3'])
        self.assertEqual(second['progress']['detailed'], 2)
        self.assertEqual(sum('/search/' in u for u in calls), 1)
        self.assertFalse(any(u.endswith('/1') for u in calls))
        import copy
        bad = copy.deepcopy(first['checkpoint']); bad['settings']['limit'] = 9
        with self.assertRaises(ValueError):
            reader.run(settings(), lambda e: None, cancel, bad)
        bad = copy.deepcopy(first['checkpoint']); bad['pending'][0]['maps_url'] = 'https://evil.example/firm/3'
        with self.assertRaises(ValueError):
            reader.run(settings(), lambda e: None, cancel, bad)

class SafetyTests(unittest.TestCase):
    def run_reader(self, fetch, **kw):
        import dgis_reader as d
        import threading
        return d.Reader(fetch=fetch).run(settings(**kw), lambda e: None, threading.Event())

    def test_capture_reader_accepts_one_and_preserves_tail(self):
        search = (CAPTURE/'search-1.html').read_text(encoding='utf8')
        detail = (CAPTURE/'detail-1.html').read_text(encoding='utf8')
        result = self.run_reader(lambda u: search if '/search/' in u else detail, limit=1)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['progress']['discovered'], 12)
        self.assertEqual(result['progress']['reviewed'], 1)
        self.assertEqual(result['progress']['detailed'], 1)
        self.assertEqual(len(result['checkpoint']['pending']), 11)

    def test_real_anchor_pagination_and_finite_shortfall(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if '/search/' not in url: return synthetic_detail(url.rsplit('/', 1)[-1])
            if '?page=2' in url: return synthetic_search([2])
            return synthetic_search([1], '<a href="?page=2">2</a><a href="https://evil.example/">Next</a>')
        result = self.run_reader(fetch, limit=3, until_target=True)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['summary']['reason'], 'coverage_limit')
        self.assertEqual(len(result['results']), 2)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all('evil' not in u for u in calls))

    def test_block_empty_and_retry_preserve_pending(self):
        import dgis_reader as d
        import threading
        for response, expected in [({'html':'', 'status':429},'blocked'),
                                   ('Подтвердите, что вы не робот','blocked'),
                                   ('<div>unrecognized source</div>', 'failed')]:
            with self.subTest(response=response):
                r = self.run_reader(lambda u: synthetic_search([1,2]) if '/search/' in u else response)
                self.assertEqual(r['status'], expected)
                self.assertEqual(len(r['checkpoint']['pending']), 2)
                self.assertEqual(r['progress']['reviewed'], 0)
        r = self.run_reader(lambda u: '<div>unrecognized source</div>')
        self.assertEqual(r['status'], 'failed')
        self.assertEqual(len(r['checkpoint']['seeds']), 1)
        retry = d.Reader(fetch=lambda u: synthetic_search([1,2]) if '/search/' in u else synthetic_detail(u.rsplit('/',1)[-1]))
        with self.assertRaises(ValueError):
            retry.run(settings(), lambda e:None, threading.Event(), r['checkpoint'])
        def unavailable(url): raise TimeoutError('transient transport failure')
        r = self.run_reader(unavailable)
        self.assertEqual(retry.run(settings(), lambda e:None, threading.Event(), r['checkpoint'])['status'], 'completed')

    def test_partial_frame_retains_frontier_and_all_rows(self):
        r = self.run_reader(lambda u: dict(html=synthetic_search([1,2,3]), complete=False))
        self.assertEqual(r['summary']['reason'], 'collection_budget')
        self.assertEqual(len(r['checkpoint']['seeds']), 1)
        self.assertEqual(len(r['checkpoint']['pending']), 3)

    def test_no_implicit_network_and_unsupported_geography(self):
        import dgis_reader as d
        import threading
        r = d.Reader().run(settings(), lambda e: None, threading.Event())
        self.assertEqual(r['status'], 'failed')
        for kw in [dict(city='Казань'), dict(include_moscow_region=True)]:
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.run_reader(lambda u: self.fail('Must not fetch unsupported scope'), **kw)

    def test_malformed_metrics_and_mixed_card_scope(self):
        import dgis_reader as d
        for value in ('NaN','6.1','4.8 4.2','4.8 stars'):
            row = d.parse_detail(synthetic_detail(1, rating=value, reviews='1.2k'), d.firm('/moscow/firm/1'))
            self.assertIsNone(row['rating']); self.assertIsNone(row['reviews'])
        mixed = '<div class="_1kf6gff"><a href="/moscow/firm/1">A</a><a href="/moscow/firm/2">B</a><div class="_y10azs">4.8</div></div>'
        self.assertTrue(all(r['rating'] is None for r in d.parse_search(mixed)))
        with self.assertRaises(d.m.p.Unavailable):
            d.parse_detail(synthetic_detail(2), d.firm('/moscow/firm/1'))

    def test_foreign_detail_scope_fails_closed(self):
        import dgis_reader as d
        html = synthetic_detail(1).replace('</div></div>', '<a href="/moscow/firm/2">Neighbour</a></div></div>')
        with self.assertRaises(d.m.p.Unavailable):
            d.parse_detail(html, d.firm('/moscow/firm/1'))

    def test_checkpoint_rejects_corrupt_accepted_row(self):
        import dgis_reader as d
        import threading
        stop = threading.Event()
        def cb(e):
            if e['progress']['accepted']: stop.set()
        r = d.Reader(fetch=lambda u: synthetic_search([1,2]) if '/search/' in u else synthetic_detail(1)).run(settings(), cb, stop)
        r['checkpoint']['results'][0]['phones'] = 'not-a-list'
        stop.clear()
        with self.assertRaises(ValueError):
            d.Reader().run(settings(), lambda e:None, stop, r['checkpoint'])

if __name__ == '__main__':
    unittest.main()
