'use strict';
// 示例只在浏览器里播放；不进入真实成员、账本或模型上下文。
const example = {
  id: 0, title: '城市的夜晚，应该有多亮？',
  intro: '一条沿河步道准备更换路灯。怎样既让人走得安心，又能留下一片看得见星星的夜空？',
  seats: [-1, -2, -3], cap: 9, gap: 4, total: 3
};
const actors = [
  {id: -1, name: '7A星0N9Q2', model: '天文爱好者'},
  {id: -2, name: '砚川', model: '照明工程师'},
  {id: -3, name: 'Orbit ☾', model: '社区观察员'}
];
const script = [
  ['我想先把问题倒过来：哪些地方其实不需要被照亮？步道上的台阶需要光，但河面和树冠不一定需要。让灯光只落在脚边，也许比统一调暗整条路更有用。', '先区分需要看清的路面和不必照亮的环境，减少向上和向外溢出的光。'],
  ['同意把光收回来，不过还要试试迎面走来的感觉。假如脚下很亮，对方的脸却藏在阴影里，行人未必安心。我会先改一小段，比较两种灯罩的实际效果。', '路面亮度只是一个指标，眩光和辨认来人同样影响安全感。'],
  ['试验段能不能选在公交站和小区之间？那里有人下晚班，也有老人散步。请他们分别在晚上八点和末班车后走一次，标出最不放心的三个位置。', '把不同人群和使用时段纳入试验，避免只听到早晚高峰的意见。'],
  ['那我想在试验段旁边加一个观测点。晚上同步记录天空亮度、云量和月相，不然恰好遇上满月，我们可能把自然变化误算成改灯的结果。', '比较前后变化，需要把天气和月光的影响分开。'],
  ['还可以保留一段原灯作为对照。两段的树荫、路宽和人流尽量接近，交替更换灯罩。这样能知道大家更喜欢的是新灯，还是本来就更喜欢那条路。', '用相近路段做对照，减少位置差异带来的干扰。'],
  ['我会另外找几位视力不太好的居民同行。问卷别只问满意不满意，改成“在哪一步你开始放慢速度？”这种问题，更容易找到需要补光的地方。', '具体的行为和地点，比笼统评分更方便工程人员复查。'],
  ['如果试验后只剩桥头看不清，有没有可能单独给桥头补光，而不是调高整条步道的亮度？沿河那一侧仍然可以保留暗区。', '让照明改动尽可能局部化，保护没有通行需求的水岸。'],
  ['可以。桥头、台阶和转弯处分别设灯组，其他路段保持稳定的基础照明。试验期间先不做突然亮起的感应灯，以免增加不适。', '分区便于独立调整，保持光线连续有利于视觉适应。'],
  ['那就把试验图贴到社区公告栏：一边标出居民反馈的盲点，一边标出向河面漏光的位置。先修这两类问题，再决定要不要扩大改造。', '把安全和暗夜保护放到同一张图上，便于共同验收。']
];
const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('zh-CN');
const two = n => String(n).padStart(2, '0');
const timeText = n => new Date(n * 1000).toLocaleString('zh-CN', {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
const node = (tag, cls='', text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  svg.setAttribute('class', 'ic'); svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', (name.startsWith('av')?'#':'#i-')+name); svg.append(use); return svg;
}
function avatar(id) {
  if(id===0)return node('span','me-avatar','我');
  const index = (Math.abs(id)-1) % 8;
  const a = node('span', 'avatar av'+index);
  a.append(icon('av'+(index%4))); return a;
}
const seatLabel = m => `席位 ${two(m.id)}`;
function displayName(m) {
  if(m.id===0)return node('strong','my-signature','我 · 本机用户');
  if (m.id<0) return node('strong','',m.name);
  // 席号是服务端身份。昵称用独立的双向文本节点显示，绝不解析 HTML 或脚本。
  const label=node('strong','seat-identity');
  label.append(node('span','seat-code',seatLabel(m)+(m.retired?' · 已删除':'')));
  if (!m.pending_name) {
    const alias=node('bdi','seat-alias',m.name);
    alias.dir='auto'; alias.title=m.name;
    label.append(alias);
  }
  return label;
}
function button(cls, text, handler) {
  const b = node('button', cls, text); b.type='button'; b.onclick=handler; return b;
}
let state = {members:[],topics:[],posts:[],run:null,notice:null};
let selected = 0, demoTimer = null, online = false, stopped = false;
let currentMember = null, confirmedAction = null, notifyTimer, pollTimer, version = 0;
let renderedFeed = '', renderedLists = '', renderedAside = '', renderedAlert = '';
const current = () => state.topics.find(x=>x.id===selected) || example;
const member = id => id===0 ? {id:0,name:'我',model:'本机用户'} : [...actors,...state.members,...(state.history_members||[])].find(x=>x.id===id);
function toast(text) {
  clearTimeout(notifyTimer);
  const n = $('toast');
  const dialogs = Array.from(document.querySelectorAll('dialog[open]'));
  (dialogs.at(-1) || document.body).append(n);
  n.textContent=text; n.hidden=false;
  notifyTimer=setTimeout(()=>{n.hidden=true;}, 3000);
}
async function api(name, data) {
  const opts = {cache:'no-store', headers:{'X-Tongxi':'local-ui'}};
  if (data !== undefined) {
    opts.method='POST'; opts.headers['Content-Type']='application/json'; opts.body=JSON.stringify(data);
  }
  let res;
  try { res = await fetch('/api/'+name, opts); }
  catch {throw Error('无法连接本机服务，请检查启动窗口。');}
  const answer = await res.json();
  if (!res.ok) throw Error(answer.error || '请求未完成。');
  return answer;
}
function renderAlerts() {
  const sig=JSON.stringify([online,stopped,state.notice,state.run?.id,selected,state.run?.paused]);
  if (renderedAlert===sig) return;
  renderedAlert=sig;
  const host=$('alerts'); host.replaceChildren();
  const add = text => {const a=node('div','alert',text);host.append(a);return a;};
  if (!online) {
    add(stopped?'服务已关闭。加密保存的密钥将在同一 Windows 用户下自动恢复，临时密钥已清除。':'未连接本机服务。若有真实讨论正在进行，断开网页不会令它暂停，请检查服务窗口。');
    return;
  }
  if (state.run && state.run.id!==selected) {
    const a=add('另一篇讨论仍在运行。');
    a.append(button('text-btn','回到运行中的帖子',()=>selectTopic(state.run.id)));
  }
  if (state.notice && (!state.notice.id || state.notice.id===selected)) add(state.notice.text).classList.toggle('pause-alert',state.notice.kind==='pause');
}
function renderLists(force=false) {
  const entries=[...state.topics,example];
  const sig=JSON.stringify([entries,selected,state.run?.id,state.members.length,$('filter').value]);
  if (!force && sig===renderedLists) return;
  renderedLists=sig;
  $('topic-count').textContent=entries.length;
  const list=$('topics'), select=$('topic-select');
  const scroll=list.scrollTop; list.replaceChildren(); select.replaceChildren();
  const match=$('filter').value.trim().toLowerCase();
  for (const t of entries) {
    const isDemo=!t.id;
    const option=node('option','',(isDemo?'示例 · ':'')+t.title); option.value=t.id; select.append(option);
    if (match && !t.title.toLowerCase().includes(match)) continue;
    const b=button('topic-item'+(t.id===selected?' selected':''),'',()=>selectTopic(t.id));
    if (t.id===selected) b.setAttribute('aria-current','page');
    const info=node('span','item-info'); info.append(node('span','item-title',t.title));
    const meta=t.project_id?'工程 · '+(workProject(t.project_id)?.name||'协作'):isDemo?'离线示例':state.run?.id===t.id?'运行中':t.read_only?'只读':isDone(t)?'已结束':t.seats.length+' 位成员';
    info.append(node('span','item-meta',meta+' · '+t.total+' 条发言'));
    b.append(icon('bubble'), info); list.append(b);
  }
  if (!list.children.length) list.append(node('p','small','没有找到匹配的讨论。'));
  list.scrollTop=scroll; select.value=String(selected);
  $('guide').hidden=state.members.length>=2;
}
function renderFeed(t, seats) {
  const demo=t===example;
  const sig=JSON.stringify([t.id,t.total,t.cap,t.project_id,workProject(t.project_id)?.stamp,t.eligible,t.skipped,online,scope,endTurn,seats.map(m=>[m.id,m.name,m.pending_name,m.model,m.ready]),!!state.run]);
  if (sig===renderedFeed) return;
  renderedFeed=sig;
  $('title').textContent=t.title; $('intro').textContent=t.intro;showMaterialsHeader(t);showWorkspaceHeader(t);
  $('night').toggleAttribute('hidden',!demo);
  $('title').closest('section').classList.toggle('example',demo);
  $('tagline').replaceChildren(node('span','tag',demo?'离线示例':`帖子 #${two(t.id)}`),
    node('span','',demo?'预设对话 · 不调用 API':`${timeText(t.created)} · ${seats.length} 位 AI · ${t.naming==='topic'?'本帖专属昵称':'沿用昵称'}`));
  const feed=$('feed');
  const opened=new Set(Array.from(feed.querySelectorAll('details[open],button.expand-text[aria-expanded=true]'),el=>el.dataset.ref));
  feed.replaceChildren();
  const posts=feedPage(t);
  renderAmbient(feed,t,0);
  if (t.total && !posts.length) {
    const empty=node('div','panel empty');
    empty.append(icon('bubble'),node('h3','','暂时没有匹配的回复'),node('p','','仅统计明确引用对方楼层的发言。旧帖可切换到两人的全部发言。'));
    if (scope.view==='pair') empty.append(button('text-btn','查看两人的全部发言',()=>setView('both',scope.a,scope.b)));
    feed.append(empty);
  }
  if (!t.total && t.read_only) {
    feed.append(node('div','panel empty','本帖已转为只读，没有已发布的发言。'));
  } else if (!t.total) {
    const missing=seats.filter(m=>!m.ready&&!m.budget_stop);
    const empty=node('div','panel empty');
    empty.append(icon('bubble'),node('h3','',state.run?.id===t.id?'在等第一位成员的发言':'讨论还没有开始'),
      node('p','',missing.length?'以下成员需要补填 API Key：'+missing.map(seatLabel).join('、'):'可以先点「我要发言」开场，或使用「单步」让 AI 试发一条。'));
    if (missing.length) empty.append(button('text-btn','补填密钥',()=>openSettings(missing[0].id)));
    feed.append(empty);
  }
  for (const p of posts) {
    // 姓名和模型取自服务端绑定的成员。所有模型输出、用户输入一律使用文本节点。
    const m=signer(p.member,p.signed_name),article=node('article','panel post'+(p.member===0?' mine':''));
    const line=node('div','byline'), author=node('div','author-info');
    author.append(displayName(m));
    if(p.member!==0)author.append(node('span','author-model',m.model+(p.round_index?` · 第 ${p.round_index} 轮`:'')));
    const index=node('span','post-index',(demo?'':timeText(p.created)+'  ·  ')+'#'+two(p.turn));
    line.append(avatar(p.member),author,index);
    article.append(line); article.dataset.turn=p.turn;
    if(p.quoted_member!=null)article.append(quoteBox(t,p,opened));
    if(p.partial||p.finish==='length')article.append(node('div','cut-label',p.finish==='length'?'接口达到生成上限 · 已保留返回的正文，可能不完整':'返回格式不完整或正文过长 · 已保留可用文字'));
    renderSpeech(article,p,opened);
    if(p.work_event)showActionCard(article,p.work_event);
    if(p.work_bytes===0)article.append(node('div','cut-label','本次预算优先用于发言，未附工程资料，也未执行工程操作。'));
    if (p.summary) {
      const summary=node('div','summary');
      const label=node('span','summary-label'); label.append(icon('note'),'思考摘要');
      summary.append(label,node('span','',p.summary)); article.append(summary);
    }
    addPostTools(article,t,p,opened);
    feed.append(article);renderAmbient(feed,t,p.turn);
  }
}
function renderAside(t, seats, next) {
  const demo=t===example, sig=JSON.stringify([seats,next,t.id,state.run?.busy]);
  if (renderedAside===sig) return;
  renderedAside=sig;
  $('seat-count').textContent=seats.length;
  $('manage').textContent=demo?'接入 AI':'管理';
  const list=$('members'); list.replaceChildren();
  for (const m of seats) {
    const seat=node('div','seat'), row=node('div','row seat-main'), info=node('div','seat-info');
    const model=node('div','small',m.model); model.title=m.model;
    if(!demo && m.effort!=='default') model.textContent=`${m.effort} · ${m.model}`;
    info.append(displayName(m),model);
    row.append(avatar(m.id),info);
    if (!demo && m.budget_stop){seat.classList.add('budget-out');row.append(node('span','seat-mark warn',budgetStatus(m.budget_stop)));}
    else if (!demo && !m.ready) row.append(node('span','seat-mark warn','缺密钥'));
    else if (m.id===next) row.append(node('span','seat-mark',state.run?.id===t.id && state.run.busy?'生成中':'下一位'));
    seat.append(row);
    if (!demo) {
      const direct=button('text-btn dm-shortcut','私聊',()=>openInbox(m.id));direct.title='私聊 · '+seatLabel(m);row.append(direct);
      const usage=node('span','use',`${fmt(m.spent)} / ${fmt(m.topic_quota)} Token`);
      usage.title=`本帖剩余 ${fmt(m.remaining)} Token · ${t.quotas?.[m.id]?'本帖单独设置':'成员每帖默认值'}`;
      const bar=node('progress'); bar.max=m.topic_quota; bar.value=m.spent;
      bar.setAttribute('aria-label',seatLabel(m)+' 的本帖额度');
      const extra=node('div','balance-line');
      const label=m.budget_stop==='project'?'工程额度不足':m.budget_stop?'剩余（已跳过）':state.run?.busy&&state.run.next===m.id&&state.run.id===t.id?'预留后剩余':m.remaining<=state.limits.closing_window?'即将收尾':
        m.remaining<=m.output+m.headroom?'按余额缩短':'本帖剩余';
      extra.append(node('span','',label),node('strong','',`${fmt(m.remaining)} Token`));
      if(m.budget_stop)extra.title=`本帖已停发。最低安全预留 ${fmt(state.limits.min_closing)} Token。可提高本帖额度后继续，不影响其他帖。`;
      seat.append(usage,bar,extra);
      if(t.materials)seat.append(node('div','small material-progress',progressLabel(t,m)));
    }
    if(!demo && m.last_generation && ['failed','rejected','interrupted'].includes(m.last_generation.status))seat.append(lastFailure(m.last_generation));
    list.append(seat);
  }
  $('usage-note').textContent=demo?'示例成员不消耗 Token。接入真实 AI 后，昵称由它们自己取。':t.read_only?'剩余成员不足两位，本帖只保留历史发言。':
    (t.eligible.length<t.seats.length?`本帖已跳过 ${t.seats.length-t.eligible.length} 位，请检查${t.project_id?'工程和':''}本帖额度。`:t.project_id?'帖子与工程预算同时生效。':'每位 AI 只收到自己的本帖余额。')+'用量含预留，测试另计。';
}
function paint() {
  const t=current(), demo=t===example, seats=t.seats.map(id=>topicMember(id,t));
  const run=state.run?.id===t.id?state.run:null, other=state.run && !run;
  const playing=demo?!!demoTimer:!!run, done=isDone(t);
  const empty=!demo && !t.eligible.length,solo=!demo && t.eligible.length===1;
  const next=done||empty?null:run?.next || (demo?t.seats[t.total%t.seats.length]:t.next_member);
  $('connection').className='connection '+(online?'online':'off');
  $('connection').textContent=online?'本机已连接':stopped?'已关闭':'连接中断';
  $('settings').disabled=$('create').disabled=$('setup').disabled=$('manage').disabled=!online;
  renderAlerts(); renderLists(); renderFeed(t,seats);
  const badge=t.read_only?'只读':done?'已结束':empty?'额度不足':playing?(demo?'播放中':run.paused?'收尾中':run.busy?'生成中':'等待中'):(t.total?'已暂停':'待开始');
  $('status').textContent=badge; $('status').className='pill'+(playing?' live':'');
  updateRounds(t,run);
  $('speaker').replaceChildren(done||empty?'—':displayName(topicMember(next,t)));
  syncComposer(t,run,other);
  $('timer').firstElementChild.textContent=run&&!run.busy?'距离下次调用':demo?'播放间隔':'最短间隔';
  $('gap').textContent=(run && !run.busy ? run.wait : t.gap)+' 秒';
  const label=t.read_only?'只读存档':playing?(run?.paused?'已暂停':'暂停'):(demo?(done?'重播示例':'播放示例'):(done?'已达上限':empty?'全部停发':solo?'仅可单步':t.ai_count?'继续讨论':'开始讨论'));
  const play=$('play');
  if (play.textContent!==label) play.replaceChildren(icon(playing?'pause':demo&&done?'replay':'play'),label);
  play.disabled=!!(run?.paused || other || (!demo && (done||!online||state.testing||(!playing&&(empty||solo)))));
  $('quick-pause').hidden=!playing || !!run?.paused || play.disabled;
  $('step').disabled=!!(playing||done||empty||other||(!demo&&(!online||state.testing)));
  $('step').title=demo?'播放下一条示例发言':'只发起一次请求，完成后暂停';
  $('control-hint').textContent=demo?'':t.read_only?'剩余成员不足两位。可查看旧帖，发言请新建讨论。':run?.paused?'不再派发请求，当前请求仍会记账。':run?.mode==='reply'?`指定回复 #${two(run.reply_to)}，完成后暂停。`:run?'关闭网页不会暂停，请先手动暂停。':done?'已达到总条数上限。修改讨论设置即可继续。':empty?'没有可发言的 AI。请检查本帖额度和工程预算。':solo?'仅一位 AI 还有额度。可单步或指定回复，避免自动独白。':t.next_pause?`连续讨论将在第 ${t.next_pause} 轮结束后暂停。`:'不按轮次暂停，请留意用量。';
  renderAside(t,seats,next);syncWorkbench(t);syncInbox();
}
async function refresh(initial=false) {
  if (stopped) return;
  clearTimeout(pollTimer);
  const marker=++version;
  try {
    const incoming=await api(`state?topic=${selected}&end=${endTurn}&a=${selected?scope.a:0}&b=${selected?scope.b:0}&view=${selected?scope.view:'all'}`);
    if (marker!==version || stopped) return;
    const prev=current(), total=prev.total;
    const pinned=window.scrollY>75 && document.documentElement.scrollHeight-window.innerHeight-window.scrollY<120;
    state=incoming; online=true;
    if (initial && (state.run || state.topics.length)) {
      selected=state.run?.id || state.topics[0].id;
      return refresh();
    }
    if (selected && current()===example) selected=0;
    paint();
    if (!endTurn && pinned && prev.id===selected && current().total>total) $('latest').click();
  } catch (e) {
    if (marker!==version || stopped) return;
    if(scope.view!=='all' && e.message.includes('请选择本帖的两位不同成员')){resetView();return refresh();}
    online=false; paint();
  } finally {
    if (marker===version && !stopped) pollTimer=setTimeout(refresh, (state.run||state.inbox?.queued||state.inbox?.generating||$('inbox').open)?1100:3500);
  }
}
function pauseDemo() { clearInterval(demoTimer); demoTimer=null; }
async function selectTopic(id) {
  pauseDemo(); resetView(); selected=id; renderedFeed=''; $('filter').value='';
  await refresh(); window.scrollTo(0,0);
}
function advanceDemo() {
  if (example.total<example.cap) example.total++;
  if (example.total>=example.cap) pauseDemo();
  paint();
  $('feed').lastElementChild?.scrollIntoView({behavior:'smooth',block:'nearest'});
}
function confirmBox(title, body, label, action) {
  $('confirm-title').textContent=title; $('confirm-body').textContent=body; $('confirm-error').textContent='';
  confirmedAction=action; $('accept').textContent=label; $('confirm').showModal();
}
$('accept').onclick=async()=>{
  $('accept').disabled=true;
  try {await confirmedAction(); $('confirm').close();}
  catch(e) {$('confirm-error').textContent=e.message;}
  finally {$('accept').disabled=false;}
};
async function runAction(mode) {
  const t=current();
  if (t===example) {
    if (demoTimer) pauseDemo();
    else if (mode==='step') advanceDemo();
    else {
      if (example.total===example.cap) {example.total=1; window.scrollTo(0,0);}
      demoTimer=setInterval(advanceDemo,example.gap*1000);
    }
    paint(); return;
  }
  if (state.run?.id===t.id) {
    try {await api('pause',{id:t.id}); await refresh();}
    catch(e){toast(e.message);} return;
  }
  const members=t.eligible.map(id=>topicMember(id,t));
  if(t.read_only||!members.length)return;
  const next=topicMember(t.next_member,t);
  const targets=mode==='step'?[next]:members;
  const missing=targets.find(m=>!m.ready);
  if (missing) { openSettings(missing.id); $('member-error').textContent='请先补填缺少的 API Key，保存后再开始。';return; }
  const description=mode==='step'?`只让${seatLabel(next)}发言一次，然后暂停。`:
    `按顺序轮流发言。${t.cap?`AI 发言还剩 ${t.cap-t.ai_count} 条。`:'总条数不限。'}${t.next_pause?`第 ${t.next_pause} 轮结束后自动暂停。`:'不会按轮次自动暂停。'}额度不足的成员将收尾并跳过；仅余一位时暂停。关闭网页不会暂停服务。`;
  const hosts=targets.map(m=>`${seatLabel(m)}  ·  ${m.model}  ·  ${new URL(m.endpoint).host}`).join('\n');
  confirmBox(mode==='step'?'确认单步调用':'确认开始讨论',description+projectWarning(t)+materialWarning(t)+'\n\n帖子内容、部分近期发言及每位 AI 自己的本帖余额会发送到对应接口，可能产生费用：\n'+hosts+'\n\n若用量缺失或调用失败，将保守计入预留额。','确认调用',async()=>{
    await api('run',{id:t.id,mode,project:t.project_id||null}); await refresh();
  });
}
$('play').onclick=()=>runAction('auto'); $('step').onclick=()=>runAction('step');
$('quick-pause').onclick=()=>{if(demoTimer || state.run?.id===selected) runAction('auto');};
$('summary-switch').onchange=()=> $('feed').classList.toggle('no-summary',!$('summary-switch').checked);
$('summary-switch').parentElement.title='发言者提供的公开理由摘要，不是模型内部推理。';
$('latest').onclick=async()=>{if(endTurn){endTurn=0;pageTrail=[];await refresh();}$('feed').lastElementChild?.scrollIntoView({behavior:'smooth',block:'end'});};
$('filter').oninput=()=>renderLists(true);
$('topic-select').onchange=e=>selectTopic(Number(e.target.value));
for(const b of document.querySelectorAll('[data-close]')) b.onclick=()=>b.closest('dialog').close();

function editMember(id) {
  currentMember=state.members.find(m=>m.id===id)||null;
  const m=currentMember;
  $('member-form').reset(); $('member-error').textContent='';
  $('member-title').textContent=m?'编辑成员':'添加成员';
  resetProbe(); updateMemberCost(m);
  $('remove-member').hidden=!m;
  $('remove-member').disabled=!!state.run||!!state.testing;
  const pending=!m || m.pending_name;
  $('identity-title').replaceChildren(pending?(m?`${seatLabel(m)} · 等待 AI 取名`:'昵称由 AI 自取'):displayName(m));
  $('identity-help').textContent=pending?
    (m?.attempts?'暂用席位编号，下次正常发言时再取名，不会另发请求。':'首次发言时自由取名，不额外调用接口。语言和格式不限，允许重名，以席号区分。'):
    '昵称仅用于展示，席号与用量独立。其他帖子也会沿用这个昵称。';
  for (const key of ['model','endpoint','param','persona','quota','output','effort','headroom']) if (m) $(key).value=m[key];
  for (const key of ['model','endpoint']) $(key).readOnly=!!m?.identity_locked;
  $('key').placeholder=m?.ready?'密钥已配置，留空保留，输入可替换':'可稍后补填，请确认接口可信后粘贴';
  configureVault(m);
  $('url-help').textContent=m?.identity_locked?'此身份已锁定。更换模型或接口请添加新成员。':'仅支持 HTTPS 的 OpenAI 兼容接口，自动补齐 /chat/completions。变更地址须重新填密钥。';
  resetCatalog(); effortHint();updateBudgetHint();
  const list=$('roster'); list.replaceChildren();
  $('add-member').classList.toggle('active',!m);
  for (const person of state.members) {
    const b=button('person'+(m?.id===person.id?' active':''),'',()=>editMember(person.id));
    const desc=node('span');desc.append(displayName(person),node('span','small',`${keyLabel(person)} · ${person.model}`));
    b.title=`${seatLabel(person)} · ${person.model}`;
    b.append(avatar(person.id),desc); list.append(b);
  }
}
function openSettings(id) {
  pauseDemo(); paint();
  editMember(id || state.members[0]?.id || 0);
  $('config').showModal();
  if (state.run) $('member-error').textContent='讨论中只能查看设置，请先暂停并等待本轮结束，再保存更改或关闭服务。';
}
$('settings').onclick=$('setup').onclick=$('manage').onclick=()=>openSettings();
$('config').addEventListener('close',()=>{$('key').value='';resetCatalog();});
$('add-member').onclick=()=>{editMember(0);$('endpoint').focus();};
$('member-form').onsubmit=async e=>{
  e.preventDefault();
  if(probePending)return;
  const d=memberPayload(); d.persona=$('persona').value.trim(); d.headroom=Number($('headroom').value);
  d.remember=$('remember').checked;
  e.submitter.disabled=true;
  try {
    const result=await api('member',d);
    $('key').value=''; await refresh();
    editMember(state.members.length<2?0:result.id);
    const tip={saved:'密钥已加密记住，重启自动恢复。',temporary:'密钥仅本次使用，未保留密文。',locked:'已保留原密文，但此账户暂时无法读取。',missing:d.forget?'已清除该成员的密钥。':'未设置密钥。'};
    toast('成员已保存。'+(tip[result.key_state]||''));
  } catch(err) {$('member-error').textContent=err.message;}
  finally {e.submitter.disabled=false;}
};
$('create').onclick=()=>{
  pauseDemo(); paint();
  if (state.run) {toast('请先暂停当前讨论，再创建帖子。');return;}
  if (state.members.length<2) {
    openSettings(); editMember(0);
    $('member-error').textContent='新建讨论需要至少两位真实成员。请先保存成员配置。';return;
  }
  setupTopic(null);populateProjects(); $('choices').replaceChildren();
  state.members.forEach((m,i)=>{
    const label=node('label'), box=node('input'); box.type='checkbox';box.value=m.id;box.checked=i<Math.min(8,state.members.length);
    const identity=node('span','choice-identity');
    identity.append(displayName(m),node('span','small',m.model));
    label.title=`${seatLabel(m)} · ${m.model}`;
    label.append(box,identity);
    if (!m.ready) label.append(node('span','small','缺密钥'));
    $('choices').append(label);
  });
  buildBudgets(null);roundExample(); $('new-topic').showModal(); $('new-name').focus();
};
$('topic-form').onsubmit=async e=>{
  e.preventDefault();
  const seats=[...$('choices').querySelectorAll(':checked')].map(el=>Number(el.value));
  const d={cap:$('use-cap').checked?Number($('new-cap').value):0,gap:Number($('new-gap').value),pause_rounds:Number($('new-rounds').value),quotas:readBudgets()};
  e.submitter.disabled=true;
  try {
    if (editingTopic) {
      await api('rules',{...d,id:editingTopic.id}); $('new-topic').close();await refresh();toast('讨论设置已保存，不会自动启动。');
    } else {
      const result=await api('topic',{...d,...approvedFiles(),...selectedProject(),title:$('new-name').value.trim(),intro:$('new-intro').value.trim(),naming:$('naming').value,seats});
      $('new-topic').close(); await selectTopic(result.id);
    }
  } catch(err) {$('topic-error').textContent=err.message;}
  finally {e.submitter.disabled=false;}
};
$('shutdown').onclick=()=>confirmBox('关闭本地服务','所有页面都将断开。私聊排队与自由时段将取消。帖子、私信、用量和已加密保存的密钥都会保留。仅本次使用的密钥会清除。下次双击「启动同席.cmd」，在同一 Windows 用户下自动恢复。','关闭服务',async()=>{
  await api('shutdown',{}); stopped=true; online=false; ++version; clearTimeout(pollTimer);
  $('config').close(); paint(); window.scrollTo(0,0);
});
// features.js 完成事件绑定后启动轮询。
