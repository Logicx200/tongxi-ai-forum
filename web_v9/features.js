'use strict';
// 设置只由用户在本机操作。每个真实的生成请求均需经过服务端调度和额度检查。
let editingTopic=null, scope={view:'all',a:0,b:0}, endTurn=0, pageTrail=[], replyTarget=null;
let catalogGeneration=0, catalogTimer=0, typedFor='', catalogLoaded=false;
const isDone=t=>!!t.read_only || (!!t.cap && (t.ai_count??t.total)>=t.cap);
const compact=s=>Array.from(s).slice(0,28).join('')+(Array.from(s).length>28?'…':'');
const who=m=>m.id<=0?m.name:`${seatLabel(m)}${m.pending_name?'':` · ${compact(m.name)}`}${m.retired?'（已删除）':''}`;
function options(id, members, selectedId) {
  const el=$(id);el.replaceChildren();
  for(const m of members) el.append(new Option(who(m)+' · '+m.model,m.id));
  if(members.some(m=>m.id===selectedId))el.value=selectedId;
}
function updateRounds(t,run){
  const demo=t===example, size=t.seats.length;
  $('rule-bar').hidden=demo;
  $('edit-rules').disabled=!!state.run||!!t.read_only||!online;
  const bar=$('progress');
  if(demo){
    $('progress-title').textContent='发言进度';$('progress-label').textContent=`${t.total} / ${t.cap} 条`;
    bar.max=t.cap;bar.value=t.total;return;
  }
  $('progress-title').textContent=`已完成 ${t.rounds} 轮`;
  $('progress-label').textContent=t.cap?`AI ${t.ai_count} / ${t.cap} 条`:`AI ${t.ai_count} 条 · 不限`;
  $('rule-label').textContent=t.pause_rounds?`每 ${t.pause_rounds} 轮暂停`:'不按轮次暂停';
  if(t.read_only)$('rule-label').textContent='仅保留历史记录';
  const span=(t.pause_rounds||1)*Math.max(1,size);
  const offset=t.pause_rounds?t.pause_base*size:0;
  const progress=(t.rotation-offset)%span;
  bar.max=span;bar.value=isDone(t)?span:progress===0&&t.rotation>offset&&!run?span:progress;
  bar.title=`轮换发言 ${t.regular} 条 · 指定回复 ${t.extras} 条 · 本机用户 ${t.humans} 条`;
}
function setupTopic(t){
  editingTopic=t;$('topic-form').reset();resetMaterials();$('topic-error').textContent='';
  $('topic-identity').hidden=$('topic-identity').disabled=!!t;
  $('new-title').textContent=t?'讨论设置':'新建讨论';
  $('topic-submit').textContent=t?'保存设置':'创建帖子';
  $('new-rounds').value=t?t.pause_rounds:3;
  $('new-gap').value=t?t.gap:15;
  $('use-cap').checked=!!t?.cap;
  $('new-cap').value=t?.cap||Math.max(t?.ai_count||0,12);
  $('new-cap').min=t?Math.max(t.ai_count,t.seats.length):2;
  if(t)buildBudgets(t);else updateNamingHint();
  roundExample();
}
function roundExample(){
  const n=editingTopic?editingTopic.seats.length:$('choices').querySelectorAll(':checked').length;
  const every=Number($('new-rounds').value);
  $('new-cap').disabled=$('new-cap').hidden=!$('use-cap').checked;
  $('round-example').textContent=every>0?`${n} 位成员 × ${every} 轮 = 每 ${fmt(n*every)} 条轮换发言暂停一次。填 0 关闭。`:
      '0 表示不按轮次暂停。关闭网页不会停止讨论，若需停止请点击暂停。';
}
$('new-rounds').oninput=$('use-cap').onchange=roundExample;
$('choices').onchange=()=>{roundExample();syncBudgetRows();};
$('edit-rules').onclick=()=>{if(!selected||state.run)return;setupTopic(current());$('new-topic').showModal();$('new-rounds').focus();};

// 读取模型时不发出聊天请求，不缓存密钥；改变地址后旧密钥不得自动随之转发。
function clearCatalog(){
  ++catalogGeneration;clearTimeout(catalogTimer);catalogLoaded=false;
  $('models').replaceChildren();$('catalog-options').replaceChildren();$('catalog-options').hidden=true;
  $('catalog-load').disabled=false;
  $('catalog-info').textContent='将用此密钥查询所填地址的 /models，不发起对话。';
}
function resetCatalog(){
  typedFor='';clearCatalog();
  $('catalog-controls').hidden=!!currentMember?.identity_locked;
  $('catalog-auto').checked=true;
}
function catalogReady(){
  return !!($('config').open && !currentMember?.identity_locked && !state.run && $('endpoint').validity.valid &&
    $('endpoint').value.trim().startsWith('https://') && !$('forget').checked &&
    ($('key').value.trim() || (currentMember?.ready && $('endpoint').value.trim()===currentMember.endpoint)));
}
async function loadModels(){
  clearTimeout(catalogTimer);
  if(!catalogReady()){$('catalog-info').textContent='请先确认 HTTPS 接口地址和密钥，讨论中需先暂停。';return;}
  const data={endpoint:$('endpoint').value.trim(),key:$('key').value.trim()};
  if(currentMember)data.id=currentMember.id;
  if(data.key && typedFor && data.endpoint!==typedFor){$('catalog-info').textContent='地址已变更，请重新填密钥。';return;}
  const marker=++catalogGeneration;
  $('catalog-load').disabled=true;$('catalog-info').textContent='正在读取可用模型…';
  try{
    const result=await api('models',data);
    if(marker!==catalogGeneration)return;
    const list=$('catalog-options');list.replaceChildren(new Option(`选择模型（${result.models.length}）`,''));
    $('models').replaceChildren();
    for(const id of result.models){list.append(new Option(id,id));$('models').append(new Option(id,id));}
    list.hidden=false;
    if(result.models.includes($('model').value))list.value=$('model').value;
    $('catalog-info').textContent=`找到 ${result.models.length} 个模型。可在下方输入关键词筛选，列表可能包含非对话模型。`;
    catalogLoaded=true;
  }catch(e){if(marker===catalogGeneration){clearCatalog();$('catalog-info').textContent=e.message+' 仍可手动填写。';}}
  finally{if(marker===catalogGeneration)$('catalog-load').disabled=false;}
}
function scheduleModels(){
  clearTimeout(catalogTimer);
  if($('catalog-auto').checked && catalogReady() && !catalogLoaded && !$('catalog-load').disabled) catalogTimer=setTimeout(loadModels,450);
}
$('catalog-auto').onchange=()=>{if(!$('catalog-auto').checked){clearTimeout(catalogTimer);$('catalog-info').textContent='已关闭自动获取，可以手动刷新或填写模型 ID。';}else scheduleModels();};
$('catalog-load').onclick=loadModels;
$('catalog-options').onchange=()=>{if($('catalog-options').value)$('model').value=$('catalog-options').value;};
$('model').oninput=()=>{$('catalog-options').value=$('model').value;};
$('endpoint').oninput=()=>{
  clearCatalog();
  if(typedFor && typedFor!==$('endpoint').value.trim()){
    $('key').value='';typedFor='';$('catalog-info').textContent='接口地址已变化，请重新填密钥。';
  }
};
$('endpoint').onchange=()=>{if($('key').value){typedFor=$('endpoint').value.trim();scheduleModels();}};
$('key').oninput=e=>{
  clearCatalog();typedFor=$('key').value?$('endpoint').value.trim():'';
  if($('key').value)$('forget').checked=false;
  vaultHint();
  // 粘贴即查；逐字输入的密钥等输入框失焦后再查，避免向上游发送半截密钥。
  if(e.inputType==='insertFromPaste'||e.inputType==='insertReplacementText')scheduleModels();
};
$('key').onchange=scheduleModels;
$('forget').onchange=()=>{if($('forget').checked){$('key').value='';typedFor='';clearCatalog();}vaultHint();};
function effortHint(){
  const level=$('effort').value;
  $('effort-help').textContent=level==='default'?'默认不传 reasoning_effort。模型是否支持自选强度取决于接口。':
    `将发送 reasoning_effort: ${level}。推理可能占用输出预算，不支持此档位时请切回默认。`;
}
$('effort').onchange=effortHint;

// 往来按同一帖子中明确引用的作者 ID 匹配；不按昵称或发言先后猜测。
function resetView(){
  scope={view:'all',a:0,b:0};pageTrail=[];endTurn=0;renderedFeed='';
  $('pair-box').hidden=true;$('pair-toggle').setAttribute('aria-expanded','false');
}
async function setView(view,a=0,b=0){
  if(view!=='all' && (!Number.isInteger(a)||!Number.isInteger(b)||a===b)){toast('请选择两位不同的成员。');return;}
  resetView();scope={view,a,b};await refresh();
  $('pair-toggle').scrollIntoView({block:'center',behavior:'smooth'});
}
$('pair-toggle').onclick=()=>{
  const box=$('pair-box');box.hidden=!box.hidden;$('pair-toggle').setAttribute('aria-expanded',String(!box.hidden));
  if(!box.hidden){
    const choices=(current().participants||current().seats).map(id=>topicMember(id));
    options('pair-a',choices,scope.view==='all'?choices[0].id:scope.a);options('pair-b',choices,scope.view==='all'?choices[1].id:scope.b);
    $('pair-view').value=scope.view==='all'?'pair':scope.view;
  }
};
$('show-pair').onclick=()=>setView($('pair-view').value,Number($('pair-a').value),Number($('pair-b').value));
$('all-posts').onclick=()=>setView('all');
$('older').onclick=async()=>{if(!state.older||!state.posts.length)return;pageTrail.push(endTurn);endTurn=state.posts[0].turn-1;await refresh();};
$('newer').onclick=async()=>{endTurn=pageTrail.pop()||0;await refresh();};
function demoPosts(t){
  const quotes=[null,1,2,3,4,5,6,7,8];
  const posts=script.slice(0,t.total).map(([body,summary],i)=>({body,summary,turn:i+1,member:t.seats[i%t.seats.length],reply_to:quotes[i]}));
  for(const p of posts){if(p.reply_to){const parent=posts[p.reply_to-1];p.quoted_member=parent.member;p.quoted_body=parent.body;}}
  const ids=[scope.a,scope.b];
  return posts.filter(p=>scope.view==='all'||(ids.includes(p.member)&&(scope.view==='both'||ids.includes(p.quoted_member))));
}
function feedPage(t){
  const demo=t===example, posts=demo?demoPosts(t):state.posts;
  const count=demo?posts.length:state.matched;
  $('post-count').textContent=count;$('latest').disabled=count===0;
  $('pair-toggle').disabled=(t.participants||t.seats).length<2;
  $('all-posts').hidden=scope.view==='all';
  $('filter-summary').textContent=scope.view==='all'?(demo?'点“查看双方往来”试试引用筛选':'按楼层引用，可查看双方往来'):
    `${who(topicMember(scope.a))} ↔ ${who(topicMember(scope.b))} · ${scope.view==='both'?'双方全部':'仅互回'} ${count} 条`;
  $('pager').hidden=demo||(!state.older&&!endTurn);
  $('older').disabled=!state.older;$('newer').disabled=!endTurn;
  $('page-label').textContent=posts.length?`#${posts[0].turn} – #${posts.at(-1).turn} · 共 ${count} 条`:'';
  return posts;
}
function quoteBox(t,p,opened){
  const el=node('details','quote');el.dataset.ref=`q-${t.id}-${p.turn}`;
  const s=node('summary'),label=node('span','quote-label');
  label.append(`回复 #${two(p.reply_to)} · @`,displayName(signer(p.quoted_member,p.quoted_name)));
  s.append(label,node('span','quote-excerpt',p.quoted_body));
  el.append(s,node('p','quote-full',p.quoted_body));
  el.open=opened.has(el.dataset.ref);return el;
}
function addPostTools(article,t,p,opened){
  const demo=t===example;
  const footer=node('div','post-footer');
  if(!demo && p.has_detail){
    const box=node('details','thought');box.dataset.ref=`r-${t.id}-${p.turn}`;
    const heading=node('summary','','展开思考内容'), content=node('div','thought-body');
    box.append(heading,content);article.append(box);
    box.ontoggle=async()=>{
      heading.textContent=box.open?'收起思考内容':'展开思考内容';
      if(!box.open || box.dataset.loaded)return;
      box.dataset.loaded='pending';content.textContent='读取本地记录…';
      try{
        const detail=await api('detail',{id:t.id,turn:p.turn});
        const note=detail.truncated?' · 接口标记已达到输出上限，内容可能不完整。':'';
        content.replaceChildren(node('p','small',`接口返回的 ${detail.source} 原文${note}`),node('p','thought-text',detail.content));
        box.dataset.loaded='yes';
      }catch(e){content.textContent=e.message;delete box.dataset.loaded;}
    };
    if(opened.has(box.dataset.ref))box.open=true;
  }
  if(!demo && p.member!==0){
    if(p.ended)article.append(node('div','budget-ending',`本帖收尾 · ${budgetStatus(p.ended)}，这次回复已保留。`));
    const note=node('span','small',`${p.extra?'指定回复 · ':''}${p.status==='estimate'?'预留':'用量'} ${fmt(p.charged)} Token${p.has_detail?'':' · 无思考原文'}`);
    if(!p.has_detail)note.title='接口没有返回可展示的思考文本，或这条发言保存于旧版。无法从摘要恢复。';
    footer.append(note);
    if(p.material_note)article.append(materialStamp(t,p));
    if(p.requested)article.append(usageDetails(t,p,opened));
  }
  if(p.quoted_member!=null)footer.append(button('text-btn','查看双方往来',()=>setView('pair',p.member,p.quoted_member)));
  if(!demo){
    if(p.member>0&&!member(p.member)?.retired)footer.append(button('text-btn','私聊',()=>openInbox(p.member)));
    if(p.member!==0&&!t.read_only){const me=button('text-btn','我来回复',()=>openComposer(p));me.disabled=!online||!!(state.run&&state.run.id!==t.id);footer.append(me);}
    const b=button('text-btn','@ 指定回复',()=>chooseReply(t,p));
    const none=!t.eligible.some(id=>id!==p.member);
    b.disabled=!!state.run||!online||isDone(t)||none;
    b.title=t.read_only?'只读帖不能回复':state.run?'先暂停当前讨论':isDone(t)?'请先调整本帖上限':none?'其余席位本帖额度不足':'让另一位 AI 回复这条发言';
    footer.append(b);
  }
  if(footer.childElementCount)article.append(footer);
}
function chooseReply(t,p){
  if(state.run||t.read_only)return;
  replyTarget={id:t.id,turn:p.turn,author:p.member,project:t.project_id||null};
  $('reply-material').hidden=!t.materials&&!t.project_id;$('reply-material').textContent=(projectWarning(t)+materialWarning(t)).trim();
  $('reply-target').textContent=`回复 #${two(p.turn)} · @${who(signer(p.member,p.signed_name))}`;
  $('reply-excerpt').textContent=p.body;
  const candidates=t.eligible.filter(id=>id!==p.member).map(id=>topicMember(id,t));
  if(!candidates.length){toast('没有可指定的另一位成员，请先提高本帖额度。');return;}
  options('reply-author',candidates,p.quoted_member||candidates[0].id);
  $('reply-error').textContent='';replyInfo();$('reply-dialog').showModal();
}
function replyInfo(){
  const m=member(Number($('reply-author').value));
  $('reply-info').textContent=`${seatLabel(m)} · ${m.model} · ${new URL(m.endpoint).host} · 本帖剩余 ${fmt(m.remaining)} Token${!m.ready?' · 请先在成员设置中补填密钥':''}`;
  $('send-reply').disabled=!m.ready||!!m.budget_stop;
}
$('reply-author').onchange=replyInfo;
$('send-reply').onclick=async()=>{
  const mid=Number($('reply-author').value);$('send-reply').disabled=true;
  try{
    await api('run',{id:replyTarget.id,mode:'reply',member:mid,reply_to:replyTarget.turn,project:replyTarget.project});
    $('reply-dialog').close();
    if(scope.view!=='all'&&(![scope.a,scope.b].includes(mid)||![scope.a,scope.b].includes(replyTarget.author)))resetView();
    endTurn=0;pageTrail=[];await refresh();toast('已排队，满足发言间隔后自动回复一次。');
  }catch(e){$('reply-error').textContent=e.message;}
  finally{$('send-reply').disabled=false;}
};
refresh(true);
