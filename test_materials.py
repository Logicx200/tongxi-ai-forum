"""合成文件、临时 SQLite 和模拟传输；不访问任何真实模型。"""
import http.client
import importlib.util
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.parse import quote
from forum import Forum,Problem,encode,INPUT_BOUND,OVERHEAD
from server import LocalServer,Handler,HOST,upgrade_snapshot
from local_files import FileProblem,extract,MAX_CHARS,MAX_FILE
from materials import EXTRA_BOUND,make_pages,wire


def bundle(entries):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for k,v in entries.items():z.writestr(k,v)
    return b.getvalue()


def pdf_sample(content=b'BT /F1 14 Tf 50 130 Td (Material test) Tj ET'):
    pdf=b'%PDF-1.4\n';idx=[]
    for i,item in enumerate([b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 160] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
            b'<< /Length %d >>\nstream\n'%len(content)+content+b'\nendstream'],1):
        idx.append(len(pdf));pdf+=(b'%d 0 obj\n'%i)+item+b'\nendobj\n'
    offset=len(pdf);pdf+=b'xref\n0 6\n0000000000 65535 f \n'
    for o in idx:pdf+=b'%010d 00000 n \n'%o
    return pdf+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF'%offset


class Extraction(unittest.TestCase):
    def test_text_encodings(self):
        for code in ('utf8','utf-8-sig','gb18030','utf-16'):
            self.assertEqual(extract('测试.MD','中文资料🌙\r\n下一行'.encode(code))['text'],'中文资料🌙\n下一行')
        for fmt in ('txt','markdown','log','csv','tsv','json','jsonl'):
            self.assertEqual(extract('x.'+fmt,b'plain input')['text'],'plain input')

    def test_reject_paths_binaries_overflow(self):
        for name in ['a.exe','a.docm','a.bin','a.png','a.doc','../a.txt','C:\\temp\\a.txt','.env','https://fixture.example/a.txt']:
            with self.assertRaises(FileProblem):extract(name,b'input')
        for body in (b'',b'\x00\x12\x00',b'%PDF-1.5',b'X'*(MAX_FILE+1),b'z'*(MAX_CHARS+1)):
            with self.assertRaises(FileProblem):extract('a.txt',body)

    @unittest.skipUnless(importlib.util.find_spec('pypdf'),'pypdf optional')
    def test_pdf_and_scanned_page(self):
        self.assertIn('Material test',extract('示例.pdf',pdf_sample())['text'])
        with self.assertRaisesRegex(FileProblem,'未提取到文字'):extract('空白.pdf',pdf_sample(b''))

    def test_docx_and_pptx(self):
        parts={'word/document.xml':'<doc><p><r><t>开篇</t></r><r><t>内容</t></r></p><tbl><p><t>表格</t></p></tbl></doc>',
               'word/comments.xml':'<p><t>不导入批注</t></p>'}
        self.assertEqual(extract('文字.docx',bundle(parts))['text'],'开篇内容\n表格')
        slides={'ppt/slides/slide12.xml':'<s><p><t>末页</t></p></s>','ppt/slides/slide2.xml':'<s><p><t>开场</t></p></s>',
                'ppt/slides/slide4.xml':'<s show="0"><p><t>隐藏内容</t></p></s>'}
        out=extract('幻灯.pptx',bundle(slides))['text'];self.assertLess(out.index('开场'),out.index('末页'));self.assertNotIn('隐藏内容',out)

    def test_xlsx_values_not_formula_execution(self):
        x={'xl/workbook.xml':'<doc xmlns:r="r"><sheet name="样例" r:id="r1"/></doc>',
           'xl/_rels/workbook.xml.rels':'<rels><item Id="r1" Target="worksheets/sheet1.xml"/></rels>',
           'xl/sharedStrings.xml':'<sst><si><t>文字</t></si></sst>',
           'xl/worksheets/sheet1.xml':'<doc><row><c r="A1" t="s"><v>0</v></c><c r="B1"><f>5+2</f><v>7</v></c></row><row hidden="1"><c r="A2"><v>隐藏</v></c></row></doc>'}
        s=extract('表格.xlsx',bundle(x))['text'];self.assertIn('A1: 文字 | B1: 7',s)
        self.assertNotIn('5+2',s);self.assertNotIn('隐藏',s)

    def test_document_fails_cleanly(self):
        with self.assertRaises(FileProblem):extract('a.docx',b'bad')
        with self.assertRaises(FileProblem):extract('a.pdf',b'bad')
        with self.assertRaises(FileProblem):extract('a.docx',bundle({'word/document.xml':'<p><t>内文</t></p>','word/vbaProject.bin':'not-used'}))


class MaterialFlow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'sample.sqlite3'
        self.sent=[];self.now=1800000000.;self.f=Forum(self.path,self.fake,lambda:self.now)
        self.accounts=[dict(name=n,endpoint='https://fixture.example/v1',key='mock-value-'+str(i),model='fixture-'+str(i),output=512,quota=50000,remember=False) for i,n in enumerate(('甲','乙'),1)]
        for a in self.accounts:self.f.change('member',a)
        self.base={'title':'样例讨论','seats':[1,2],'pause_rounds':0,'gap':10}
        self.docs=[{'name':'气象记录.md','text':'很少见的材料编号：WX-006。\n测试值为 12。'}]
    def tearDown(self):self.f.db.close()
    def fake(self,url,key,payload):
        self.sent.append(payload)
        return {'choices':[{'message':{'role':'assistant','content':'这是正常的简短回复。'},'finish_reason':'stop'}],'usage':{'total_tokens':187}}
    def make(self,docs=None,**opts):
        return self.f.change('topic',{**self.base,'attachments':self.docs if docs is None else docs,'share_attachments':True,**opts})['id']
    def step(self,t):
        self.now+=32;self.f.change('run',{'id':t,'mode':'step'});self.f.tick()
        return json.loads(self.sent[-1]['messages'][1]['content'])

    def test_preview_and_explicit_confirmation(self):
        raw='导入前的材料'.encode('utf-8');doc=self.f.extract_file('附件.txt',raw)
        self.assertEqual(doc['text'],'导入前的材料')
        p={'attachments':self.docs};self.assertEqual(self.f.attachment_plan(p)['materials']['parts'],1)
        self.assertEqual(self.f.one('SELECT count(*) FROM material_sets')[0],0)
        with self.assertRaises(Problem):self.f.change('topic',{**self.base,**p})
        self.assertEqual(self.f.state(0)['topics'],[])
        t=self.make();self.assertFalse(self.sent)
        self.assertNotIn('WX-006',str(self.f.state(t)))
        self.assertNotIn('WX-006',str(self.f.state(0)))
        self.assertEqual(self.f.documents({'id':t})['attachments'][0]['text'],self.docs[0]['text'])
        with self.assertRaises(Problem):self.f.change('rules',{'id':t,'attachments':[]})
        self.assertEqual(self.f.documents({'id':t,'part':1})['attachments'][0]['name'],'气象记录.md')
        with self.assertRaises(Problem):self.f.documents({'id':t,'part':2})

    def test_http_upload_no_file_paths_or_raw_persistence(self):
        srv=LocalServer((HOST,0),Handler);srv.forum=self.f
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        def send(name,body,marker=True):
            h={'X-Tongxi-Filename':quote(name),'Origin':srv.origin,'Content-Type':'application/octet-stream'}
            if marker:h['X-Tongxi']='local-ui'
            c=http.client.HTTPConnection(HOST,srv.server_port,timeout=5)
            try:
                c.request('POST','/api/extract',body=body,headers=h);r=c.getresponse();return r.status,json.loads(r.read())
            finally:c.close()
        try:
            code,res=send('中文资料.txt','纯文本材料'.encode());self.assertEqual(code,200);self.assertEqual(res['text'],'纯文本材料')
            code,res=send('测试.docx',bundle({'word/document.xml':'<doc><p><t>资料正文</t></p></doc>'}))
            self.assertEqual((code,res['text']),(200,'资料正文'))
            self.assertEqual(send('../a.txt',b'input')[0],400)
            self.assertEqual(send('a.txt',b'input',False)[0],403)
            self.assertNotIn('纯文本材料',' '.join(self.f.db.iterdump()));self.assertFalse(self.sent)
        finally:srv.shutdown();srv.server_close();thread.join(2)

    def test_invalid_file_limit_and_secret_rejection(self):
        for docs in (self.docs*4,[{'name':'x.txt','text':'a'*(MAX_CHARS+1)}],[{'name':'x.txt','text':'   '}],
                     [{'name':'x.txt','text':'see mock-value-1 here'}],[{'name':'mock-value-2.txt','text':'test'}],
                     [{'name':'x.txt','path':'ignored','text':'test'}],[{'name':'not-allowed.jpg','text':'x'}]):
            with self.assertRaises(Problem):self.make(docs)
        with self.assertRaises(Problem):self.f.extract_file('a.txt',b'mock-value-2')
        with self.assertRaises(Problem):self.make(attachment_mode='other')
        self.assertFalse(self.f.state(0)['topics'])
        with self.assertRaises(Problem):self.make(quotas={'1':-1})
        self.assertFalse(self.f.state(0)['topics'])

    def test_each_seat_first_time_no_cross_topic_leak(self):
        t=self.make();other=self.make([])
        a=self.step(t);b=self.step(t);c=self.step(t)
        self.assertEqual(a['attachments'],b['attachments'])
        self.assertEqual(a['attachments']['items'][0]['text'],self.docs[0]['text'])
        self.assertNotIn('attachments',c)
        self.assertNotIn('WX-006',self.sent[0]['messages'][0]['content'])
        self.assertEqual(set(self.sent[0]),{'model','stream','messages','max_tokens'})
        self.assertEqual(self.f.state(t)['posts'][-1]['material_note'],'done')
        self.assertEqual([m['material_sent'] for m in self.f.state(t)['members']],[1,1])
        self.assertNotIn('attachments',self.step(other));self.assertNotIn('WX-006',str(self.sent[-1]))
        self.assertEqual(len(self.sent),4)
        with self.assertRaises(Problem):self.f.documents({'id':other})
        self.assertEqual(self.f.topic_accounting(1,t)['spent'],374)

    def test_long_text_chunks_reassembly_and_wire_budget(self):
        originals=[{'name':'表.csv','text':('甲\t乙,\\"\n🌙'*530).strip()},{'name':'文档.md','text':'中英文连续句子。'*816},{'name':'第三份.txt','text':'很短。'}]
        t=self.make(originals);meta=self.f.topic(t)['materials'];self.assertGreater(meta['parts'],1)
        full=self.f.documents({'id':t})['attachments'];self.assertEqual([d['text'] for d in full],[d['text'] for d in originals])
        for i in range(meta['parts']):
            for _ in range(2):
                current=self.step(t);page=current['attachments'];self.assertEqual(page['part'],i+1)
                self.assertEqual(self.f.documents({'id':t,'part':i+1})['attachments'],page['items'])
                call=self.f.one('SELECT c.reserved,r.extra_bytes FROM calls c JOIN material_reads r ON c.id=r.call ORDER BY c.id DESC LIMIT 1')
                self.assertLessEqual(call['extra_bytes'],EXTRA_BOUND)
                req=self.sent[-1];reserve=len(encode(req['messages']))+OVERHEAD+req['max_tokens']
                self.assertEqual(call['reserved'],reserve);self.assertLessEqual(reserve,INPUT_BOUND+EXTRA_BOUND+512)
        self.assertNotIn('attachments',self.step(t))

    def test_loop_and_explicit_reply(self):
        t=self.make(attachment_mode='loop');self.step(t)
        self.f.change('run',{'id':t,'mode':'reply','member':2,'reply_to':1});self.now+=32;self.f.tick()
        self.assertIn('WX-006',str(self.sent[-1]))
        self.assertIn('attachments',self.step(t));self.assertIn('attachments',self.step(t))
        self.assertEqual([m['material_sent'] for m in self.f.state(t)['members']],[2,2])
        self.assertEqual(len(self.sent),4)

    def test_pause_restart_persisted_material_cursors(self):
        t=self.make([{'name':'长文.txt','text':'长文序列。'*1000}]);self.step(t);self.step(t)
        self.f.change('shutdown',{});self.f.db.close();self.f=Forum(self.path,self.fake,lambda:self.now)
        for mid,p in enumerate(self.accounts,1):self.f.change('member',dict(p,id=mid))
        self.assertIsNone(upgrade_snapshot(self.path))
        self.assertEqual(self.step(t)['attachments']['part'],2)
        self.assertEqual(self.f.state(t)['members'][1]['material_sent'],1)
        self.assertEqual(len(self.f.documents({'id':t})['attachments'][0]['text']),5000)

    def test_low_balance_and_closing_do_not_force_overrun(self):
        t=self.make([{'name':'较长.txt','text':'正常讨论材料'*560}],quotas={'1':3500,'2':1300})
        self.assertNotIn('attachments',self.step(t));self.assertNotIn('attachments',self.step(t))
        self.assertEqual([r['material_note'] for r in self.f.state(t)['posts']],['budget','closing'])
        self.assertEqual(self.f.state(t)['members'][0]['material_sent'],0)
        self.f.change('rules',{'id':t,'quotas':{'1':30000}})
        self.assertEqual(self.step(t)['attachments']['part'],1)

    def test_failed_response_no_auto_retry_and_no_progress(self):
        t=self.make()
        self.f.transport=lambda *args:{'choices':[{'message':{'content':''}}],'usage':{'total_tokens':190}}
        self.f.change('run',{'id':t,'mode':'auto'});self.f.tick();self.assertIsNone(self.f.active)
        self.assertEqual(self.f.state(t)['members'][0]['material_sent'],0)
        self.assertEqual(self.f.topic_accounting(1,t)['spent'],190)
        self.f.transport=self.fake;self.assertEqual(self.step(t)['attachments']['part'],1)

    def test_loop_segments_and_reading_resume_without_republishing(self):
        t=self.make([{'name':'长文章.md','text':'每一份文件，顺序阅读。'*275}],attachment_mode='loop')
        self.assertEqual(self.f.topic(t)['materials']['parts'],2)
        values=[self.step(t)['attachments']['part'] for _ in range(6)]
        self.assertEqual(values,[1,1,2,2,1,1])
        self.assertEqual(len(self.sent),6)
        self.assertEqual(self.f.topic(t)['rounds'],3)

    def test_materials_never_enter_test_calls_or_system_messages(self):
        t=self.make([{'name':'示意.txt','text':'演示文字 / 固定引文 A-849。'}])
        self.f.test_request(dict(self.accounts[0],id=1,key=''))
        self.assertNotIn('A-849',str(self.sent[-1]))
        self.step(t)
        self.assertNotIn('A-849',self.sent[-1]['messages'][0]['content'])
        self.assertIn('A-849',self.sent[-1]['messages'][1]['content'])
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.f.topic(t)['total'],1)

    def test_large_topic_http_and_record_metadata(self):
        srv=LocalServer((HOST,0),Handler);srv.forum=self.f
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:
            raw='附件中的中文正文与段落。'*2300
            request=encode({**self.base,'attachments':[{'name':'原始.txt','text':raw}], 'share_attachments':True})
            self.assertGreater(len(request),32768)
            c=http.client.HTTPConnection(HOST,srv.server_port,timeout=4)
            try:
                c.request('POST','/api/topic',body=request,headers={'X-Tongxi':'local-ui','Origin':srv.origin,'Content-Type':'application/json'})
                response=c.getresponse();self.assertEqual(response.status,200);tid=json.loads(response.read())['id']
            finally:c.close()
            self.assertEqual(self.f.documents({'id':tid})['attachments'][0]['text'],raw)
            self.assertNotIn('附件中的中文正文',str(self.f.state(tid)));self.assertFalse(self.sent)
        finally:srv.shutdown();srv.server_close();thread.join(2)

    def test_large_unusual_text_limits(self):
        text=('🌙\\\t\n"中文'*20000)[:MAX_CHARS]
        pages=make_pages([{'ref':1,'name':'大文档.log','text':text}])
        self.assertTrue(all(wire(p)<=7600 for p in pages))
        self.assertEqual(''.join(d['text'] for p in pages for d in p['items']),text)
