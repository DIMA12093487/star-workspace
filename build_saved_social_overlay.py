"""Build a replacement enrichment overlay from finite cached public reads.

Writes ONLY explicit --output (staging/scratch). Publishing is a separate guarded
operation. Original jobs, CRM records and provider/outbound stores are never opened
for writes. No network or browser operation is performed.
"""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from social_saved_inventory import saved_inventory
from social_contact_overlay import SocialContactOverlay
from social_contact_enrichment import enrich_public_social_contacts


def build(data_dir, cache_path, output):
    output = Path(output)
    if output.exists():
        raise ValueError('Output already exists; refuse destructive replacement')
    inventory = saved_inventory(Path(data_dir).resolve())
    with sqlite3.connect(Path(cache_path).resolve().as_uri()+'?mode=ro', uri=True) as db:
        pages = {url: json.loads(raw) for url, raw in db.execute('SELECT url,result FROM pages')}
    missing = set(inventory['urls']) - set(pages)
    if missing:
        raise ValueError(f'Public read not attempted for {len(missing)} original destinations')
    overlay = SocialContactOverlay(output)
    types = Counter()
    statuses = Counter()
    detail_count = 0
    fetch_cache = {}
    for url in inventory['urls']:
        family = 'telegram' if url.startswith('https://t.me/') else 'vk'
        facts = enrich_public_social_contacts({family: [url]}, lambda dest: pages.get(dest, {}).get('html', ''), cache=fetch_cache)
        types[facts.get('social_contact_types', {}).get(url, 'unknown')] += 1
        statuses[pages[url].get('status', 'unavailable')] += 1
        detail_count += len(facts.get('public_contact_details', []))
        # Checked means the attempt/evidence was processed, not that unknown
        # becomes affirmative, nor that private contacts were made accessible.
        overlay.put(url, facts, status='checked')
    changed = Counter()
    for record in inventory['records']:
        if overlay.apply(record['facts']) != record['facts']:
            changed['crm_occurrences' if record['kind']=='crm' else 'saved_rows'] += 1
    with sqlite3.connect(output.resolve().as_uri()+'?mode=ro', uri=True) as db:
        count = db.execute('SELECT count(*) FROM social_contact_enrichment').fetchone()[0]
    assert count == len(inventory['urls'])
    return dict(destinations=count, types=dict(types), public_read_status=dict(statuses), public_contact_details=detail_count,
                projected_changes=dict(changed), jobs=inventory['jobs'], crm_occurrences=inventory['crm_occurrences'], output=str(output))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data-dir', required=True)
    p.add_argument('--cache-db', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    report = build(a.data_dir, a.cache_db, a.output)
    Path(a.output+'.report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
