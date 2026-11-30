"""Read-time saved-company enrichment; only put() may create/write the database.

SocialContactOverlay(path).put(original_url, facts_patch, status='checked') stores
one current row per canonical social identity. get(url) returns None or a dict
with canonical_url, exact_url, facts_patch and status. put is an explicit replace
of that URL's evidence; apply is append-only for endpoint arrays and never mutates
its input. Only checked patches are projected. Bare historical ``unknown`` types
may gain checked proof; affirmative types, canonical disagreements and manual locks
are preserved, except validated bot-suffix URLs override stale automated types.
Manual provenance is represented by social_contact_types_source,
manual_fields/locked_fields or social_contact_type_locks/social_contact_types_locked.
Company names, aliases, status, opt-outs and histories are never patchable.

apply_saved_social_contacts(facts, data_dir) reads the sibling
social-contact-enrichment.sqlite3 without creating directories or databases.
"""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import sqlite3
import json
from social_contact_types import canonical_url, _published, TYPES, project_bot_suffix

# Only endpoint evidence is permitted, never company identity or business state.
ARRAY_FIELDS = ('telegram', 'telegram_urls', 'vk', 'vk_urls', 'emails',
                'phones', 'whatsapp', 'whatsapp_urls', 'websites', 'public_contact_details')


def _append(target, patch):
    for key in ARRAY_FIELDS:
        values = patch.get(key)
        if _field_locked(target, key) or not isinstance(values, list): continue
        old = target.get(key, [])
        if not isinstance(old, list): old = [old]
        merged = []
        identities = set()
        for value in [*old,*values]:
            identity = None
            if key in ('phones','emails') and isinstance(value,str):
                from social_contact_enrichment import contact_identity
                identity = contact_identity('phone' if key == 'phones' else 'email',value)
            if identity is not None:
                if identity in identities: continue
                identities.add(identity)
            if value not in merged: merged.append(deepcopy(value))
        target[key] = merged


def _field_locked(facts, field):
    for key in ('locked_fields', 'manual_fields'):
        fields = facts.get(key, [])
        if isinstance(fields, dict) and fields.get(field): return True
        if isinstance(fields, list) and field in fields: return True
    return False


def _type_locked(facts, url):
    if _field_locked(facts, 'social_contact_types') or _field_locked(facts, url): return True
    for key in ('social_contact_type_locks', 'social_contact_types_locked'):
        locks = facts.get(key)
        if locks is True: return True
        if isinstance(locks, dict) and any(value and canonical_url(exact) == canonical_url(url) for exact, value in locks.items()): return True
        if isinstance(locks, list) and any(canonical_url(exact) == canonical_url(url) for exact in locks): return True
    sources = facts.get('social_contact_types_source', {})
    return isinstance(sources, dict) and any(value == 'manual' and canonical_url(exact) == canonical_url(url) for exact, value in sources.items())


class SocialContactOverlay:
    def __init__(self, db_path):
        self.path = Path(db_path)

    def put(self, url, facts_patch, status='checked'):
        identity = canonical_url(url)
        if not identity or not isinstance(facts_patch, dict) or not isinstance(status, str):
            raise ValueError('Canonical public social URL and facts patch required')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS social_contact_enrichment(canonical_url TEXT PRIMARY KEY, exact_url TEXT NOT NULL, facts_patch TEXT NOT NULL, status TEXT NOT NULL)')
            db.execute('INSERT OR REPLACE INTO social_contact_enrichment VALUES(?,?,?,?)',
                       (identity, url, json.dumps(facts_patch, ensure_ascii=False, allow_nan=False), status))
        return self.get(url)

    def get(self, url):
        identity = canonical_url(url)
        if not identity or not self.path.is_file(): return None
        # URI mode=ro is essential: a concurrent missing file must not be created.
        db = sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True)
        try:
            row = db.execute('SELECT exact_url, facts_patch, status FROM social_contact_enrichment WHERE canonical_url=?', (identity,)).fetchone()
            return dict(canonical_url=identity, exact_url=row[0], facts_patch=json.loads(row[1]), status=row[2]) if row else None
        finally: db.close()

    def apply(self, facts):
        result = deepcopy(facts)
        if not isinstance(facts, dict): return result
        from contact_refresh import company_patch
        patch=company_patch(facts,self.path.parent/'contact-refresh.sqlite3')
        if patch:
            from selected_card_refresh import project
            project(result,patch)
            _append(result,patch)
            for exact,kind in patch.get('social_contact_types',{}).items():
                if kind not in TYPES or kind=='unknown' or _type_locked(facts,exact):continue
                identity=canonical_url(exact)
                if not identity:continue
                metadata=result.setdefault('social_contact_types',{})
                kinds={value for alias,value in patch.get('social_contact_types',{}).items()
                       if canonical_url(alias)==identity and value!='unknown'}
                prior={value for alias,value in metadata.items()
                       if canonical_url(alias)==identity and value!='unknown'}
                if kinds!={kind} or (prior and prior!={kind}):continue
                for alias in set(metadata)|{exact}:
                    if canonical_url(alias)==identity and metadata.get(alias,'unknown')=='unknown':metadata[alias]=kind
        originals = [url for family in ('telegram', 'vk') for url in _published(facts, family)]
        for url in originals:
            row = self.get(url)
            if not row or row['status'] != 'checked': continue
            patch = row['facts_patch']
            _append(result, patch)
            metadata = patch.get('social_contact_types', {})
            if not isinstance(metadata, dict): continue
            # Rebind evidence only to the matched original or newly published
            # endpoints in this patch. A metadata-only alias is never evidence
            # for another account or company.
            candidates = [url] + [endpoint for family in ('telegram', 'vk')
                                  for endpoint in _published(patch, family)
                                  if endpoint in _published(result, family)]
            for endpoint in candidates:
                identity = canonical_url(endpoint)
                if not identity: continue
                kinds = {kind if isinstance(kind, str) and kind in TYPES else 'unknown'
                         for exact, kind in metadata.items() if canonical_url(exact) == identity}
                if not kinds: continue
                kind = next(iter(kinds)) if len(kinds) == 1 else 'unknown'
                existing = result.get('social_contact_types', {})
                if not isinstance(existing, dict) or _type_locked(facts, endpoint): continue
                # Never erase an existing explicit disagreement between aliases.
                prior = facts.get('social_contact_types', {})
                prior_kinds = {json.dumps(value, sort_keys=True) for exact, value in prior.items()
                               if canonical_url(exact) == identity} if isinstance(prior, dict) else set()
                if len(prior_kinds) > 1: continue
                if endpoint not in existing or (existing[endpoint] == 'unknown' and kind != 'unknown'):
                    result.setdefault('social_contact_types', {})[endpoint] = kind
        return project_bot_suffix(result)


def apply_saved_social_contacts(facts, data_dir):
    return SocialContactOverlay(Path(data_dir)/'social-contact-enrichment.sqlite3').apply(facts)
