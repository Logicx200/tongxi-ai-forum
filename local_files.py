"""本机附件转文字。输入只能是请求体中的字节；不按附件名打开文件，不跟随关系或超链接。"""
import io
import json
import os
import re
import subprocess
import sys
import threading
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_FILE = 5 * 1024 * 1024
MAX_CHARS = 120_000
MAX_FILES = 3
TEXT = {'txt','md','markdown','csv','tsv','json','jsonl','log'}
OFFICE = {'docx','pptx','xlsx'}
SUPPORTED = TEXT | OFFICE | {'pdf'}
WORKER_LOCK=threading.BoundedSemaphore(1)


class FileProblem(Exception):
    pass


def clean_name(name):
    if (not isinstance(name,str) or not name.strip() or len(name)>150 or
        any(c in '\\/:*?"<>|' or unicodedata.category(c) in ('Cc','Cs','Cf') for c in name)):
        raise FileProblem('文件名无效。请只用普通文件名，不要填写路径。')
    name=name.strip()
    if '.' not in name or name.startswith('.') or name.rsplit('.',1)[1].lower() not in SUPPORTED:
        raise FileProblem('不支持该格式。请选纯文本、文字版 PDF、DOCX、PPTX 或 XLSX。')
    return name


def clean_text(value):
    if not isinstance(value,str) or len(value)>MAX_CHARS*3:
        raise FileProblem('文字太长或格式错误。请截取关键部分，最多 12 万字。')
    value=value.replace('\r\n','\n').replace('\r','\n')
    value=''.join(c for c in value if c in '\n\t\u200c\u200d' or unicodedata.category(c) not in ('Cc','Cs','Cf')).strip()
    if not value:
        raise FileProblem('未提取到文字。若是扫描件或图片，请先做文字识别或粘贴文字。')
    if len(value)>MAX_CHARS:
        raise FileProblem('文字超过 12 万字，请将原文分开或仅使用节选。')
    return value


def text_bytes(raw):
    if raw.startswith((b'%PDF-',b'MZ',b'PK\x03\x04',b'\x89PNG',b'\xff\xd8\xff',b'\x7fELF',b'\xd0\xcf\x11\xe0')):
        raise FileProblem('内容与文本格式不符。请勿直接修改扩展名。')
    codecs=['utf-16'] if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','gb18030']
    for codec in codecs:
        try: value=raw.decode(codec)
        except UnicodeError:continue
        if any(ord(c)<32 and c not in '\n\t\r\f' for c in value):break
        return clean_text(value)
    raise FileProblem('无法识别文本编码或检测到二进制内容，请另存为 UTF-8 文本。')


class Body:
    def __init__(self):self.lines=[];self.size=0
    def append(self,text):
        if not text or not text.strip():return
        self.size+=len(text)+1
        if self.size>MAX_CHARS+1:raise FileProblem('文字超过 12 万字，请拆分文件或粘贴节选。')
        self.lines.append(text)
    def value(self):return clean_text('\n'.join(self.lines))


def pdf_text(raw):
    if not raw.startswith(b'%PDF-'):raise FileProblem('PDF 文件头无效。')
    try:from pypdf import PdfReader
    except ImportError:raise FileProblem('本机缺少可选 PDF 解析库 pypdf。可改为粘贴文字。') from None
    doc=PdfReader(io.BytesIO(raw),strict=False)
    if doc.is_encrypted:raise FileProblem('不读取受密码保护的 PDF。请使用有权限阅读的非加密版本。')
    if len(doc.pages)>240:raise FileProblem('PDF 超过 240 页，请先拆分或粘贴节选。')
    text=Body(); blank=0
    for i,page in enumerate(doc.pages,1):
        content=(page.extract_text() or '').strip()
        if content:text.append(f'〔第 {i} 页〕\n{content}')
        else:blank+=1
    return text.value(),f'有 {blank} 页未提取到文字，未做 OCR。' if blank else '仅提取文字层。请核对顺序和表格，图片未包含。'


def tag(e):return e.tag.rsplit('}',1)[-1]


def read_xml(z,part):
    # 固定内部条目名；不解压到文件系统。只读取 UTF-8 XML，拒绝 DTD 和外部实体声明。
    item=z.getinfo(part)
    if item.file_size>10*1024*1024 or item.flag_bits&1:raise FileProblem('文档内部内容太大或经过加密。')
    with z.open(item,'r') as src:raw=src.read(10*1024*1024+1)
    if len(raw)>10*1024*1024 or b'\x00' in raw or re.search(br'<!\s*(?:DOCTYPE|ENTITY)',raw,re.I):
        raise FileProblem('不支持这种文档内部结构。')
    return ET.fromstring(raw.decode('utf-8-sig'))


def paragraphs(root):
    for p in root.iter():
        if tag(p)!='p':continue
        parts=[]
        for el in p.iter():
            kind=tag(el)
            if kind=='t':parts.append(el.text or '')
            if kind=='tab':parts.append('\t')
            if kind in ('br','cr'):parts.append('\n')
        line=''.join(parts).strip()
        if line:yield line


def office_text(raw,ext):
    if not raw.startswith(b'PK\x03\x04'):raise FileProblem('不是支持的 Office 文档，可能已加密或格式不符。')
    text=Body()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos=z.infolist();names={i.filename for i in infos}
        if len(infos)>1600 or len(names)!=len(infos) or sum(i.file_size for i in infos)>40*1024*1024:
            raise FileProblem('文档解压后过大或内部条目异常，请拆分或粘贴节选。')
        if any(i.flag_bits&1 or i.filename.lower().endswith('vbaproject.bin') for i in infos):
            raise FileProblem('不接受含宏或加密的文档。')
        if ext=='docx':
            doc=read_xml(z,'word/document.xml')
            for line in paragraphs(doc):text.append(line)
            note='仅提取主文档文字与表格文本，不含图片、页眉和批注。'
        elif ext=='pptx':
            parts=sorted((int(m[1]),n) for n in names if (m:=re.fullmatch(r'ppt/slides/slide([0-9]{1,5})\.xml',n)))
            if len(parts)>300:raise FileProblem('幻灯片过多，请先拆分。')
            for index,part in parts:
                slide=read_xml(z,part)
                if slide.get('show') in ('0','false'):continue
                lines=list(paragraphs(slide))
                if lines:text.append('〔幻灯片 %d〕\n'%index+'\n'.join(lines))
            note='按幻灯片文件编号提取可见页的文字，不含图片及演讲者备注。'
        else:
            book=read_xml(z,'xl/workbook.xml');rels=read_xml(z,'xl/_rels/workbook.xml.rels')
            targets={}
            for rel in rels:
                if rel.get('TargetMode')=='External':continue
                p=rel.get('Target','')
                if re.fullmatch(r'(?:/xl/)?worksheets/sheet[0-9]{1,5}\.xml',p):
                    targets[rel.get('Id')]=p.lstrip('/') if p.startswith('/') else 'xl/'+p
            shared=[]
            if 'xl/sharedStrings.xml' in names:
                for si in read_xml(z,'xl/sharedStrings.xml'):
                    shared.append(''.join(t.text or '' for t in si.iter() if tag(t)=='t'))
            for sh in book.iter():
                if tag(sh)!='sheet' or sh.get('state','visible')!='visible':continue
                sid=next((v for k,v in sh.attrib.items() if k.endswith('}id')),None)
                if not sid or sid not in targets:continue
                sheet=read_xml(z,targets[sid]);first=True;hidden=set()
                for col in sheet.iter():
                    if tag(col)=='col' and col.get('hidden') in ('1','true'):
                        hidden.update(range(max(1,int(col.get('min','0'))),min(16384,int(col.get('max','0')))+1))
                for row in sheet.iter():
                    if tag(row)!='row' or row.get('hidden') in ('1','true'):continue
                    cells=[];line_size=0
                    for c in row:
                        if tag(c)!='c':continue
                        pos=c.get('r','');ref=re.fullmatch(r'([A-Z]{1,3})[0-9]{1,7}',pos)
                        if not ref:continue
                        col_num=0
                        for ch in ref[1]:col_num=col_num*26+ord(ch)-64
                        if col_num in hidden:continue
                        v=next((v.text or '' for v in c if tag(v)=='v'),'')
                        if c.get('t')=='s':v=shared[int(v)] if v.isdigit() and int(v)<len(shared) else ''
                        if c.get('t')=='inlineStr':v=''.join(t.text or '' for t in c.iter() if tag(t)=='t')
                        if c.get('t')=='b':v={'1':'TRUE','0':'FALSE'}.get(v,'')
                        if v:
                            line_size+=len(v)+len(pos)+3
                            if line_size>MAX_CHARS:raise FileProblem('表格太长，请截取需要的区域。')
                            cells.append(pos+': '+v)
                    if cells:
                        if first:text.append('〔工作表：'+sh.get('name','')+'〕');first=False
                        text.append(' | '.join(cells))
            note='按单元格提取可见工作表中的值，公式只读已缓存结果，不计算公式。请核对原始数值、日期和隐藏内容。'
    return text.value(),note


def worker_limits():
    # 独立短时解析进程；Windows Job 仅约束自身，不注入论坛进程或模型密钥。
    if os.name!='nt':
        import resource
        maximum=384*1024*1024
        resource.setrlimit(resource.RLIMIT_AS,(maximum,maximum));return
    import ctypes as c
    from ctypes import wintypes as w
    api=c.WinDLL('kernel32.dll',winmode=0x800,use_last_error=True)
    class Basic(c.Structure):
        _fields_=[('proc_time',c.c_longlong),('job_time',c.c_longlong),('flags',w.DWORD),
                  ('min_ws',c.c_size_t),('max_ws',c.c_size_t),('procs',w.DWORD),('aff',c.c_size_t),
                  ('priority',w.DWORD),('sched',w.DWORD)]
    class Limits(c.Structure):
        _fields_=[('basic',Basic),('io',c.c_ulonglong*6),('process_memory',c.c_size_t),
                  ('job_memory',c.c_size_t),('peak_process',c.c_size_t),('peak_job',c.c_size_t)]
    api.CreateJobObjectW.argtypes=[w.LPVOID,w.LPCWSTR];api.CreateJobObjectW.restype=w.HANDLE
    api.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,w.LPVOID,w.DWORD];api.SetInformationJobObject.restype=w.BOOL
    api.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];api.AssignProcessToJobObject.restype=w.BOOL
    api.GetCurrentProcess.restype=w.HANDLE
    job=api.CreateJobObjectW(None,None);limits=Limits();limits.basic.flags=0x100;limits.process_memory=384*1024*1024
    if not job or not api.SetInformationJobObject(job,9,c.byref(limits),c.sizeof(limits)) or not api.AssignProcessToJobObject(job,api.GetCurrentProcess()):
        raise FileProblem('当前环境无法启用文档解析内存限制，请另存为 TXT 或粘贴文字。')


def extract(name,raw):
    name=clean_name(name);ext=name.rsplit('.',1)[1].lower()
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_FILE:
        raise FileProblem('请选择非空文件，单个文件不超过 5 MiB。')
    if ext in TEXT:return {'name':name,'text':text_bytes(raw),'note':'按纯文字导入，不执行其中的链接、脚本或公式。'}
    if not WORKER_LOCK.acquire(blocking=False):raise FileProblem('另一份文档正在提取，请稍后再试。')
    try:
        env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','LANG','TMP','TEMP')}
        run=subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve()),ext],input=raw,
                           stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,env=env,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if run.returncode or len(run.stdout)>1024*1024:raise FileProblem('文档处理超出限制，请拆分或改用纯文本。')
        result=json.loads(run.stdout.decode('utf8'))
        if 'error' in result:raise FileProblem(result['error'])
        return {'name':name,'text':clean_text(result['text']),'note':result['note']}
    except subprocess.TimeoutExpired:raise FileProblem('文档提取超过 15 秒，已停止。请拆分或粘贴文字。') from None
    except (ValueError,OSError,KeyError):raise FileProblem('无法读取此文件，请另存为 TXT 或粘贴文字。') from None
    finally:WORKER_LOCK.release()


if __name__=='__main__':
    try:
        worker_limits()
        ext=sys.argv[1];raw=sys.stdin.buffer.read(MAX_FILE+1)
        if len(raw)>MAX_FILE or ext not in OFFICE|{'pdf'}:raise FileProblem('文档类型或大小不符合要求。')
        text,note=pdf_text(raw) if ext=='pdf' else office_text(raw,ext)
        result={'text':text,'note':note}
    except FileProblem as e:result={'error':str(e)}
    except (MemoryError,RecursionError):result={'error':'文档结构过于复杂，请改用纯文本。'}
    except Exception:result={'error':'无法解析此文档。请确认文件完整、未加密且类型正确。'}
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False).encode('utf8'))
