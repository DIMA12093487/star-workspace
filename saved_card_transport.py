"""Source-specific saved-card reads; contact-site HTTP remains separate.

The caller holds the accepted refresh operation/profile admission gate until
this context closes. No browser is opened on status/constructor calls.
"""
from contextlib import contextmanager
import re
import maps_reader as m

@contextmanager
def detail_transport(manager, operation, *, fetch=None):
    kind=operation.get('kind')
    ident=operation.get('id')
    if kind not in ('maps','google_maps','dgis') or not isinstance(ident,str) or not re.fullmatch(r'[a-f0-9]{32}',ident):
        raise ValueError('Invalid saved-card operation')
    if fetch is not None:
        yield fetch
        return
    if kind!='dgis':
        yield m.SafeHTTP().get
        return
    from dgis_transport import PublicBrowserTransport
    transport=PublicBrowserTransport(
        profile_dir=manager.dgis_profile_dir,
        evidence_dir=manager.store.path/'evidence'/('card-refresh-'+ident),
        headless=False)
    def fetch_html(url):
        response=transport.get(url)
        if isinstance(response,str):return response
        if not isinstance(response,dict):raise m.p.Unavailable('2GIS: invalid detail response')
        status=response.get('status',200)
        if status in (403,429):raise m.p.Blocked('2GIS: access restriction; no bypass')
        if status!=200 or not isinstance(response.get('html'),str) or response.get('complete') is False:
            raise m.p.Unavailable('2GIS: unavailable detail document')
        from dgis_transport import same_public_document
        if not same_public_document(url,response.get('url',url)):
            raise m.p.Unavailable('2GIS: unexpected detail document redirect')
        return response['html']
    try:
        yield fetch_html
    finally:
        transport.close()
