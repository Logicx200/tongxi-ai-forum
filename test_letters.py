"""私信使用合成消息、临时数据库和模拟模型验证。不读取实际用户数据。"""
import io, json, sqlite3, tempfile, threading, unittest, http.client
from pathlib import Path
from unittest.mock import patch
from forum import Forum,Problem,encode
from server import LocalServer,Handler,HOST,upgrade_snapshot
from tests import profile,answer
from win_vault import VaultError


class Letters(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'dm.db';self.now=1790100000.;self.out=[];self.sent=[];self.serial=0
        self.f=self.open()
        if not self.f.vault.available:
            self.f.db.close();self.skipTest('Windows DPAPI required')
        for name in ['甲','乙','丙','丁']:
            self.f.change('member',profile(name,remember=True))
        self.pid=self.f.studio_request({'op':'create','name':'模拟资料','goal':'只有工程知道的数据 137YQ'},'studio')['project']
        self.t=self.f.change('topic',{'title':'公开话题 5TNF','intro':'仅公开','seats':[1,2,3,4],
            'project':self.pid,'share_project':True,'attachments':[{'name':'资料.md','text':'附件独有信息 AA8A'}],'share_attachments':True})['id']
    def open(self):return Forum(self.path,self.mock,lambda:self.now)
    def tearDown(self):self.f.db.close()
    def mock(self,url,key,payload):
        self.sent.append(payload)
        msg=self.out.pop(0) if self.out else '正常的测试回复'
        if isinstance(msg,Exception):raise msg
        if isinstance(msg,tuple):return msg[0]
        return answer(content=json.dumps(msg,ensure_ascii=False) if isinstance(msg,dict) else msg,tokens=70)
    def dm(self,op,**d):return self.f.private_request({'op':op,**d})
    def send(self,mid,body,ask=True):
        self.serial+=1
        return self.dm('send',peer=mid,text=body,ask=ask,nonce=f'nonce-{self.serial:020d}')
    def start(self,starters=None,peers=None,mode='now',replies=1,audience='any'):
        return self.dm('start',starters=starters or [1],peers=peers or [1,2,3,4],mode=mode,replies=replies,audience=audience,confirm=True)
    def pump(self,seconds=35):self.now+=seconds;self.f.pump()
    def reenter(self):
        self.f.change('shutdown',{});self.f.db.close();self.f=self.open()
    def test_no_activation_or_unexpected_cost(self):
        for _ in range(6):self.pump()
        self.assertFalse(self.sent);self.assertFalse(self.dm('panel')['session'])
        self.assertEqual(len(self.dm('panel')['threads']),4);self.assertEqual(self.dm('observe')['total'],0)
        self.assertEqual(self.dm('panel')['spent'],0)
        self.f.change('run',{'id':self.t,'mode':'step'});self.pump()
        self.pump();self.assertEqual(len(self.sent),1);self.assertFalse(self.f.mail.queue)
    def test_user_pair_reply_and_read_receipt(self):
        self.out=['这是只发给本机的消息 R22']
        r=self.send(1,'用户测试信息 T11');self.assertTrue(r['queued']);self.assertEqual(len(self.sent),0)
        self.pump();self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.state(self.t)['inbox']['unread'],1)
        s=self.dm('history',peer=1)['messages'];self.assertEqual([m['sender'] for m in s],[0,1]);self.assertEqual(s[1]['text'],'这是只发给本机的消息 R22')
        self.assertEqual(self.dm('history',peer=2)['messages'],[]);self.assertFalse(self.dm('observe')['messages'])
        with self.assertRaises(Problem):self.dm('seen',peer=2,upto=s[1]['id'])
        self.dm('seen',peer=1,upto=s[1]['id']);self.assertEqual(self.dm('panel')['unread'],0)
        self.assertEqual(self.f.topic(self.t)['total'],0)
        self.assertEqual(self.f.studio.summary(self.pid)['spent'],0);self.assertEqual(self.f.accounting(1)['spent'],0)
        self.assertEqual(self.dm('panel')['spent'],70);self.assertNotIn('T11',str(self.f.state(self.t)))
        self.assertNotIn('R22',str(self.f.studio_request({'project':self.pid,'view':'log'},'studio_view')))
        self.assertNotIn('137YQ',str(self.sent));self.assertNotIn('5TNF',str(self.sent));self.assertNotIn('AA8A',str(self.sent))
        self.f.change('run',{'id':self.t,'mode':'step'});self.pump()
        self.assertNotIn('T11',str(self.sent[-1]));self.assertNotIn('R22',str(self.sent[-1]))
    def test_personal_send_without_calls_cancel_and_dedup(self):
        req={'peer':2,'text':'仅留言','ask':False,'nonce':'1234567890abcdef'}
        a=self.dm('send',**req);self.assertEqual(a,self.dm('send',**req));self.pump();self.assertFalse(self.sent)
        with self.assertRaises(Problem):self.dm('send',**dict(req,peer=3))
        with self.assertRaises(Problem):self.dm('send',**dict(req,sender=1))
        self.dm('reply',peer=2,last=a['id']);self.dm('cancel',peer=2);self.pump();self.assertFalse(self.sent)
        self.dm('reply',peer=2,last=a['id']);self.pump();self.assertEqual(len(self.sent),1)
        with self.assertRaises(Problem):self.dm('reply',peer=2,last=a['id'])
        with self.assertRaises(Problem):self.dm('send',peer=0,ask=True,text='无效',nonce='abcdef9876543210')
    def test_all_n_plus_one_directed_pairs(self):
        for mid in range(1,5):self.send(mid,'从用户发给席位'+str(mid),ask=False)
        for mid in range(1,5):
            for peer in range(5):
                if mid==peer:continue
                self.out=[{'to':peer,'text':f'{mid} 对 {peer} 的单独问候'}];self.start([mid],replies=0);self.pump()
        pairs=set((m[0],m[1]) for m in self.f.db.execute('SELECT sender,recipient FROM dm_letters'))
        self.assertEqual(pairs,{(a,b) for a in range(5) for b in range(5) if a!=b})
        self.assertEqual(len(self.sent),16)
        watch=self.dm('observe');self.assertEqual((watch['total'],len(watch['pairs'])),(12,6))
        self.assertEqual(self.dm('panel')['unread'],4)
        for mid in range(1,5):self.assertEqual(len(self.dm('history',peer=mid)['messages']),2)
    def test_observer_readonly_and_no_forward(self):
        self.out=[{'to':2,'text':'资料仅 A-B 1337'},'资料仅 B-A 7331',{'to':4,'text':'仅 C-D 2991'},'仅 D-C 2992']
        for a,b in [(1,2),(3,4)]:
            self.start([a],[a,b],audience='ai');self.pump();self.pump()
        count=len(self.sent);rows=self.dm('observe',a=2,b=1)
        self.assertEqual(rows['total'],2);self.assertEqual([m['sender'] for m in rows['messages']],[1,2])
        self.assertNotIn('2991',str(rows['messages']));self.assertNotIn('1337',str(self.sent[3]))
        self.assertNotIn('1337',str(self.dm('panel')));self.assertNotIn('1337',str(self.f.state(self.t)))
        self.assertEqual(self.dm('observe')['total'],4);self.assertEqual(self.dm('panel')['unread'],0)
        self.assertEqual(self.dm('history',peer=1)['messages'],[])
        self.assertEqual(len(self.sent),count)
        for req in [dict(a=2,b=2),dict(a=0,b=1),dict(a=1,b=2,text='代发言'),dict(a=1,b=2,sender=2)]:
            with self.assertRaises(Problem):self.dm('observe',**req)
        self.assertIn('本机管理员',self.sent[0]['messages'][0]['content']);self.assertEqual(self.f.topic(self.t)['total'],0)
    def test_only_me_and_only_ai_audiences(self):
        self.out=[{'to':2,'text':'未授权的对象'}];self.start([1],audience='me');self.pump()
        self.assertEqual(self.dm('observe')['total'],0)
        self.assertEqual([m['id'] for m in json.loads(self.sent[0]['messages'][1]['content'])['contacts']],[0])
        self.out=[{'to':0,'text':'不可发送'}];self.start([1],[1,2],audience='ai');self.pump()
        self.assertEqual(self.dm('panel')['unread'],0)
        self.assertEqual([m['id'] for m in json.loads(self.sent[1]['messages'][1]['content'])['contacts']],[2])
        with self.assertRaises(Problem):self.start([2],[2],audience='ai')
        self.out=[{'to':0,'text':'主动发给用户'}];self.start([3],[3],audience='me');self.pump()
        self.assertEqual(self.dm('history',peer=3)['messages'][0]['text'],'主动发给用户')
    def test_no_recursive_action_or_impersonation(self):
        for value in [{'to':1,'text':'自己'}, {'to':3,'text':'未授权'}, {'to':2,'text':'冒名','sender':3}, {'to':2,'text':'拒绝','work':{'op':'task'}}, {'to':False,'text':'无效'}, {'to':2,'text':profile('甲')['key']}]:
            self.out=[value];self.start([1],[1,2]);self.pump()
        self.assertFalse(self.dm('observe')['messages']);self.assertFalse(self.f.mail.queue)
        self.out=[{'to':2,'text':'合法消息'},{'to':3,'text':'改收件人'}]
        self.start([1],[1,2,3],replies=3);self.pump();self.pump();self.pump()
        self.assertEqual(self.dm('observe')['total'],1);self.assertFalse(self.f.mail.queue)
        self.assertEqual(self.f.studio.summary(self.pid)['tasks'],0)
        with self.assertRaises(Problem):self.send(1,profile('乙')['key'])
    def test_automatic_limits_skip_and_stop(self):
        self.out=[{'to':2,'text':'开头'},'回复一','回复二','回复三','回复四']
        self.start([1],[1,2],replies=4)
        for _ in range(9):self.pump()
        self.assertEqual(len(self.sent),5);self.assertEqual(self.dm('observe')['total'],5)
        self.assertFalse(self.dm('panel')['batch']['live']);self.assertEqual(self.dm('panel')['batch']['max_calls'],5)
        self.out=[{'skip':True}];self.start([2],[1,2]);self.pump()
        self.assertEqual(self.dm('panel')['batch']['passed'],1);self.assertEqual(len(self.sent),6)
        self.start([1,2]);self.dm('stop');self.pump();self.assertEqual(len(self.sent),6)
        self.start([1]);self.pump(1801);self.assertEqual(len(self.sent),6)
        self.assertFalse(self.dm('panel')['session'])
    def test_trigger_from_forum_has_no_post_text(self):
        self.out=['仅限公开的讨论 9QQ',{'to':2,'text':'聊天气 27X'},'接话 56Y']
        self.start([1],[1,2],mode='along',replies=1);self.pump();self.assertFalse(self.sent)
        self.f.change('run',{'id':self.t,'mode':'step'});self.pump();self.assertEqual(len(self.sent),1)
        self.pump(29);self.assertEqual(len(self.sent),1);self.pump(1);self.assertEqual(len(self.sent),2)
        self.assertNotIn('9QQ',str(self.sent[1]));self.assertNotIn('137YQ',str(self.sent[1]))
        self.pump(10);self.assertEqual(len(self.sent),3);self.assertIn('27X',str(self.sent[2]))
        self.assertEqual(self.dm('observe')['total'],2);self.assertEqual(self.f.topic(self.t)['total'],1)
        self.assertEqual(self.f.studio.summary(self.pid)['spent'],70);self.assertEqual(self.dm('panel')['spent'],140)
        self.assertNotIn('27X',str(self.f.studio_request({'project':self.pid,'view':'log'},'studio_view')))
    def test_limits_private_and_public_and_rollover(self):
        self.dm('limits',daily=4200,per_seat=1600,output=512)
        self.out=[(answer(content='一次小额私聊',tokens=1200),)]
        self.send(1,'限额');self.pump();self.assertEqual(self.dm('panel')['spent'],1200)
        with self.assertRaises(Problem):self.send(1,'已达限制')
        self.send(2,'其他人');self.pump(9);self.assertEqual(len(self.sent),1);self.pump(1);self.assertEqual(len(self.sent),2)
        self.now+=86400;self.assertEqual(self.dm('panel')['spent'],0);self.assertEqual(self.dm('panel')['policy']['per_seat'],1600)
        self.assertEqual(self.f.accounting(1)['spent'],0)
    def test_queue_cancellation_and_encryption_after_restart(self):
        message='Only in this private conversation 第三次检查'
        self.send(1,message);self.pump();self.send(2,'不应自动调用');self.start([3]);self.reenter();self.pump()
        self.assertFalse(self.dm('panel')['session']);self.assertFalse(self.f.mail.queue);self.assertEqual(len(self.sent),1)
        self.assertEqual(self.dm('history',peer=1)['messages'][0]['text'],message)
        self.assertNotIn(message,' '.join(self.f.db.iterdump()));self.assertNotIn(message,str(self.f.state(0)))
        for p in self.path.parent.glob('dm.db*'):self.assertNotIn(message.encode(),p.read_bytes())
        self.assertEqual(self.dm('panel')['spent'],70);self.assertIsNone(upgrade_snapshot(self.path))
        self.f.change('remove_member',{'id':1,'confirm':True})
        with self.assertRaises(Problem):self.send(1,'不能发送')
        self.assertEqual(self.dm('history',peer=1)['messages'][0]['text'],message)
    def test_history_older_page_and_peer_unchanged(self):
        for i in range(44):self.send(1,f'留言 {i}',ask=False)
        data=self.dm('history',peer=1);self.assertTrue(data['older']);self.assertEqual(len(data['messages']),40)
        older=self.dm('history',peer=1,before=data['messages'][0]['id']);self.assertEqual(len(older['messages']),4)
        self.assertEqual(self.dm('panel')['spent'],0)
        with self.assertRaises(Problem):self.f.change('member',profile('甲',id=1,model='替换模型'))
    def test_dm_fails_closed_and_does_not_fallback_to_plaintext(self):
        with patch.object(self.f.vault,'seal_letter',side_effect=VaultError('test')):
            with self.assertRaises(Problem):self.send(1,'不应保存')
        self.assertFalse(self.f.mail.queue);self.assertFalse(self.dm('history',peer=1)['messages'])
        self.send(1,'本人留言',ask=False)
        with patch.object(self.f.vault,'open_letter',side_effect=VaultError('private')):
            self.assertIn('无法读取',self.dm('history',peer=1)['messages'][0]['text'])
            self.dm('reply',peer=1,last=1);self.pump()
        self.assertFalse(self.sent)
    def test_private_overage_and_timeouts(self):
        self.out=[TimeoutError('not to expose')];self.send(1,'网络异常');self.pump();self.pump()
        self.assertEqual(len(self.sent),1);self.assertNotIn('not to expose',str(self.dm('panel')))
        self.assertGreater(self.dm('panel')['spent'],512);self.assertFalse(self.dm('panel')['generating'])
        self.out=[(answer(content='仅一条消息',tokens=10000),)];self.start([2],[1,2]);self.pump()
        self.assertFalse(self.f.mail.queue);self.assertFalse(self.dm('panel')['session'])
        self.assertEqual(self.dm('panel')['per'][2],10000)
    def test_parallel_private_generation_does_not_duplicate_or_follow_after_stop(self):
        started,release=threading.Event(),threading.Event()
        def slow(*args):started.set();release.wait(3);return self.mock(*args)
        self.f.transport=slow;self.out=[{'to':2,'text':'这是一次在途消息'}]
        self.start([1],[1,2],replies=4);thread=threading.Thread(target=self.f.pump);thread.start()
        try:
            self.assertTrue(started.wait(2));self.assertTrue(self.dm('panel')['generating'])
            self.f.pump();self.dm('stop');self.assertGreater(self.dm('panel')['spent'],0)
            with self.assertRaises(Problem):self.f.change('shutdown',{})
            with self.assertRaises(Problem):self.f.test_request(profile('甲',id=1,key=''))
            with self.assertRaises(Problem):self.f.change('remove_member',{'id':1,'confirm':True})
        finally:release.set();thread.join(4)
        self.pump();self.assertEqual(len(self.sent),1);self.assertEqual(self.dm('observe')['total'],1)
        self.assertFalse(self.dm('panel')['generating'])
    def test_insufficient_for_input_no_provider_request(self):
        self.dm('limits',daily=3000,per_seat=700,output=512)
        self.send(1,'限额');self.pump();self.assertFalse(self.sent)
        p=self.dm('panel');self.assertEqual(p['spent'],0)
        self.assertIn('预算不足',next(m['error'] for m in p['threads'] if m['id']==1))
        self.assertEqual(len(self.dm('history',peer=1)['messages']),1)

    def test_pair_history_selection_and_observer_pagination(self):
        for i in range(44):
            sender,other=(1,2) if i%2==0 else (2,1)
            self.out=[{'to':other,'text':'双人模拟消息'+str(i)}];self.start([sender],[1,2],replies=0,audience='ai');self.pump()
        latest=self.dm('observe',a=1,b=2);self.assertTrue(latest['older']);self.assertEqual(latest['total'],44)
        self.assertEqual(len(latest['messages']),40)
        page=self.dm('observe',a=2,b=1,before=latest['messages'][0]['id']);self.assertEqual(len(page['messages']),4)
        self.assertFalse(page['older']);self.assertEqual(page['messages'][0]['text'],'双人模拟消息0')
        self.assertEqual(len(self.sent),44)
        self.reenter();self.assertEqual(self.dm('observe')['total'],44);self.assertEqual(self.dm('panel')['unread'],0)
        self.assertNotIn('双人模拟消息',str(self.f.state(0)))

    def test_private_http(self):
        self.send(1,'明确受众',ask=False)
        srv=LocalServer((HOST,0),Handler);srv.forum=self.f
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        def post(payload,origin=srv.origin):
            c=http.client.HTTPConnection(HOST,srv.server_port,timeout=4)
            try:
                c.request('POST','/api/private',body=encode(payload),headers={'Origin':origin,'X-Tongxi':'local-ui','Content-Type':'application/json'})
                r=c.getresponse();return r.status,json.loads(r.read())
            finally:c.close()
        try:
            self.assertEqual(post({'op':'observe'},'https://fixture.example')[0],403)
            self.assertEqual(post({'op':'send','sender':2,'peer':1,'text':'不允许'})[0],400)
            self.assertEqual(post({'op':'history','peer':1})[1]['messages'][0]['text'],'明确受众')
            self.assertEqual(post({'op':'observe'})[1]['messages'],[])
        finally:srv.shutdown();srv.server_close();th.join(3)
