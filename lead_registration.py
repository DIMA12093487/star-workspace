"""Bounded, serial registration enrichment for an explicitly selected business job.

Telegram: https://core.telegram.org/method/contacts.resolvePhone (one call / 3s).
No login, contact import, outbound messages, or URL-based registration inference.
"""
import copy
import time

from messenger_registration import normalize_phone


def _unchecked(provider, phone, status, reason):
    return dict(provider=provider, phone=phone, status=status, reason=reason,
                exists=None, checked_at=None, url=None, cached=False,
                company_identity_verified=False, outbound_allowed=False,
                messages_sent=0, contacts_imported=0, retry_after=None)


def enrich_registration(store, job_id, result, cancel, deadline, *,
                        clock=time.monotonic, wait=None, max_lookups=32):
    """Return a deep-copied reader result; publish rows without final job status.

    deadline is an absolute monotonic deadline shared with the reader. The caller
    owns completion/status/finished_at. Store.registration is the shared service.
    wait defaults to cancel.wait; injected clock/wait are for offline tests only.
    """
    output = copy.deepcopy(result)
    rows = output.get('results', [])
    wait = wait or cancel.wait
    service = store.registration
    cache = {}
    attempts = 0
    next_probe = clock()
    circuit = None
    progress = copy.deepcopy(output.get('progress', {}))
    progress.update(stage='registration', registration_rows=0, registration_lookups=0)

    def publish():
        store.update(job_id, {'results': rows, 'progress': progress})

    # Bind every subsequent service request to the saved shortlist before probing.
    publish()
    for index, row in enumerate(rows):
        phones = []
        for value in row.get('phones', []):
            try:
                phone = normalize_phone(value)
            except ValueError:
                continue
            if phone not in phones:
                phones.append(phone)
        checks = []
        for phone in phones:
            stopped_reason=output.get('summary',{}).get('reason')
            if stopped_reason in ('source_unavailable','cancelled','deadline'):
                checked = _unchecked('telegram', phone, 'pending', stopped_reason)
            elif row.get('preparation_status') == 'pending':
                checked = _unchecked('telegram', phone, 'pending', 'not_prepared')
            elif phone in cache:
                checked = copy.deepcopy(cache[phone])
                checked['cached'] = True
            elif cancel.is_set():
                checked = _unchecked('telegram', phone, 'pending', 'cancelled')
            elif clock() >= deadline:
                checked = _unchecked('telegram', phone, 'pending', 'deadline_exhausted')
            elif attempts >= max_lookups:
                checked = _unchecked('telegram', phone, 'skipped', 'skipped_budget')
            elif circuit:
                checked = _unchecked('telegram', phone, 'unavailable', circuit)
            else:
                delay = max(0, next_probe - clock())
                if delay >= deadline - clock():
                    checked = _unchecked('telegram', phone, 'pending', 'deadline_exhausted')
                elif delay and wait(delay):
                    checked = _unchecked('telegram', phone, 'pending', 'cancelled')
                elif cancel.is_set() or clock() >= deadline:
                    checked = _unchecked('telegram', phone, 'pending', 'cancelled' if cancel.is_set() else 'deadline_exhausted')
                else:
                    body = dict(source='job', job_id=job_id, key=row.get('key'),
                                provider='telegram', phone=phone)
                    attempts += 1
                    checked = service.check(body, timeout=min(35, max(0, deadline - clock())))
                    # The service sets its gate AFTER entering check(). Pacing
                    # from our pre-call timestamp can race it by milliseconds.
                    # A fresh interval after completion also respects its gate.
                    next_probe = clock() + 3
                    cache[phone] = copy.deepcopy(checked)
                    if checked['status'] == 'unavailable':
                        circuit = checked['reason']
            checks.append(checked)
        if not phones:
            checks.append(_unchecked('telegram', None, 'unavailable', 'no_full_phone'))
        checks.extend([_unchecked('whatsapp', None, 'unavailable', 'no_account_session'),
                       _unchecked('vk', None, 'unavailable', 'unsupported_lookup')])
        row['registration_checks'] = checks
        progress.update(registration_rows=index + 1, registration_lookups=attempts)
        publish()
    output['progress'] = progress
    return output
