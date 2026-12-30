"""同席虚拟工程：只操作本地 SQLite 文本和内存对象。路径不是本机路径。"""
import json
import sqlite3
import unicodedata
from virtual_text import TextError, path_name, file_text, ensure_free, diff_text, zip_text


class WorkError(ValueError):
    pass


SCHEMA='''
CREATE TABLE IF NOT EXISTS projects(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, goal TEXT NOT NULL, total_budget INTEGER NOT NULL,
 seat_budget INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS work_topics(
 topic INTEGER PRIMARY KEY REFERENCES topics(id),project INTEGER NOT NULL REFERENCES projects(id),
 since_turn INTEGER NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS work_link ON work_topics(project,topic);
CREATE TABLE IF NOT EXISTS work_calls(
 call INTEGER PRIMARY KEY REFERENCES calls(id),project INTEGER NOT NULL REFERENCES projects(id),
 context_bytes INTEGER NOT NULL, excerpt TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS work_cost ON work_calls(project,call);
CREATE TABLE IF NOT EXISTS work_tasks(
 id INTEGER PRIMARY KEY,project INTEGER NOT NULL REFERENCES projects(id),title TEXT NOT NULL,
 state TEXT NOT NULL,owner INTEGER NOT NULL DEFAULT 0,author INTEGER NOT NULL,rev INTEGER NOT NULL,
 created REAL NOT NULL,updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS task_list ON work_tasks(project,id);
CREATE TABLE IF NOT EXISTS work_proposals(
 id INTEGER PRIMARY KEY,project INTEGER NOT NULL REFERENCES projects(id),path TEXT NOT NULL,
 base INTEGER NOT NULL,kind TEXT NOT NULL,author INTEGER NOT NULL,signature TEXT NOT NULL,
 reason TEXT NOT NULL,body TEXT NOT NULL,status TEXT NOT NULL,task INTEGER,created REAL NOT NULL,
 decided REAL,decision TEXT,merged_version INTEGER);
CREATE INDEX IF NOT EXISTS change_list ON work_proposals(project,path,status,id);
CREATE TABLE IF NOT EXISTS work_versions(
 project INTEGER NOT NULL REFERENCES projects(id),path TEXT NOT NULL,version INTEGER NOT NULL,
 body TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0,author INTEGER NOT NULL,
 signature TEXT NOT NULL,reason TEXT NOT NULL,proposal INTEGER NOT NULL UNIQUE REFERENCES work_proposals(id),
 created REAL NOT NULL,PRIMARY KEY(project,path,version));
CREATE TRIGGER IF NOT EXISTS work_versions_no_edit BEFORE UPDATE ON work_versions
 BEGIN SELECT RAISE(ABORT,'immutable version'); END;
CREATE TRIGGER IF NOT EXISTS work_versions_no_delete BEFORE DELETE ON work_versions
 BEGIN SELECT RAISE(ABORT,'immutable version'); END;
CREATE TABLE IF NOT EXISTS work_events(
 id INTEGER PRIMARY KEY,project INTEGER NOT NULL REFERENCES projects(id),topic INTEGER REFERENCES topics(id),
 turn INTEGER,anchor INTEGER NOT NULL,kind TEXT NOT NULL,member INTEGER NOT NULL,signature TEXT NOT NULL,
 title TEXT NOT NULL,note TEXT NOT NULL,object_id INTEGER,path TEXT,version INTEGER,created REAL NOT NULL,UNIQUE(topic,turn));
CREATE INDEX IF NOT EXISTS work_journal ON work_events(project,id);
CREATE INDEX IF NOT EXISTS work_stream ON work_events(topic,anchor,id);
CREATE TRIGGER IF NOT EXISTS work_events_no_edit BEFORE UPDATE ON work_events
 BEGIN SELECT RAISE(ABORT,'immutable event'); END;
CREATE TRIGGER IF NOT EXISTS work_events_no_delete BEFORE DELETE ON work_events
 BEGIN SELECT RAISE(ABORT,'immutable event'); END;
CREATE TABLE IF NOT EXISTS work_call_reads(
 call INTEGER PRIMARY KEY REFERENCES calls(id),project INTEGER NOT NULL REFERENCES projects(id),
 member INTEGER NOT NULL REFERENCES members(id),path TEXT NOT NULL,version INTEGER NOT NULL,complete INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS work_reads(
 project INTEGER NOT NULL REFERENCES projects(id),member INTEGER NOT NULL REFERENCES members(id),
 path TEXT NOT NULL,version INTEGER NOT NULL,proposal INTEGER,offset INTEGER NOT NULL,
 PRIMARY KEY(project,member));
'''


def check(condition,hint):
    if not condition:raise WorkError(hint)


def integer(v,minimum=1,maximum=2_000_000_000):
    check(type(v) is int and minimum<=v<=maximum,'编号或数值超出允许范围。')
    return v


def text(value,limit,optional=False):
    check(isinstance(value,str),'请输入文字。')
    value=value.strip()
    check((value or optional) and len(value)<=limit and not any(
        unicodedata.category(c) in ('Cc','Cs','Cf') and c not in '\n\t\r\u200c\u200d' for c in value),
        f'请填写有效文字，不超过 {limit} 字。')
    return value


def public(obj):
    return dict(obj) if obj else None


def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)


class Studio:
    def __init__(self,forum):
        self.forum=forum
        self.db=forum.db
        self.clock=forum.clock
        self.one=forum.one
        self.db.executescript(SCHEMA)

    def rows(self,sql,*params):
        return [dict(r) for r in self.db.execute(sql,params)]

    def guard(self,*strings):
        for key in self.forum.keys.values():
            if len(key)>=8 and any(key in s for s in strings if isinstance(s,str)):
                raise WorkError('内容中疑似含有已配置的 API Key，已拦截。')

    def project(self,pid):
        row=self.one('SELECT * FROM projects WHERE id=?',integer(pid))
        check(row,'没有这个工程。')
        return row

    def linked(self,tid):
        row=self.one('SELECT project FROM work_topics WHERE topic=?',tid)
        return row[0] if row else None

    def people(self,pid):
        ids=set()
        for row in self.db.execute('SELECT t.seats FROM topics t JOIN work_topics w ON w.topic=t.id WHERE w.project=?',(pid,)):
            ids.update(json.loads(row[0]))
        return {r['id'] for r in self.db.execute('SELECT id FROM members WHERE retired=0') if r['id'] in ids}

    def ledger(self,pid,pending=True):
        query='''SELECT c.member,sum(c.charged) n FROM calls c JOIN work_calls wc ON c.id=wc.call WHERE wc.project=?'''
        if not pending:query+=" AND c.status<>'pending'"
        per={r[0]:r[1] for r in self.db.execute(query+' GROUP BY c.member',(pid,))}
        return sum(per.values()),per

    def summary(self,pid):
        project=self.project(pid);total,per=self.ledger(pid)
        info=self.one('''SELECT
            (SELECT count(*) FROM work_tasks WHERE project=?) tasks,
            (SELECT count(*) FROM work_tasks WHERE project=? AND state='done') completed,
            (SELECT count(*) FROM work_proposals WHERE project=? AND status='open') waiting,
            (SELECT count(*) FROM work_topics WHERE project=?) threads,
            (SELECT coalesce(max(id),0) FROM work_events WHERE project=?) stamp''',pid,pid,pid,pid,pid)
        return {**project,**info,'spent':total,'per_seat':per,'files':len(self.files(pid))}

    def summaries(self):
        return [self.summary(r[0]) for r in self.db.execute('SELECT id FROM projects ORDER BY id DESC')]

    def event(self,pid,tid,turn,actor,signature,kind,title,note='',oid=None,path=None,version=None):
        anchor=turn or (self.one('SELECT coalesce(max(turn),0) FROM timeline WHERE topic=?',tid)[0] if tid else 0)
        new=self.db.execute('''INSERT INTO work_events(project,topic,turn,anchor,kind,member,signature,title,note,object_id,path,version,created)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(pid,tid,turn,anchor,kind,actor,signature,title,note,oid,path,version,self.clock()))
        return new.lastrowid

    def link(self,pid,tid,consent):
        self.project(pid);integer(tid)
        check(consent is True,'关联后该讨论的成员可使用工程资料，请先确认共享。')
        t=self.one('SELECT title FROM topics WHERE id=?',tid);check(t,'帖子不存在。')
        check(not self.forum.topic(tid)['read_only'],'只读帖不能再接入新工程。')
        check(not self.linked(tid),'这个帖子已关联工程，不能切换以免串入其他工程的上下文。')
        check(self.one('SELECT count(*) FROM work_topics WHERE project=?',pid)[0]<60,'每个工程最多关联 60 个帖子。')
        first=self.one('SELECT coalesce(max(turn),0)+1 FROM timeline WHERE topic=?',tid)[0]
        self.db.execute('INSERT INTO work_topics(topic,project,since_turn,created) VALUES(?,?,?,?)',(tid,pid,first,self.clock()))
        self.event(pid,tid,None,0,'我','link','关联讨论：'+t['title'],'自此接入虚拟工作区。已有发言仍在原帖，旧用量不会重复扣除。')

    def create(self,data):
        name=text(data.get('name'),48);goal=text(data.get('goal'),600)
        self.guard(name,goal)
        cap=integer(data.get('total_budget',300000),1,500000000)
        per=integer(data.get('seat_budget',100000),1,500000000)
        check(not self.one('SELECT id FROM projects WHERE name=? COLLATE NOCASE',name),'已有同名工程，请换一个名称。')
        pid=self.db.execute('INSERT INTO projects(name,goal,total_budget,seat_budget,created) VALUES(?,?,?,?,?)',
                            (name,goal,cap,per,self.clock())).lastrowid
        self.event(pid,None,None,0,'我','project','创建工程：'+name,goal)
        if data.get('topic'):self.link(pid,data['topic'],data.get('consent'))
        return {'project':pid}

    def files(self,pid,all_versions=False):
        return self.rows('''SELECT v.path,v.version,v.deleted,v.author,v.signature,v.reason,v.created,length(v.body) chars,v.proposal
                    FROM work_versions v WHERE v.project=? AND v.version=(SELECT max(b.version) FROM work_versions b
                    WHERE b.project=v.project AND b.path=v.path) AND (v.deleted=0 OR ?) ORDER BY v.path''',pid,int(all_versions))

    def file(self,pid,path,version=None):
        path=path_name(path)
        if version is not None:
            return self.one('SELECT * FROM work_versions WHERE project=? AND path=? AND version=?',pid,path,integer(version))
        return self.one('SELECT * FROM work_versions WHERE project=? AND path=? ORDER BY version DESC LIMIT 1',pid,path)

    def proposal(self,pid,cid):
        c=self.one('SELECT * FROM work_proposals WHERE project=? AND id=?',pid,integer(cid))
        check(c,'本工程中未找到该提案。')
        return c

    def task(self,pid,task):
        r=self.one('SELECT * FROM work_tasks WHERE project=? AND id=?',pid,integer(task))
        check(r,'本工程中未找到该任务。')
        return r

    def validate_path(self,pid,path,base):
        ver=self.file(pid,path)
        current=ver['version'] if ver else 0
        check(current==base,f'版本冲突：当前为 v{current}，请重新读取文件后再提案。')
        if not ver or ver['deleted']:
            files=self.files(pid);check(len(files)<80,'工作区已达到 80 个有效文件上限。')
            ensure_free(path,[f['path'] for f in files])
        return ver

    def propose(self,pid,actor,signature,item):
        path=path_name(item.get('path'));base=integer(item.get('base'),0)
        reason=text(item.get('reason'),600);op=item['op']
        task=item.get('task')
        if task is not None:self.task(pid,task)
        check(self.one("SELECT count(*) FROM work_proposals WHERE project=? AND status='open'",pid)[0]<100,'待审提案已满，请先处理。')
        old=self.validate_path(pid,path,base)
        if op=='delete':
            check(actor==0 and old and not old['deleted'],'只能由管理员提议移除已有文件。')
            body='';kind='delete'
        elif op=='restore':
            check(actor==0 and old,'只能由管理员发起恢复。')
            src=self.file(pid,path,integer(item.get('version')))
            check(src and not src['deleted'],'该版本没有可供恢复的正文。')
            body=src['body'];kind='restore'
        elif op=='replace':
            check(old and not old['deleted'],'请先阅读已有文件。')
            needle=file_text(item.get('old'));replacement=file_text(item.get('new'))
            check(needle and old['body'].count(needle)==1,'原文字段必须在当前版本中恰好出现一次，请重新阅读。')
            body=file_text(old['body'].replace(needle,replacement,1));kind='edit'
        elif op=='append':
            check(old and not old['deleted'],'只能向已有文件追加文字。')
            body=file_text(old['body']+file_text(item.get('content')));kind='edit'
        else:
            check(not old or not old['deleted'],'已移除的文件需由管理员选择历史版本恢复。')
            body=file_text(item.get('content'));kind='edit' if old else 'create'
            # 防止模型只看到片段时误把整个长文件替换成片段。
            if actor and old:
                check(len(old['body'])<=1600,'长文件请使用 replace 或 append 局部修改，不能整篇覆盖。')
                # 已有文本必须在提案前先被该席位完整阅读，避免根据目录盲改。
                check(self.one('SELECT 1 FROM work_call_reads WHERE project=? AND member=? AND path=? AND version=? AND complete=1',pid,actor,path,base),
                      '请先申请阅读这个版本，之后再提交完整替换。')
        if actor:check(kind!='edit' or bool(body.strip()),'AI 不可请求清空整个文件。')
        check(kind=='delete' or not old or old['deleted'] or old['body']!=body,'新旧内容一致，无需提案。')
        self.guard(path,reason,body)
        check(not self.one("SELECT id FROM work_proposals WHERE project=? AND path=? AND base=? AND body=? AND kind=? AND status='open'",pid,path,base,body,kind),'已有相同的待审提案。')
        cid=self.db.execute('''INSERT INTO work_proposals(project,path,base,kind,author,signature,reason,body,status,task,created)
            VALUES(?,?,?,?,?,?,?,?,'open',?,?)''',(pid,path,base,kind,actor,signature,reason,body,task,self.clock())).lastrowid
        return ('proposal',f'提交提案 #{cid} · {path}',reason,cid,path,base)

    def decide(self,pid,item):
        c=self.proposal(pid,item.get('proposal'));cid=c['id'];path=c['path']
        check(c['status']=='open','提案已审结或已过期，不会重复写入。')
        verdict=item.get('decision');check(verdict in ('merge','reject'),'请选择合入或退回。')
        note=text(item.get('note',''),600,True);self.guard(note)
        now=self.clock()
        if verdict=='reject':
            self.db.execute("UPDATE work_proposals SET status='rejected',decided=?,decision=? WHERE id=?",(now,note,cid))
            return ('rejected',f'退回提案 #{cid} · {path}',note,cid,path,c['base'])
        check(item.get('confirm') is True,'请查看差异后明确确认合入。')
        self.validate_path(pid,path,c['base']);self.guard(path,c['body'],c['reason'])
        new=c['base']+1
        live=sum(f['chars'] for f in self.files(pid) if f['path']!=path)
        check(live+len(c['body'])<=1_000_000,'有效文件合计不能超过 100 万字。')
        self.db.execute('''INSERT INTO work_versions(project,path,version,body,deleted,author,signature,reason,proposal,created)
                          VALUES(?,?,?,?,?,?,?,?,?,?)''',(pid,path,new,c['body'],int(c['kind']=='delete'),c['author'],c['signature'],c['reason'],cid,now))
        self.db.execute("UPDATE work_proposals SET status='merged',decided=?,decision=?,merged_version=? WHERE id=?",(now,note,new,cid))
        self.db.execute("UPDATE work_proposals SET status='stale',decided=?,decision=? WHERE project=? AND path=? AND status='open' AND base<?",
                        (now,'同一路径已合入其他版本。请以最新内容重做提案。',pid,path,new))
        verb='移除' if c['kind']=='delete' else '合入'
        return ('merged',f'{verb} · {path} · v{new}',note or c['reason'],cid,path,new)

    def apply(self,pid,actor,signature,item):
        check(isinstance(item,dict),'工程请求应为一个对象。')
        op=item.get('op');check(isinstance(op,str),'缺少工程操作类型。')
        if actor:
            check(op in ('task','claim','ready','release','note','propose','append','replace','read','comment','report'),
                  '该操作不对 AI 开放。未执行任何本机操作。')
            check(not {'actor','member','project','topic','signature','decision','confirm','author'} & item.keys(),
                  'AI 不可指定发言人、工程、权限或审批结果。')
        if op=='task':
            title=text(item.get('title'),100);note=text(item.get('note',''),600,True);self.guard(title,note)
            owner=integer(item.get('owner',0),0)
            if owner:check(owner in self.people(pid),'只能指派本工程关联帖中的有效成员。')
            check(not self.one("SELECT id FROM work_tasks WHERE project=? AND title=? AND state<>'done'",pid,title),'已有同名进行中的任务。')
            check(self.one('SELECT count(*) FROM work_tasks WHERE project=?',pid)[0]<300,'每个工程最多 300 项任务。')
            now=self.clock();task=self.db.execute('''INSERT INTO work_tasks(project,title,state,owner,author,rev,created,updated)
                      VALUES(?,?,?,?,?,1,?,?)''',(pid,title,'doing' if owner else 'open',owner,actor,now,now)).lastrowid
            return ('task',f'新任务 #{task} · {title}'+(f' → 席位 {owner:02d}' if owner else ' · 待认领'),note,task)
        if op in ('claim','release','assign','ready','done','reopen'):
            t=self.task(pid,item.get('task'));task=t['id'];owner=t['owner'];new=t['state']
            if actor==0:check(integer(item.get('rev'))==t['rev'],'任务刚刚被更新，请刷新再操作。')
            note=text(item.get('note',''),600,True);self.guard(note)
            if op=='claim':
                check(actor and not owner and new=='open','任务已有人负责或暂不可认领。')
                owner=actor;new='doing';verb=f'席位 {owner:02d} 认领'
            elif op=='release':
                check(owner and (actor==owner or not actor) and new!='done','只能放回自己未完成的任务。')
                owner=0;new='open';verb='放回待认领'
            elif op=='assign':
                check(not actor and new!='done','仅管理员能改派未完成任务。')
                owner=integer(item.get('owner'),0)
                if owner:check(owner in self.people(pid),'请选择工程成员。')
                new='doing' if owner else 'open';verb=f'指派给席位 {owner:02d}' if owner else '改为待认领'
            elif op=='ready':
                check(new=='doing' and (actor==owner or not actor),'只能为自己已认领的任务申请验收。')
                check(note,'请填写交付说明。');new='review';verb='申请验收'
            elif op=='done':
                check(not actor and new!='done','仅管理员可确认完成。');new='done';verb='确认完成'
            else:
                check(not actor and new in ('done','review'),'当前任务无需重新打开。')
                if owner not in self.people(pid):owner=0
                new='doing' if owner else 'open';verb='重新打开'
            self.db.execute('UPDATE work_tasks SET owner=?,state=?,rev=rev+1,updated=? WHERE id=?',(owner,new,self.clock(),task))
            return ('task',f'{verb} · #{task} {t["title"]}',note,task)
        if op in ('propose','replace','append','delete','restore'):
            return self.propose(pid,actor,signature,item)
        if op=='decide' and not actor:return self.decide(pid,item)
        if op=='comment':
            c=self.proposal(pid,item.get('proposal'));note=text(item.get('note'),1000);self.guard(note)
            return ('comment',f'评议提案 #{c["id"]} · {c["path"]}',note,c['id'],c['path'],c['base'])
        if op in ('note','report'):
            note=text(item.get('note'),1000);path=path_name(item['path']) if item.get('path') else None;self.guard(note,path)
            task=item.get('task');verb='修改意见' if op=='note' else '进度汇报'
            if task is not None:self.task(pid,task);verb+=f' · 任务 #{task}'
            if path:verb+=' · '+path
            return (op,verb,note,task,path)
        if op=='read' and actor:
            proposal=item.get('proposal');offset=integer(item.get('offset',0),0,40000)
            if proposal is not None:
                f=self.proposal(pid,proposal);path=f['path'];version=f['base'];label=f'提案 #{proposal} · {path}'
            else:
                path=path_name(item.get('path'));f=self.file(pid,path);check(f and not f['deleted'],'本工程中没有该文件。')
                version=f['version'];label=f'{path} · v{version}'
            check(offset<=len(f['body']),'起点超过文件长度。')
            self.db.execute('''INSERT INTO work_reads(project,member,path,version,proposal,offset) VALUES(?,?,?,?,?,?)
                    ON CONFLICT(project,member) DO UPDATE SET path=excluded.path,version=excluded.version,proposal=excluded.proposal,offset=excluded.offset''',
                    (pid,actor,path,version,proposal,offset))
            return ('read','申请阅读 · '+label,'在该成员下次工程发言时提供文字片段。',proposal,path,version)
        raise WorkError('未开放这一操作。')

    def admin(self,d):
        op=d.get('op')
        if op=='create':return self.create(d)
        pid=integer(d.get('project'));project=self.project(pid)
        if op=='link':
            self.link(pid,d.get('topic'),d.get('consent'));return {'project':pid}
        tid=d.get('topic') or None
        if tid:
            check(self.linked(integer(tid))==pid,'帖子不属于该工程。')
        else:
            r=self.one('SELECT topic FROM work_topics WHERE project=? ORDER BY created LIMIT 1',pid);tid=r[0] if r else None
        if op=='limits':
            cap=integer(d.get('total_budget'),1,500000000);per=integer(d.get('seat_budget'),1,500000000)
            self.db.execute('UPDATE projects SET total_budget=?,seat_budget=? WHERE id=?',(cap,per,pid))
            result=('project','调整工程预算',f'工程总上限 {cap}，每个席位 {per} Token。')
        else:result=self.apply(pid,0,'我',d)
        eid=self.event(pid,tid,None,0,'我',*result)
        return {'project':pid,'event':eid,'object_id':result[3] if len(result)>3 else None}

    def on_post(self,t,turn,mid,signature,item,refused=''):
        pid=t.get('project_id')
        if not pid:return
        result=('chat','本机发言' if not mid else '讨论','')
        if refused:result=('blocked','未处理工程请求',refused)
        elif item is not None:
            self.db.execute('SAVEPOINT ai_work')
            try:
                result=self.apply(pid,mid,signature,item)
            except (WorkError,TextError,ValueError,TypeError,sqlite3.IntegrityError) as exc:
                self.db.execute('ROLLBACK TO ai_work')
                message=str(exc) if isinstance(exc,(WorkError,TextError)) else '格式或版本不符合要求，未修改工程。'
                result=('blocked','工程请求未通过',message)
            finally:self.db.execute('RELEASE ai_work')
        self.event(pid,t['id'],turn,mid,signature,*result)

    def event_page(self,pid,before=0,category='all'):
        check(category in ('all','changes','tasks','talk'),'请选择有效分类。')
        condition={'all':'','talk':" AND e.turn IS NOT NULL",'changes':" AND e.kind IN ('proposal','note','comment','merged','rejected','blocked','read')",'tasks':" AND e.kind IN ('task','report')"}[category]
        sql='''SELECT e.*,p.body AS message,p.reply_to,t.title AS thread FROM work_events e
               LEFT JOIN timeline p ON p.topic=e.topic AND p.turn=e.turn
               LEFT JOIN topics t ON t.id=e.topic WHERE e.project=? AND (?=0 OR e.id<?)'''
        rows=self.rows(sql+condition+' ORDER BY e.id DESC LIMIT 31',pid,before,before)
        return {'items':rows[:30],'older':len(rows)>30}

    def feed(self,t,posts,end,older,view):
        if not t or not t.get('project_id') or view!='all':return []
        start=posts[0]['turn'] if posts and older else 0
        last=posts[-1]['turn'] if posts else t['total']
        # 仅带轻量活动条目。若同一页有大量管理操作，可在工程日志中完整翻阅。
        return self.rows('''SELECT id,project,anchor,kind,member,signature,title,note,object_id,path,version,created FROM work_events
                 WHERE topic=? AND turn IS NULL AND anchor BETWEEN ? AND ? ORDER BY id DESC LIMIT 100''',t['id'],start,last)[::-1]

    def view(self,d):
        pid=integer(d.get('project'));self.project(pid);what=d.get('view','board')
        if what=='board':
            tasks=self.rows('''SELECT t.*,(SELECT note FROM work_events e WHERE e.project=t.project AND e.kind='task'
                    AND e.object_id=t.id ORDER BY e.id LIMIT 1) AS instructions FROM work_tasks t
                    WHERE project=? ORDER BY updated DESC,id DESC''',pid)
            proposals=self.rows('''SELECT id,path,base,kind,author,signature,reason,status,task,created,merged_version,length(body) chars
                         FROM work_proposals WHERE project=? ORDER BY (status='open') DESC,id DESC LIMIT 200''',pid)
            history=self.rows('''SELECT member,count(*) replies,sum(CASE WHEN kind='proposal' THEN 1 ELSE 0 END) suggestions
                     FROM work_events WHERE project=? AND turn IS NOT NULL GROUP BY member''',pid)
            return {'project':self.summary(pid),'people':sorted(self.people(pid)),'tasks':tasks,'files':self.files(pid,True),
                    'proposals':proposals,'history':history,'log':self.event_page(pid)}
        if what=='log':return self.event_page(pid,integer(d.get('before',0),0),d.get('category','all'))
        if what=='file':
            path=path_name(d.get('path'));r=self.file(pid,path,d.get('version'));check(r,'未找到指定文件版本。')
            history=self.rows('SELECT version,reason,signature,author,deleted,proposal,created FROM work_versions WHERE project=? AND path=? ORDER BY version DESC',pid,path)
            notes=self.rows("SELECT * FROM work_events WHERE project=? AND path=? AND kind='note' ORDER BY id DESC LIMIT 50",pid,path)
            return {'file':dict(r),'versions':history,'notes':notes}
        if what=='proposal':
            c=self.proposal(pid,d.get('proposal'));base=self.file(pid,c['path'],c['base']) if c['base'] else None
            old=base['body'] if base else ''
            notes=self.rows("SELECT * FROM work_events WHERE project=? AND ((kind='comment' AND object_id=?) OR (path=? AND kind='note')) ORDER BY id",pid,c['id'],c['path'])
            return {'proposal':dict(c),'before':old,'diff':diff_text(old,c['body']),'notes':notes}
        raise WorkError('未开放该查询。')

    def export(self,d):
        pid=integer(d.get('project'));self.project(pid)
        check(d.get('confirm') is True,'请先确认导出。')
        check(integer(d.get('stamp'))==self.summary(pid)['stamp'],'工程已变化，请刷新后重新确认导出内容。')
        records=[]
        for item in self.files(pid):
            path=item['path'];value=self.file(pid,path)['body'];self.guard(path,value);records.append((path,value))
        return zip_text(records)
