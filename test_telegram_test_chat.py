"""TESTONLY: genuine HTTP path, temporary DB, injected offline transport only."""
import unittest
import uuid
from pathlib import Path
import test_server


class TestChatHTTP(unittest.TestCase):
    setUp = test_server.HTTPTests.setUp
    stop = test_server.HTTPTests.stop
    request = test_server.HTTPTests.request

    def test_restart_marks_inflight_reservation_unknown_and_still_blocks_resend(self):
        import server
        from pathlib import Path
        path=Path(self.tmp.name)/'test-chat-restart-TESTONLY'
        first=server.Store(path)
        try:
            state=first.test_chat._read()
            state['operations'].append(dict(operation_key=str(uuid.uuid4()),text='TESTONLY in flight',state='sending',
                                           reason='in_progress',created_at='2026-10-15T09:00:00+00:00',
                                           message_id=None,random_id=123456789))
            state.update(state='sending',reason='in_progress')
            with first.lock,first.db: first.test_chat._save(state)
        finally: first.close()
        second=server.Store(path)
        second.test_chat.adapter=lambda payload:(_ for _ in ()).throw(AssertionError('TESTONLY transport forbidden'))
        try:
            operations=second.test_chat.snapshot()['operations']
            self.assertEqual(operations[-1]['state'],'unknown')
            self.assertEqual(operations[-1]['reason'],'interrupted_operation')
            self.assertIsNone(operations[-1]['message_id'])
            with self.assertRaises(server.Conflict):
                second.test_chat.send({'text':'TESTONLY manual retry','operation_key':str(uuid.uuid4())})
        finally: second.close()

    def test_same_operation_is_never_transported_twice_across_restart(self):
        import server
        from pathlib import Path
        path=Path(self.tmp.name)/'test-chat-once-TESTONLY'
        calls=[]
        first=server.Store(path)
        first.test_chat.adapter=lambda payload:(calls.append(payload) or dict(state='sent-on-server',
            reason='verified_readback',actor_id=8894359133,recipient_id=7713568726,message_id=404,
            text=payload['text'],baseline=400,sent_at='2026-10-15T09:00:00+00:00'))
        body={'operation_key':str(uuid.uuid4()),'text':'TESTONLY once'}
        try:
            self.assertEqual(first.test_chat.send(body)['operations'][0]['state'],'sent-on-server')
            self.assertEqual(len(calls),1)
        finally: first.close()
        second=server.Store(path)
        second.test_chat.adapter=lambda payload:(_ for _ in ()).throw(AssertionError('TESTONLY transport forbidden'))
        try:
            self.assertEqual(second.test_chat.send(body)['operations'][0]['state'],'sent-on-server')
            self.assertEqual(len(calls),1)
            with self.assertRaises(server.Conflict):
                second.test_chat.send({'text':'TESTONLY other','operation_key':body['operation_key']})
        finally: second.close()

    def test_uncertain_send_is_resolved_only_by_server_readback(self):
        sent_key=str(uuid.uuid4())
        def send_adapter(payload):
            return dict(state='unknown',reason='timeout',actor_id=8894359133,recipient_id=7713568726,baseline=900,message_id=None,text=None,sent_at=None)
        self.store.test_chat.adapter=send_adapter
        self.assertEqual(self.request('/api/test-chat/send','POST',{'operation_key':sent_key,'text':'TESTONLY resolve me'})[0],200)
        self.assertEqual(self.request('/api/test-chat')[1]['operations'][0]['state'],'unknown')
        created=self.request('/api/test-chat')[1]['operations'][0]['created_at']
        def window(texts):
            return dict(state='refreshed',reason='refreshed',actor_id=8894359133,recipient_id=7713568726,baseline=900,
                        window_marker=905,messages=[dict(id=901+i,date='2026-10-15T23:59:00+00:00',direction='out',text=t) for i,t in enumerate(texts)])
        self.store.test_chat.adapter=lambda payload: window(['TESTONLY unrelated'])
        self.request('/api/test-chat/refresh','POST',{})
        self.assertEqual(self.request('/api/test-chat')[1]['operations'][0]['state'],'unknown')
        self.store.test_chat.adapter=lambda payload: window(['TESTONLY resolve me','TESTONLY resolve me'])
        self.request('/api/test-chat/refresh','POST',{})
        self.assertEqual(self.request('/api/test-chat')[1]['operations'][0]['state'],'unknown')
        self.store.test_chat.adapter=lambda payload: window(['TESTONLY resolve me'])
        status,value,_=self.request('/api/test-chat/refresh','POST',{})
        self.assertEqual(status,200)
        operation=value['operations'][0]
        self.assertEqual(operation['state'],'sent-on-server')
        self.assertEqual(operation['reason'],'reconciled_readback')
        self.assertEqual(operation['message_id'],901)
        self.assertGreaterEqual(operation['sent_at'],created)
        self.assertEqual(self.request('/api/test-chat/send','POST',{'operation_key':sent_key,'text':'TESTONLY resolve me'})[1],value)

    def test_second_operation_is_refused_while_one_is_in_flight(self):
        import threading
        import http.client
        import json as jsonlib
        started=threading.Event(); release=threading.Event()
        def slow_adapter(payload):
            started.set(); release.wait(5)
            return dict(state='sent-on-server',reason='verified_readback',actor_id=8894359133,
                        recipient_id=7713568726,message_id=777,text=payload['text'],baseline=400,
                        sent_at='2026-10-15T09:00:00+00:00')
        self.store.test_chat.adapter=slow_adapter
        results={}
        def poster(name,path,body):
            conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=10)
            conn.request('POST',path,body=jsonlib.dumps(body).encode(),
                         headers={'Origin':self.origin,'X-Repustar-Request':'1','Content-Type':'application/json'})
            response=conn.getresponse(); results[name]=(response.status,response.read()); conn.close()
        sender=threading.Thread(target=poster,args=('send','/api/test-chat/send',{'operation_key':str(uuid.uuid4()),'text':'TESTONLY inflight'}))
        sender.start(); self.assertTrue(started.wait(5))
        poster('refresh','/api/test-chat/refresh',{})
        self.assertEqual(results['refresh'][0],409)
        release.set(); sender.join(10)
        self.assertEqual(results['send'][0],200)
        self.assertEqual(jsonlib.loads(results['send'][1])['operations'][0]['state'],'sent-on-server')

    def test_worker_runs_isolated_and_refuses_foreign_payloads(self):
        import json as jsonlib
        import subprocess
        import communications as comm
        script=Path(comm.__file__).with_name('telegram_test_chat.py')
        base=[str(comm._INTERPRETER),'-B','-E','-s',str(script),'--test-chat']
        def run(action,payload):
            done=subprocess.run(base+[action],input=payload,stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,timeout=30,check=False)
            return done.returncode,jsonlib.loads(done.stdout)
        for action,payload in (('send',b'{}'),('refresh',b'{"action":"refresh","baseline":5,"started_at":"x","text":"TESTONLY"}'),
                               ('refresh',b'{"action":"send","baseline":null,"started_at":"x"}'),('refresh',b'not-json')):
            with self.subTest(payload=payload[:40]):
                code,value=run(action,payload)
                self.assertEqual(code,0)
                self.assertEqual(value['state'],'unknown')
                self.assertEqual(value['reason'],'invalid_transport_response')
        done=subprocess.run(base+['mute'],input=b'{}',stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,check=False)
        self.assertNotEqual(done.returncode,0)
        self.assertIn('pinned',done.stderr.decode('utf-8','replace'))

    def test_worker_telethon_symbols_resolve_in_the_installed_transport(self):
        import json as jsonlib
        import subprocess
        import communications as comm
        program = ('import telegram_test_chat as t, json; s=t._telethon_symbols(); '
                   'print(json.dumps({"rpc":s.rpc.__name__,"flood_is_rpc":issubclass(s.flood,s.rpc),'
                   '"flood":s.flood.__name__,"send":s.send.__name__,"history":s.history.__name__,'
                   '"resolve":s.resolve.__name__,"message":s.message.__name__}))')
        done = subprocess.run([str(comm._INTERPRETER), '-B', '-E', '-s', '-c', program],
                              cwd=str(Path(comm.__file__).parent), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', 'replace')[-400:])
        symbols = jsonlib.loads(done.stdout)
        self.assertEqual(symbols['rpc'], 'RPCError')
        self.assertTrue(symbols['flood_is_rpc'])
        self.assertEqual(symbols['flood'], 'FloodWaitError')
        self.assertEqual(symbols['send'], 'SendMessageRequest')
        self.assertEqual(symbols['history'], 'GetHistoryRequest')
        self.assertEqual(symbols['resolve'], 'ResolveUsernameRequest')

    def test_provider_rpc_failures_are_blocked_with_a_sanitized_error_name(self):
        import telegram_test_chat as chat
        for name,expected in (('PeerIdInvalidError',('blocked','provider_rejected','PeerIdInvalidError')),
                              ('UserPrivacyRestrictedError',('blocked','provider_rejected','UserPrivacyRestrictedError')),
                              ('RandomIdDuplicateError',('unknown','duplicate_random_id','RandomIdDuplicateError')),
                              ('AuthKeyUnregisteredError',('blocked','provider_rejected','AuthKeyUnregisteredError')),
                              ('TESTONLY_PRIVATE',('blocked','provider_rejected','RpcError'))):
            with self.subTest(name=name):
                fake=type(name,(Exception,),{})('TESTONLY_PRIVATE detail')
                outcome=chat._rpc_outcome(fake)
                self.assertEqual((outcome['state'],outcome['reason'],outcome['error_name']),expected)
                self.assertNotIn('TESTONLY_PRIVATE',str(outcome))
        blocked=self.store.test_chat._sanitize_result('send',{'state':'blocked','reason':'provider_rejected',
            'actor_id':8894359133,'recipient_id':7713568726,'error_name':'PeerIdInvalidError'},'x')
        self.assertEqual((blocked['state'],blocked['reason'],blocked['error_name']),('blocked','provider_rejected','PeerIdInvalidError'))
        hostile=self.store.test_chat._sanitize_result('send',{'state':'blocked','reason':'provider_rejected',
            'actor_id':8894359133,'recipient_id':7713568726,'error_name':'TESTONLY_PRIVATE'},'x')
        self.assertIsNone(hostile['error_name'])
        self.assertNotIn('TESTONLY_PRIVATE',str(hostile))

    def test_unverified_send_records_only_a_bounded_stage_code(self):
        chat=self.store.test_chat
        for stage in ('request_build','request_send','id_extract','readback','id_missing','readback_missing','readback_mismatch','readback_timeout'):
            with self.subTest(stage=stage):
                value=chat._sanitize_result('send',{'state':'unknown','reason':'unconfirmed','stage':stage,
                    'actor_id':8894359133,'recipient_id':7713568726},'x')
                self.assertEqual((value['state'],value['reason'],value['stage']),('unknown','unconfirmed',stage))
        internal=chat._sanitize_result('send',{'state':'unknown','reason':'internal_error','stage':'request_send',
            'error_name':'TypeError','actor_id':8894359133,'recipient_id':7713568726},'x')
        self.assertEqual((internal['state'],internal['reason'],internal['stage'],internal['error_name']),
                         ('unknown','internal_error','request_send','TypeError'))
        hostile=chat._sanitize_result('send',{'state':'unknown','reason':'unconfirmed','stage':'TESTONLY_PRIVATE',
            'actor_id':8894359133,'recipient_id':7713568726},'x')
        self.assertIsNone(hostile['stage'])
        self.assertNotIn('TESTONLY_PRIVATE',str(hostile))

    def test_uncertain_send_stays_unknown_and_blocks_further_sends(self):
        def TESTONLY_adapter(payload):
            return dict(state='unknown',reason='timeout',actor_id=8894359133,recipient_id=7713568726,baseline=400,message_id=None,text=None,sent_at=None)
        self.store.test_chat.adapter=TESTONLY_adapter
        body={'operation_key':str(uuid.uuid4()),'text':'TESTONLY uncertain'}
        status,value,_=self.request('/api/test-chat/send','POST',body)
        self.assertEqual(status,200); self.assertEqual(value['state'],'unknown')
        self.assertEqual(value['operations'][0]['reason'],'timeout')
        self.assertEqual(self.request('/api/test-chat/send','POST',{'operation_key':str(uuid.uuid4()),'text':'TESTONLY second'})[0],409)
        self.assertEqual(self.request('/api/test-chat/send','POST',body)[1],value)

    def test_send_reserves_before_transport_and_deduplicates_persisted_operation(self):
        calls=[]
        def TESTONLY_adapter(payload):
            calls.append(payload)
            reserved=self.request('/api/test-chat')[1]['operations'][0]
            self.assertEqual(reserved['state'],'sending')
            self.assertEqual(reserved['operation_key'],body['operation_key'])
            self.assertGreater(payload['random_id'],0)
            return dict(state='sent-on-server',reason='verified_readback',actor_id=8894359133,recipient_id=7713568726,baseline=400,message_id=401,text=payload['text'],sent_at='2026-10-15T09:00:00+00:00')
        self.store.test_chat.adapter=TESTONLY_adapter
        body={'operation_key':str(uuid.uuid4()),'text':'TESTONLY <b>plain</b> https://example.test/'}
        status,value,_=self.request('/api/test-chat/send','POST',body)
        self.assertEqual(status,200)
        self.assertEqual(value['operations'][0]['state'],'sent-on-server')
        self.assertEqual(value['operations'][0]['message_id'],401)
        self.assertEqual(self.request('/api/test-chat/send','POST',body)[1],value)
        self.assertEqual(len(calls),1)
        self.assertEqual(self.request('/api/test-chat/send','POST',body|{'text':'TESTONLY changed'})[0],409)
        for change in ({'recipient':'@nemgmt'},{'lead_id':'TESTONLY'},{'approved':True},{'path':'x'},{'text':'x'*1001},{'text':' '},{'operation_key':'invalid'}):
            self.assertEqual(self.request('/api/test-chat/send','POST',body|change)[0],400)
        self.assertEqual(len(calls),1)
        self.assertEqual(self.request('/api/leads')[1],[])
        self.assertEqual(self.request('/api/jobs')[1],[])

    def test_refresh_opens_window_marker_then_returns_bounded_text_only_window(self):
        seen=[]
        def TESTONLY_adapter(payload):
            seen.append(payload)
            if payload['baseline'] is None:
                return dict(state='refreshed',reason='window_opened',actor_id=8894359133,recipient_id=7713568726,baseline=900,window_marker=900,messages=[])
            return dict(state='refreshed',reason='refreshed',actor_id=8894359133,recipient_id=7713568726,baseline=900,window_marker=900,
                        messages=[dict(id=901,date='2026-10-15T09:05:00+00:00',direction='out',text='TESTONLY panel message')]+
                                 [dict(id=800+i,date='2026-10-01T00:00:00+00:00',direction='in',text='TESTONLY old '+str(i)) for i in range(40)]+
                                 [dict(id=990,date='2026-10-15T09:06:00+00:00',direction='in',text=None)])
        self.store.test_chat.adapter=TESTONLY_adapter
        status,first,_=self.request('/api/test-chat/refresh','POST',{})
        self.assertEqual(status,200)
        self.assertEqual(first['messages'],[])
        self.assertEqual(first['baseline'],900)
        self.assertEqual(first['reason'],'window_opened')
        status,second,_=self.request('/api/test-chat/refresh','POST',{})
        self.assertEqual(status,200)
        self.assertEqual(second['baseline'],900)
        self.assertEqual(len(second['messages']),1)
        self.assertEqual(second['messages'][0]['id'],901)
        self.assertEqual(second['messages'][0]['direction'],'out')
        self.assertEqual(seen[0],{'action':'refresh','baseline':None,'started_at':first['started_at']})
        self.assertEqual(seen[1]['action'],'refresh')
        self.assertEqual(set(seen[1]),{'action','baseline','started_at'})
        self.assertEqual(self.request('/api/test-chat')[1]['messages'],second['messages'])

    def test_adapter_response_is_sanitized_and_identity_is_enforced(self):
        chat=self.store.test_chat
        good=dict(state='sent-on-server',reason='verified_readback',actor_id=8894359133,recipient_id=7713568726,
                  message_id=402,text='TESTONLY exact',baseline=400,sent_at='2026-10-15T09:00:00+00:00')
        value=chat._sanitize_result('send',good,'TESTONLY exact')
        self.assertEqual(value['state'],'sent-on-server')
        for raw in (good|{'actor_id':7713568726},good|{'actor_id':None},good|{'recipient_id':1138168675},
                    good|{'recipient_id':8894359133},good|{'recipient_id':None},good|{'recipient_bot':True},
                    good|{'username':'TESTONLY_other'},good|{'phone':'TESTONLY_PRIVATE'},good|{'auth_key':'TESTONLY_PRIVATE'},
                    good|{'session':'TESTONLY_PRIVATE'},good|{'error':'TESTONLY_PRIVATE'},good|{'message_id':None},
                    good|{'text':'TESTONLY different'},good|{'reason':'TESTONLY_PRIVATE'},good|{'state':'delivered'},
                    good|{'state':'read'},None,[],'x',{'state':'sent-on-server'},good|{'messages':[{'id':1}]}):
            with self.subTest(kind=str(raw)[:40]):
                sanitized=chat._sanitize_result('send',raw,'TESTONLY exact')
                self.assertIn(sanitized['state'],('blocked','unknown'))
                self.assertIsNone(sanitized['message_id'])
                self.assertNotIn('TESTONLY_PRIVATE',str(sanitized))
        flood=chat._sanitize_result('send',{'state':'blocked','reason':'flood_wait','actor_id':8894359133,'recipient_id':7713568726,'retry_after':42},'TESTONLY exact')
        self.assertEqual((flood['state'],flood['reason'],flood['retry_after']),('blocked','flood_wait',42))
        self.assertIsNone(chat._sanitize_result('send',{'state':'blocked','reason':'flood_wait','actor_id':8894359133,'recipient_id':7713568726,'retry_after':'TESTONLY'},'x')['retry_after'])
        # An envelope carrying any unexpected key is not trusted at all, even with the right identities.
        hostile=chat._sanitize_result('send',{'state':'blocked','reason':'flood_wait','actor_id':8894359133,'recipient_id':7713568726,'retry_after':42,'phone':'TESTONLY_PRIVATE'},'x')
        self.assertIn(hostile['state'],('blocked','unknown'))
        self.assertNotIn('TESTONLY_PRIVATE',str(hostile))

    def test_passive_snapshot_and_strict_no_recipient_http_scope(self):
        status, value, _ = self.request('/api/test-chat')
        self.assertEqual(status, 200)
        self.assertEqual(value['state'], 'not_checked')
        self.assertEqual(value['recipient'], {'id':7713568726,'username':'nemgmt'})
        self.assertFalse(value['customer_messaging_allowed'])
        for body in ({'recipient':'@other'}, {'lead_id':'TESTONLY'}, {'keys':['TESTONLY']}, {'path':'x'}, {'allowlist':['@nemgmt']}):
            self.assertEqual(self.request('/api/test-chat/refresh','POST',body)[0],400)
        self.assertEqual(self.request('/api/test-chat/refresh','POST',{},headers={'Origin':''})[0],403)
        self.assertEqual(self.request('/api/test-chat',headers={'Host':'evil'})[0],403)
        self.assertEqual(self.request('/api/test-chat')[1],value)


