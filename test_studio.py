"""仅模拟模型、回环 HTTP、临时 SQLite、内存 ZIP。不调用任何真实 API。"""
import io
import json
import sqlite3
import tempfile
import threading
import http.client
import unittest
import zipfile
from pathlib import Path
from forum import Forum, Problem, encode, OVERHEAD
from server import LocalServer,Handler,HOST
from tests import profile,answer
from virtual_text import path_name,file_text,ensure_free,diff_text,zip_text,TextError
from collaboration import MAX_WORK_BYTES


class VirtualFiles(unittest.TestCase):
    def test_plain_names_relative_only(self):
        self.assertEqual(path_name('手册/概览 v1.md'),'手册/概览 v1.md')
        for path in ['',None,'/main.py','../notes.md','./abc.txt','d:/try.py',r'sub\main.py','folder//x.md',
                     'readme.exe','autorun.inf','app.cmd','app.bat','config.ps1','CON.md','.env.txt','file.txt.','f/.. /x.py',
                     'project/.config/a.json','app.py\0.txt','a/\u202efile.md','a'*151+'.txt','a/'*9+'test.txt','setup.py']:
            with self.subTest(path=path),self.assertRaises(TextError):path_name(path)

    def test_case_conflicts_and_file_directory(self):
        for v,used in [('Notes.md',['notes.md']),('one.md/child.txt',['One.md']),('one.md',['one.md/child.txt'])]:
            with self.assertRaises(TextError):ensure_free(v,used)
        ensure_free('src/a.py',['src/b.py'])

    def test_newlines_limits_and_zip(self):
        self.assertEqual(file_text('  a\r\nb\r'), '  a\nb\n')
        for value in ('\x00','a'*40001,123):
            with self.assertRaises(TextError):file_text(value)
        for entries in ([],[('main.py','a'),('MAIN.py','b')],[('../sample.txt','x')],[('a.md',None)],[(str(i)+'.md','a') for i in range(81)]):
            with self.assertRaises(TextError):zip_text(entries)
        with zipfile.ZipFile(io.BytesIO(zip_text([('目录/hello.txt','世界\r\n')]))) as z:
            self.assertIsNone(z.testzip());self.assertEqual(z.read('目录/hello.txt'),'世界\n'.encode());self.assertFalse(z.infolist()[0].is_dir())

    def test_diff_limits(self):
        d=diff_text('a\nb\nc\n','a\nd\nc\n')
        self.assertEqual((d['added'],d['removed']),(1,1))
        self.assertEqual(diff_text('a','a')['lines'],[])
        self.assertNotEqual(diff_text('a\n','a')['lines'],[])
        large=diff_text('x\n'*15000,'y\n'*15000)
        self.assertTrue(large['limited']);self.assertLessEqual(len(large['lines']),240)


class ProjectFlow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.now=1790000000.;self.path=Path(self.tmp.name)/'tmp.db';self.sent=[];self.out=None
        self.f=Forum(self.path,self.mock,lambda:self.now)
        for n in ('甲','乙','丙'):self.f.change('member',profile(n,quota=600000))
        self.p=self.new_project('手册')
        self.t=self.new_topic(self.p)
    def tearDown(self):self.f.db.close()
    def mock(self,url,key,payload):self.sent.append(payload);return self.out
    def request(self,action,data):return self.f.studio_request(data,action)
    def new_project(self,name):return self.request('studio',{'op':'create','name':name,'goal':'共同创作，按章形成版本。'})['project']
    def new_topic(self,pid=None,**fields):
        return self.f.change('topic',{'title':'独立测试','seats':[1,2],'pause_rounds':0,'project':pid,'share_project':True,**fields})['id']
    def admin(self,op,**d):return self.request('studio',{'project':self.p,'op':op,**d})
    def view(self,view='board',**d):return self.request('studio_view',{'project':self.p,'view':view,**d})
    def merge(self,cid):return self.admin('decide',decision='merge',proposal=cid,confirm=True)
    def post(self,work=None,tid=None,body='公开发言',tokens=99,finish='stop'):
        self.now+=35;tid=tid or self.t
        obj={'text':body,'summary':'公开摘要'}
        if work is not None:obj['work']=work
        self.out=answer(content=json.dumps(obj,ensure_ascii=False),tokens=tokens)
        self.out['choices'][0]['finish_reason']=finish
        self.f.change('run',{'id':tid,'mode':'step'});self.f.tick()
        return self.f.state(tid)['posts'][-1]
    def draft(self,path='草稿/开篇.md',content='第一段\n'):
        return self.admin('propose',path=path,base=0,reason='先写草稿',content=content)['object_id']

    def test_explicit_link_single_project_no_background(self):
        self.assertEqual(self.sent,[]);self.assertEqual(self.f.topic(self.t)['project_id'],self.p)
        with self.assertRaises(Problem):self.new_topic(self.p,share_project=False)
        self.assertEqual(len(self.f.state(0)['topics']),1)
        other=self.new_project('另一工程')
        with self.assertRaises(Problem):self.admin('link',project=other,topic=self.t,consent=True)
        with self.assertRaises(Problem):self.admin('link',project=other,topic=self.t,consent=False)
        self.assertEqual(self.f.studio.summary(self.p)['threads'],1)
        self.assertEqual(self.f.studio.summary(other)['threads'],0)

    def test_stale_page_must_confirm_correct_link(self):
        for value in (None,False,True,self.p+1):
            with self.assertRaises(Problem):self.f.change('run',{'id':self.t,'mode':'step','project':value})
        self.assertEqual(self.sent,[])
        self.f.change('run',{'id':self.t,'mode':'step','project':self.p})
        self.assertTrue(self.f.active)
        self.f.change('pause',{'id':self.t})

    def test_ordinary_discussion_unchanged_even_if_work_returned(self):
        ordinary=self.new_topic();p=self.post({'op':'task','title':'不得生效'},tid=ordinary)
        self.assertFalse(p.get('work_event'));self.assertNotIn('workspace',str(self.sent[0]))
        self.assertEqual(len(self.view()['tasks']),0);self.assertEqual(self.f.studio.summary(self.p)['spent'],0)
        self.admin('link',topic=ordinary,consent=True)
        self.assertEqual(self.f.studio.summary(self.p)['spent'],0)
        self.post(tid=ordinary);self.assertEqual(self.f.studio.summary(self.p)['spent'],99)
        self.assertEqual(self.f.topic_accounting(2,ordinary)['spent'],99)
        self.assertEqual(len(self.view('log',category='talk')['items']),1)

    def test_every_public_exchange_including_human_and_idle_chat(self):
        self.post(body='吃午饭去吗？');self.post({'op':'report','note':'未合入，正在修订。'},body='进度汇报。')
        self.f.change('human',{'id':self.t,'text':'我来补充。','nonce':'1234567890abcdef'})
        self.post({'op':'note','note':'先补一个定义。','path':'说明.md'},body='先讨论目标。')
        log=self.view('log',category='talk')['items']
        self.assertEqual([r['message'] for r in log][::-1],['吃午饭去吗？','进度汇报。','我来补充。','先讨论目标。'])
        self.assertEqual([r['member'] for r in log][::-1],[1,2,0,1])
        self.assertEqual(len(self.f.state(self.t)['posts']),4)
        self.assertEqual(len(self.sent),3);self.assertEqual(self.view()['project']['spent'],297)
        self.assertEqual([r['kind'] for r in self.view('log',category='changes')['items']],['note'])

    def test_suggestions_then_review_and_accept(self):
        self.post({'op':'note','path':'说明.md','note':'先讲明目的。'})
        p=self.post({'op':'propose','path':'说明.md','base':0,'reason':'增加简介','content':'开头文字\n'})
        e=p['work_event'];self.assertEqual(e['kind'],'proposal');cid=e['object_id']
        self.assertEqual(self.view()['files'],[]);self.assertEqual(e['proposal_state'],'open')
        self.admin('comment',proposal=cid,note='我同意这段。');self.post({'op':'comment','proposal':cid,'note':'建议补充适用范围。'})
        result=self.view('proposal',proposal=cid)
        self.assertEqual(len(result['notes']),3);self.assertEqual(result['diff']['added'],1)
        with self.assertRaises(Problem):self.admin('decide',proposal=cid,decision='merge')
        self.merge(cid);self.assertEqual(self.view()['project']['waiting'],0)
        with self.assertRaises(Problem):self.merge(cid)
        f=self.view('file',path='说明.md')['file']
        self.assertEqual((f['version'],f['author'],f['body']),(1,2,'开头文字\n'))
        latest=self.f.state(self.t)
        self.assertEqual(latest['posts'][1]['work_event']['proposal_state'],'merged')
        self.assertEqual(latest['work_activity'][-1]['kind'],'merged')
        self.assertEqual(latest['work_activity'][-1]['project'],self.p)

    def test_conflicting_proposals_and_immutable_versions(self):
        self.merge(self.draft())
        a=self.admin('append',path='草稿/开篇.md',base=1,reason='补充 A',content='A')['object_id']
        b=self.admin('append',path='草稿/开篇.md',base=1,reason='补充 B',content='B')['object_id']
        self.merge(a);self.assertEqual(self.view('proposal',proposal=b)['proposal']['status'],'stale')
        with self.assertRaises(Problem):self.merge(b)
        with self.assertRaises(Problem):self.admin('append',path='草稿/开篇.md',base=1,reason='迟到',content='C')
        self.assertEqual(self.view('file',path='草稿/开篇.md')['file']['body'],'第一段\nA')
        for sql in ["UPDATE work_versions SET body='改写'",'DELETE FROM work_versions','DELETE FROM work_events']:
            with self.assertRaises(sqlite3.IntegrityError),self.f.db:self.f.db.execute(sql)

    def test_delete_and_restore_new_version(self):
        self.merge(self.draft());path='草稿/开篇.md'
        cid=self.admin('delete',path=path,base=1,reason='暂时移除')['object_id']
        self.assertFalse(self.view('file',path=path)['file']['deleted']);self.merge(cid)
        self.assertEqual(self.view()['project']['files'],0)
        rid=self.admin('restore',path=path,base=2,version=1,reason='恢复旧版')['object_id'];self.merge(rid)
        result=self.view('file',path=path);self.assertEqual(len(result['versions']),3)
        self.assertEqual(result['file']['body'],self.view('file',path=path,version=1)['file']['body'])
        self.assertFalse(result['file']['deleted'])

    def test_disallowed_model_actions_do_not_swallow_speech(self):
        for item in [{'op':'decide','proposal':1,'decision':'merge'}, {'op':'delete','path':'正文.md'},
                     {'op':'export'}, {'op':'link','topic':1}, {'op':'limits'}, {'op':'done','task':1},
                     {'op':'task','title':'无效','author':2}, {'op':'propose','reason':'缺失路径'},
                     {'op':'propose','path':'../bad.md','reason':'无效','base':0,'content':'无'},
                     {'op':'propose','path':'text.md','base':0,'content':'未填意见'}, ['not permitted']]:
            p=self.post(item,body='我的发言应保留')
            self.assertEqual(p['work_event']['kind'],'blocked');self.assertEqual(p['body'],'我的发言应保留')
        self.assertEqual(self.view()['files'],[]);self.assertEqual(self.view()['tasks'],[]);self.assertEqual(self.view()['proposals'],[])
        self.assertEqual(len(self.view('log',category='talk')['items']),len(self.sent))

    def test_truncation_and_plain_text(self):
        p=self.post({'op':'propose','path':'draft.txt','reason':'文字','base':0,'content':'不完整'},finish='length')
        self.assertEqual(p['work_event']['kind'],'blocked');self.assertEqual(self.view()['proposals'],[])
        msg='这是长篇纯文字，超过旧版单帖截断限制。'*270
        p=self.post(body=msg);self.assertEqual(p['body'],msg)
        self.assertEqual(self.view('log')['items'][0]['message'],msg)

    def test_scoped_reads_and_no_background_calls(self):
        self.merge(self.draft(content='独立工程长文片段。'*600))
        p=self.post({'op':'read','path':'草稿/开篇.md','offset':15});self.assertEqual(p['work_event']['kind'],'read')
        self.assertNotIn('独立工程长文片段',str(self.sent[0]));self.assertEqual(len(self.sent),1)
        self.post();self.assertNotIn('独立工程长文片段',str(self.sent[1]))
        self.post();self.assertEqual(len(self.sent),3)
        req=self.sent[2];m=json.loads(req['messages'][1]['content']);excerpt=m['workspace']['read_result']
        self.assertEqual(excerpt['offset'],15);self.assertLessEqual(len(excerpt['text']),1600)
        self.assertNotIn('独立工程长文片段',req['messages'][0]['content']);self.assertNotIn('tools',req)
        r=self.f.one('SELECT reserved FROM calls ORDER BY id DESC LIMIT 1')
        self.assertEqual(r[0],len(encode(req['messages']))+OVERHEAD+req['max_tokens'])
        self.assertLessEqual(self.f.one('SELECT max(context_bytes) FROM work_calls')[0],MAX_WORK_BYTES)
        self.assertIsNone(self.f.one('SELECT 1 FROM work_reads'))

    def test_full_edit_requires_read_or_use_local_change(self):
        path='草稿/开篇.md';self.merge(self.draft())
        work={'op':'propose','path':path,'base':1,'content':'替代原文','reason':'准备修改'}
        self.assertEqual(self.post(work)['work_event']['kind'],'blocked')
        self.post({'op':'read','path':path});self.post()
        p=self.post(work);self.assertEqual(p['work_event']['kind'],'proposal')
        self.merge(p['work_event']['object_id']);self.assertEqual(self.view('file',path=path)['file']['body'],'替代原文')
        q=self.post({'op':'replace','path':path,'base':2,'old':'原文','new':'正文','reason':'调整用词'})
        self.assertEqual(q['work_event']['kind'],'proposal');self.merge(q['work_event']['object_id'])
        self.assertEqual(self.view('file',path=path)['file']['body'],'替代正文')

    def test_independent_projects_cannot_mix(self):
        a=self.draft(content='不应进入另一个工程的变量。');self.merge(a)
        other=self.new_project('其他工程');t=self.new_topic(other)
        for item in [{'op':'read','proposal':a},{'op':'read','path':'草稿/开篇.md'},{'op':'comment','proposal':a,'note':'不应成功'}]:
            self.assertEqual(self.post(item,t)['work_event']['kind'],'blocked')
        self.assertNotIn('不应进入另一个工程的变量',str(self.sent))
        with self.assertRaises(Problem):self.view('proposal',proposal=a,project=other)
        with self.assertRaises(Problem):self.admin('note',topic=t,note='无效')
        self.assertEqual(self.view()['project']['spent'],0)

    def test_tasks_claim_and_review(self):
        self.post({'op':'task','title':'写第一章','owner':0});self.post({'op':'claim','task':1})
        task=self.view()['tasks'][0];self.assertEqual((task['owner'],task['state']),(2,'doing'))
        self.assertEqual(self.post({'op':'ready','task':1,'note':'别人的任务'})['work_event']['kind'],'blocked')
        self.post({'op':'ready','task':1,'note':'请验收。'});task=self.view()['tasks'][0]
        self.assertEqual(task['state'],'review')
        with self.assertRaises(Problem):self.admin('done',task=1,rev=1)
        self.admin('done',task=1,rev=task['rev']);self.assertEqual(self.view()['project']['completed'],1)
        with self.assertRaises(Problem):self.admin('task',title='未加入项目',owner=3)

    def test_cross_topic_budget_and_no_extra_requests(self):
        second=self.new_topic(self.p);self.admin('limits',total_budget=9000,seat_budget=9000)
        self.post(tokens=5201);self.assertEqual(self.view()['project']['spent'],5201)
        self.assertEqual(self.f.topic(second)['eligible'],[])
        with self.assertRaises(Problem):self.f.change('run',{'id':second,'mode':'step'})
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.topic_accounting(1,second)['spent'],0)
        self.admin('limits',total_budget=30000,seat_budget=9000)
        self.assertEqual(self.f.topic(second)['eligible'],[2]);self.post(tid=second)
        self.assertEqual(self.f.state(second)['posts'][0]['member'],2)
        self.assertEqual(self.view()['project']['spent'],5300)

    def test_rejection_and_secret_redaction(self):
        cid=self.draft();self.admin('decide',proposal=cid,decision='reject',note='缺少例子')
        self.assertEqual(self.view()['files'],[])
        with self.assertRaises(Problem):self.draft(content=profile('乙')['key'])
        p=self.post({'op':'task','title':profile('甲')['key']});self.assertEqual(p['work_event']['kind'],'blocked')
        self.assertNotIn(profile('甲')['key'],' '.join(self.f.db.iterdump()))

    def test_interrupted_project_and_persistence(self):
        self.merge(self.draft());self.post({'op':'task','title':'下一章','owner':1})
        self.f.change('shutdown',{});self.f.db.close();self.f=Forum(self.path,self.mock,lambda:self.now)
        self.assertEqual(self.view()['project']['files'],1);self.assertEqual(self.view()['tasks'][0]['title'],'下一章')
        self.assertEqual(len(self.f.state(self.t)['posts']),1);self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.topic(self.t)['project_id'],self.p)

    def test_log_pages(self):
        for i in range(37):self.admin('note',note='意见'+str(i))
        first=self.view('log',category='changes');second=self.view('log',category='changes',before=first['items'][-1]['id'])
        self.assertTrue(first['older']);self.assertFalse(second['older'])
        self.assertEqual(len(set(r['id'] for r in first['items']+second['items'])),37)

    def test_http_export_only_accepted_files(self):
        self.merge(self.draft());self.draft(path='待审.md',content='不导出草稿')
        stamp=self.view()['project']['stamp']
        srv=LocalServer((HOST,0),Handler);srv.forum=self.f
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        def send(marker=True,confirm=True,version=stamp):
            c=http.client.HTTPConnection(HOST,srv.server_port,timeout=4)
            h={'Origin':srv.origin,'Content-Type':'application/json'}
            if marker:h['X-Tongxi']='local-ui'
            try:
                c.request('POST','/api/studio_export',body=encode({'project':self.p,'stamp':version,'confirm':confirm}),headers=h)
                r=c.getresponse();return r.status,r.getheader('Content-Type'),r.read()
            finally:c.close()
        try:
            self.assertEqual(send(False)[0],403);self.assertEqual(send(confirm=False)[0],400)
            self.assertEqual(send(version=stamp-1)[0],400)
            code,mime,out=send();self.assertEqual((code,mime),(200,'application/zip'))
            with zipfile.ZipFile(io.BytesIO(out)) as z:
                self.assertEqual(z.namelist(),['草稿/开篇.md']);self.assertEqual(z.read(z.namelist()[0]).decode('utf8'),'第一段\n')
        finally:srv.shutdown();srv.server_close();th.join(3)

    def test_failed_generation_appears_in_journal_not_as_post(self):
        self.out=answer(content='')
        self.f.change('run',{'id':self.t,'mode':'step'});self.f.tick()
        self.assertEqual(self.view('log')['items'][0]['kind'],'failed')
        self.assertEqual(self.f.state(self.t)['posts'],[])
        self.assertEqual(self.f.state(self.t)['work_activity'][-1]['kind'],'failed')
        self.assertEqual(self.view()['project']['spent'],80)

    def test_long_file_unambiguous_append_and_read_proposal(self):
        content='一段长文。'*700;cid=self.draft(content=content);self.merge(cid)
        q=self.post({'op':'append','path':'草稿/开篇.md','content':'尾声。','base':1,'reason':'补充尾声。'})['work_event']['object_id']
        self.post({'op':'read','proposal':q,'offset':3500});self.post();self.post()
        material=json.loads(self.sent[-1]['messages'][1]['content'])['workspace']['read_result']
        self.assertEqual(material['proposal'],q);self.assertEqual(material['text'],'尾声。')
        self.assertEqual(self.view('file',path='草稿/开篇.md')['file']['body'],content)
        self.merge(q);self.assertEqual(self.view('file',path='草稿/开篇.md')['file']['body'],content+'尾声。')

    def test_work_budget_cannot_charge_extra_implicit_calls(self):
        self.admin('limits',total_budget=4000,seat_budget=3900)
        self.f.change('member',profile('甲',id=1,output=8192,quota=900000))
        p=self.post({'op':'task','title':'本次预算只能发言'})
        self.assertEqual(p['work_event']['kind'],'blocked')
        self.assertEqual(len(self.sent),1);self.assertEqual(len(self.view()['tasks']),0)
        self.assertLessEqual(self.f.one('SELECT reserved FROM calls')[0],3900)
        self.assertEqual(self.f.topic_accounting(1,self.t)['spent'],99)
        self.assertEqual(self.view()['project']['spent'],99)

    def test_active_blocks_admin_but_allows_read_only(self):
        self.f.change('run',{'id':self.t,'mode':'auto'})
        self.assertEqual(self.view()['project']['files'],0)
        with self.assertRaises(Problem):self.draft()
        with self.assertRaises(Problem):self.admin('limits',total_budget=25000,seat_budget=9000)
        self.f.change('pause',{'id':self.t});self.draft()
        self.assertEqual(self.view()['project']['waiting'],1)
