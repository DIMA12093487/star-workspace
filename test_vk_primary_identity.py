"""Offline reduced fixtures from anonymous SafeHTTP GET VK SSR, 2026-11-12.
Only identity fields retained from window.cur.apiPrefetchCache; no tokens/data.
Live originals: vk.com/portal_vr_msk (130170930), vk.com/durov (1).
"""
import json
import unittest
from copy import deepcopy
import social_contact_types as s


def page(name='portal_vr_msk', kind='group', ident=130170930):
    record = {'id': ident, 'screen_name': name}
    if kind == 'group': record['type'] = 'page'
    entries = [
        {'method': 'utils.resolveScreenName', 'request': {'screen_name': name},
         'version': '5.289', 'response': {'object_id': ident, 'type': kind}, 'error': None},
        {'method': 'groups.getById' if kind == 'group' else 'users.get',
         'request': {'group_ids' if kind == 'group' else 'user_ids': ident},
         'version': '5.289', 'response': {'groups': [record]} if kind == 'group' else [record], 'error': None}]
    return '<script>Object.assign(window.cur || {}, '+json.dumps({'apiPrefetchCache': entries})+');</script>'


class PrimaryVKIdentity(unittest.TestCase):
    def test_real_ssr_community_and_profile(self):
        self.assertEqual(s.classify_page('https://vk.com/portal_vr_msk', page()), 'vk_community')
        self.assertEqual(s.classify_page('https://vk.ru/durov', page('durov', 'user', 1)), 'vk')

    def test_unrelated_shell_and_unbound_canonical(self):
        for html in [page('someoneelse'), '<a href="/club123">Groups</a>',
                     '<link rel="canonical" href="https://vk.com/id123">',
                     '<title>Business Group Person</title>', '<div id="captcha">Challenge</div>',
                     '<script>'+json.dumps({'apiPrefetchCache': []})+'</script>']:
            with self.subTest(html=html):
                self.assertEqual(s.classify_page('https://vk.com/portal_vr_msk', html), 'unknown')

    def test_conflict_and_wrong_data_identity(self):
        for html in [page()+page('portal_vr_msk', 'user', 2),
                     page().replace('"id": 130170930', '"id": 999'),
                     page()+'<link rel="canonical" href="https://vk.com/id123">',
                     page().replace('"group_ids": 130170930', '"group_ids": 999')]:
            self.assertEqual(s.classify_page('https://vk.com/portal_vr_msk', html), 'unknown')

    def test_recommended_and_nearby_authors_do_not_count(self):
        # Matching identity hidden in arbitrary JSON or a later recommended
        # resolver is not the primary window.cur assignment's first request.
        arbitrary='<script>'+json.dumps({'recommended': {'screen_name':'portal_vr_msk', 'type':'group', 'id':130170930}})+'</script>'
        unrelated=page('someoneelse').replace('"error": null}', '"error": null}')
        self.assertEqual(s.classify_page('https://vk.com/portal_vr_msk', arbitrary+unrelated), 'unknown')
        for broken in [page().replace('"screen_name": "portal_vr_msk"', '"screen_name": null',1),
                       page().replace('"error": null', '"error": {"code": 5}',1),
                       page().replace('"type": "page"','"type": "unknown"')]:
            self.assertEqual(s.classify_page('https://vk.com/portal_vr_msk', broken), 'unknown')

    def test_actual_prepare_path_uses_primary_ssr(self):
        from contact_preparation import prepare_contacts
        raw='https://vk.com/portal_vr_msk'
        row={'vk':[raw], 'social_contact_types':{raw:'unknown'}}
        prepare_contacts(row, fetch=lambda u: page())
        self.assertEqual(row['social_contact_types'][raw], 'vk_community')
        self.assertEqual(row['vk'], [raw])

    def test_numeric_policy_unchanged(self):
        for path, kind in [('club12','vk_community'), ('public12','vk_community'),
                           ('event12','vk_community'), ('id12','vk'), ('gid12','unknown')]:
            self.assertEqual(s.classify_url('https://vk.com/'+path), kind)
        self.assertEqual(s.classify_url('https://vk.me/-12'), 'vk_community')

    def test_new_enrichment_and_saved_unknown_manual_lock_raw_urls(self):
        raw='https://www.vk.ru/Portal_VR_Msk/'
        facts={'vk': [raw], 'tag': {'keep': True}}
        s.enrich_social_contacts(facts, lambda u: page())
        self.assertEqual(facts['vk'], [raw])
        self.assertEqual(facts['social_contact_types'][raw], 'vk_community')
        self.assertEqual(s.typed_contacts(facts)['vk_community'], [raw])
        for metadata, extra in [({raw:'unknown'}, {}), ({raw:'vk'}, {'social_contact_types_source':{raw:'manual'}})]:
            saved={'vk':[raw], 'social_contact_types':metadata, **extra}
            old=deepcopy(saved)
            s.enrich_social_contacts(saved, lambda u: page())
            self.assertEqual(saved, old)

if __name__ == '__main__': unittest.main()
