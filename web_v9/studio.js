'use strict';
// 可见的交流在论坛；可修改的仅为服务器托管的工程草稿。界面没有模型脚本或 HTML 预览入口。
const workProject=id=>(state.projects||[]).find(p=>p.id===id);
const wb={id:0,view:'overview',board:null,stamp:null,serial:0,item:0,busy:false,filter:'all',before:0,trail:[],edit:null,refreshing:false};
const W=(tag,cls,...children)=>{const el=node(tag,cls);for(const c of children)if(c!==undefined&&c!==null)el.append(c);return el;};
const para=s=>node('p','work-muted',s);
const btn=(caption,fn,style='btn')=>button(style,caption,fn);
const pill=(s,tone='')=>node('span','wb-pill '+tone,s);
const personName=(id,signature)=>id===0?'我':`席位 ${two(id)}${signature?' · '+compact(signature):''}`;
const budgetNum=x=>`${fmt(x)} Token`;
const statusLabels={open:'待审核',merged:'已合入',rejected:'已退回',stale:'已过期'};
const actionLabels={link:'关联',project:'设置',task:'任务',report:'进度',proposal:'修改提案',note:'修改意见',comment:'评议',merged:'版本',rejected:'退回',read:'阅读',blocked:'未采用',failed:'请求失败',chat:'交流'};
const changeType={create:'新建',edit:'修改',restore:'恢复',delete:'移除'};
function workTitle(text,sub){return W('div','work-title',node('h3','',text),sub?para(sub):null);}
function shortText(text,limit=220){const s=String(text||'');return s.length>limit?s.slice(0,limit)+'…':s;}
function publicBlock(text,cls='work-message',limit=400){
  const box=node('div',cls),p=node('p','',text);box.append(p);
  if(text.length>limit||text.split('\n').length>6){
    p.classList.add('fold-text');const toggle=btn('展开全文',()=>{const folded=p.classList.toggle('fold-text');toggle.textContent=folded?'展开全文':'收起';toggle.setAttribute('aria-expanded',String(!folded));},'text-btn expand-text');
    toggle.setAttribute('aria-expanded','false');box.append(toggle);
  }
  return box;
}
function renderSpeech(article,p,opened){
  const content=publicBlock(p.body,'speech',560);content.firstElementChild.classList.add('body-text');
  const toggle=content.querySelector('button');if(toggle){const key=`speech-${selected}-${p.turn}`;toggle.dataset.ref=key;
    if(opened.has(key))toggle.click();}
  article.append(content);
}
function projectWarning(t){
  const pr=workProject(t.project_id);if(!pr)return '';
  return `\n\n已关联工程「${pr.name}」。目标、目录、任务、相关意见与按需读取的文件片段可能发送给模型服务商，增加输入用量。AI 只能提案，不能合入或执行文件。工程剩余 ${budgetNum(Math.max(0,pr.total_budget-pr.spent))}，与帖子同时限额。`;
}
function showWorkspaceHeader(t){
  const pr=workProject(t.project_id),strip=$('work-strip');strip.replaceChildren();strip.hidden=!pr;
  $('work-stream-info').hidden=true;
  if(!pr)return;
  const name=W('div','project-name',icon('folder'),node('strong','',pr.name));
  const progress=node('span','work-muted',`任务 ${pr.completed}/${pr.tasks} · ${pr.files} 个文件 · ${pr.waiting} 待审`);
  const left=W('div','strip-left',name,progress);
  strip.append(left,btn('工作区',()=>openBench(pr.id)),btn('写意见',()=>startNote(pr.id),'text-btn'));
  const info=$('work-stream-info');info.hidden=false;
  info.replaceChildren(node('span','',`工程已用 ${fmt(pr.spent)} / ${fmt(pr.total_budget)} Token`),btn('全部交流与动态',()=>openBench(pr.id,'log'),'text-btn'));
}
function eventBadge(e){return pill(actionLabels[e.kind]||'工程', ['blocked','failed','rejected'].includes(e.kind)?'warn':e.kind==='merged'?'good':'');}
function eventAction(e){
  if(['proposal','comment','merged','rejected'].includes(e.kind)&&e.object_id)return btn('查看提案',()=>openChange(e.project,e.object_id),'text-btn');
  if(e.kind==='task'||e.kind==='report')return btn('任务板',()=>openBench(e.project,'tasks'),'text-btn');
  if(e.kind==='note'||e.kind==='read')return btn('工作区',()=>openBench(e.project,'files'),'text-btn');
  return null;
}
function showActionCard(article,e){
  if(e.kind==='chat')return;
  const card=node('div','work-card '+(e.kind==='blocked'?'work-warning':''));
  const line=W('div','work-line',eventBadge(e),node('strong','',e.title));
  if(e.proposal_state)line.append(pill(statusLabels[e.proposal_state]||'',e.proposal_state==='merged'?'good':''));
  const link=eventAction(e);if(link)line.append(link);card.append(line);
  if(e.note)card.append(publicBlock(e.note,'work-message',240));article.append(card);
}
function renderAmbient(feed,t,anchor){
  if(!t.project_id||scope.view!=='all')return;
  const rows=(state.work_activity||[]).filter(r=>r.anchor===anchor);if(!rows.length)return;
  const group=node('div','work-signals');
  for(const e of rows){
    const bar=W('div','work-line',eventBadge(e),node('span','signal-text',`${personName(e.member,e.signature)} · ${e.title}`),eventAction(e),node('time','work-muted',timeText(e.created)));
    const item=W('div','work-signal',bar);if(e.note)item.append(publicBlock(e.note,'signal-note',180));group.append(item);
  }
  if(rows.length>3){const folded=W('details','signal-fold',node('summary','',`${rows.length} 条工程动态 · 展开查看`),group);feed.append(folded);}else feed.append(group);
}
$('focus-toggle').onclick=()=>{
  const on=document.body.classList.toggle('reading-mode');$('focus-toggle').setAttribute('aria-pressed',String(on));$('focus-toggle').textContent=on?'退出专注':'专注阅读';
};
function populateProjects(preselect=0){
  const menu=$('thread-project');menu.replaceChildren(new Option('普通讨论 · 不接入工作区',''));
  for(const p of state.projects||[])menu.append(new Option('工程 · '+p.name,p.id));
  if(preselect)menu.value=String(preselect);
  $('project-consent').checked=false;$('project-consent-line').hidden=!menu.value;
}
$('thread-project').onchange=()=>{$('project-consent-line').hidden=!$('thread-project').value;$('project-consent').checked=false;};
function selectedProject(){
  if(!$('thread-project').value)return {};
  if(!$('project-consent').checked){$('project-consent').focus();throw Error('请先确认工程资料的共享范围。');}
  return {project:Number($('thread-project').value),share_project:true};
}
function refreshBenchBar(){
  const bar=$('work-running');bar.hidden=!state.run&&!state.testing;
  if(bar.hidden){bar.replaceChildren();return;}
  const paused=!!state.run?.paused;
  bar.replaceChildren(node('span','',state.testing?'测试请求正在进行，暂时只能查看。':paused?'正在等当前模型返回，请稍后再操作。':'讨论进行中，可查看工程。修改前请先暂停。'));
  if(state.run&&!paused)bar.append(btn('暂停讨论',async()=>{try{await api('pause',{id:state.run.id});await refresh();}catch(e){toast(e.message);}},'text-btn'));
}
function syncWorkbench(t){
  const count=(state.projects||[]).reduce((n,p)=>n+p.waiting,0);
  $('work-dot').hidden=count===0;$('work-dot').textContent=count;$('studio-launch').disabled=!online;
  const linked=workProject(t.project_id);
  if(linked&&$('work-stream-info').firstElementChild)$('work-stream-info').firstElementChild.textContent=`工程已用 ${fmt(linked.spent)} / ${fmt(linked.total_budget)} Token`;
  if(!$('workbench').open)return;
  refreshBenchBar();
  const p=workProject(wb.id);
  if(p&&p.stamp!==wb.stamp&&!wb.refreshing&&!$('work-edit').open&&!$('work-item').open&&!wb.before)loadBoard();
}
function viewWork(pid,view='board',args={}){return api('studio_view',{project:pid,view,...args});}
function currentTid(pid){return current().project_id===pid?current().id:undefined;}
function editAllowed(){
  if(!online||state.run||state.testing){toast('请先暂停讨论并等待在途请求结束，再修改工程。');return false;}
  return true;
}
async function mutate(pid,d){
  if(!online||state.run||state.testing)throw Error('请先暂停并等待在途请求结束。');
  const result=await api('studio',{project:pid,topic:currentTid(pid),...d});
  await refresh();
  if($('workbench').open&&pid===wb.id)await loadBoard();
  return result;
}
function openBench(pid=0,view='overview'){
  pauseDemo();paint();
  wb.id=pid||current().project_id||wb.id||state.projects?.[0]?.id||0;
  wb.view=view;wb.filter='all';wb.before=0;wb.trail=[];wb.board=null;wb.stamp=null;
  if(!$('workbench').open)$('workbench').showModal();
  refreshBenchBar();loadBoard();
}
$('studio-launch').onclick=()=>openBench();
$('work-select').onchange=()=>openBench(Number($('work-select').value));
$('workbench').addEventListener('close',()=>{wb.serial++;wb.refreshing=false;wb.stamp=null;});
function tabs(){
  const list=$('bench-tabs');list.replaceChildren();list.hidden=!wb.board;
  if(!wb.board)return;
  const p=wb.board.project;
  for(const [key,label] of [['overview','概览'],['tasks',`任务 ${p.completed}/${p.tasks}`],['files',`文件 ${p.files}`],['changes',`待审 ${p.waiting}`],['log','交流日志']]){
    const b=btn(label,()=>{if(key!==wb.view){wb.view=key;wb.before=0;wb.trail=[];renderBoard();$('workbench').scrollTop=0;}},'bench-tab');
    b.setAttribute('aria-pressed',String(key===wb.view));list.append(b);
  }
}
async function loadBoard(){
  const marker=++wb.serial;wb.refreshing=true;
  const menu=$('work-select');menu.replaceChildren();
  for(const p of state.projects||[])menu.append(new Option(p.name,p.id));
  menu.value=String(wb.id);menu.hidden=!wb.id;
  if(!wb.id){wb.board=null;renderBoard();wb.refreshing=false;return;}
  if(!wb.board)$('work-content').replaceChildren(para('正在读取本地工程…'));
  try{
    const board=await viewWork(wb.id);if(marker!==wb.serial)return;
    wb.board=board;wb.stamp=board.project.stamp;
    renderBoard();
  }catch(e){if(marker===wb.serial){wb.stamp=workProject(wb.id)?.stamp;$('work-content').replaceChildren(node('p','form-error',e.message));}}
  finally{if(marker===wb.serial)wb.refreshing=false;}
}
function renderBoard(){
  tabs();const host=$('work-content');host.replaceChildren();
  if(!wb.board){
    host.append(W('section','work-empty welcome',W('span','wb-icon',icon('folder')),node('h3','','先创建一个共同工程'),
      para('为 AI 写下共同目标，关联一个或多个帖子。成员能分配任务、讨论意见和提交文本草稿。你审核后，草稿才会成为正式版本。'),
      btn('创建第一个工程',()=>createProject(false),'btn primary'),para('只在本地数据库中协作，不运行代码，不自动写入任何目录。')));return;
  }
  ({overview:overviewPane,tasks:tasksPane,files:filesPane,changes:changesPane,log:logPane})[wb.view](host,wb.board);
}
function benchGo(view){wb.view=view;wb.before=0;wb.trail=[];renderBoard();$('workbench').scrollTop=0;}
function metric(label,value,help,tab){const el=btn('',()=>benchGo(tab),'wb-metric');el.append(para(label),node('strong','',value),para(help));return el;}
function topicFromBoard(pid){
  if(!editAllowed())return;
  if(state.members.length<2){toast('请先在成员设置里添加至少两位成员。');return;}
  $('workbench').close();$('create').click();if($('new-topic').open)populateProjects(pid);
}
function overviewPane(host,b){
  const p=b.project;const usage=Math.min(p.spent,p.total_budget);
  const progress=node('progress','work-progress');progress.max=p.total_budget;progress.value=usage;
  const sum=W('section','wb-block project-overview',W('div','work-line',node('h3','',p.name),pill('人工合入','good'),btn('调整预算',()=>editLimits(p),'text-btn')),
    publicBlock(p.goal,'work-message',260),W('div','row between',para('跨帖工程总用量'),node('strong','',`${fmt(p.spent)} / ${budgetNum(p.total_budget)}`)),progress,
    para(`每席跨帖上限 ${budgetNum(p.seat_budget)}，与原帖额度同时生效。不会新增后台调用。`));
  host.append(sum,W('div','wb-metrics',metric('任务进度',`${p.completed} / ${p.tasks}`,'由你确认完成','tasks'),metric('正式文件',String(p.files),'可查看历史版本','files'),metric('待审提案',String(p.waiting),'核对差异后再合入','changes')));
  const links=state.topics.filter(t=>t.project_id===p.id);
  const block=W('section','wb-block',W('div','section-line',workTitle('关联讨论','共用工程目录、任务、修改意见和预算。闲聊保留在各自帖子里。'),W('div','work-line',btn('关联已有帖',()=>linkTopic(p)),btn('新开讨论',()=>topicFromBoard(p.id),'btn primary'))));
  if(!links.length)block.append(para('尚未关联帖子。可以先准备文件，也可以现在邀请 AI 参与。'));
  for(const t of links){const line=W('div','linked-row',workTitle(t.title,`帖子 #${two(t.id)} · ${t.seats.length} 位 AI · ${t.total} 条发言`),btn('进入讨论 →',()=>{$('workbench').close();selectTopic(t.id);},'text-btn'));block.append(line);}
  host.append(block);
  const people=W('section','wb-block',workTitle('成员贡献','按固定席号统计关联后的发言和提案。'));
  const ids=[...new Set([...b.people,...b.history.map(h=>h.member)])];
  for(const id of ids){const h=b.history.find(r=>r.member===id);const m=member(id);const identity=m?displayName(m):node('strong','',personName(id));
    people.append(W('div','linked-row',identity,para(`${h?.replies||0} 条发言 · ${h?.suggestions||0} 个提案`+(id?` · ${budgetNum(p.per_seat[id]||0)}`:''))));}
  if(ids.length)host.append(people);
  host.append(W('div','section-line',workTitle('最近动态','发言、意向和执行结果分别标识。'),btn('完整日志',()=>benchGo('log'),'text-btn')));
  for(const e of b.log.items.slice(0,4))host.append(logEntry(e));
}
function taskOwner(id){return !id?'待认领':member(id)?who(member(id)):`席位 ${two(id)}（已删除）`;}
function tasksPane(host,b){
  host.append(W('div','section-line',workTitle('任务板','AI 可分工、认领、汇报、申请验收；完成由你确认。'),btn('＋ 添加任务',()=>newTask(b),'btn primary')));
  const lanes=node('div','task-lanes');
  for(const [key,name] of [['open','待认领'],['doing','进行中'],['review','待验收'],['done','已完成']]){
    const group=b.tasks.filter(t=>t.state===key);
    const column=W('section','task-lane',W('div','row between',node('strong','',name),pill(String(group.length))));
    if(!group.length)column.append(para('暂无任务'));
    for(const task of group){const box=W('article','task-unit',para(`#${task.id}`),node('h4','',task.title),para(taskOwner(task.owner)));
      if(task.instructions)box.append(publicBlock(task.instructions,'signal-note',110));
      const controls=node('div','work-line');
      if(key!=='done')controls.append(btn('分配',()=>assignTask(b,task),'text-btn'),btn('验收',()=>finishTask(b,task),'text-btn'));
      if(key==='done'||key==='review')controls.append(btn('重新打开',()=>reopenTask(b,task),'text-btn'));
      const related=b.proposals.filter(c=>c.task===task.id);
      for(const c of related.slice(0,4))box.append(btn(`提案 #${c.id} · ${statusLabels[c.status]}`,()=>openChange(b.project.id,c.id),'text-btn task-related'));
      box.append(controls);column.append(box);}
    lanes.append(column);
  }
  host.append(lanes);
  const reports=b.log.items.filter(e=>e.kind==='task'||e.kind==='report');if(reports.length){host.append(workTitle('最近任务记录'));for(const e of reports.slice(0,6))host.append(logEntry(e));}
}
function filesPane(host,b){
  const id=b.project.id;
  const actions=W('div','work-line',btn('写修改意见',()=>startNote(id)),btn('导出 ZIP',()=>exportProject(b)),btn('＋ 新文件',()=>draftFile(id),'btn primary'));
  host.append(W('div','section-line',workTitle('虚拟文件','只显示已合入版本，路径只在工程内生效。'),actions));
  if(!b.files.length)host.append(W('div','work-empty',icon('folder'),node('h3','','工作区还没有正式文件'),para('可先写一份 README.md，或让帖子里的 AI 提交第一份草稿。新建和修改都需要在“待审”中合入。')));
  const paths={};for(const f of b.files){const folder=f.path.includes('/')?f.path.slice(0,f.path.lastIndexOf('/'))+'/':'根目录';(paths[folder]??=[]).push(f);}
  for(const [folder,items] of Object.entries(paths)){
    const list=W('section','wb-block file-group',W('div','work-line',icon('folder'),node('strong','',folder)));
    for(const f of items){const title=f.path.split('/').at(-1);const main=btn('',()=>openFile(id,f.path),'file-open');
      main.append(W('div','work-line',node('strong','',title),pill('v'+f.version),f.deleted?pill('已移除','warn'):null),para(`${fmt(f.chars)} 字 · ${personName(f.author,f.signature)} · ${timeText(f.created)}`));
      list.append(W('div','linked-row',main,btn('版本与正文',()=>openFile(id,f.path),'text-btn')));}
    host.append(list);
  }
  host.append(para('所有内容按纯文本查看，不运行 HTML、脚本或程序。导出不会包含密钥、数据库、未合入的提案或附件原件。'));
}
function changesPane(host,b){
  host.append(W('div','section-line',workTitle('修改提案','先看理由和差异，再评论、合入或退回。待审内容不是正式文件。'),btn('写修改意见',()=>startNote(b.project.id))));
  if(!b.proposals.length)host.append(W('div','work-empty',icon('diff'),node('h3','','还没有提案'),para('可以在文件页手动提交，或在关联帖中让 AI 提议改动。')));
  for(const c of b.proposals){
    const head=W('div','work-line',pill(statusLabels[c.status],c.status==='open'?'warn':c.status==='merged'?'good':''),node('strong','',`#${c.id} · ${changeType[c.kind]} ${c.path}`));
    const card=W('article','wb-block',head,publicBlock(c.reason,'work-message',220),W('div','section-line',para(`${personName(c.author,c.signature)} · 基于 v${c.base} · ${fmt(c.chars)} 字${c.task?' · 任务 #'+c.task:''}`),btn(c.status==='open'?'审阅差异':'查看记录',()=>openChange(b.project.id,c.id),c.status==='open'?'btn primary':'btn')));
    host.append(card);
  }
  if(b.proposals.length>=200)host.append(para('此页列出至多 200 份提案，更早的提案请从工程日志打开。'));
}
function logEntry(e){
  const item=node('article','journal-row');
  const meta=W('div','work-line',eventBadge(e),node('strong','',personName(e.member,e.signature)),node('time','work-muted',timeText(e.created)));
  item.append(meta);if(e.kind!=='chat')item.append(node('h4','',e.title));
  if(e.message)item.append(publicBlock(e.message,'work-message',360));
  if(e.note&&e.note!==e.message)item.append(publicBlock(e.note,'signal-note',230));
  const bottom=W('div','section-line',para(e.thread?`${e.thread}${e.turn?' · #'+two(e.turn):''}`:'工程记录'));
  if(['proposal','comment','merged','rejected'].includes(e.kind)&&e.object_id)bottom.append(btn('查看提案',()=>openChange(e.project,e.object_id),'text-btn'));
  item.append(bottom);return item;
}
async function logPane(host,b){
  const title=workTitle('交流与工程记录','按时间倒序，保留每次公开发言、修改说明、申请和实际结果。');
  const filter=node('select');filter.setAttribute('aria-label','筛选日志');
  for(const [id,label] of [['all','全部记录'],['talk','全部交流'],['changes','文件与意见'],['tasks','任务进度']])filter.append(new Option(label,id));
  filter.value=wb.filter;filter.onchange=()=>{wb.filter=filter.value;wb.before=0;wb.trail=[];renderBoard();};
  host.append(W('div','section-line journal-head',title,filter));const page=node('section','journal-page');host.append(page);
  try{
    const events=wb.filter==='all'&&!wb.before?b.log:await viewWork(b.project.id,'log',{before:wb.before,category:wb.filter});
    for(const e of events.items)page.append(logEntry(e));if(!events.items.length)page.append(para('暂无符合条件的记录。'));
    const controls=node('div','row between');
    if(wb.trail.length)controls.append(btn('← 较新记录',()=>{wb.before=wb.trail.pop();renderBoard();$('workbench').scrollTop=0;}));
    if(events.older)controls.append(btn('更早记录 →',()=>{wb.trail.push(wb.before);wb.before=events.items.at(-1).id;renderBoard();$('workbench').scrollTop=0;}));
    page.append(controls);
  }catch(e){page.append(node('div','form-error',e.message));}
}

// 仅管理员表单。工作区所有输入、文件以及差异均通过 textContent/value 展示。
function fieldSpec(key,label,opts={}){return {key,label,...opts};}
const noteSpec=(label='说明',required=true)=>fieldSpec('note',label,{rows:3,max:600,required});
function showEdit(title,fields,action,submit,desc=''){
  if(!editAllowed())return;
  const host=$('we-fields');host.replaceChildren();$('we-error').textContent='';$('we-title').textContent=title;$('we-submit').textContent=action;
  $('work-edit').classList.toggle('wide',fields.some(f=>f?.key==='content'));
  const inputs={};if(desc)host.append(para(desc));
  for(const f of fields){
    if(!f)continue;
    const label=node('label',f.key==='content'?'text-draft':'');
    const input=node(f.opts?'select':f.rows?'textarea':'input');inputs[f.key]=input;
    if(f.opts){for(const [v,t] of f.opts)input.append(new Option(t,String(v)));}
    else if(f.rows){input.rows=f.rows;input.spellcheck=false;}
    else input.type=f.type||'text';
    input.required=f.required!==false;input.autocomplete='off';input.name=f.key;
    if(f.type==='number'){input.min=String(f.min??1);input.max=String(f.max||500000000);input.step='1';}
    else if(f.max)input.maxLength=f.max;
    if(f.type==='checkbox'){label.className='check consent-edit';input.checked=!!f.value;label.append(input,node('span','',f.label));}
    else{label.append(f.label,input);if(f.value!==undefined)input.value=f.value;}
    if(f.placeholder)input.placeholder=f.placeholder;
    if(f.key==='path')input.spellcheck=false;
    if(f.help)label.append(para(f.help));host.append(label);
  }
  wb.edit={fields:fields.filter(Boolean),inputs,submit};$('work-edit').showModal();$('work-edit').scrollTop=0;
  const first=Object.values(inputs)[0];if(first&&first.type!=='checkbox')first.focus({preventScroll:true});
}
$('we-form').onsubmit=async e=>{
  e.preventDefault();if(wb.busy||!wb.edit)return;
  const {fields,inputs,submit}=wb.edit,data={};
  for(const f of fields){const i=inputs[f.key];data[f.key]=f.type==='checkbox'?i.checked:f.type==='number'||f.asNumber?Number(i.value):i.value;}
  wb.busy=true;$('we-submit').disabled=true;$('we-error').textContent='';
  try{const callback=await submit(data);$('work-edit').close();if(typeof callback==='function')await callback();}
  catch(err){$('we-error').textContent=err.message;$('we-error').scrollIntoView({block:'nearest'});}
  finally{wb.busy=false;$('we-submit').disabled=false;}
};
function limits(p){return [fieldSpec('total_budget','工程总预算 · Token',{type:'number',value:p?.total_budget||300000}),fieldSpec('seat_budget','每位 AI 的工程预算 · Token',{type:'number',value:p?.seat_budget||100000,help:'同一个工程的全部关联帖共享。此限额和每帖限额同时生效。'})];}
function createProject(quick){
  const t=current(),canLink=!quick&&t.id&&!t.project_id&&!t.read_only;
  const link=canLink?fieldSpec('consent',`同时关联当前帖《${t.title}》。本帖的 AI 可接收工程资料；以后此帖不再切换工程。`,{type:'checkbox',required:false}):null;
  showEdit('新建工程',[fieldSpec('name','工程名称',{max:48,placeholder:'例如：夜航观测手册'}),fieldSpec('goal','共同目标',{rows:4,max:600,placeholder:'要做什么、怎样分工、什么结果算完成？'}),...limits(),link],
    '创建工程',async data=>{
      const result=await api('studio',{op:'create',...data,topic:data.consent?t.id:undefined});await refresh();
      return ()=>{if(quick)populateProjects(result.project);else openBench(result.project);toast('已创建虚拟工程，没有调用模型。');};
    },'文件只保存在本机数据库中。AI 可自由讨论、提建议和提交草稿，不能直接改动正式版本。');
}
$('new-project').onclick=()=>createProject(false);$('quick-project').onclick=()=>createProject(true);
function editLimits(p){showEdit('调整工程预算',limits(p),'保存预算',async d=>{await mutate(p.id,{op:'limits',...d});return ()=>toast('工程预算已更新，历史用量不变。');},`目前共用 ${budgetNum(p.spent)}。预算低于已用量时将停止派发。`);}
function linkTopic(p){
  const list=state.topics.filter(t=>!t.project_id&&!t.read_only);
  if(!list.length){toast('没有可关联的已有帖子，请用“新开讨论”。');return;}
  showEdit('关联已有讨论',[fieldSpec('topic','选择未关联的帖子',{opts:list.map(t=>[t.id,`#${two(t.id)} · ${t.title}`]),asNumber:true,value:list.find(t=>t.id===selected)?.id||list[0].id}),
      fieldSpec('consent','确认本帖成员可阅读工程资料、参与任务与提案。相关资料可发送给各关联帖的模型服务商。',{type:'checkbox'})],
    '确认关联',async d=>{await mutate(p.id,{op:'link',...d});return ()=>toast('已关联。不会自动启动讨论。');},
    `关联至「${p.name}」。关联后不能切换工程，以免混淆上下文。旧记录和用量保留，工程预算只统计关联后的请求。`);
}
function ownerChoices(b){return [[0,'暂不指定 · 等待认领'],...b.people.map(id=>[id,taskOwner(id)])];}
function newTask(b){showEdit('添加任务',[fieldSpec('title','任务名称',{max:100,placeholder:'用一句话描述可交付的成果'}),fieldSpec('owner','负责人',{opts:ownerChoices(b),asNumber:true}),noteSpec('任务说明（可选）',false)],'创建任务',async d=>{await mutate(b.project.id,{op:'task',...d});return ()=>toast('已记录任务，成员下次发言时可见。');},'只可指定已关联讨论中的工程成员。');}
function assignTask(b,t){showEdit('分配任务',[fieldSpec('owner','负责人',{opts:ownerChoices(b),asNumber:true,value:b.people.includes(t.owner)?t.owner:0}),noteSpec('分配说明（可选）',false)],'确认分配',async d=>{await mutate(b.project.id,{op:'assign',task:t.id,rev:t.rev,...d});},`#${t.id} · ${t.title}`);}
function finishTask(b,t){showEdit('确认任务完成',[noteSpec('验收意见（可选）',false)],'确认完成',async d=>{await mutate(b.project.id,{op:'done',task:t.id,rev:t.rev,...d});},`#${t.id} · ${t.title}。仅修改任务状态，不会自动合入文件。`);}
function reopenTask(b,t){showEdit('重新打开任务',[noteSpec('说明需要补充的内容')],'重新打开',async d=>{await mutate(b.project.id,{op:'reopen',task:t.id,rev:t.rev,...d});},t.title);}
function startNote(pid,path=''){
  showEdit('写修改意见',[fieldSpec('path','相关虚拟路径（可选）',{value:path,max:150,required:false,placeholder:'例如：docs/提纲.md'}),noteSpec('你希望怎样修改？')],'发表意见',async d=>{
    await mutate(pid,{op:'note',...d});return async()=>{if($('work-item').open&&path)await openFile(pid,path);toast('意见已记录，文件没有改变。');};
  },'意见会出现在工程记录与关联帖中，不会修改文件。');
}
function draftFile(pid,file=null,seed=null){
  const existing=!!file;
  showEdit(existing?'提出文件修改':'新建虚拟文件',[
    existing?null:fieldSpec('path','虚拟文件路径',{max:150,placeholder:'docs/方案.md 或 src/main.py',help:'只允许相对路径和纯文本格式。用 / 表示子目录，不填写本机路径。'}),
    fieldSpec('reason','修改意见 · 先说明为什么改',{rows:3,max:600,placeholder:'改动目的、影响范围、希望其他人检查的内容'}),
    fieldSpec('content','候选全文',{value:seed??file?.body??'',rows:14,max:40000,required:false,help:'草稿不会覆盖正式版本。请勿粘贴密钥、密码、隐私或不应发送给服务商的内容。'})],
    '提交待审提案',async d=>{const res=await mutate(pid,{op:'propose',base:file?.version||0,path:file?.path,...d});
      return ()=>openChange(pid,res.object_id);},existing?`${file.path} · 基于 v${file.version}，请在完整原文上修改。`:'可直接输入或粘贴文本。提交后可先比较差异、收集意见，再决定是否合入。');
}
function fileOperation(pid,file,base,restore){
  const op=restore?'restore':'delete';
  showEdit(restore?'恢复为新版本':'提议移除文件',[fieldSpec('reason','修改意见',{rows:3,max:600,placeholder:'请说明这次操作的理由'})],
    '提交待审提案',async d=>{const result=await mutate(pid,{op,path:file.path,base,version:file.version,...d});return ()=>openChange(pid,result.object_id);},
    `${file.path} · 当前 v${base}。${restore?'将 v'+file.version+' 的内容作为下一版候选。':'审核通过后才移除，过去的版本仍保留。'}`);
}
function showItem(title){
  const serial=++wb.item;$('item-title').textContent=title;$('item-content').replaceChildren(para('正在加载…'));$('item-actions').replaceChildren();
  if(!$('work-item').open)$('work-item').showModal();$('work-item').scrollTop=0;return serial;
}
function addNotes(container,notes,title='已发表意见'){
  if(!notes.length)return;
  const box=W('section','item-notes',node('h3','',`${title} · ${notes.length}`));
  for(const e of notes){box.append(W('article','note-item',W('div','section-line',node('strong','',personName(e.member,e.signature)),para(timeText(e.created))),publicBlock(e.note,'work-message',300)));}
  container.append(box);
}
function codeBlock(s){const pre=node('pre','text-preview',s);pre.tabIndex=0;return pre;}
async function openFile(pid,path,version){
  const serial=showItem(path);const host=$('item-content'),foot=$('item-actions');
  try{
    const res=await viewWork(pid,'file',{path,version});if(serial!==wb.item)return;
    const f=res.file,head=res.versions[0],now=f.version===head.version;
    const select=node('select');select.setAttribute('aria-label','历史版本');
    for(const v of res.versions)select.append(new Option(`v${v.version}${v.version===head.version?' · 当前':''}${v.deleted?' · 已移除':''} · ${timeText(v.created)} · ${shortText(v.reason,34)}`,v.version));
    select.value=String(f.version);select.onchange=()=>openFile(pid,path,Number(select.value));
    host.replaceChildren(W('div','version-picker',select,btn(`提案 #${f.proposal}`,()=>openChange(pid,f.proposal),'text-btn')),
      para(`${personName(f.author,f.signature)} · ${timeText(f.created)} · ${fmt(f.body.length)} 字 · ${now?'当前版本':'历史版本'}`),
      publicBlock(f.reason,'signal-note'),f.deleted?para('此版本标记为已移除。选择未删除的旧版本可发起恢复提案。'):codeBlock(f.body));
    addNotes(host,res.notes,'文件修改意见');
    foot.append(btn('写修改意见',()=>startNote(pid,path)));
    if(now&&!f.deleted){foot.append(btn('提议移除',()=>fileOperation(pid,f,head.version,false),'text-btn danger'),btn('提出修改',()=>draftFile(pid,f),'btn primary'));}
    if(!now&&!f.deleted)foot.append(btn(`恢复 v${f.version} 为新版本`,()=>fileOperation(pid,f,head.version,true),'btn primary'));
  }catch(e){host.replaceChildren(node('p','form-error',e.message));}
}
function renderDiff(diff){
  const container=node('div','diff-wrap');container.tabIndex=0;
  if(!diff.lines.length)container.append(para('无文本行差异，请查看变更类型。'));
  for(const line of diff.lines){const marker={same:' ',add:'+',del:'−',hunk:''}[line.kind];container.append(W('div','diff-line '+line.kind,node('span','delta-mark',marker),node('span','',line.text||' ')));}
  return container;
}
async function openChange(pid,id){
  const serial=showItem('审阅提案 #'+id), host=$('item-content'), foot=$('item-actions');
  try{
    const data=await viewWork(pid,'proposal',{proposal:id});if(serial!==wb.item)return;
    const c=data.proposal, diff=data.diff;
    const heading=W('div','work-line',pill(statusLabels[c.status],c.status==='open'?'warn':'good'),node('strong','',`${changeType[c.kind]} · ${c.path}`),pill(`v${c.base} → v${c.base+1}`));
    host.replaceChildren(heading,para(`${personName(c.author,c.signature)} · ${timeText(c.created)}${c.task?' · 任务 #'+c.task:''}`),
       W('section','review-reason',node('strong','','修改意见'),publicBlock(c.reason,'work-message',600)));
    if(c.decision)host.append(publicBlock('审核说明：'+c.decision,'signal-note'));
    const tabs=W('div','diff-options'),view=node('div','diff-container');
    const swap=mode=>{view.replaceChildren(mode==='diff'?renderDiff(diff):codeBlock(mode==='old'?data.before:c.body));
      for(const b of tabs.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.mode===mode));};
    for(const [mode,title] of [['diff','差异'],['old','原文'],['new','候选全文']]){const el=btn(title,()=>swap(mode),'bench-tab');el.dataset.mode=mode;tabs.append(el);}
    tabs.append(pill('+'+diff.added,'good'),pill('−'+diff.removed,'warn'));host.append(tabs);
    if(diff.limited)host.append(node('p','form-error','这里只显示了部分差异或合并统计。请打开“候选全文”核对完整内容。'));
    host.append(view);swap('diff');addNotes(host,data.notes,'讨论与评议');
    foot.append(btn('写评议',()=>showEdit('评议提案 #'+id,[noteSpec('评议内容')],'发表评议',async d=>{
      await mutate(pid,{op:'comment',proposal:id,...d});return ()=>openChange(pid,id);
    },'评议只记录意见，不改变文件。')));
    if(c.status==='open'){
      foot.append(btn('退回',()=>reviewDecision(pid,c,false)),btn('审核合入',()=>reviewDecision(pid,c,true),'btn primary'));
    }else if(c.status==='merged')foot.append(btn('查看版本',()=>openFile(pid,c.path,c.merged_version),'btn primary'));
    else foot.append(btn('查看工程',()=>{$('work-item').close();openBench(pid,'files');}));
  }catch(e){host.replaceChildren(node('p','form-error',e.message));}
}
function reviewDecision(pid,c,merge){
  const title=merge?(c.kind==='delete'?'确认移除虚拟文件':'确认合入新版本'):'退回提案';
  showEdit(title,[noteSpec(merge?'审核意见（可选）':'请说明希望修改的地方',!merge),merge?fieldSpec('confirm',`我已核对提案 #${c.id} 的差异，确认${changeType[c.kind]}该虚拟文件。`,{type:'checkbox'}):null],
    merge?'确认合入':'确认退回',async d=>{await mutate(pid,{...d,op:'decide',proposal:c.id,decision:merge?'merge':'reject'});
      return async()=>{await openChange(pid,c.id);toast(merge?'已生成新的虚拟版本。':'已退回，没有更改正式文件。');};},
    `${c.path} · ${merge?`v${c.base} → v${c.base+1}，只在虚拟工作区生效。`:'不会修改当前版本。'}`);
}
function exportProject(b){
  const p=b.project;if(!p.files){toast('还没有可导出的正式文件。');return;}
  confirmBox('导出工程 ZIP',`只打包「${p.name}」的 ${p.files} 个当前正式文本文件，不含待审草稿、数据库或论坛记录。\n\n导出的代码未经执行验证。请解压到新目录，检查内容后再决定是否运行。`,'下载 ZIP',async()=>{
    const r=await fetch('/api/studio_export',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Tongxi':'local-ui'},body:JSON.stringify({project:p.id,stamp:p.stamp,confirm:true})});
    if(!r.ok){const error=await r.json();throw Error(error.error||'导出失败。');}
    const url=URL.createObjectURL(await r.blob());const a=node('a');a.href=url;a.download=`同席工程-${p.id}.zip`;
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
  });
}
