"""Transactional accepted-result index. Jobs and leads remain authoritative history."""
import hashlib
import json

VERSION = 'accepted-identities-v1'
TABLES = {'local_identity_meta', 'local_identity_jobs', 'local_accepted_identities'}


def identities(record, identity):
    if not isinstance(record, dict):
        raise ValueError('invalid historical result')
    for field in ('key', 'name', 'site', 'maps_url'):
        if field in record and record[field] is not None and not isinstance(record[field], str):
            raise ValueError('invalid historical identity field')
    chain = record.get('chain_id')
    if chain is not None and type(chain) not in (str, int):
        raise ValueError('invalid historical chain')
    keys = identity(record)
    if any(not isinstance(key, str) or not key.strip() for key in keys):
        raise ValueError('invalid historical identity')
    if type(chain) in (str, int) and str(chain).strip():
        keys.add('chain:' + str(chain))
    return keys


def digest(keys):
    return hashlib.sha256(json.dumps(sorted(keys), ensure_ascii=False).encode('utf-8')).hexdigest()


class LocalIdentityIndex:
    def __init__(self, db, identity):
        self.db, self.identity = db, identity
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not TABLES & existing:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE local_identity_meta (version TEXT PRIMARY KEY)')
                db.execute('CREATE TABLE local_identity_jobs (job_id TEXT PRIMARY KEY, valid INTEGER NOT NULL, key_count INTEGER NOT NULL, digest TEXT NOT NULL)')
                db.execute('CREATE TABLE local_accepted_identities (identity TEXT NOT NULL, job_id TEXT NOT NULL, PRIMARY KEY(identity,job_id)) WITHOUT ROWID')
                db.execute('CREATE INDEX local_accepted_job ON local_accepted_identities(job_id)')
                for jid, data in db.execute('SELECT id,data FROM jobs').fetchall():
                    try:
                        job = json.loads(data)
                    except (ValueError, TypeError):
                        job = {}
                    self.replace(jid, job)
                db.execute('INSERT INTO local_identity_meta VALUES (?)', (VERSION,))
                # Out-of-band history writes must never leave a trusted stale index.
                for action in ('INSERT', 'UPDATE'):
                    db.execute(f'''CREATE TRIGGER local_identity_dirty_{action.lower()} AFTER {action} ON jobs
                        BEGIN INSERT OR REPLACE INTO local_identity_jobs VALUES (NEW.id,0,0,''); END''')
                db.execute('''CREATE TRIGGER local_identity_dirty_delete AFTER DELETE ON jobs
                    BEGIN UPDATE local_identity_jobs SET valid=0 WHERE job_id=OLD.id; END''')
        self.check_schema()
        self.reconcile_unchanged_dirty()

    def reconcile_unchanged_dirty(self):
        """Verify metadata-only external writes; never trust a changed identity set.

        Dirty triggers intentionally erase the checksum, not identity rows. A
        restart can certify those rows only against fully validated history.
        Mismatches and malformed histories remain dirty and fail closed.
        """
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            dirty = self.db.execute('''SELECT j.id,j.data FROM jobs j
                JOIN local_identity_jobs s ON s.job_id=j.id
                WHERE s.valid=0 AND s.key_count=0 AND s.digest='' ''').fetchall()
            for jid, data in dirty:
                try:
                    results = json.loads(data)['results']
                    if not isinstance(results, list):
                        raise ValueError('invalid historical results')
                    expected = set()
                    for record in results:
                        expected.update(identities(record, self.identity))
                except (ValueError, TypeError, KeyError, AttributeError):
                    continue
                stored = {row[0] for row in self.db.execute(
                    'SELECT identity FROM local_accepted_identities WHERE job_id=?', (jid,))}
                if stored == expected:
                    self.db.execute('''UPDATE local_identity_jobs SET valid=1,key_count=?,digest=?
                        WHERE job_id=?''', (len(expected), digest(expected), jid))

    def check_schema(self):
        if self.db.execute('SELECT version FROM local_identity_meta').fetchall() != [(VERSION,)]:
            raise ValueError('incomplete local identity migration')
        triggers = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        if not {'local_identity_dirty_insert', 'local_identity_dirty_update', 'local_identity_dirty_delete'} <= triggers:
            raise ValueError('incomplete local identity triggers')

    def replace(self, jid, job):
        keys = set()
        valid = 1
        try:
            results = job['results']
            if not isinstance(results, list):
                raise ValueError('invalid historical results')
            for record in results:
                keys.update(identities(record, self.identity))
        except (ValueError, TypeError, KeyError, AttributeError):
            # Preserve legacy Store.update acceptance; fail closed when read for dedup.
            valid = 0
            keys = set()
        self.db.execute('DELETE FROM local_accepted_identities WHERE job_id=?', (jid,))
        self.db.executemany('INSERT INTO local_accepted_identities VALUES (?,?)', ((key, jid) for key in sorted(keys)))
        self.db.execute('INSERT OR REPLACE INTO local_identity_jobs VALUES (?,?,?,?)', (jid, valid, len(keys), digest(keys)))

    def known(self, current):
        self.check_schema()
        # Missing/orphan state is corruption, even if its identity set was empty.
        if self.db.execute('''SELECT 1 FROM jobs j LEFT JOIN local_identity_jobs s ON s.job_id=j.id
                WHERE s.job_id IS NULL UNION ALL
                SELECT 1 FROM local_identity_jobs s LEFT JOIN jobs j ON s.job_id=j.id WHERE j.id IS NULL LIMIT 1''').fetchone():
            raise ValueError('incomplete local identity history')
        states = {jid: (valid, count, checksum) for jid, valid, count, checksum in self.db.execute('SELECT * FROM local_identity_jobs')}
        grouped = {jid: set() for jid in states}
        for key, jid in self.db.execute('SELECT identity,job_id FROM local_accepted_identities'):
            if jid not in grouped:
                raise ValueError('orphan identity')
            grouped[jid].add(key)
        known = set()
        for jid, keys in grouped.items():
            valid, count, checksum = states[jid]
            if count != len(keys) or checksum != digest(keys):
                raise ValueError('corrupt local identity index')
            if jid == current:
                continue
            if valid != 1:
                raise ValueError('invalid historical results')
            known.update(keys)
        return known
