"""Opt-in own-test sender. Not wired into HTTP; selectors require live acceptance.

Only explicit send may launch the slot's native profile. No retry of a send,
no legacy fallback, no private stores, no chat/body dumps or image capture.
"""
import re
from mailing_campaigns import outbound_text, OutboundFailure


class WhatsAppTestAdapter:
    def __init__(self, registry, allowed_endpoint, *, native_factory=None):
        if not isinstance(allowed_endpoint, str) or not re.fullmatch(
                r'https://wa[.]me/[1-9][0-9]{6,14}', allowed_endpoint):
            raise ValueError('Invalid own-test endpoint')
        self.registry = registry
        self.allowed_endpoint = allowed_endpoint
        self.phone = allowed_endpoint.rsplit('/', 1)[1]
        self._native_factory = native_factory

    @staticmethod
    def _slot(channel, account_id):
        from account_registry import DEFAULT_IDS
        if channel != 'whatsapp' or not isinstance(account_id, str) or not re.fullmatch(
                '[a-f0-9]{32}', account_id) or account_id == DEFAULT_IDS['whatsapp']:
            raise RuntimeError('Own-test slot refused')

    @staticmethod
    def _phone(value):
        if not isinstance(value, str) or not re.fullmatch(r'\+?[0-9 ()\-\u00a0]{7,30}', value):
            raise RuntimeError('Phone identity unavailable')
        digits = re.sub(r'[^0-9]', '', value)
        if not re.fullmatch('[1-9][0-9]{6,14}', digits):
            raise RuntimeError('Phone identity unavailable')
        return digits

    def _ready(self, service, account_id):
        if not all(hasattr(service, key) for key in ('_lock', '_guard', '_profile', '_stop')):
            raise RuntimeError('Native slot unavailable')
        thread = service._thread
        if thread is not None and thread.is_alive():
            raise RuntimeError('Authentication active')
        # A restart resets the in-memory phase, not the saved own-profile receipt.
        # This is preflight only: _send_page still requires fresh UI identities.
        # All active/error/expired/unknown phases and explicit cancellation refuse.
        if service._phase not in ('connected', 'disconnected') or service._stop.is_set():
            raise RuntimeError('Slot not connected')
        receipt = self.registry._cache('whatsapp', account_id).record
        if not receipt.get('last_observed'):
            raise RuntimeError('Own-profile receipt unavailable')
        return self._phone(receipt.get('phone'))

    def available(self, channel, account_id):
        # No status/snapshot/cache decoration: those can persist observations.
        try:
            self._slot(channel, account_id)
            with self.registry._lock:
                service = self.registry.service(channel, account_id)
                if not service._lock.acquire(blocking=False):
                    raise RuntimeError('Slot busy')
                try:
                    self._ready(service, account_id)
                finally:
                    service._lock.release()
            return {'ready': True, 'reason': 'Explicit own-test only; fresh identity required'}
        except Exception:
            return {'ready': False, 'reason': 'Slot unavailable, busy or missing own receipt'}

    @staticmethod
    def validate_text(text):
        return outbound_text('whatsapp',text)

    def send(self, channel, account_id, endpoint, text):
        if channel != 'whatsapp' or endpoint != self.allowed_endpoint:
            raise ValueError('Own-test destination refused')
        self._slot(channel, account_id)
        self.validate_text(text)
        evidence=dict(stage='preflight',error_code='preflight_failed',send_invoked=False)
        try:
            # Same order as registry lifecycle: registry -> service -> profile.
            # Holding registry lock prevents archive/removal throughout cleanup.
            with self.registry._lock:
                service = self.registry.service(channel, account_id)
                if not service._lock.acquire(blocking=False):
                    raise RuntimeError('Slot busy')
                try:
                    owner = self._ready(service, account_id)
                    with service._guard():
                        factory = self._native_factory
                        if factory is None:
                            from functools import partial
                            from account_whatsapp_native import native_context
                            factory = partial(native_context, headless=True)
                        with factory(service._profile, service._stop) as context:
                            page = context.new_page()
                            # Headless Chrome's small default uses a different chat
                            # layout; retain the verified desktop controls without a window.
                            page.set_viewport_size({'width':1440,'height':900})
                            page.set_default_timeout(1500)
                            page.goto('https://web.whatsapp.com/send?phone=' + self.phone,
                                      wait_until='domcontentloaded', timeout=30000)
                            receipt=self._send_page(page, owner, text, service._stop)
                            evidence.update(stage='provider_receipt',error_code='adapter_failed',send_invoked=True,provider_accepted=True)
                            return receipt
                finally:
                    service._lock.release()
        except OutboundFailure: raise
        except Exception:
            # Never forward browser diagnostics (can include message/URL/DOM).
            raise OutboundFailure(evidence) from None

    @staticmethod
    def _one(page, selector):
        locator = page.locator(selector)
        if locator.count() != 1 or not locator.is_visible():
            raise RuntimeError('Required UI ambiguous or unavailable')
        return locator

    @staticmethod
    def _challenge(page):
        # Presence/visibility only. Never read QR contents or challenge text.
        selector = ('[data-ref] canvas, [data-testid="qrcode"], '
                    'iframe[title*="captcha" i], [data-testid="captcha"], '
                    '[data-testid="challenge"]')
        nodes = page.locator(selector)
        if nodes.count() > 10 or any(nodes.nth(i).is_visible() for i in range(nodes.count())):
            raise RuntimeError('Authentication/challenge required')

    def _wait_one(self, page, selector, *, timeout=35000):
        import time
        deadline = time.monotonic() + timeout / 1000
        while True:
            self._challenge(page)
            locator = page.locator(selector)
            count = locator.count()
            if count > 1:
                raise RuntimeError('Required UI ambiguous')
            if count == 1 and locator.is_visible():
                return locator
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('Required UI unavailable')
            page.wait_for_timeout(min(100, remaining * 1000))

    def _owner(self, page):
        self._wait_one(page, '#app button[aria-label="Profile"], '
                  '#app button[aria-label="Профиль"]').evaluate('(e)=>e.click()',timeout=1500)
        panel = self._wait_one(page, '#app [data-testid="profile-drawer"]')
        header = panel.locator('[data-testid="profile-drawer-header"]')
        # Modern headers also contain close/edit controls. Prove the exact own
        # Profile label, not the concatenated text of the entire control header.
        if (header.count() != 1 or header.locator('span').filter(
                has_text=re.compile(r'^(Profile|Профиль)$')).count() != 1):
            raise RuntimeError('Own profile not proven')
        fields = panel.locator('span,label').filter(has_text=re.compile(r'^(Phone number|Номер телефона)$'))
        if fields.count() != 1:
            raise RuntimeError('Own phone ambiguous')
        value = fields.locator('xpath=following-sibling::*[1]').inner_text(timeout=1500)
        phone = self._phone(value.strip())
        close = panel.locator('button[aria-label="Close"], button[aria-label="Закрыть"]')
        if close.count() != 1:
            raise RuntimeError('Own profile close unavailable')
        close.evaluate('(e)=>e.click()',timeout=1500)
        return phone

    def _target(self, page):
        title = self._one(page, '#main header [data-testid="conversation-info-header-chat-title"]')
        # The unique rendered exact phone is proof, never a name-only header.
        # A duplicated title is not independent proof, but must not contradict it.
        visible = title.inner_text(timeout=1500).strip()
        attribute = title.get_attribute('title', timeout=1500)
        if (self._phone(visible) != self.phone or
                (attribute and self._phone(attribute) != self.phone)):
            raise RuntimeError('Target identity mismatch')

    def _rows(self, page):
        sender_selector = ('[data-testid="msg-container"] > div > div > '
                           'span:is([aria-label="Вы:"], [aria-label="You:"])')
        rows = page.locator('#main .message-out[data-id], '
                            '#main [data-id][data-testid^="conv-msg-"]:has(' + sender_selector + ')')
        count = rows.count()
        if count > 40:
            raise RuntimeError('Readback bound exceeded')
        result = {}
        prefix = 'true_' + self.phone + '@c.us_'
        for index in range(count):
            row = rows.nth(index)
            ident = row.get_attribute('data-id', timeout=1500)
            legacy = (isinstance(ident, str) and len(ident) <= 180
                      and ident.startswith(prefix)
                      and re.fullmatch(r'[A-Za-z0-9_@.:-]+', ident))
            modern = False
            if isinstance(ident, str) and re.fullmatch(r'[A-Fa-f0-9]{16,64}', ident):
                container = row.locator('[data-testid="msg-container"]')
                # The empty accessibility prefix may have zero size. Its own
                # visibility is not evidence; the containing message must render.
                markers = container.locator(':scope > div > div > span[aria-label]')
                modern = (row.get_attribute('data-testid', timeout=1500) == 'conv-msg-' + ident
                          and row.is_visible() and container.count() == 1
                          and container.is_visible() and markers.count() == 1
                          and markers.get_attribute('aria-label', timeout=1500) in ('Вы:', 'You:')
                          and container.evaluate('(e,id) => e.closest("[data-id]")?.getAttribute("data-id") === id', ident))
            if not (legacy or modern) or ident in result:
                raise RuntimeError('Outgoing identity ambiguous')
            result[ident] = row
        return result

    @staticmethod
    def _acknowledged(row):
        if (row.get_attribute('data-testid') or '').startswith('conv-msg-'):
            meta = row.locator('[data-testid="msg-meta"]')
            if meta.count() != 1 or not meta.is_visible():
                return False
            # Modern accessibility status labels include surrounding whitespace.
            ack = meta.locator('[aria-label]')
            matches = []
            if ack.count() > 10:
                return False
            for index in range(ack.count()):
                candidate = ack.nth(index)
                label = (candidate.get_attribute('aria-label') or '').strip()
                if label in ('Sent','Delivered','Read','Отправлено','Доставлено','Прочитано'):
                    matches.append(candidate)
            return len(matches) == 1 and matches[0].is_visible()
        ack = row.locator('[data-icon="msg-check"], [data-icon="msg-dblcheck"]')
        return ack.count() == 1 and ack.is_visible()

    def _send_page(self, page, owner, text, stop):
        evidence=dict(stage='preflight',error_code='preflight_failed',send_invoked=False)
        try:
            return self._send_page_checked(page,owner,text,stop,evidence)
        except Exception:
            raise OutboundFailure(evidence) from None

    def _send_page_checked(self, page, owner, text, stop, evidence):
        import time
        self._challenge(page)
        self._wait_one(page, '#main header [data-testid="conversation-info-header-chat-title"]')
        self._wait_one(page, '#main footer [contenteditable="true"][role="textbox"]')
        if self._owner(page) != owner:
            raise RuntimeError('Fresh sender differs from receipt')
        self._target(page)
        composer = self._wait_one(page, '#main footer [contenteditable="true"][role="textbox"]')
        if composer.inner_text(timeout=1500).strip():
            raise RuntimeError('Existing draft refused')
        before = set(self._rows(page))  # IDs only; no pre-existing message text.
        composer.fill(text, timeout=1500)
        if composer.inner_text(timeout=1500) != text:
            raise RuntimeError('Composition mismatch')
        self._challenge(page)
        self._target(page)
        if stop.is_set():
            raise RuntimeError('Cancelled')
        send = self._one(page, '#main footer button:is([data-testid="compose-btn-send"], [aria-label="Send"], [aria-label="Отправить"])')
        if not send.is_enabled():
            raise RuntimeError('Send control disabled')
        # Exactly one DOM control action; pointer input is unavailable minimized.
        # Exceptions after here are uncertain, not retryable.
        evidence.update(stage='provider_send',error_code='provider_send_failed',send_invoked=True)
        send.evaluate('(e)=>e.click()', timeout=1500)
        evidence.update(stage='provider_receipt',error_code='provider_receipt_unconfirmed')
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self._challenge(page)
            self._target(page)
            rows = self._rows(page)
            new = set(rows) - before
            if len(new) > 1:
                raise RuntimeError('Multiple outgoing candidates')
            if len(new) == 1:
                ident = next(iter(new))
                row = rows[ident]
                content = row.locator('.selectable-text')
                if (content.count() == 1 and content.inner_text(timeout=1500) == text
                        and self._acknowledged(row)):
                    return {'status': 'accepted', 'provider_message_id': ident}
            if stop.is_set():
                break
            page.wait_for_timeout(100)
        raise RuntimeError('Missing unique acknowledged outgoing message')
