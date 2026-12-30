"""离线验证：不使用任何上游服务、用户数据或真实密钥。"""
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from forum import Forum, Problem, INPUT_BOUND, OVERHEAD, encode, endpoint, call_api, read_reply
from server import LocalServer, Handler, HOST, upgrade_snapshot


def profile(name='甲', **kw):
    return dict({'name': name, 'endpoint': 'https://fixture.example/v1', 'model': 'model-'+str(ord(name[0])),
                 'persona': '说说你的观点', 'key': 'local-test-value-'+str(ord(name[0])), 'quota': 30000,
                 'output': 512, 'param': 'max_tokens', 'remember':False}, **kw)


def answer(text='正常发言', tokens=80, **extra):
    public = {'text':text, 'summary':'公开说明', 'name':'不是本次发言者', 'member':999, 'turn':22}
    msg = {'role':'assistant', 'content':json.dumps(public,ensure_ascii=False),
           'private_unused_field':'不可进入公开页面', **extra}
    return {'choices':[{'message':msg}], 'usage':{'total_tokens':tokens}}


class Flow(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000.0
        self.sent = []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dbpath = Path(self.tmp.name) / 'temporary.db'
        self.f = self.open()
        self.a, self.b, self.c = [self.f.change('member', profile(n))['id'] for n in '甲乙丙']
        self.t = self.create([self.a,self.b])

    def open(self):
        return Forum(self.dbpath, self.fake, lambda:self.now)

    def tearDown(self):
        self.f.db.close()

    def fake(self,url,key,payload):
        self.sent.append((url,key,payload))
        return answer()

    def create(self, ids, cap=12, gap=10):
        return self.f.change('topic',{'title':'离线讨论','intro':'背景','seats':ids,'cap':cap,'gap':gap})['id']

    def run_forum(self, tid=None, mode='auto'):
        self.f.change('run',{'id':tid or self.t,'mode':mode})
        self.f.tick()

    def advance(self,n=30):
        self.now+=n
        self.f.tick()

    def new_seat(self, label):
        d=profile(label)
        del d['name']
        return self.f.change('member',d)['id']

    def naming_transport(self, *names):
        candidates=iter(names)
        def propose(url,key,payload):
            self.sent.append((url,key,payload))
            body={'nickname':next(candidates),'text':'正文','summary':'公开说明','member':self.a,'author':'甲'}
            return answer(content=json.dumps(body,ensure_ascii=False))
        self.f.transport=propose

    def test_first_reply_names_seat_without_extra_request(self):
        d,e=self.new_seat('丁'),self.new_seat('戊')
        self.assertEqual(self.f.member(d)['name'],'席位 04')
        self.assertTrue(self.f.state(0)['members'][-1]['pending_name'])
        self.assertEqual(self.sent,[])
        t=self.create([d,e],cap=3)
        self.naming_transport('7A星0N9Q2','7A星0N9Q2','被忽略的改名')
        self.run_forum(t);self.advance();self.advance()
        s=self.f.state(t)
        self.assertEqual([m['name'] for m in s['members'][-2:]],['7A星0N9Q2','7A星0N9Q2'])
        self.assertEqual([p['member'] for p in s['posts']],[d,e,d])
        self.assertTrue(all(p['body']=='正文' and p['summary']=='公开说明' for p in s['posts']))
        self.assertFalse(any(m['pending_name'] for m in s['members'][-2:]))
        self.assertEqual([m['spent'] for m in s['members'][-2:]],[160,80])
        self.assertEqual(self.f.member(self.a)['name'],'甲')
        self.assertEqual(len(self.sent),3)
        self.assertIn('nickname',self.sent[0][2]['messages'][0]['content'])
        self.assertIn('7A星0N9Q2',self.sent[1][2]['messages'][1]['content'])
        self.assertNotIn('nickname',self.sent[2][2]['messages'][0]['content'])
        self.assertNotIn('7A星0N9Q2',self.sent[2][2]['messages'][0]['content'])
        last=json.loads(self.sent[2][2]['messages'][1]['content'])
        self.assertEqual(last['your_name'],'7A星0N9Q2')
        self.assertEqual([r['seat'] for r in last['recent']],[d,e])

    def test_invalid_names_keep_body_and_wait_for_regular_turn(self):
        d,e=self.new_seat('丁'),self.new_seat('戊')
        t=self.create([d,e],cap=6)
        self.naming_transport('   ',None,{'unexpected':'object'},'\u202e\n','Ｍｏｓｓ','moss')
        self.run_forum(t)
        for _ in range(3): self.advance()
        s=self.f.state(t)
        self.assertEqual(len(self.sent),4)
        self.assertEqual(len(s['posts']),4)
        self.assertTrue(all(m['pending_name'] for m in s['members'][-2:]))
        self.advance();self.advance()
        self.assertEqual(self.f.member(d)['name'],'Ｍｏｓｓ')
        self.assertEqual(self.f.member(e)['name'],'moss')
        self.assertEqual(len(self.sent),6)

    def test_freeform_nicknames_and_literal_display(self):
        names=['00004217','Δείγμα こんにちは','🌙👩‍🚀','!!! +++','<b>原样显示</b>','12345678901234567890','席位 10','🌊'*500]
        seats=[self.new_seat(str(i)) for i in range(len(names))]
        t=self.create(seats,cap=len(names))
        self.naming_transport(*names);self.run_forum(t)
        for _ in range(len(names)-1):self.advance()
        data=self.f.state(t)
        self.assertEqual([p['member'] for p in data['posts']],seats)
        self.assertEqual([m['name'] for m in data['members'][-len(names):]],names)
        self.assertFalse(any(m['pending_name'] for m in data['members'][-len(names):]))
        self.assertEqual(len(self.sent),len(names))
        self.assertNotIn('<b>原样显示</b>',self.sent[-1][2]['messages'][0]['content'])
        self.advance();other=self.create([seats[-1],self.a]);self.naming_transport('不换名')
        self.run_forum(other,'step')
        self.assertEqual(len(json.loads(self.sent[-1][2]['messages'][1]['content'])['your_name']),64)
        self.assertEqual(self.f.member(seats[-1])['name'],names[-1])

    def test_legacy_name_migration(self):
        legacy=Path(self.tmp.name)/'older.db'
        db=sqlite3.connect(legacy)
        db.execute('''CREATE TABLE members(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                   endpoint TEXT NOT NULL, model TEXT NOT NULL, persona TEXT NOT NULL,
                   quota INTEGER NOT NULL, output INTEGER NOT NULL, param TEXT NOT NULL)''')
        db.executemany("INSERT INTO members VALUES(?,?,'https://fixture.example/v1','m','',30000,512,'max_tokens')",[(1,'旧名字'),(2,'席位 02')])
        db.commit();db.close()
        for _ in range(2):
            old=Forum(legacy,self.fake,lambda:self.now)
            try:
                self.assertEqual(old.member(1)['name'],'旧名字')
                self.assertFalse(old.member(1)['pending_name'])
                self.assertTrue(old.member(2)['pending_name'])
            finally:old.db.close()

    def test_snapshot_and_legacy_posts_preserved(self):
        legacy=Path(self.tmp.name)/'old-forum.sqlite3'
        db=sqlite3.connect(legacy)
        db.executescript('''
           PRAGMA journal_mode=WAL;
           CREATE TABLE members(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,endpoint TEXT NOT NULL,
               model TEXT NOT NULL,persona TEXT NOT NULL,quota INTEGER NOT NULL,output INTEGER NOT NULL,param TEXT NOT NULL,nickname TEXT);
           CREATE TABLE topics(id INTEGER PRIMARY KEY,title TEXT,intro TEXT,seats TEXT,cap INTEGER,gap INTEGER,created REAL);
           CREATE TABLE calls(id INTEGER PRIMARY KEY,topic INTEGER,member INTEGER,started REAL,reserved INTEGER,charged INTEGER,status TEXT);
           CREATE TABLE posts(id INTEGER PRIMARY KEY,topic INTEGER,turn INTEGER,member INTEGER,body TEXT,summary TEXT,created REAL,call INTEGER UNIQUE,UNIQUE(topic,turn));
           INSERT INTO members VALUES(1,'席位 01','https://fixture.example/v1/chat/completions','m','',30000,512,'max_tokens','原昵称');
           INSERT INTO members VALUES(2,'席位 02','https://fixture.example/v1/chat/completions','m','',30000,512,'max_tokens','原昵称');
           INSERT INTO topics VALUES(1,'旧话题','','[1,2]',12,15,1);
           INSERT INTO calls VALUES(1,1,1,1,1800,105,'actual');
           INSERT INTO posts VALUES(1,1,1,1,'旧正文','旧摘要',1,1);
        ''')
        snapshot=upgrade_snapshot(legacy);db.close()
        saved=sqlite3.connect(snapshot)
        try:
            self.assertEqual(saved.execute('SELECT body FROM posts').fetchone()[0],'旧正文')
            self.assertNotIn('reply_to',[r[1] for r in saved.execute('PRAGMA table_info(posts)')])
        finally:saved.close()
        f=Forum(legacy,self.fake,lambda:self.now)
        try:
            self.assertIsNone(upgrade_snapshot(legacy))
            s=f.state(1);self.assertEqual(s['members'][0]['name'],'原昵称')
            self.assertEqual(s['members'][0]['spent'],105)
            self.assertEqual(s['topics'][0]['cap'],12)
            self.assertEqual(s['topics'][0]['regular'],1)
            self.assertIsNone(s['posts'][0]['reply_to']);self.assertFalse(s['posts'][0]['has_detail'])
            self.assertEqual(s['posts'][0]['summary'],'旧摘要')
        finally:f.db.close()

    def test_name_survives_restart_and_cross_topic(self):
        d=self.new_seat('丁'); t=self.create([d,self.a]);self.naming_transport('溪桥')
        self.run_forum(t,'step')
        self.f.db.close();self.f=self.open()
        self.assertEqual(self.f.member(d)['name'],'溪桥')
        self.assertEqual(self.f.member(self.b)['name'],'乙')
        settings=profile('丁',id=d);del settings['name']
        self.f.change('member',settings)
        with self.assertRaises(Problem):self.f.change('member',dict(settings,name='另一个作者'))
        self.f.change('member',profile('甲',id=self.a))
        self.advance();other=self.create([d,self.a]);self.naming_transport('换个昵称')
        self.run_forum(other,'step')
        self.assertNotIn('nickname',self.sent[-1][2]['messages'][0]['content'])
        self.assertEqual(self.f.member(d)['name'],'溪桥')
        self.assertEqual(self.f.accounting(d)['spent'],160)

    def test_rejected_reply_cannot_bind_name(self):
        d=self.new_seat('丁');t=self.create([d,self.b])
        self.f.transport=lambda *_:answer(content='{"nickname":"无效作者","text":""}')
        self.run_forum(t,'step')
        self.assertEqual(self.f.state(t)['posts'],[])
        self.assertEqual(self.f.member(d)['name'],'席位 04')
        self.advance();self.naming_transport('松间');self.run_forum(t,'step')
        self.assertEqual(self.f.member(d)['name'],'松间')

    def test_three_members_and_cap(self):
        t = self.create([self.b,self.c,self.a], cap=5)
        self.run_forum(t)
        for _ in range(8): self.advance(10)
        s = self.f.state(t)
        self.assertEqual([p['member'] for p in s['posts']],[self.b,self.c,self.a,self.b,self.c])
        self.assertEqual([p['turn'] for p in s['posts']],list(range(1,6)))
        self.assertEqual([m['spent'] for m in s['members']],[80,160,160])
        self.assertIsNone(s['run'])
        with self.assertRaises(Problem): self.run_forum(t)
        self.assertEqual(len(self.sent),5)
        self.assertEqual(self.f.state(self.t)['posts'],[])
        for url,key,payload in self.sent:
            self.assertEqual(set(payload),{'stream','model','messages','max_tokens'})
            self.assertFalse(payload['stream'])
            self.assertNotIn(key,str(payload))
            self.assertEqual(payload['max_tokens'],512)
        self.assertEqual(json.loads(self.sent[1][2]['messages'][1]['content'])['recent'],[{'turn':1,'reply_to':None,'seat':self.b,'author':'乙','text':'正常发言'}])

    def test_identity_append_only_and_secret_separation(self):
        self.run_forum(mode='step')
        s=self.f.state(self.t)
        self.assertEqual(s['posts'][0]['member'],self.a)
        for value in ['local-test-value-', '不可进入公开页面','不是本次发言者']:
            self.assertNotIn(value,str(s))
            self.assertNotIn(value,' '.join(self.f.db.iterdump()))
        for sql in ["UPDATE posts SET body='编辑'",'DELETE FROM posts']:
            with self.assertRaises(sqlite3.IntegrityError), self.f.db:
                self.f.db.execute(sql)
        with self.assertRaises(Problem):self.f.change('member',profile('甲',id=self.a,model='other'))
        same=self.f.change('member',profile('甲'))['id']
        self.assertNotEqual(same,self.a)
        self.assertEqual(self.f.accounting(same)['spent'],0)
        with self.assertRaises(Problem):self.f.change('post',{'member':self.b,'text':'无此接口'})
        self.assertEqual(self.f.state(self.t)['posts'],s['posts'])

    def test_rate_limits_across_topics_and_restart(self):
        other = self.create([self.a,self.c])
        self.run_forum(mode='step')
        self.assertIsNone(self.f.active)
        self.run_forum(mode='step')
        self.advance(9.9)
        self.assertEqual(len(self.sent),1)
        self.advance(.2)
        self.assertEqual(len(self.sent),2)
        self.f.db.close(); self.f=self.open()
        self.assertTrue(all(not m['ready'] for m in self.f.state(0)['members']))
        self.assertEqual(self.f.accounting(self.a)['spent'],80)
        with self.assertRaises(Problem):self.run_forum(other)
        for i,name in enumerate('甲乙丙',1):self.f.change('member',profile(name,id=i))
        self.run_forum(other,'step');self.advance(19)
        self.assertEqual(len(self.sent),2)
        self.advance(1)
        self.assertEqual(len(self.sent),3)
        self.assertEqual(self.f.accounting(self.a)['spent'],160)

    def test_topic_gap_and_pause_while_waiting(self):
        t=self.create([self.a,self.b],gap=120)
        self.run_forum(t);self.advance(119)
        self.assertEqual(len(self.sent),1)
        self.f.change('pause',{'id':t});self.advance(150)
        self.assertEqual(len(self.sent),1)

    def test_budget_blocks_before_network(self):
        self.f.change('member',profile('乙',quota=20,id=self.b))
        self.run_forum();self.advance(10)
        self.assertEqual(len(self.sent),1)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.accounting(self.b)['spent'],0)
        self.assertIn('仅余一位',self.f.notice['text'])
        self.assertEqual(self.f.topic(self.t)['eligible'],[self.a])
        self.f.change('member',profile('甲',id=self.a,quota=10))
        with self.assertRaises(Problem):self.run_forum()
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],0)
        self.assertEqual(self.f.state(self.t)['members'][0]['spent'],80)

    def test_uncertain_cost_and_no_retry(self):
        self.f.transport=lambda *_:answer(tokens=None)
        self.run_forum(mode='step')
        r=self.f.one('SELECT * FROM calls')
        self.assertEqual(r['charged'],r['reserved'])
        self.assertEqual(r['status'],'estimate')
        def fail(*_):raise TimeoutError('private-error')
        self.f.transport=fail
        self.advance();self.run_forum();self.advance()
        self.assertIsNone(self.f.active)
        self.assertNotIn('private-error',str(self.f.state(self.t)))
        r=self.f.one('SELECT * FROM calls ORDER BY id DESC LIMIT 1')
        self.assertEqual(r['status'],'failed')
        self.assertEqual(r['charged'],r['reserved'])
        self.assertEqual(self.f.accounting(self.b)['attempts'],1)
        self.assertEqual(len(self.f.state(self.t)['posts']),1)

    def test_tool_reply_rejected_but_charged(self):
        self.f.transport=lambda *_:answer(tool_calls=[{'id':'unused'}])
        self.run_forum();self.advance(100)
        self.assertEqual(self.f.state(self.t)['posts'],[])
        self.assertEqual(self.f.accounting(self.a)['spent'],80)
        self.assertIsNone(self.f.active)
        self.assertIn('拒绝',self.f.notice['text'])

    def test_provider_overage_stops_session(self):
        self.f.transport=lambda *_:answer(tokens=40000)
        self.run_forum();self.advance(50)
        self.assertIsNone(self.f.active)
        self.assertIn('超过预留',self.f.notice['text'])
        self.assertEqual(self.f.accounting(self.a)['spent'],40000)
        self.assertEqual(self.f.accounting(self.b)['spent'],0)

    def test_output_limit_mismatch_stops(self):
        result=answer()
        result['usage']={'prompt_tokens':100,'completion_tokens':600,'total_tokens':700}
        self.f.transport=lambda *_:result
        self.run_forum();self.advance(60)
        self.assertIsNone(self.f.active)
        self.assertIn('单次输出',self.f.notice['text'])
        self.assertEqual(self.f.accounting(self.a)['spent'],700)
        self.assertEqual(self.f.accounting(self.b)['attempts'],0)

    def test_context_is_bounded(self):
        self.f.change('rules',{'id':self.t,'pause_rounds':0})
        def big(url,key,payload):
            self.sent.append(payload)
            return answer('公开信息'*650)
        self.f.transport=big
        self.run_forum()
        for _ in range(14):self.advance()
        self.assertEqual(len(self.sent),12)
        for i,p in enumerate(self.sent):
            self.assertLessEqual(len(encode(p['messages']))+OVERHEAD,INPUT_BOUND)
            recent=json.loads(p['messages'][1]['content'])['recent']
            self.assertLessEqual(len(recent),6)
            if i:self.assertTrue(recent)
            self.assertTrue(all(len(r['text'])<=420 for r in recent))
        self.assertEqual(len(self.f.state(self.t)['posts'][0]['body']),2400)

    def test_one_in_flight_reservation_and_pause(self):
        started,release=threading.Event(), threading.Event()
        def slow(*args):
            started.set();release.wait(3);return self.fake(*args)
        self.f.transport=slow
        self.f.change('run',{'id':self.t,'mode':'auto'})
        worker=threading.Thread(target=self.f.tick);worker.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertTrue(self.f.state(self.t)['run']['busy'])
            self.assertGreater(self.f.accounting(self.a)['spent'],512)
            with self.assertRaises(Problem):self.run_forum()
            with self.assertRaises(Problem):self.f.change('shutdown',{})
            with self.assertRaises(Problem):self.f.change('member',profile('丁'))
            self.f.tick();self.f.change('pause',{'id':self.t})
            self.assertTrue(self.f.state(self.t)['run']['paused'])
        finally:
            release.set();worker.join(3)
        self.advance(40)
        self.assertIsNone(self.f.active)
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.accounting(self.a)['spent'],80)
        self.assertEqual(len(self.f.state(self.t)['posts']),1)

    def test_interrupted_charge_survives(self):
        with self.f.db:
            self.f.db.execute("INSERT INTO calls(topic,member,started,reserved,charged,status) VALUES(1,1,?,2000,2000,'pending')",(self.now,))
        self.f.db.close();self.f=self.open();self.advance()
        self.assertEqual(self.f.accounting(self.a)['spent'],2000)
        self.assertEqual(self.f.one('SELECT status FROM calls')[0],'interrupted')
        self.assertIsNone(self.f.active)
        self.assertEqual(self.sent,[])

    def test_configuration_constraints(self):
        with self.assertRaises(Problem): self.create([self.a])
        with self.assertRaises(Problem): self.create([self.a,self.a])
        with self.assertRaises(Problem): self.create([self.a,self.b],gap=2)
        with self.assertRaises(Problem): self.create([self.a,self.b],cap=-1)
        with self.assertRaises(Problem): self.f.change('rules',{'id':self.t,'pause_rounds':-1})
        self.f.change('member',profile('甲',id=self.a,key='',endpoint='https://new.example/v1'))
        self.assertNotIn(self.a,self.f.keys)
        with self.assertRaises(Problem): self.run_forum()
        self.f.change('member',profile('甲',id=self.a,param='max_completion_tokens'))
        self.run_forum(mode='step')
        self.assertEqual(self.sent[0][2]['max_completion_tokens'],512)

    def test_default_pause_three_rounds(self):
        t=self.f.change('topic',{'title':'默认三轮','seats':[self.a,self.b]})['id']
        self.run_forum(t)
        for _ in range(10):self.advance()
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.topic(t)['cap'],0)
        self.assertEqual(self.f.topic(t)['total'],6)

    def test_pause_each_two_rounds_and_resume(self):
        self.f.change('rules',{'id':self.t,'cap':0,'pause_rounds':2})
        self.run_forum();self.advance()
        self.f.change('pause',{'id':self.t});self.advance()
        self.run_forum();self.advance();self.advance()
        self.assertEqual(len(self.sent),4)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.notice['kind'],'pause')
        self.assertEqual(self.f.topic(self.t)['rounds'],2)
        self.assertEqual(self.f.topic(self.t)['next_pause'],4)
        self.run_forum()
        for _ in range(5):self.advance()
        self.assertEqual(len(self.sent),8)
        self.assertIsNone(self.f.active)

    def test_uncapped_and_paginated(self):
        t=self.create([self.a,self.b],cap=0)
        self.f.change('rules',{'id':t,'pause_rounds':0})
        self.run_forum(t)
        for _ in range(104): self.advance()
        s=self.f.state(t)
        self.assertTrue(s['run'])
        self.assertEqual(s['matched'],105)
        self.assertEqual(len(s['posts']),40)
        self.assertEqual(s['posts'][0]['turn'],66)
        self.assertTrue(s['older'])
        older=self.f.state(t,65)
        self.assertEqual([p['turn'] for p in older['posts']],list(range(26,66)))
        self.assertFalse(self.f.state(t,25)['older'])
        with self.assertRaises(Problem):self.f.change('rules',{'id':t,'cap':0})
        self.f.change('pause',{'id':t})
        self.f.change('rules',{'id':t,'pause_rounds':1})
        self.advance();self.run_forum(t)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.topic(t)['regular'],106)

    def test_reopen_legacy_topic(self):
        t=self.create([self.a,self.b],cap=2)
        self.run_forum(t);self.advance()
        with self.assertRaises(Problem):self.run_forum(t)
        self.f.change('rules',{'id':t,'cap':0,'pause_rounds':1})
        self.advance();self.run_forum(t);self.advance()
        self.assertEqual(self.f.topic(t)['total'],4)
        self.assertIsNone(self.f.active)

    def test_extra_direct_reply_keeps_rotation_and_target(self):
        self.f.change('rules',{'id':self.t,'cap':0,'pause_rounds':1})
        self.run_forum(mode='step')
        req={'id':self.t,'member':self.b,'reply_to':1,'mode':'reply'}
        for invalid in [dict(req,member=self.a),dict(req,member=self.c),dict(req,reply_to=90)]:
            with self.assertRaises(Problem):self.f.change('run',invalid)
        self.f.change('run',req);self.f.tick()
        self.assertEqual(len(self.sent),1)
        self.advance(10)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.topic(self.t)['regular'],1)
        self.assertEqual(self.f.state(self.t)['posts'][-1]['reply_to'],1)
        self.assertEqual(self.f.state(self.t)['posts'][-1]['extra'],1)
        self.run_forum();self.advance(30)
        self.assertIsNone(self.f.active)
        self.assertEqual([p['member'] for p in self.f.state(self.t)['posts']],[self.a,self.b,self.b])
        self.assertEqual(self.f.topic(self.t)['rounds'],1)
        self.assertEqual(self.f.accounting(self.b)['spent'],160)

    def test_quote_pair_filter_and_old_target(self):
        t=self.create([self.a,self.b,self.c],cap=0)
        self.f.change('rules',{'id':t,'pause_rounds':0})
        targets=iter([None,'#01',2,'2',2,999,None,None,1,7])
        def choose(url,key,payload):
            self.sent.append(payload)
            return answer(content=json.dumps({'text':'逐一回复','reply_to':next(targets)}))
        self.f.transport=choose; self.run_forum(t)
        for _ in range(8):self.advance()
        self.f.change('pause',{'id':t})
        self.assertEqual([p['reply_to'] for p in self.f.state(t)['posts']],[None,1,2,2,None,None,None,None,None])
        self.f.change('run',{'id':t,'mode':'reply','member':self.b,'reply_to':1});self.advance()
        self.assertEqual(json.loads(self.sent[-1]['messages'][1]['content'])['recent'][0]['turn'],1)
        pair=self.f.state(t,0,self.a,self.b,'pair')
        self.assertEqual([p['turn'] for p in pair['posts']],[2,4,10])
        self.assertEqual(pair['posts'][-1]['reply_to'],1)
        self.assertEqual(pair['posts'][-1]['quoted_body'],'逐一回复')
        self.assertEqual(self.f.state(t,0,self.a,self.b,'both')['matched'],7)
        with self.assertRaises(Problem): self.f.state(t,0,self.a,self.a,'pair')

    def test_visible_detail_only_on_demand(self):
        detail='模型接口返回的说明。\n'*500
        def speak(url,key,payload):
            self.sent.append(payload)
            return answer(reasoning_content=detail)
        self.f.transport=speak;self.run_forum();self.advance()
        self.assertNotIn('模型接口返回的说明',str(self.f.state(self.t)))
        self.assertNotIn('模型接口返回的说明',str(self.sent))
        self.assertTrue(self.f.state(self.t)['posts'][0]['has_detail'])
        self.assertEqual(self.f.detail({'id':self.t,'turn':1})['content'],detail)
        self.assertEqual(len(self.sent),2)
        with self.assertRaises(Problem): self.f.detail({'id':self.t,'turn':800})

    def test_effort_is_per_seat_and_persistent(self):
        self.f.change('member',profile('甲',id=self.a,effort='high'))
        self.run_forum();self.advance()
        self.assertEqual(self.sent[0][2]['reasoning_effort'],'high')
        self.assertNotIn('reasoning_effort',self.sent[1][2])
        self.f.change('pause',{'id':self.t})
        self.f.change('member',profile('甲',id=self.a,effort='low'))
        with self.assertRaises(Problem):self.f.change('member',profile('甲',id=self.a,effort='random'))
        self.f.db.close();self.f=self.open()
        self.assertEqual(self.f.member(self.a)['effort'],'low')

    @patch('forum.call_api')
    def test_models_endpoint_and_no_key_transfer(self,api):
        req={'id':self.a,'endpoint':'https://fixture.example/v1/chat/completions'}
        api.return_value={'data':[{'id':'Zeta'},{'id':'model/a:beta'},{'id':'Zeta'},{'id':profile('甲')['key']},{}]}
        self.assertEqual(self.f.list_models(req)['models'],['model/a:beta','Zeta'])
        api.assert_called_once_with('https://fixture.example/v1/models',profile('甲')['key'],None)
        self.assertEqual(self.f.accounting(self.a)['attempts'],0)
        with self.assertRaises(Problem):self.f.list_models(dict(req,endpoint='https://other.example/v1'))
        self.assertEqual(api.call_count,1)
        api.return_value={'data':[]}
        with self.assertRaises(Problem):self.f.list_models(req)

    def test_remove_confirmation_protected_and_tombstone(self):
        with self.assertRaises(Problem): self.f.change('remove_member',{'id':self.c})
        self.assertIn(self.c,self.f.keys)
        out=self.f.change('remove_member',{'id':self.c,'confirm':True})
        self.assertEqual(out['affected'],0)
        self.assertNotIn(self.c,self.f.keys)
        self.assertFalse(self.f.state(0)['history_members'])
        self.assertEqual(self.f.one('SELECT endpoint,persona,model FROM members WHERE id=?',self.c)[:],('','',''))
        with self.assertRaises(Problem):self.f.change('member',profile('丙',id=self.c))
        with self.assertRaises(Problem):self.create([self.a,self.c])
        with self.assertRaises(Problem):self.f.test_request(profile('丙',id=self.c))
        self.assertGreater(self.new_seat('新'),self.c)

    def test_delete_keeps_posts_quotes_and_billing_across_restart(self):
        replies=iter([None,1]);self.f.transport=lambda *_:answer(content=json.dumps({'text':'文字','reply_to':next(replies)}))
        self.run_forum();self.advance()
        with self.assertRaises(Problem):self.f.change('remove_member',{'id':self.a,'confirm':True})
        self.f.change('pause',{'id':self.t})
        before=self.f.state(self.t)['posts']
        res=self.f.change('remove_member',{'id':self.a,'confirm':True})
        self.assertEqual(res['read_only'],1)
        self.assertTrue(self.f.topic(self.t)['read_only'])
        with self.assertRaises(Problem):self.run_forum()
        self.f.change('remove_member',{'id':self.b,'confirm':True})
        self.f.db.close();self.f=self.open()
        s=self.f.state(self.t)
        self.assertEqual(s['posts'],before)
        self.assertEqual(s['topics'][0]['seats'],[])
        self.assertEqual([m['id'] for m in s['members']],[self.c])
        self.assertEqual([m['name'] for m in s['history_members']],['甲','乙'])
        self.assertTrue(all('endpoint' not in m for m in s['history_members']))
        self.assertEqual(self.f.state(self.t,0,self.a,self.b,'pair')['matched'],1)
        self.assertEqual(self.f.accounting(self.a)['spent'],80)
        self.assertEqual(self.f.topic(self.t)['rounds'],1)

    def test_remove_does_not_skip_or_repeat_speaker(self):
        d=self.new_seat('丁')
        t=self.create([self.a,self.b,self.c,d]);self.f.change('rules',{'id':t,'pause_rounds':1})
        self.run_forum(t);self.advance()
        self.f.change('pause',{'id':t})
        self.f.change('remove_member',{'id':self.a,'confirm':True})
        self.assertEqual(self.f.next_info(self.f.topic(t))[0],self.c)
        self.f.change('remove_member',{'id':self.c,'confirm':True})
        self.assertEqual(self.f.next_info(self.f.topic(t))[0],d)
        with self.assertRaises(Problem):self.f.change('run',{'id':t,'mode':'reply','member':self.a,'reply_to':2})
        self.advance();self.run_forum(t)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.topic(t)['rounds'],1)
        self.assertEqual([p['member'] for p in self.f.state(t)['posts']],[self.a,self.b,d])
        self.assertEqual(self.f.next_info(self.f.topic(t))[0],self.b)

    def test_probe_active_and_unsaved_form_values(self):
        before=self.f.member(self.a)
        d=profile('甲',id=self.a,key='',model='temporary-model',param='max_completion_tokens',effort='high',output=4096)
        r=self.f.test_request(d)
        self.assertTrue(r['ok']);self.assertEqual(r['charged'],80)
        self.assertEqual(len(self.sent),1)
        url,key,payload=self.sent[0]
        self.assertEqual(key,profile('甲')['key']);self.assertNotIn(key,str(r))
        self.assertEqual(payload['model'],'temporary-model');self.assertEqual(payload['reasoning_effort'],'high')
        self.assertEqual(payload['max_completion_tokens'],256)
        self.assertNotIn('离线讨论',str(payload));self.assertNotIn('工具接口',str(payload))
        self.assertEqual(dict(self.f.member(self.a)),dict(before))
        self.assertEqual(self.f.accounting(self.a)['attempts'],0)
        self.assertEqual(self.f.accounting(self.a)['probes'],1)
        self.assertEqual(self.f.accounting(self.a)['spent'],80)
        self.assertIsNone(self.f.active);self.assertFalse(self.f.testing)
        self.assertEqual(self.f.state(self.t)['posts'],[])
        self.assertEqual(self.f.one('SELECT count(*) FROM calls')[0],0)
        self.f.change('member',profile('甲',id=self.a,model='editable-after-check'))
        self.run_forum(mode='step');self.advance(29);self.assertEqual(len(self.sent),1)
        self.advance(1);self.assertEqual(len(self.sent),2)

    def test_probe_draft_and_member_charge(self):
        d=profile('丁');del d['name']
        r=self.f.test_request(d);self.assertTrue(r['ok'])
        self.assertEqual(len(self.f.state(0)['members']),3)
        self.assertNotIn(r['draft'],str(self.f.state(0)))
        self.assertNotIn(d['key'],' '.join(self.f.db.iterdump()))
        self.assertNotIn(r['draft'],str(self.sent))
        self.advance(11)
        with self.assertRaises(Problem):self.f.test_request(dict(d,draft=r['draft']))
        member=self.f.change('member',dict(d,draft=r['draft']))['id']
        self.assertEqual(self.f.accounting(member)['probe_spent'],80)
        self.assertTrue(self.f.member(member)['pending_name'])
        self.f.db.close();self.f=self.open()
        self.assertEqual(self.f.accounting(member)['spent'],80)
        self.assertFalse(self.f.keys)

    def test_probe_secrets_and_budget(self):
        with self.assertRaises(Problem):self.f.test_request(profile('甲',key='',id=self.a,endpoint='https://other.example/v1'))
        with self.assertRaises(Problem):self.f.test_request(profile('甲',key='',id=self.a,forget=True))
        with self.assertRaises(Problem):self.f.test_request(profile('甲',key=''))
        self.f.change('member',profile('乙',id=self.b,quota=20))
        self.assertEqual(self.sent,[])
        self.assertTrue(self.f.test_request(profile('乙',id=self.b,quota=20))['ok'])
        self.assertEqual(self.f.state(self.t)['members'][1]['remaining'],20)
        self.advance(30)
        self.run_forum()
        with self.assertRaises(Problem):self.f.test_request(profile('甲',id=self.a))
        self.f.change('pause',{'id':self.t})
        with self.assertRaises(Problem):self.f.test_request(profile('丙',id=self.c))
        self.advance(10)
        self.f.test_request(profile('丙',id=self.c,key='replacement-probe-only'))
        self.assertEqual(self.f.keys[self.c],profile('丙')['key'])
        self.assertEqual(self.sent[-1][1],'replacement-probe-only')

    def test_probe_error_timing_and_no_echo(self):
        def timeout(*_):raise TimeoutError('secret-not-to-echo')
        self.f.transport=timeout
        r=self.f.test_request(profile('甲',id=self.a))
        self.assertFalse(r['ok']);self.assertIn('超时',r['message']);self.assertTrue(r['estimated'])
        self.assertNotIn('secret-not-to-echo',str(r));self.assertGreater(r['charged'],256)
        self.assertFalse(self.f.testing);self.assertEqual(self.f.accounting(self.a)['spent'],r['charged'])
        for invalid in [answer(content=''),answer(content=None),answer(tool_calls=[{'id':'unused'}]),{'error':{'message':'private-error'}}]:
            self.advance();self.f.transport=lambda *_:invalid
            result=self.f.test_request(profile('甲',id=self.a))
            self.assertFalse(result['ok']);self.assertIn('HTTP 200',result['message']);self.assertNotIn('private-error',str(result))
        self.assertEqual(self.f.topic(self.t)['total'],0)

    def test_probe_single_flight(self):
        started,release=threading.Event(),threading.Event()
        def slow(*args):started.set();release.wait(3);return self.fake(*args)
        self.f.transport=slow
        worker=threading.Thread(target=self.f.test_request,args=(profile('甲',id=self.a),));worker.start()
        try:
            self.assertTrue(started.wait(2));self.assertTrue(self.f.state(0)['testing'])
            with self.assertRaises(Problem):self.run_forum()
            with self.assertRaises(Problem):self.f.test_request(profile('乙',id=self.b))
            with self.assertRaises(Problem):self.f.change('remove_member',{'id':self.a,'confirm':True})
            with self.assertRaises(Problem):self.f.change('shutdown',{})
        finally:
            release.set();worker.join(3)
        self.assertEqual(len(self.sent),1);self.assertFalse(self.f.testing)

    def test_rejected_check_and_global_rate(self):
        def rejected(*_):raise Problem('接口返回 HTTP 401。密钥未通过验证。')
        self.f.transport=rejected
        r=self.f.test_request(profile('甲',id=self.a,key=''))
        self.assertFalse(r['ok']);self.assertIn('401',r['message']);self.assertTrue(r['estimated'])
        self.assertEqual(self.f.accounting(self.a)['attempts'],0)
        self.assertNotIn(profile('甲')['key'],str(r))
        self.f.transport=self.fake
        with self.assertRaises(Problem):self.f.test_request(profile('乙',id=self.b,key=''))
        self.advance(10)
        self.assertTrue(self.f.test_request(profile('乙',id=self.b,key=''))['ok'])
        self.assertEqual(self.f.state(self.t)['matched'],0)

    def test_legacy_v2_upgrade_preserves_posts_and_prepare_snapshot(self):
        # v2 帖子已有引用字段，但成员还没有删除状态，必须仍创建升级快照。
        old=Path(self.tmp.name)/'v2.db'
        db=sqlite3.connect(old)
        try:
            db.executescript('''CREATE TABLE members(id INTEGER PRIMARY KEY, name TEXT UNIQUE,
                endpoint TEXT, model TEXT,persona TEXT,quota INTEGER, output INTEGER,param TEXT,nickname TEXT,effort TEXT);
                INSERT INTO members VALUES(1,'席位 01','https://fixture.example/v1/chat/completions','m','',12000,512,'max_tokens','一','high');
                CREATE TABLE topics(id INTEGER PRIMARY KEY,title TEXT,intro TEXT,seats TEXT,cap INTEGER,gap INTEGER,created REAL,pause_rounds INTEGER,pause_base INTEGER);
                CREATE TABLE posts(id INTEGER PRIMARY KEY,topic INTEGER,turn INTEGER,member INTEGER,body TEXT,summary TEXT,created REAL,call INTEGER UNIQUE,reply_to INTEGER,extra INTEGER,UNIQUE(topic,turn));''')
        finally:db.close()
        self.assertTrue(upgrade_snapshot(old).is_file())
        app=Forum(old,self.fake,lambda:self.now)
        try:
            self.assertIsNone(upgrade_snapshot(old))
            m=app.state(0)['members'][0]
            self.assertEqual((m['name'],m['effort'],m['probes']),('一','high',0))
        finally:app.db.close()

    def test_per_topic_usage_and_remaining_independent(self):
        other=self.create([self.a,self.c])
        self.run_forum(self.t,'step')
        self.advance();self.run_forum(self.t,'step')
        self.advance();self.run_forum(self.t,'step')
        first=self.f.state(self.t)['members'][0];second=self.f.state(other)['members'][0]
        self.assertEqual((first['spent'],first['remaining']),(160,29840))
        self.assertEqual((second['spent'],second['remaining']),(0,30000))
        self.advance();self.run_forum(other,'step')
        self.f.db.close();self.f=self.open()
        self.assertEqual(self.f.state(self.t)['members'][0]['spent'],160)
        self.assertEqual(self.f.state(other)['members'][0]['spent'],80)
        self.assertEqual(self.f.state(other)['members'][0]['chat_history'],240)
        self.assertEqual(self.f.state(0)['members'][0]['spent'],0)

    def test_exhaustion_in_one_thread_does_not_block_others(self):
        other=self.create([self.a,self.c])
        with self.f.db:
            self.f.db.execute("INSERT INTO calls(topic,member,started,reserved,charged,status) VALUES(?,?,?,30000,30000,'actual')",(self.t,self.a,self.now-100))
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],0)
        self.run_forum(self.t,'step')
        self.assertEqual(self.f.state(self.t)['posts'][-1]['member'],self.b)
        self.advance(30);self.run_forum(other,'step')
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.f.state(other)['members'][0]['remaining'],29920)
        self.assertEqual(self.f.state(self.t)['members'][0]['spent'],30000)
        self.f.change('member',profile('甲',id=self.a,key='',quota=12000))
        self.assertEqual(self.f.state(other)['members'][0]['remaining'],11920)
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],0)

    def test_topic_budget_overrides_new_and_existing(self):
        other=self.f.change('topic',{'title':'独立额度','seats':[self.a,self.b],'quotas':{str(self.a):25000}})['id']
        self.assertEqual(self.f.state(other)['members'][0]['topic_quota'],25000)
        self.f.change('rules',{'id':self.t,'quotas':{str(self.a):5,str(self.b):10000}})
        self.assertEqual(self.f.topic(self.t)['next_member'],self.b)
        with self.assertRaises(Problem):self.f.change('rules',{'id':self.t,'quotas':{str(self.a):200,str(self.c):5}})
        self.assertEqual(self.f.topic(self.t)['quotas'][str(self.a)],5)
        self.f.change('member',profile('甲',id=self.a,key='',quota=20000))
        self.assertEqual(self.f.state(other)['members'][0]['topic_quota'],25000)
        self.f.change('rules',{'id':self.t,'quotas':{str(self.a):None}})
        self.run_forum(mode='step')
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],19920)
        self.assertEqual(self.f.state(other)['members'][0]['remaining'],25000)

    def test_probes_never_charge_a_chat_budget(self):
        report=self.f.test_request(profile('甲',id=self.a,key=''))
        self.assertEqual(report['charged'],80)
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],30000)
        self.advance();self.run_forum(mode='step')
        other=self.create([self.a,self.b])
        self.advance();self.f.change('run',{'mode':'reply','id':self.t,'reply_to':1,'member':self.b});self.f.tick()
        self.assertEqual([m['spent'] for m in self.f.state(self.t)['members'][:2]],[80,80])
        self.assertEqual(self.f.state(other)['members'][0]['probe_spent'],80)
        self.assertEqual([m['spent'] for m in self.f.state(other)['members'][:2]],[0,0])

    def test_unknown_or_interrupted_usage_scoped_to_its_thread(self):
        other=self.create([self.a,self.b]);self.f.transport=lambda *_:answer(tokens=None)
        self.run_forum(mode='step')
        self.assertGreater(self.f.state(self.t)['members'][0]['spent'],512)
        self.assertEqual(self.f.state(other)['members'][0]['spent'],0)
        self.assertEqual(self.f.state(other)['members'][0]['topic_estimated'],0)
        with self.f.db:
            self.f.db.execute("INSERT INTO calls(topic,member,started,reserved,charged,status) VALUES(?,?,?,1100,1100,'pending')",(self.t,self.b,self.now))
        self.f.db.close();self.f=self.open()
        self.assertEqual(self.f.state(self.t)['members'][1]['spent'],1100)
        self.assertEqual(self.f.state(other)['members'][1]['spent'],0)

    def require_windows_vault(self):
        if not self.f.vault.available:self.skipTest('Windows current user DPAPI not installed')

    def reopen_forum(self):
        self.f.change('shutdown',{});self.f.db.close();self.f=self.open()

    def test_vault_restart_real_dpapi_and_no_plaintext(self):
        self.require_windows_vault()
        d=profile('甲',id=self.a);d.pop('remember')
        self.assertEqual(self.f.change('member',d)['key_state'],'saved')
        self.f.change('member',profile('乙',id=self.b,remember=True))
        self.assertNotIn(d['key'],str(self.f.state(self.t)))
        self.assertNotIn(d['key'],' '.join(self.f.db.iterdump()))
        self.reopen_forum()
        for entry in self.dbpath.parent.glob('temporary.db*'):
            self.assertNotIn(d['key'].encode(),entry.read_bytes())
        self.assertEqual([m['key_state'] for m in self.f.state(self.t)['members']],['saved','saved','missing'])
        self.assertFalse(self.sent)
        self.run_forum(mode='step')
        self.assertEqual(self.sent[0][1],d['key']);self.assertNotIn(d['key'],str(self.sent[0][2]))

    def test_vault_promote_temporary_replace_and_forget(self):
        self.require_windows_vault()
        self.f.change('member',profile('甲',id=self.a,key='',remember=True))
        self.reopen_forum()
        self.assertEqual(self.f.state(0)['members'][0]['key_state'],'saved')
        d=profile('甲',id=self.a,key='',remember=True,quota=18000)
        self.f.change('member',d);self.reopen_forum()
        self.assertTrue(self.f.state(0)['members'][0]['ready'])
        self.f.change('member',dict(d,key='fixture-replaced-value'));self.reopen_forum()
        self.assertEqual(self.f.keys[self.a],'fixture-replaced-value')
        self.f.change('member',dict(d,forget=True));self.reopen_forum()
        self.assertFalse(self.f.state(0)['members'][0]['ready'])
        self.assertEqual(self.f.one('SELECT count(*) FROM member_secrets')[0],0)

    def test_vault_opt_out_new_address_and_member_removal(self):
        self.require_windows_vault()
        for mid,name in enumerate('甲乙丙',1):self.f.change('member',profile(name,id=mid,remember=True))
        self.f.change('member',profile('甲',id=self.a,key='',remember=False))
        self.assertEqual(self.f.state(0)['members'][0]['key_state'],'temporary')
        self.f.change('member',profile('乙',id=self.b,key='',remember=True,endpoint='https://different.example/v1'))
        self.assertNotIn(self.b,self.f.keys)
        self.f.change('remove_member',{'id':self.c,'confirm':True})
        self.assertEqual(self.f.one('SELECT count(*) FROM member_secrets')[0],0)
        self.reopen_forum();self.assertFalse(self.f.keys)

    def test_vault_read_failure_does_not_erase_saved_data(self):
        self.require_windows_vault()
        from win_vault import VaultError
        d=profile('甲',id=self.a,remember=True)
        self.f.change('member',d)
        with patch('win_vault.UserVault.restore',side_effect=VaultError('unavailable')):
            self.reopen_forum()
            self.assertEqual(self.f.state(0)['members'][0]['key_state'],'locked')
            self.f.change('member',dict(d,key='',quota=18000))
            self.assertNotIn(self.a,self.f.keys)
        self.reopen_forum()
        self.assertEqual(self.f.keys[self.a],d['key'])
        with patch.object(self.f.vault,'protect',side_effect=VaultError('unavailable')):
            with self.assertRaises(Problem):self.f.change('member',dict(d,key='new-test-value',quota=18001))
        self.assertEqual(self.f.member(self.a)['quota'],18000)
        self.assertEqual(self.f.keys[self.a],d['key'])
        self.reopen_forum();self.assertEqual(self.f.keys[self.a],d['key'])

    def test_probe_never_persists_an_unsaved_key(self):
        d=profile('新',remember=True)
        self.f.test_request(d)
        self.assertEqual(self.f.one('SELECT count(*) FROM member_secrets')[0],0)
        self.assertNotIn(d['key'],str(self.f.state(0)))

    def say(self,tid=None,text='本机插话',turn=None,nonce='0123456789abcdef'):
        return self.f.change('human',{'id':tid or self.t,'text':text,'reply_to':turn,'nonce':nonce})

    def test_human_post_fixed_identity_no_call_idempotent(self):
        for key in ('member','name','author','role','turn','id_override'):
            with self.assertRaises(Problem):
                self.f.change('human',{'id':self.t,'text':'模拟','nonce':'1234567890abcdef',key:1})
        with self.assertRaises(Problem):self.say(text='   ')
        with self.assertRaises(Problem):self.say(text=profile()['key'])
        with self.assertRaises(Problem):self.say(turn=300)
        msg='你好，🌍！\n这只是文本。'
        self.assertEqual(self.say(text=msg),{'turn':1})
        self.assertEqual(self.say(text=msg),{'turn':1})
        with self.assertRaises(Problem):self.say(text='changed')
        self.assertEqual(len(self.sent),0)
        self.assertEqual(self.f.one('select count(*) from calls')[0],0)
        p=self.f.state(self.t)['posts'][0]
        self.assertEqual((p['member'],p['signed_name'],p['body'],p['call']),(0,'我',msg,None))
        self.assertEqual(self.f.topic(self.t)['rotation'],0)
        self.assertEqual(self.f.topic(self.t)['ai_count'],0)
        self.assertEqual(self.f.topic(self.t)['total'],1)
        for sql in ('UPDATE human_posts SET body=\'bad\'','DELETE FROM human_posts'):
            with self.assertRaises(sqlite3.IntegrityError),self.f.db:self.f.db.execute(sql)
        self.assertEqual(self.f.next_info(self.f.topic(self.t))[0],self.a)

    def test_human_context_quotes_pair_and_cap(self):
        t=self.create([self.a,self.b],cap=2)
        self.run_forum(t,'step'); self.say(t,'补充问题',1)
        self.f.transport=lambda url,key,payload: (self.sent.append((url,key,payload)) or answer(content='{"text":"答复","reply_to":2}'))
        self.advance();self.run_forum(t)
        self.assertEqual(len(self.sent),2)
        self.assertTrue(self.f.active is None)
        material=json.loads(self.sent[-1][2]['messages'][1]['content'])
        self.assertEqual(material['recent'][-1],{'turn':2,'reply_to':1,'seat':0,'author':'我','text':'补充问题'})
        rows=self.f.state(t)['posts']
        self.assertEqual([p['member'] for p in rows],[self.a,0,self.b])
        self.assertEqual((rows[-1]['quoted_member'],rows[-1]['quoted_name']),(0,'我'))
        self.assertEqual(self.f.topic(t)['rounds'],1)
        self.assertEqual(self.f.state(t,0,0,self.b,'pair')['matched'],1)
        self.assertEqual(self.f.state(t,0,self.a,0,'pair')['matched'],1)
        self.assertEqual(self.f.state(t,0,self.a,0,'both')['matched'],2)
        with self.assertRaises(Problem):self.run_forum(t)
        self.say(t,'最后补充',nonce='0123456789abcdef2')
        self.assertEqual(self.f.topic(t)['ai_count'],2)

    def test_directed_reply_to_user_does_not_rotate(self):
        self.say(text='请回答我')
        self.f.change('run',{'id':self.t,'mode':'reply','member':self.b,'reply_to':1});self.f.tick()
        s=self.f.state(self.t);self.assertEqual(s['posts'][-1]['quoted_member'],0)
        self.assertEqual(s['posts'][-1]['extra'],1)
        self.assertEqual(self.f.topic(self.t)['regular'],0)
        self.assertEqual(self.f.next_info(self.f.topic(self.t))[0],self.a)
        self.assertEqual(self.f.topic_accounting(self.b,self.t)['spent'],80)
        self.assertEqual(self.f.topic_accounting(self.a,self.t)['spent'],0)
        self.assertEqual(json.loads(self.sent[0][2]['messages'][1]['content'])['recent'][0]['text'],'请回答我')

    def test_human_pause_during_flight_and_wait(self):
        started,release=threading.Event(),threading.Event()
        def slow(*args):started.set();release.wait(3);return self.fake(*args)
        self.f.transport=slow
        self.f.change('run',{'id':self.t,'mode':'auto'})
        worker=threading.Thread(target=self.f.tick);worker.start()
        try:
            self.assertTrue(started.wait(2));self.f.change('pause',{'id':self.t})
            with self.assertRaises(Problem):self.say()
        finally:release.set();worker.join(3)
        self.assertEqual(self.say()['turn'],2)
        self.advance();self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.next_info(self.f.topic(self.t))[0],self.b)
        self.assertEqual(self.f.topic(self.t)['regular'],1)

    def test_human_post_pagination_and_isolation(self):
        other=self.create([self.a,self.c])
        for i in range(42):self.say(text=f'手动插话{i}',nonce=f'nonce-{i:020}')
        self.assertEqual(self.f.state(self.t)['posts'][0]['turn'],3)
        self.assertTrue(self.f.state(self.t)['older'])
        self.assertEqual(self.f.state(other)['posts'],[])
        self.assertEqual(self.f.topic(self.t)['regular'],0)
        self.assertEqual(self.f.state(self.t,2)['posts'][-1]['turn'],2)
        self.f.change('remove_member',{'id':self.a,'confirm':True})
        with self.assertRaises(Problem):self.say(nonce='frozen-123456789012')
        self.assertEqual(self.f.topic(self.t)['total'],42)

    def test_per_thread_name_stable_no_extra_call(self):
        t=self.f.change('topic',{'title':'按帖取名','seats':[self.a,self.b],'naming':'topic','pause_rounds':0})['id']
        self.naming_transport('小夜','D9','放晴','小北')
        self.run_forum(t)
        for _ in range(3):self.advance()
        self.f.change('pause',{'id':t})
        rows=self.f.state(t)['posts']
        self.assertEqual([p['signed_name'] for p in rows],['小夜','D9','小夜','D9'])
        self.assertEqual([p['round_index'] for p in rows],[1,1,2,2])
        self.assertEqual(self.f.member(self.a)['name'],'甲')
        self.assertEqual(self.f.topic(self.t)['naming'],'keep')
        self.assertEqual(len(self.sent),4)
        self.assertEqual(json.loads(self.sent[3][2]['messages'][1]['content'])['recent'][0]['author'],'小夜')
        self.reopen_forum()
        self.assertEqual([p['signed_name'] for p in self.f.state(t)['posts']],['小夜','D9','小夜','D9'])
        self.assertEqual(self.f.topic(t)['aliases'][str(self.a)],'小夜')

    def test_post_alias_extra_reply_and_human_interruption(self):
        t=self.f.change('topic',{'title':'按帖','seats':[self.a,self.b],'naming':'topic'})['id']
        self.naming_transport('wind','wave','不应采用','不应采用','wind')
        self.run_forum(t,'step');self.say(t,'插话',1)
        self.f.change('run',{'id':t,'mode':'reply','reply_to':2,'member':self.b});self.advance()
        self.advance();self.run_forum(t,'step')
        self.f.change('run',{'id':t,'mode':'reply','reply_to':1,'member':self.b});self.advance()
        self.advance();self.run_forum(t,'step')
        rows=self.f.state(t)['posts']
        self.assertEqual([p['signed_name'] for p in rows[:5]],['wind','我','wave','wave','wave'])
        self.assertEqual(rows[-1]['signed_name'],'wind')
        self.assertEqual(rows[-1]['round_index'],2)
        self.assertEqual(rows[4]['quoted_name'],'wind')
        self.assertEqual(self.f.topic(t)['rounds'],1)
        self.assertEqual(len(self.sent),5)
        self.assertEqual(self.f.topic(t)['ai_count'],5)
        self.assertEqual(self.f.topic(t)['humans'],1)

    def test_fixed_name_kept_across_rounds(self):
        with self.assertRaises(Problem):self.f.change('topic',{'title':'test','seats':[self.a,self.b],'naming':'invalid'})
        self.naming_transport('other','alt','again')
        self.run_forum();self.advance();self.advance()
        self.assertEqual([p['signed_name'] for p in self.f.state(self.t)['posts']],['甲','乙','甲'])
        self.assertEqual(len(self.sent),3)

    def test_limit_budget_prompt_extra_output_and_diagnostics(self):
        d=profile('甲',id=self.a,output=256,headroom=1024,model='gemini-compatible')
        self.f.change('member',d)
        def reply(url,key,payload):
            self.sent.append(payload)
            x=answer(content='{"text":"小预算先发结论。"}')
            x['usage']={'prompt_tokens':450,'completion_tokens':900,'completion_tokens_details':{'reasoning_tokens':820},'total_tokens':1350}
            x['choices'][0]['finish_reason']='stop'
            return x
        self.f.transport=reply
        self.run_forum(mode='step')
        payload=self.sent[0];self.assertEqual(payload['max_tokens'],1280)
        system=payload['messages'][0]['content']
        self.assertIn('1280 Token',system);self.assertIn('先写完正文',system);self.assertNotIn('"summary"',system)
        post=self.f.state(self.t)['posts'][0]
        self.assertEqual((post['input_tokens'],post['output_tokens'],post['thought_tokens'],post['charged']),(450,900,820,1350))
        self.assertEqual(post['requested'],1280)
        self.assertEqual(post['finish'],'stop')
        self.assertFalse(post['has_detail'])
        self.assertEqual(self.f.accounting(self.a)['spent'],1350)

    def test_extra_headroom_requires_upfront_balance_and_no_auto_increase(self):
        self.f.change('member',profile('甲',id=self.a,output=4096,quota=8000,headroom=8000))
        plan=self.f.prepare(self.f.topic(self.t),self.a)
        self.assertLessEqual(plan[2],8000)
        self.assertLess(plan[1]['max_tokens'],8000)
        self.assertEqual(plan[4]['stage'],'reduced')
        self.assertEqual(len(self.sent),0)
        self.f.change('member',profile('甲',id=self.a,output=4096,quota=8000,headroom=0))
        self.run_forum(mode='step');self.assertEqual(self.sent[0][2]['max_tokens'],4096)
        self.f.change('member',profile('甲',id=self.a,output=16384,headroom=16384))
        with self.assertRaises(Problem):self.f.change('member',profile('甲',id=self.a,headroom=16385))

    def test_length_preserves_public_body_not_incomplete_fields(self):
        def reply(*args):
            self.sent.append(args)
            r=answer(content='```json\n{"text":"完整句子。","reply_to":null,"summary":"没有结尾')
            r['choices'][0]['finish_reason']='length'
            return r
        self.f.transport=reply; self.run_forum(mode='step')
        p=self.f.state(self.t)['posts'][0]
        self.assertEqual(p['body'],'完整句子。');self.assertEqual(p['summary'],'')
        self.assertTrue(p['partial']);self.assertEqual(p['finish'],'length');self.assertEqual(len(self.sent),1)
        self.assertIsNone(self.f.active)
        self.assertEqual(self.f.accounting(self.a)['attempts'],1)

    def test_empty_at_max_tokens_explicit_not_retried(self):
        def reply(*args):
            self.sent.append(args)
            return {'choices':[{'message':{'role':'assistant','content':''},'finish_reason':'MAX_TOKENS'}],
                    'usageMetadata':{'promptTokenCount':400,'thoughtsTokenCount':512,'candidatesTokenCount':0,'totalTokenCount':912}}
        self.f.transport=reply;self.run_forum();self.advance()
        s=self.f.state(self.t)
        self.assertEqual(s['posts'],[]);self.assertIsNone(s['run']);self.assertEqual(len(self.sent),1)
        self.assertIn('达到输出上限',s['notice']['text']);self.assertIn('512',s['notice']['text'])
        latest=s['members'][0]['last_generation']
        self.assertEqual((latest['finish'],latest['thought_tokens'],s['members'][0]['spent']),('length',512,912))
        self.assertEqual(self.f.next_info(self.f.topic(self.t))[0],self.a)

    def test_empty_unconfirmed_limit_is_not_mislabeled(self):
        self.f.transport=lambda *_:answer(content='');self.run_forum(mode='step')
        self.assertNotIn('达到输出上限',self.f.notice['text'])
        self.assertIn('未报告明确停止原因',self.f.notice['text'])
        self.assertIsNone(self.f.state(self.t)['members'][0]['last_generation']['thought_tokens'])

    def test_truncated_json_strings_and_safety(self):
        for raw,expected in [('hello','hello'),('{"text":"半句','半句'),('{"text":"半句\\u12','半句'),
                             ('{"text":"两行\\n字符\\"内','两行\n字符"内'),
                             ('{"text":"正文","summary":"理由','正文')]:
            r=answer(content=raw);r['choices'][0]['finish_reason']='length'
            self.assertEqual(read_reply(r)[0],expected)
        for raw in ['{"reasoning":{"text":"不可当作正文"},"summary":"a', '{"nickname":"随意','{"text":"','{"text":"<think>不应发布']:
            r=answer(content=raw);r['choices'][0]['finish_reason']='length'
            with self.assertRaises(Problem):read_reply(r)
        with self.assertRaises(Problem):read_reply(answer(content='{"text":"无明确截断'))
        for reason in ['content_filter','SAFETY','tool_calls','error']:
            r=answer(content='{"text":"不要显示","summary":"abc');r['choices'][0]['finish_reason']=reason
            with self.assertRaises(Problem):read_reply(r)
        r=answer(content=[{'type':'text','text':'A'},{'type':'reasoning','text':'跳过'},{'type':'text','text':'B'}])
        self.assertEqual(read_reply(r)[0],'AB')

    def test_topic_alias_not_leaked_to_new_topic_or_permanent_identity(self):
        def make():return self.f.change('topic',{'title':'新话题','seats':[self.a,self.b],'naming':'topic'})['id']
        a,b=make(),make()
        self.naming_transport('一盏灯','午后','另一个建议','新帖名')
        self.run_forum(a,'step');self.advance();self.run_forum(a,'step');self.advance();self.run_forum(a,'step')
        self.advance();self.run_forum(b,'step')
        self.assertEqual([p['signed_name'] for p in self.f.state(a)['posts']],['一盏灯','午后','一盏灯'])
        self.assertEqual(self.f.state(b)['posts'][0]['signed_name'],'新帖名')
        self.assertEqual(self.f.member(self.a)['name'],'甲')
        self.assertEqual(self.f.topic(self.t)['aliases'],{})
        self.assertNotIn('一盏灯',str(self.sent[3][2]))
        self.assertIn('nickname',self.sent[0][2]['messages'][0]['content'])
        self.assertNotIn('nickname',self.sent[2][2]['messages'][0]['content'])
        self.assertIn('nickname',self.sent[3][2]['messages'][0]['content'])
        self.assertEqual(len(self.sent),4)

    def test_v5_round_name_uses_last_alias_without_changing_old_posts(self):
        with self.f.db:
            self.f.db.execute("UPDATE topics SET naming='round' WHERE id=?",(self.t,))
            for turn,mid,nick in [(1,self.a,'从前'),(2,self.b,'名字乙'),(3,self.a,'现在'),(4,self.b,'名字乙二')]:
                cid=self.f.db.execute("INSERT INTO calls(topic,member,started,reserved,charged,status) VALUES(?,?,?,800,80,'actual')",(self.t,mid,self.now-100)).lastrowid
                self.f.db.execute("INSERT INTO posts(topic,member,turn,body,summary,created,call,signed_name,round_index) VALUES(?,?,?,'旧内容','',?,?,?,?)",(self.t,mid,turn,self.now-100,cid,nick,(turn+1)//2))
        self.naming_transport('本次不生效');self.run_forum(mode='step')
        s=self.f.state(self.t)
        self.assertEqual(s['topics'][0]['naming'],'topic')
        self.assertEqual([p['signed_name'] for p in s['posts']],['从前','名字乙','现在','名字乙二','现在'])
        self.assertEqual(json.loads(self.sent[0][2]['messages'][1]['content'])['your_name'],'现在')

    def test_member_only_receives_own_current_topic_budget(self):
        other=self.create([self.a,self.c]);self.run_forum(other,'step');self.advance()
        self.f.change('rules',{'id':self.t,'quotas':{'1':17777,'2':98989}})
        self.run_forum(mode='step')
        payload=self.sent[-1][2];b=json.loads(payload['messages'][1]['content'])['your_budget']
        self.assertEqual((b['topic_limit'],b['spent_tokens'],b['remaining_tokens']),(17777,0,17777))
        self.assertNotIn('98989',str(payload))
        self.advance();self.f.change('run',{'id':self.t,'mode':'reply','member':self.b,'reply_to':1});self.f.tick()
        b=json.loads(self.sent[-1][2]['messages'][1]['content'])['your_budget']
        self.assertEqual(b['remaining_tokens'],98989)
        self.advance();self.run_forum(mode='step')
        b=json.loads(self.sent[-1][2]['messages'][1]['content'])['your_budget']
        self.assertEqual((b['remaining_tokens'],b['spent_tokens']),(98909,80))
        self.assertEqual(b['output_cap'],self.sent[-1][2]['max_tokens'])
        self.assertEqual(self.f.state(self.t)['posts'][-1]['balance_before'],98909)

    def test_tight_budget_resizes_output_and_keeps_full_response(self):
        self.f.change('member',profile('甲',id=self.a,output=4096))
        with self.f.db:
            self.f.db.execute("INSERT INTO calls(topic,member,started,reserved,charged,status) VALUES(?,?,?,30000,25901,'actual')",(self.t,self.a,self.now-100))
        self.run_forum(mode='step')
        payload=self.sent[-1][2];r=self.f.one('SELECT * FROM calls ORDER BY id DESC LIMIT 1')
        self.assertLess(payload['max_tokens'],4096);self.assertGreaterEqual(payload['max_tokens'],64)
        self.assertLessEqual(r['reserved'],4099)
        self.assertEqual(json.loads(payload['messages'][1]['content'])['your_budget']['remaining_tokens'],4099)
        self.assertIn('余额有限',payload['messages'][0]['content'])
        self.assertEqual(self.f.state(self.t)['posts'][0]['body'],'正常发言')
        self.assertEqual(self.f.state(self.t)['members'][0]['remaining'],4019)

    def test_close_once_skip_persist_through_restart_raise_quota(self):
        t=self.create([self.a,self.b,self.c],cap=0)
        self.f.change('rules',{'id':t,'quotas':{'1':1200},'pause_rounds':2})
        self.run_forum(t)
        self.assertTrue(self.f.active)
        self.assertIn('一句话收尾',self.sent[0][2]['messages'][0]['content'])
        self.assertEqual(self.f.state(t)['posts'][0]['ended'],'closing')
        self.assertLessEqual(self.f.one('SELECT reserved FROM calls')[0],1200)
        self.assertEqual(self.f.topic(t)['eligible'],[self.b,self.c])
        for _ in range(7):self.advance()
        self.assertIsNone(self.f.active)
        self.assertEqual([p['member'] for p in self.f.state(t)['posts']],[self.a,self.b,self.c,self.b,self.c])
        self.assertEqual(self.f.topic(t)['rounds'],2)
        self.assertEqual(len(self.sent),5)
        self.assertEqual(self.f.topic(self.t)['eligible'],[self.a,self.b])
        self.reopen_forum()
        self.assertEqual(self.f.topic(t)['eligible'],[self.b,self.c])
        with self.assertRaises(Problem):self.f.change('run',{'id':t,'mode':'reply','member':self.a,'reply_to':2})
        self.f.change('rules',{'id':t,'quotas':{'1':30000}})
        self.assertEqual(self.f.topic(t)['eligible'],[self.a,self.b,self.c])
        self.assertEqual(self.f.topic_accounting(self.a,t)['spent'],80)

    def test_post_budget_overrun_preserves_last_continues_and_no_extra_request(self):
        t=self.create([self.a,self.b,self.c],cap=0)
        self.f.change('rules',{'id':t,'pause_rounds':2})
        def spend(url,key,payload):
            self.sent.append(payload['model'])
            return answer('最后一句已返回。',tokens=31000 if key==profile('乙')['key'] else 80)
        self.f.transport=spend;self.run_forum(t);self.advance()
        self.assertTrue(self.f.active);self.assertEqual(self.f.topic(t)['next_member'],self.c)
        for _ in range(5):self.advance()
        rows=self.f.state(t)['posts']
        self.assertEqual([p['member'] for p in rows],[1,2,3,1,3])
        self.assertEqual(rows[1]['body'],'最后一句已返回。');self.assertEqual(rows[1]['ended'],'exhausted')
        self.assertEqual(self.sent.count(profile('乙')['model']),1)
        self.assertEqual(self.f.state(t)['members'][1]['remaining'],0)
        self.assertEqual(self.f.topic(t)['rounds'],2)
        self.assertEqual(self.f.topic_accounting(self.b,t)['spent'],31000)

    def test_tail_and_head_skips_preserve_pause_and_skip_missing_keys(self):
        d=self.new_seat('丁');t=self.create([self.a,self.b,self.c,d],cap=0)
        self.f.change('rules',{'id':t,'pause_rounds':2,'quotas':{'1':3,str(d):12}})
        self.f.change('member',profile('甲',id=self.a,key='',forget=True))
        self.run_forum(t)
        for _ in range(6):self.advance()
        self.assertIsNone(self.f.active);self.assertEqual(len(self.sent),4)
        self.assertEqual([p['member'] for p in self.f.state(t)['posts']],[self.b,self.c,self.b,self.c])
        self.assertEqual([p['round_index'] for p in self.f.state(t)['posts']],[1,1,2,2])
        self.assertEqual(self.f.topic(t)['rounds'],2)
        self.assertEqual(self.f.topic(t)['next_member'],self.b)
        self.assertEqual(self.f.topic(t)['regular'],4)

    def test_all_seats_unavailable_never_send_or_spin(self):
        self.f.change('rules',{'id':self.t,'quotas':{'1':1,'2':50}})
        with self.assertRaises(Problem):self.run_forum()
        for _ in range(5):self.advance()
        self.assertFalse(self.sent);self.assertIsNone(self.f.active)
        self.assertIsNone(self.f.topic(self.t)['next_member'])
        self.say(text='我仍可以发言')
        self.assertEqual(self.f.topic(self.t)['regular'],0)

    def test_last_turn_empty_length_no_fake_post_or_repeat(self):
        t=self.create([self.a,self.b,self.c],cap=0)
        self.f.change('rules',{'id':t,'quotas':{'1':1000},'pause_rounds':1})
        def empty_first(url,key,payload):
            self.sent.append(payload)
            if key==profile('甲')['key']:
                r=answer(content='',tokens=1000);r['choices'][0]['finish_reason']='length';return r
            return answer()
        self.f.transport=empty_first;self.run_forum(t);self.advance();self.advance();self.advance()
        self.assertEqual([p['member'] for p in self.f.state(t)['posts']],[self.b,self.c])
        self.assertEqual(self.f.topic(t)['rounds'],1)
        self.assertEqual(len(self.sent),3);self.assertEqual(self.f.topic(t)['skipped']['1'],'exhausted')

    def test_personal_budget_works_for_targeted_close(self):
        t=self.create([self.a,self.b,self.c]);self.run_forum(t,'step')
        self.f.change('rules',{'id':t,'quotas':{'2':1320}})
        self.advance();self.f.change('run',{'id':t,'mode':'reply','member':2,'reply_to':1});self.f.tick()
        p=self.f.state(t)['posts'][-1]
        self.assertEqual((p['reply_to'],p['member'],p['extra'],p['ended']),(1,2,1,'closing'))
        self.assertEqual(self.f.topic(t)['next_member'],3)
        self.assertEqual(self.f.topic(t)['regular'],1)
        with self.assertRaises(Problem):self.f.change('run',{'id':t,'mode':'reply','member':2,'reply_to':1})

    def test_http_surface(self):
        srv=LocalServer((HOST,0),Handler);srv.forum=self.f
        worker=threading.Thread(target=srv.serve_forever,daemon=True);worker.start()
        def request(path,method='GET',origin=None,marker=True):
            client=http.client.HTTPConnection(HOST,srv.server_port,timeout=4)
            headers={'Content-Type':'application/json'}
            if marker:headers['X-Tongxi']='local-ui'
            if origin:headers['Origin']=origin
            try:
                client.request(method,path,body=b'{}' if method=='POST' else None,headers=headers)
                response=client.getresponse();return response.status,response.getheaders(),response.read()
            finally:client.close()
        try:
            code,headers,body=request('/',marker=False)
            self.assertEqual(code,200)
            self.assertIn("default-src 'none'",dict(headers)['Content-Security-Policy'])
            self.assertEqual(request('/api/state?topic=1',marker=False)[0],403)
            self.assertEqual(request('/api/pause','POST','https://other.example')[0],403)
            self.assertEqual(request('/api/pause','POST',srv.origin)[0],200)
            self.assertEqual(request('/api/post','POST',srv.origin)[0],404)
            self.assertEqual(request('/data/forum.sqlite3')[0],404)
            self.assertNotIn(b'local-test-value-',request('/api/state?topic=1')[2])
        finally:
            srv.shutdown();srv.server_close();worker.join(2)


class Wire(unittest.TestCase):
    def test_only_final_content(self):
        self.assertEqual(read_reply(answer(content='<think>跳过</think>正文')),('正文','','',None))
        self.assertEqual(read_reply(answer(content='```json\n{"text":"回帖","summary":"公开"}\n```')),('回帖','公开','',None))
        for content in ['<think>不完整的推理', '', None, {'type':'other'}]:
            with self.assertRaises(Problem): read_reply(answer(content=content))

    def test_address_normalization(self):
        url='https://fixture.example/v1/chat/completions'
        self.assertEqual(endpoint(url),url)
        self.assertEqual(endpoint('https://fixture.example/v1/'),url)
        for value in ['http://fixture.example/v1','https://127.0.0.1','https://localhost','https://fixture.example/v1?key=unused','https://id@fixture.example/']:
            with self.assertRaises(Problem): endpoint(value)

    @patch('forum.http.client.HTTPSConnection')
    def test_transport_contract_without_network(self,connection):
        c=connection.return_value
        c.sock.getpeername.return_value=('93.184.216.34',443)
        reply=c.getresponse.return_value
        reply.status=200; reply.read.return_value=encode(answer())
        url=endpoint('https://fixture.example/v1')
        self.assertEqual(call_api(url,'dummy',{'model':'m'}),answer())
        self.assertEqual(c.request.call_args.args,('POST','/v1/chat/completions'))
        self.assertEqual(c.request.call_args.kwargs['headers']['Authorization'],'Bearer dummy')
        reply.status=302
        with self.assertRaises(Problem):call_api(url,'dummy',{})
        self.assertEqual(c.request.call_count,2)
        c.sock.getpeername.return_value=('127.0.0.1',443)
        with self.assertRaises(Problem):call_api(url,'dummy',{})
        self.assertEqual(c.request.call_count,2)
        c.sock.getpeername.return_value=('93.184.216.34',443);reply.status=200
        call_api('https://fixture.example/v1/models','dummy',None)
        self.assertEqual(c.request.call_args.args,('GET','/v1/models'))
        self.assertIsNone(c.request.call_args.kwargs['body'])


if __name__=='__main__':unittest.main(verbosity=2)
