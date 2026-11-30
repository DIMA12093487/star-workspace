"""Offline suffix policy and additive bot filter regression tests."""
import copy
import tempfile
import unittest
from pathlib import Path
import social_contact_types as s
from social_contact_overlay import SocialContactOverlay

BOT = 'https://t.me/zamm_mebel_bot'

class BotSuffixPolicy(unittest.TestCase):
    def test_suffix_overrides_stale_automatic_proof_without_network(self):
        for old in ('unknown', 'telegram', 'telegram_channel'):
            facts = dict(telegram=[BOT], social_contact_types={BOT:old})
            original = copy.deepcopy(facts)
            self.assertEqual(s.classify_url(BOT), 'telegram_bot')
            self.assertEqual(s.typed_contacts(facts)['telegram_bot'], [BOT])
            self.assertEqual(s.typed_contacts(facts)['telegram'], [])
            with tempfile.TemporaryDirectory() as tmp:
                overlay = SocialContactOverlay(Path(tmp)/'absent.sqlite3')
                projected = overlay.apply(facts)
                self.assertEqual(projected['social_contact_types'][BOT], 'telegram_bot')
                self.assertFalse(overlay.path.exists())
            s.enrich_social_contacts(facts, lambda _:self.fail('suffix needs no fetch'))
            self.assertEqual(facts['social_contact_types'][BOT], 'telegram_bot')
            self.assertEqual(original['social_contact_types'][BOT], old)

    def test_validation_precedes_suffix_and_non_bot_unknown_is_unchanged(self):
        for url in ('https://t.me/ShopBoT','https://telegram.me/s/ShopBot/12','https://t.me/ShopBot/12'):
            self.assertEqual(s.classify_url(url), 'telegram_bot')
        for url in ('https://t.me.evil/ShopBot','https://user@t.me/ShopBot','https://t.me:443/ShopBot','https://t.me/ShopBot?x=1','https://t.me/share/ShopBot','https://t.me/ShopBot/bad','https://t.me/%53hopBot','https://t.me//ShopBot','https://t.me/ShopBot//','https://t.me/bot'):
            self.assertEqual(s.classify_url(url), 'unknown', url)
        self.assertEqual(s.classify_url('https://t.me/shopnews'), 'unknown')

    def test_manual_locks_remain_authoritative(self):
        locks = [dict(manual_fields=['social_contact_types']),dict(locked_fields=['social_contact_types']),dict(social_contact_type_locks={BOT:True}),dict(social_contact_types_locked=True),dict(social_contact_types_source={BOT:'manual'})]
        for lock in locks:
            facts = dict(telegram=[BOT], social_contact_types={BOT:'telegram'}) | lock
            with tempfile.TemporaryDirectory() as tmp:
                projected = SocialContactOverlay(Path(tmp)/'absent.sqlite3').apply(facts)
            self.assertEqual(projected, facts)
            self.assertEqual(s.typed_contacts(projected)['telegram'], [BOT])
            self.assertEqual(s.typed_contacts(projected)['telegram_bot'], [])
            s.enrich_social_contacts(facts, lambda _:self.fail('locked proof needs no fetch'))
            self.assertEqual(facts, projected)

    def test_public_enrichment_preserves_manual_type_and_overrides_stale_cache(self):
        from social_contact_enrichment import enrich_public_social_contacts
        for manual in (False,True):
            facts=dict(telegram=[BOT],social_contact_types={BOT:'telegram'})
            if manual:facts['social_contact_types_source']={BOT:'manual'}
            cache={('public_social_contacts',s.canonical_url(BOT)):dict(html='',details=[],kind='telegram')}
            enrich_public_social_contacts(facts,lambda _:'<p>Unknown</p>',cache)
            self.assertEqual(facts['social_contact_types'][BOT],'telegram' if manual else 'telegram_bot')

class BotFilter(unittest.TestCase):
    def test_optional_flag_validation_and_shared_any_all(self):
        from maps_reader import validate_settings
        base=dict(query='TESTONLY',city='Москва',contact_filters_version=2)
        self.assertIs(validate_settings(base)['telegram_bot_required'],False)
        for bad in (1,'true',None):
            with self.assertRaises(ValueError):validate_settings(base|dict(telegram_bot_required=bad))
        settings=validate_settings(base|dict(telegram_bot_required=True))
        facts=dict(telegram=[BOT],social_contact_types={BOT:'telegram'})
        self.assertIsNone(s.message_contact_failure(facts,settings))
        self.assertEqual(s.message_contact_failure({},settings),'message_required')
        self.assertEqual(s.message_contact_failure(facts,settings|dict(telegram_required=True,message_match='all')),'message_required')
        self.assertIsNone(s.message_contact_failure(facts,settings|dict(telegram_required=True,message_match='any')))
        for version in (0,1):
            self.assertEqual(s.message_contact_failure(facts,settings|dict(contact_filters_version=version)),'message_required')

    def test_legacy_fingerprints_and_resume_settings_are_unchanged_when_false(self):
        from maps_reader import validate_settings
        from search_checkpoint import settings_fingerprint, saved_settings_match, OPTIONAL, _digest
        for version in (0,1,2):
            settings=validate_settings(dict(query='TESTONLY',city='Москва',contact_filters_version=version))
            old={k:v for k,v in settings.items() if k!='telegram_bot_required'}
            excluded=OPTIONAL|{'contact_filters_version','vk_required','message_match','telegram_channel_required','vk_community_required'}
            value={k:v for k,v in old.items() if k not in excluded}
            if version>=1:
                policy=excluded-{'finish_target'}
                if version==1: policy-= {'telegram_channel_required','vk_community_required'}
                value['public_contact_policy']={k:old[k] for k in sorted(policy)}
            self.assertEqual(settings_fingerprint(old),_digest(value))
            self.assertEqual(settings_fingerprint(settings),_digest(value))
            self.assertNotEqual(settings_fingerprint(settings|dict(telegram_bot_required=True)),_digest(value))
            self.assertTrue(saved_settings_match(old,settings))
            self.assertFalse(saved_settings_match(old,settings|dict(telegram_bot_required=True)))

    def test_maps_bot_only_qualifies_separately_and_resumes(self):
        import threading
        import maps_reader as m
        from test_contact_filters import ContactFilters
        from test_maps_reader import row
        helper=ContactFilters()
        settings=helper.settings(telegram_bot_required=True)|dict(contact_filters_version=2,limit=2)
        event=threading.Event()
        def emit(snapshot):
            if snapshot['results']:event.set()
        out,_=helper.run_rows([row('101',urls=[BOT]),row('102',urls=[BOT])],settings=settings,event=event,emit=emit)
        self.assertEqual(out['status'],'cancelled')
        event.clear()
        def resumed_fetch(url):
            self.assertEqual(url,BOT)  # Existing optional public-contact preparation.
            return '<p>No extra contacts</p>'
        from search_checkpoint import validate_checkpoint
        with self.assertRaises(ValueError):validate_checkpoint(out['checkpoint'],m.validate_settings(settings|dict(telegram_bot_required=False)))
        out=m.Reader(fetch=resumed_fetch,sheets=lambda:set()).run(settings,lambda _:None,event,resume=out['checkpoint'])
        self.assertEqual(len(out['results']),2)
        self.assertEqual(s.typed_contacts(out['results'][0])['telegram_bot'],[BOT])
        rejected,_=helper.run_rows([row(urls=[BOT])],settings=settings|dict(telegram_bot_required=False,telegram_required=True))
        self.assertEqual(rejected['results'],[])

    def test_export_preserves_bot_filter_and_titles(self):
        from exports import _snapshot
        from export_titles import export_title
        settings=dict(city='Москва',query='TESTONLY',contact_filters_version=2,telegram_bot_required=True)
        self.assertTrue(_snapshot(dict(settings=settings,results=[]))['settings']['telegram_bot_required'])
        self.assertIn('TG-бот',export_title(dict(settings=settings)))

    def test_crm_and_public_saved_projection_are_read_only_without_overlay(self):
        from lead_workspace import LeadWorkspace, channels
        from lead_workspace_http import LeadWorkspaceAPI
        from server import public_job_projection
        raw=dict(key='org:1',name='TESTONLY',telegram=[BOT],social_contact_types={BOT:'telegram'})
        source=dict(id='TESTONLY-bot',kind='maps',created_at='2026-11-01T00:00:00+00:00',settings=dict(city='Москва'),results=[raw])
        original=copy.deepcopy(source)
        with tempfile.TemporaryDirectory() as tmp:
            repo=LeadWorkspace(Path(tmp)/'leads.sqlite3')
            ident=repo.import_selected(source,['org:1'])[0]
            with repo.connection() as db: before=db.execute('SELECT facts FROM workspace_occurrences').fetchall()[0][0]
            api=LeadWorkspaceAPI(repo,lambda _:source)
            code,payload=api.handle('GET','/api/lead-workspace/leads?channels=telegram_bot')
            self.assertEqual(code,200)
            self.assertEqual([x['id'] for x in payload['items']],[ident])
            self.assertFalse(payload['outbound_allowed'])
            self.assertEqual(repo.list(dict(channels='telegram')),[])
            projected=public_job_projection(source,tmp)
            self.assertEqual(projected['results'][0],repo.get(ident)['facts'])
            self.assertEqual(projected['results'][0]['social_contact_types'][BOT],'telegram_bot')
            self.assertEqual(channels(repo.get(ident)['facts'])['telegram'],[BOT])
            with repo.connection() as db: after=db.execute('SELECT facts FROM workspace_occurrences').fetchall()[0][0]
            self.assertEqual(before,after)
            self.assertFalse((Path(tmp)/'social-contact-enrichment.sqlite3').exists())
        self.assertEqual(source,original)

    def test_google_and_dgis_filter_and_legacy_resume_compatibility(self):
        import threading
        import google_maps_reader as google
        import dgis_reader as dgis
        from maps_reader import validate_settings
        from test_dgis_reader import synthetic_search, synthetic_detail
        base=dict(city='Москва',query='TESTONLY',limit=1,rating_enabled=False,reviews_enabled=False,branches_enabled=False,site_enabled=False,contact_filters_version=2,telegram_bot_required=True)
        google_search='<a href="https://www.google.com/maps/place/x/data=!1s0x1:0x1">TESTONLY</a>'
        google_detail='<h1>TESTONLY</h1><span data-item-id="address" aria-label="Адрес: Москва"></span><a data-item-id="authority" href="https://testonly.example/">Site</a>'
        dgis_detail=synthetic_detail(1).replace('</div></div>','<a href="'+BOT+'">TG</a></div></div>')
        for module,search,detail in ((google,google_search,google_detail),(dgis,synthetic_search([1]),dgis_detail)):
            def fetch(url):
                if url.startswith('https://t.me/'):return '<p>Unknown</p>'
                if url=='https://testonly.example/':return '<a href="'+BOT+'">TG</a>'
                return search if '/search/' in url else detail
            reader=module.Reader(fetch=fetch)
            out=reader.run(base,lambda _:None,threading.Event())
            self.assertEqual(len(out['results']),1,(module.__name__,out))
            self.assertEqual(s.typed_contacts(out['results'][0])['telegram_bot'],[BOT])
            no_bot=base|dict(telegram_bot_required=False)
            stop=threading.Event();stop.set()
            cp=reader.run(no_bot,lambda _:None,stop)['checkpoint']
            cp['settings'].pop('telegram_bot_required')
            self.assertEqual(reader.run(no_bot,lambda _:None,stop,resume=cp)['status'],'cancelled')
            with self.assertRaises(ValueError):reader.run(base,lambda _:None,stop,resume=cp)

if __name__ == '__main__': unittest.main()
