"""Collect saved job + CRM identities without reading account/auth databases."""
import json, sqlite3
from pathlib import Path
from social_contact_types import canonical_url

def saved_inventory(data_dir):
    data_dir=Path(data_dir); records=[]; jobs_count=0; crm_count=0
    source=data_dir/'workspace.sqlite3'
    if source.exists():
        with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as c:
            for (raw,) in c.execute('SELECT data FROM jobs'):
                job=json.loads(raw);jobs_count+=1
                for row in job.get('results',[]):
                    if isinstance(row,dict):records.append({'kind':job.get('kind','maps'),'key':row.get('key'),'facts':row,'job_id':job.get('id')})
    source=data_dir/'lead-workspace.sqlite3'
    if source.exists():
        with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as c:
            for raw,lead_id in c.execute('SELECT facts,lead_id FROM workspace_occurrences'):
                facts=json.loads(raw);crm_count+=1
                if isinstance(facts,dict):records.append({'kind':'crm','key':lead_id,'facts':facts})
    urls=set(); links=0
    for record in records:
        facts=record['facts']
        for family in ('telegram','vk'):
            for key in (family,family+'_url',family+'_urls'):
                values=facts.get(key,[])
                if isinstance(values,str):values=[values]
                if not isinstance(values,list):continue
                for url in values:
                    canonical=canonical_url(url)
                    if canonical:urls.add(canonical);links+=1
    return {'jobs':jobs_count,'crm_occurrences':crm_count,'records':records,'urls':sorted(urls),'raw_links':links}
