"""Offline contract tests: no network, accounts, writes or mapper changes."""
import unittest
from public_business_contact_discovery import discover_public_business_contacts

HOME = 'https://company.example/'

class DiscoveryTests(unittest.TestCase):
    def discover(self, pages, **kwargs):
        self.calls = []
        def fetch(url):
            self.calls.append(url)
            return pages[url]
        company = {'site': HOME, 'name': 'Acme'} | kwargs.pop('company_overrides', {})
        return discover_public_business_contacts(company, fetch=fetch, **kwargs)

    def test_standalone_import_does_not_load_reader_or_network_dependencies(self):
        import builtins
        import importlib.util
        from unittest.mock import patch
        original = builtins.__import__
        def guarded(name, *args, **kwargs):
            if name == 'maps_reader':
                raise AssertionError('circular reader dependency')
            return original(name, *args, **kwargs)
        spec = importlib.util.spec_from_file_location('standalone_discovery', __import__('public_business_contact_discovery').__file__)
        with patch('builtins.__import__', guarded):
            spec.loader.exec_module(importlib.util.module_from_spec(spec))

    def test_missing_search_is_honestly_not_checked(self):
        r = self.discover({HOME: ''})
        self.assertTrue(any(s['stage'] == 'search' and s['status'] == 'not_checked' for s in r['stages']))
        self.assertEqual(r['legal_status'], 'unknown')

    def test_search_requires_real_callable_before_fetch(self):
        with self.assertRaises(ValueError): self.discover({HOME: ''}, search=True)
        self.assertEqual(self.calls, [])

    def test_only_relevant_endpoints_not_blog_mentions_or_query_traps(self):
        html = '<header><a href="/contacts">Contacts</a></header><footer><a href="mailto:office@company.example">Email</a></footer>'
        html += '<a href="/blog/how-to-contact">How to contact suppliers</a><a href="/shop?next=contacts">Shop</a>'
        r = self.discover({HOME: html, HOME+'contacts': '<p>ИНН 1234567890 ОГРН 1234567890123</p>'})
        self.assertEqual(self.calls, [HOME, HOME+'contacts'])
        self.assertEqual([c['channel'] for c in r['contacts']], ['email'])

    def test_malformed_anchors_do_not_discard_good_business_contacts(self):
        html = '<a href>Empty</a><a href="https://[broken/">Contacts</a><a href="mailto:office@company.example">Office</a>'
        r = self.discover({HOME: html})
        self.assertEqual([c['channel'] for c in r['contacts']], ['email'])

    def test_zero_search_budget_is_not_checked(self):
        def forbidden(*args, **kwargs): raise AssertionError('must not search')
        r = self.discover({HOME: ''}, search=forbidden, max_search_queries=0, company_overrides={'inn':'1234567890'})
        self.assertTrue(any(s['stage'] == 'search' and s['status'] == 'not_checked' for s in r['stages']))

    def test_named_official_schema_with_conflicting_inn_is_not_business_proof(self):
        import json
        org = {'@type':'Organization', 'name':'Acme', 'url':HOME, 'taxID':'9876543210', 'email':'other@company.example'}
        r = self.discover({HOME:'<script type="application/ld+json">'+json.dumps(org)+'</script>'}, company_overrides={'inn':'1234567890'})
        self.assertFalse(r['contacts'])
        self.assertEqual(r['legal_status'], 'unknown')

    def test_role_contact_must_be_explicitly_business_not_negated(self):
        import json
        org = {'@type':'Organization', 'name':'Acme', 'url':HOME, 'employee': {'@type':'Person', 'name':'Alice', 'jobTitle':'Director', 'contactPoint': {'contactType':'not business', 'email':'private@company.example'}}}
        r = self.discover({HOME:'<script type="application/ld+json">'+json.dumps(org)+'</script>'})
        self.assertFalse(r['contacts'])

    def test_conflicts_across_pages_suppress_all_role_contacts_without_mutation(self):
        import copy
        import json
        company = {'site': HOME, 'name': 'Acme'}
        before = copy.deepcopy(company)
        def org(inn, person):
            return '<script type="application/ld+json">'+json.dumps({'@type':'Organization','name':'Acme','url':HOME,'taxID':inn,'founder':{'@type':'Person','name':person,'contactPoint':{'contactType':'business','email':person+'@company.example'}}})+'</script>'
        pages = {HOME:org('1234567890','Alice')+'<a href="/requisites">Requisites</a>', HOME+'requisites':org('9876543210','Bob')}
        r = discover_public_business_contacts(company, fetch=pages.__getitem__)
        self.assertEqual(company, before)
        self.assertEqual(r['legal_status'], 'ambiguous')
        self.assertFalse(any(c.get('person') for c in r['contacts']))

    def test_search_global_fetch_budget_and_provenance(self):
        import json
        external = 'https://registry.example/acme'
        org = {'@type':'Organization','name':'Acme','taxID':'1234567890','email':'office@company.example'}
        r = self.discover({HOME:'',external:'<script type="application/ld+json">'+json.dumps(org)+'</script>'}, company_overrides={'inn':'1234567890','legal_address':'Office'}, search=lambda q,limit: iter([external,external+'/extra']), max_search_pages=1, credible_business_hosts={'registry.example'})
        self.assertEqual(self.calls, [HOME, external])
        self.assertEqual(r['contacts'][0]['source_url'], external)
        self.assertEqual(r['contacts'][0]['provenance'], 'organization_jsonld')
        self.assertTrue(r['limited'])

    def test_observed_relevant_same_origin_only(self):
        result = self.discover({HOME: '<a href="/about">About</a><a href="/shop">Shop</a><a href="https://other.example/contacts">Contacts</a>', HOME+'about': '<a href="tel:+74951234567">Sales</a>'})
        self.assertEqual(self.calls, [HOME, HOME+'about'])
        self.assertEqual(result['contacts'][0]['value'], '+74951234567')
        self.assertEqual(result['contacts'][0]['label'], 'Sales')
        self.assertFalse(any(c['channel'] in ('telegram','whatsapp') for c in result['contacts']))

    def test_caps_dedup_labels_and_actual_links(self):
        html = '<script><a href="mailto:fake@bad.example">Fake</a></script>'
        html += '<a href="tel:8 (495) 123-45-67">Sales</a><a href="tel:+74951234567">Support</a>'
        html += '<a href="mailto:office@company.example?subject=hello">'+('x'*180)+'</a>'
        html += '<a href="https://t.me/acme_sales">Telegram</a><a href="https://vk.com/club123">VK</a><a href="https://wa.me/74951234567">WA</a>'
        html += '<a href="https://t.me/share/url?url=x">Share</a>'
        html += ''.join('<a href="/contacts/%s">Contacts</a>' % n for n in range(30))
        r = self.discover({HOME: html, HOME+'contacts/0': '', HOME+'contacts/1': ''}, max_pages=3, max_contacts=5)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(r['contacts']), 5)
        self.assertEqual(len([c for c in r['contacts'] if c['channel']=='phone']), 1)
        self.assertEqual(r['contacts'][0]['labels'], ['Sales', 'Support'])
        self.assertTrue(all(len(c['label']) <= 100 for c in r['contacts']))
        self.assertTrue(all(c['source_url'] == HOME for c in r['contacts']))
        self.assertNotIn('fake@bad.example', str(r))
        self.assertTrue(r['limited'])

    def test_unsafe_destinations_and_redirects_are_refused(self):
        html = ''.join('<a href="%s">Contacts</a>' % u for u in ['http://127.0.0.1/x', 'http://2130706433/', 'http://169.254.169.254/', 'https://u:p@evil.example/', 'https://company.example:81/x', 'javascript:alert(1)', 'https://company.example.evil.example/contacts'])
        r = self.discover({HOME: html})
        self.assertEqual(self.calls, [HOME])
        r = self.discover({HOME: {'html':'<a href="tel:+74951234567">Sales</a>', 'url':'http://127.0.0.1/'}})
        self.assertFalse(r['contacts'])
        self.assertEqual(r['stages'][0]['status'], 'unsafe_redirect')

    def test_unavailable_stages_keep_earlier_contacts(self):
        for state in ('robots', 'captcha', 'unavailable'):
            r = self.discover({HOME:'<a href="tel:+74951234567">Sales</a><a href="/contacts">Contacts</a>', HOME+'contacts': {'state':state}})
            self.assertEqual(len(r['contacts']), 1)
            self.assertEqual([s for s in r['stages'] if s['stage']=='website'][-1]['status'], state)
        r = self.discover({HOME: {'status':429, 'html':''}})
        self.assertEqual(r['stages'][0]['status'], 'unavailable')

    def test_schema_whitelist_not_descriptions_or_arbitrary_persons(self):
        import json
        org = {'@type':'Organization', 'name':'Acme', 'telephone':'+74951234567', 'email':'hello@company.example', 'description':'private@bad.example', 'contactPoint': {'@type':'ContactPoint', 'contactType':'Sales', 'telephone':'84951234567'}, 'sameAs':['https://t.me/acme_sales'], 'founder': {'@type':'Person', 'name':'Alice', 'telephone':'+79991234567'}}
        r = self.discover({HOME:'<script type="application/ld+json">'+json.dumps(org)+'</script>'})
        self.assertEqual({c['channel'] for c in r['contacts']}, {'phone','email','telegram'})
        self.assertNotIn('+79991234567', str(r['contacts']))
        self.assertNotIn('private@bad.example', str(r))

    def test_search_candidates_not_snippet_proof_and_shared_address_wrong_name(self):
        import json
        external='https://registry.example/acme'
        for org in [ {'@type':'Organization','name':'Other','address':'Shared office'}, {'@type':'Organization','name':'Other','taxID':'1234567890','url':HOME}, {'@type':'Organization','name':'Acme','address':'Shared office'} ]:
            org['telephone']='+79991234567'
            queries=[]
            def search(q, *, limit):
                queries.append(q)
                return [{'url':external, 'snippet':'Acme INN 1234567890 director Alice +79991234567'}]
            r = self.discover({HOME:'', external:'<script type="application/ld+json">'+json.dumps(org)+'</script>'}, search=search, credible_business_hosts={'registry.example'}, company_overrides={'inn':'1234567890','legal_address':'Shared office'})
            self.assertFalse(r['contacts'])
            self.assertEqual(r['legal_status'], 'unknown')
            self.assertTrue(any('Shared office' in q for q in queries))

    def test_legal_corroboration_founder_is_not_director_and_business_contact_only(self):
        import json
        external='https://registry.example/acme'
        org={'@type':'Organization','name':'Acme','taxID':'1234567890','url':HOME,
             'founder':{'@type':'Person','name':'Alice','telephone':'+79990000001','contactPoint':{'@type':'ContactPoint','contactType':'business','email':'alice@company.example'}},
             'employee':{'@type':'Person','name':'Bob','jobTitle':'Director','contactPoint':{'@type':'ContactPoint','contactType':'business','telephone':'+79990000002'}}}
        r = self.discover({HOME:'', external:'<script type="application/ld+json">'+json.dumps(org)+'</script>'}, search=lambda q,limit:[external], credible_business_hosts={'registry.example'}, company_overrides={'inn':'1234567890'})
        self.assertEqual(r['legal_status'], 'resolved')
        people={c['person']:c for c in r['contacts'] if c.get('person')}
        self.assertEqual(people['Alice']['role'], 'founder')
        self.assertEqual(people['Bob']['role'], 'director')
        self.assertNotIn('+79990000001', str(r['contacts']))

    def test_ambiguous_entities_do_not_associate_people(self):
        import json
        orgs=[{'@type':'Organization','name':'Acme','url':HOME,'taxID':inn,'founder':{'@type':'Person','name':name,'contactPoint':{'contactType':'business','email':name+'@company.example'}}} for inn,name in [('1234567890','Alice'),('9876543210','Bob')]]
        r=self.discover({HOME:'<script type="application/ld+json">'+json.dumps(orgs)+'</script>'})
        self.assertEqual(r['legal_status'], 'ambiguous')
        self.assertFalse(any(c.get('person') for c in r['contacts']))

    def test_invalid_identifier_not_repaired_and_unrelated_schema_ignored(self):
        import json
        org={'@type':'Organization','name':'Other','telephone':'+79991234567'}
        r=self.discover({HOME:'<script type="application/ld+json">'+json.dumps(org)+'</script>'})
        self.assertFalse(r['contacts'])
        org.update(name='Acme',taxID='bad-token')
        r=self.discover({HOME:'', 'https://registry.example/a':'<script type="application/ld+json">'+json.dumps(org)+'</script>'}, company_overrides={'inn':'bad-token'}, search=lambda q,limit:['https://registry.example/a'], credible_business_hosts={'registry.example'})
        self.assertEqual(r['legal_status'], 'unknown')
        self.assertFalse(r['contacts'])

    def test_exact_phone_search_caps_errors_and_cancellation(self):
        queries=[]
        def search(q, *, limit):
            queries.append(q)
            return ['http://127.0.0.1/','https://untrusted.example/a']
        r=self.discover({HOME:''}, company_overrides={'phones':['+74951234567']}, search=search)
        self.assertIn('"+74951234567"',queries[0])
        self.assertFalse(r['contacts'])
        def unavailable(q, *, limit): raise OSError('secret should not be recorded')
        r=self.discover({HOME:''},company_overrides={'inn':'1234567890'},search=unavailable)
        self.assertEqual(r['stages'][-1]['status'],'unavailable')
        self.assertNotIn('secret',str(r))
        def cancel(): raise RuntimeError('cancelled')
        with self.assertRaises(RuntimeError): self.discover({HOME:''},check=cancel)
        with self.assertRaises(ValueError): self.discover({HOME:''},max_pages=True)
        r=self.discover({HOME:'x'*100},max_html_chars=10)
        self.assertEqual(r['stages'][0]['status'],'unavailable')

if __name__ == '__main__':
    unittest.main()
