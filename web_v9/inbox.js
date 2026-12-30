'use strict';
// 我的会话和管理员只读旁观分离。关闭时清除浏览器消息节点，不存浏览器持久存储。
const boxState={peer:0,tab:'chats',panel:null,serial:0,history:0,loaded:-1,updating:false,sending:false,setting:false,dirty:false,
  draft:new Map(),nonce:new Map(),peopleSig:'',threadsSig:'',budgetSig:'',hydrated:false,upTo:0};
const dmApi=(op,data={})=>api('private',{op,...data});
const dmThread=()=>boxState.panel?.threads.find(m=>m.id===boxState.peer);
const dmPerson=m=>m?`${seatLabel(m)}${m.name===seatLabel(m)?'':' · '+compact(m.name)}`:'';
function dmError(msg=''){$('dm-warning').textContent=msg;}
function syncInbox(){
  const status=state.inbox||{};
  $('dm-launch').disabled=!online||!state.inbox;
  $('dm-counter').hidden=!status.unread;$('dm-counter').textContent=status.unread>99?'99+':status.unread||'';
  $('dm-live-dot').hidden=!!status.unread||!(status.session||status.generating||status.queued);
  $('dm-launch').title=status.unread?`${status.unread} 条未读私信`:status.session?'自由私聊进行中':'我的私聊';
  if(!$('inbox').open)return;
  const p=boxState.panel;
  if(!online){dmError('本机服务已断开。');return;}
  if(!boxState.updating&&(!p||status.revision!==p.revision||status.unread!==p.unread||p.queued||p.generating||p.session||!boxState.hydrated||boxState.tab==='settings'&&p.day!==new Date().toLocaleDateString('sv-SE')))reloadDM();
}
function openInbox(preferred=0){
  if(!online)return;pauseDemo();
  boxState.peer=preferred;boxState.loaded=-1;boxState.upTo=0;boxState.panel=null;boxState.hydrated=false;
  boxState.peopleSig='';boxState.threadsSig='';boxState.budgetSig='';boxState.dirty=false;boxState.tab='chats';
  $('dm-filter').value='';$('dm-text').value='';$('dm-text').disabled=true;$('dm-room').hidden=true;
  $('dm-no-users').hidden=true;$('dm-contacts').replaceChildren(para('正在加载…'));
  $('dm-network').textContent='';$('dm-status').textContent='';dmError();
  $('inbox').showModal();dmTab('chats');reloadDM();
}
$('dm-launch').onclick=()=>openInbox();
$('inbox').addEventListener('close',()=>{
  boxState.serial++;boxState.history++;boxState.panel=null;boxState.loaded=-1;boxState.updating=false;boxState.sending=false;
  boxState.draft.clear();boxState.nonce.clear();$('dm-text').value='';$('dm-filter').value='';
  for(const id of ['dm-messages','dm-contacts','dm-peer-name','dm-people','dm-starters','dm-batch-card','dm-stats','dm-warning','dm-response-status'])$(id).replaceChildren();
});
function dmTab(name){
  boxState.tab=name;dmError();
  for(const tab of ['chats','observe','social','settings']){
    $('dm-'+tab).setAttribute('aria-pressed',String(name===tab));
    $('dm-'+(tab==='chats'?'chat':tab)+'-area').hidden=name!==tab;
  }
  if(boxState.panel){paintDM();if(name==='chats'){reloadDM();markSeen();}}
}
for(const key of ['chats','observe','social','settings'])$('dm-'+key).onclick=()=>dmTab(key);
async function reloadDM(){
  if(!$('inbox').open)return;
  const serial=++boxState.serial;boxState.updating=true;
  try{
    const panel=await dmApi('panel');if(serial!==boxState.serial)return;
    boxState.panel=panel;boxState.hydrated=true;
    if(!dmThread())boxState.peer=panel.threads[0]?.id||0;
    paintDM();
    const t=dmThread();
    if(t&&boxState.tab==='chats'&&boxState.loaded!==t.last_id)await loadDMHistory();
  }catch(e){if(serial===boxState.serial)dmError(e.message);}
  finally{if(serial===boxState.serial)boxState.updating=false;}
}
function paintDM(){
  const p=boxState.panel;if(!p)return;
  const n=p.threads.filter(m=>!m.retired).length;
  $('dm-network').textContent=`${n} 位 AI 和我 · ${n*(n+1)/2} 组双人会话`;
  $('dm-status').textContent=p.generating?'生成中':p.queued?`排队 ${p.queued} 项`:p.session?'自由时段中':p.available?'本机加密保存':'加密不可用';
  $('dm-chats').textContent=p.unread?`我的会话 ${p.unread}`:'我的会话';
  $('dm-social').textContent=p.session?'自由私聊 · 进行中':'自由私聊';
  if(!p.available)dmError('当前系统不支持 Windows 加密，私聊发送暂不可用。');
  if(boxState.tab==='chats'){paintContacts();paintComposer();}
  if(boxState.tab==='observe'&&dmWatch.revision!==p.revision&&!dmWatch.loading)loadWatch();
  if(boxState.tab==='social')paintSocial();
  if(boxState.tab==='settings')paintDMLimits();
}
function paintContacts(){
  const list=$('dm-contacts'),q=$('dm-filter').value.toLowerCase().trim();
  const sig=JSON.stringify([boxState.panel.threads,boxState.peer,q]);if(sig===boxState.threadsSig)return;
  boxState.threadsSig=sig;const top=list.scrollTop,x=list.scrollLeft;list.replaceChildren();
  for(const m of boxState.panel.threads){
    if(q&&!(dmPerson(m)+' '+m.model).toLowerCase().includes(q))continue;
    const b=btn('',()=>dmSelect(m.id),'dm-contact');b.setAttribute('aria-pressed',String(m.id===boxState.peer));
    b.title=dmPerson(m)+' · '+m.model;
    const label=W('span','dm-contact-text',node('strong','',dmPerson(m)),node('span','dm-preview',m.waiting?'等待回复…':m.retired?'已移除 · 只读':(m.last_sender===0?'我：':'')+(m.preview||m.model)));
    b.append(avatar(m.id),label);
    if(m.unread)b.append(node('span','dm-badge',m.unread>99?'99+':String(m.unread)));
    list.append(b);
  }
  if(!list.childElementCount)list.append(para(q?'没有匹配的联系人':'暂无联系人'));
  list.scrollTop=top;list.scrollLeft=x;
}
$('dm-filter').oninput=()=>{if(boxState.panel)paintContacts();};
function dmSelect(mid){
  if(boxState.sending||boxState.peer===mid)return;
  boxState.draft.set(boxState.peer,$('dm-text').value);
  boxState.peer=mid;boxState.loaded=-1;boxState.upTo=0;boxState.history++;
  $('dm-text').value=boxState.draft.get(mid)||'';$('dm-messages').replaceChildren();dmError();paintDM();loadDMHistory();
}
function paintComposer(){
  const t=dmThread(),p=boxState.panel;
  $('dm-room').hidden=!t;$('dm-no-users').hidden=!!t;if(!t)return;
  const m=member(t.id),ok=!!(m?.ready&&!t.retired),waiting=t.waiting;
  $('dm-peer-name').replaceChildren(avatar(t.id),W('div','dm-heading',node('strong','',dmPerson(t)),node('span','small',t.model||'历史会话')));
  $('dm-peer-state').textContent=t.retired?'只读':ok?'双人会话':'缺少密钥';
  const busy=boxState.sending||!!t.retired||!p.available||waiting;
  $('dm-text').disabled=busy;$('dm-length').textContent=`${$('dm-text').value.length} / 2000`;
  $('dm-only').disabled=busy;$('dm-send').disabled=busy||!ok;
  $('dm-input-label').textContent='写给 '+dmPerson(t);
  const action=$('dm-resume');action.hidden=true;action.disabled=boxState.sending;
  const status=$('dm-response-status');status.textContent='';
  if(t.retired)status.textContent='成员已删除，可阅读历史消息。';
  else if(waiting){
    const wait=p.waiting[t.id];status.textContent=p.mine_busy===t.id?'对方正在回复…':wait>0?`已排队 · 约 ${wait} 秒后可调用`:'已排队，等待调度…';
    if(p.mine_busy!==t.id){action.hidden=false;action.textContent='取消排队';action.onclick=()=>dmCommand('cancel',{peer:t.id});}
  }else if(t.last_sender===0){
    status.textContent=t.error||'你的留言已保存，尚未收到回复。';
    action.hidden=!ok;action.textContent='请 TA 回复一次';action.onclick=()=>dmCommand('reply',{peer:t.id,last:t.last_id});
  }else if(t.error)status.textContent=t.error;
  $('dm-response-info').hidden=!status.textContent;
  const host=ok?new URL(m.endpoint).host:'';
  $('dm-cost').textContent=t.retired?'本机私信 · 当前 Windows 账户加密保存。':
    ok?`仅留言不调用模型。请回复会将双方近期私信发给 ${host}，调用 1 次，可能计费。${m.identity_locked?'':'首次私信会固定对方的接口与模型。'}`:
    '对方未配置可用密钥，可先留言。首次私信会固定对方的接口与模型身份。';
  $('dm-send').title=ok?`向 ${host} 提交一次私聊请求`:'请先在成员设置中配置 API Key';
}
function bubble(r,t){
  const mine=r.sender===0,block=node('article','dm-entry'+(mine?' from-me':''));
  const meta=node('div','dm-msg-meta',`${mine?'我':dmPerson(t)} · ${timeText(r.created)}${r.charged!=null?` · ${r.status==='estimate'?'预留 ':''}${fmt(r.charged)} Token`:''}`);
  block.append(meta,node('div','dm-bubble',r.text));return block;
}
async function loadDMHistory(before=0){
  const t=dmThread();if(!t)return;const serial=++boxState.history;
  const host=$('dm-messages');
  try{
    const data=await dmApi('history',{peer:t.id,before});if(serial!==boxState.history||t.id!==boxState.peer)return;
    const oldHeight=host.scrollHeight,top=host.scrollTop;
    if(!before){host.replaceChildren();boxState.loaded=t.last_id;boxState.upTo=0;}
    else host.querySelector('.dm-older')?.remove();
    const fragment=document.createDocumentFragment();
    if(data.older&&data.messages.length)fragment.append(btn('查看更早的消息',()=>loadDMHistory(data.messages[0].id),'text-btn dm-older'));
    if(!data.messages.length&&!before){
      fragment.append(W('div','dm-start-empty',W('span','wb-icon',icon('letter')),node('strong','','给 '+dmPerson(t)+' 留言'),para('这里只带双方的近期私信，不读取论坛、工程或附件。')));
    }
    for(const msg of data.messages){fragment.append(bubble(msg,t));if(msg.sender===t.id)boxState.upTo=Math.max(boxState.upTo,msg.id);}
    host.prepend(fragment);host.scrollTop=before?top+host.scrollHeight-oldHeight:host.scrollHeight;
    if(!before)markSeen();
  }catch(e){if(serial===boxState.history)dmError(e.message);}
}
async function markSeen(){
  const t=dmThread();if(!t||!boxState.upTo||!t.unread||boxState.tab!=='chats'||!$('inbox').open||document.hidden)return;
  try{await dmApi('seen',{peer:t.id,upto:boxState.upTo});await refresh();}catch(e){dmError(e.message);}
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&$('inbox').open)markSeen();});
async function dmCommand(op,data,success){
  if(boxState.sending)return;
  const serial=boxState.peer;boxState.sending=true;dmError();if(boxState.tab==='chats')paintComposer();
  try{
    const result=await dmApi(op,data);
    if(!$('inbox').open)return;
    if(op==='send'&&boxState.peer===serial){$('dm-text').value='';boxState.draft.delete(serial);boxState.nonce.delete(serial);}
    if(op==='limits')boxState.dirty=false;
    if(success)toast(success);
    await reloadDM();await refresh();return result;
  }catch(e){dmError(e.message);}
  finally{boxState.sending=false;if($('inbox').open&&boxState.panel)paintDM();}
}
async function sendDM(ask){
  const t=dmThread(),text=$('dm-text').value.trim();if(!t||boxState.sending)return;
  if(!text){dmError('请先输入私信。');$('dm-text').focus();return;}
  if(!boxState.nonce.has(t.id))boxState.nonce.set(t.id,crypto.randomUUID());
  await dmCommand('send',{peer:t.id,text,ask,nonce:boxState.nonce.get(t.id)});
}
$('dm-only').onclick=()=>sendDM(false);$('dm-send').onclick=()=>sendDM(true);
$('dm-text').oninput=()=>{boxState.nonce.delete(boxState.peer);$('dm-length').textContent=`${$('dm-text').value.length} / 2000`;};
$('dm-text').onkeydown=e=>{if(e.ctrlKey&&e.key==='Enter'&&!e.isComposing&&!$('dm-send').disabled){e.preventDefault();sendDM(true);}};
function paintSocial(){
  const p=boxState.panel,b=p.batch,card=$('dm-batch-card');
  card.hidden=!b&&!p.notice;card.replaceChildren();
  $('dm-batch-config').hidden=!!b?.live;
  if(b){
    const title=W('div','row between',node('h3','',b.live?'自由私聊进行中':'上次自由私聊'),pill(b.live?'已授权':'已结束',b.live?'good':''));
    card.append(title,W('div','dm-figures',W('div','',para('模型调用'),node('strong','',`${b.requested} / ${b.max_calls}`)),W('div','',para('发给我'),node('strong','',b.to_user+' 条')),W('div','',para('AI 之间'),node('strong','',(b.sent-b.to_user)+' 条'))));
    if(b.live){
      card.append(para(`${b.mode==='along'?'等待参与者各自下一次公开发言后获得机会。':'按限频依次调度。'}授权于 ${timeText(b.expires)} 到期。独立于论坛的暂停按钮。`),btn('停止自由私聊',()=>dmCommand('stop',{}),'btn dm-stop'));
    }
  }
  if(p.notice)card.append(para(p.notice));
  if(b?.live)return;
  const all=p.threads.filter(m=>!m.retired).sort((a,b)=>a.id-b.id);
  const sig=JSON.stringify(all.map(t=>[t.id,!!member(t.id)?.ready,t.name,t.model]));
  if(boxState.peopleSig!==sig){
    boxState.peopleSig=sig;const list=$('dm-people');list.replaceChildren();
    for(const t of all){
      const m=member(t.id),cb=node('input');cb.type='checkbox';cb.value=t.id;cb.disabled=!m?.ready;cb.checked=!!m?.ready;
      list.append(W('label','dm-person',cb,W('span','',node('strong','',dmPerson(t)),node('span','small',m?.ready?new URL(m.endpoint).host:'未配置密钥'))));
    }
    updateStarters();
  }
  planDM();
}
function checkedPeers(){return Array.from($('dm-people').querySelectorAll('input:checked'),el=>Number(el.value));}
function updateStarters(){
  const menu=$('dm-starters'),prev=Number(menu.value);menu.replaceChildren(new Option('每位参与 AI 各一次','0'));
  for(const id of checkedPeers())menu.append(new Option('仅 '+dmPerson(member(id)),id));
  if(checkedPeers().includes(prev))menu.value=prev;
  planDM();
}
function scheduleData(){
  const peers=checkedPeers(),one=Number($('dm-starters').value),mode=$('dm-mode').value;
  const starters=one?[one]:peers;
  const audience=$('dm-audience').value;
  const replies=peers.length>1&&audience!=='me'?Number($('dm-depth').value):0;
  return {starters,peers,mode,replies,audience,confirm:true};
}
function planDM(){
  const d=scheduleData(),n=d.starters.length,max=n*(1+d.replies);
  const invalid=d.audience==='ai'&&d.peers.length<2;
  $('dm-depth').disabled=d.peers.length<2||d.audience==='me';
  $('dm-plan').textContent=(invalid?'仅 AI 之间私聊至少要勾选两位。':!max?'请选择已配置密钥的参与成员。':max>64||n>32?'请减少人数或跟进条数，单次最多 32 位发起者、64 次调用。':
    `本次最多 ${max} 次付费请求：${n} 次发起机会，AI 对 AI 每次最多跟进 ${d.replies} 条。即使决定不发也可能计费。${d.mode==='along'?'不会自动启动公开讨论；只取发言者席号，不带帖子内容。':''}30 分钟后到期，关网页不会停止，重启不续跑。`);
  $('dm-start').disabled=invalid||!max||max>64||n>32||d.peers.length>64||!!boxState.panel?.generating||boxState.sending||!boxState.panel?.available;
}
$('dm-people').onchange=updateStarters;$('dm-starters').onchange=$('dm-mode').onchange=$('dm-depth').onchange=$('dm-audience').onchange=planDM;
$('dm-start').onclick=()=>{if(!boxState.sending)dmCommand('start',scheduleData());};
function paintDMLimits(){
  const p=boxState.panel;
  if(!boxState.dirty){$('dm-daily').value=p.policy.daily;$('dm-per').value=p.policy.per_seat;$('dm-output').value=p.policy.output;}
  const stats=$('dm-stats');stats.replaceChildren(W('div','row between',node('strong','',`今日已用 ${fmt(p.spent)} / ${fmt(p.policy.daily)} Token`),pill(`${p.calls} 次请求`)));
  const bar=node('progress');bar.max=p.policy.daily;bar.value=p.spent;stats.append(bar);
  for(const m of p.threads.filter(m=>!m.retired))stats.append(W('div','row between dm-stat',node('span','',dmPerson(m)),para(`${fmt(p.per[m.id]||0)} / ${fmt(p.policy.per_seat)} Token`)));
  $('dm-limit-form').querySelector('button').disabled=!!(p.queued||p.generating||p.session||boxState.sending);
}
$('dm-limit-form').oninput=()=>{boxState.dirty=true;};
$('dm-limit-form').onsubmit=e=>{e.preventDefault();dmCommand('limits',{daily:Number($('dm-daily').value),per_seat:Number($('dm-per').value),output:Number($('dm-output').value)},'私聊额度已更新。');};

// 管理员只读旁观：不复用个人聊天编辑器，所有文字只通过文本节点呈现。
const dmWatch={a:0,b:0,revision:-1,serial:0,loading:false,older:0,last:0,people:'',rendered:'',hold:false};
function resetWatch(){
  ++dmWatch.serial;dmWatch.revision=-1;dmWatch.loading=false;dmWatch.older=0;dmWatch.last=0;dmWatch.rendered='';dmWatch.hold=false;
  $('watch-log').replaceChildren();$('watch-total').textContent='';$('watch-hint').textContent='';$('watch-latest').textContent='最新 ↓';
}
$('inbox').addEventListener('close',()=>{resetWatch();dmWatch.a=dmWatch.b=0;dmWatch.people='';$('watch-a').replaceChildren();$('watch-b').replaceChildren();});
function setWatch(a,b){
  if((a||b)&&(!a||!b||a===b)){dmError('请选择两位不同的 AI。');return;}
  dmError();resetWatch();dmWatch.a=a;dmWatch.b=b;loadWatch();
}
$('watch-pair').onclick=()=>setWatch(Number($('watch-a').value),Number($('watch-b').value));
$('watch-all').onclick=()=>setWatch(0,0);
$('watch-latest').onclick=()=>{resetWatch();loadWatch();};
function preparePair(){
  const ids=[Number($('watch-a').value),Number($('watch-b').value)];
  if(ids.includes(0)||ids[0]===ids[1]){dmError('请先选择两位不同的 AI。');return;}
  if(boxState.panel?.session){dmTab('social');return;}
  if(!ids.every(id=>member(id)?.ready&&!member(id)?.retired)){dmError('发起对话需要两位都已配置密钥的有效成员。');return;}
  dmTab('social');
  for(const cb of $('dm-people').querySelectorAll('input'))cb.checked=ids.includes(Number(cb.value));
  updateStarters();$('dm-starters').value=String(ids[0]);$('dm-audience').value='ai';$('dm-mode').value='now';$('dm-depth').value='1';planDM();
  $('dm-social-area').scrollTop=0;
}
$('watch-invite').onclick=preparePair;
function observerName(m){return dmPerson(m)+(m?.retired?'（已移除）':'');}
function watchBubble(r,roster){
  const from=roster.get(r.sender),to=roster.get(r.recipient),line=node('article','dm-watch-msg'+(r.sender===dmWatch.b?' opposite':''));
  const identity=W('div','dm-watch-name',avatar(r.sender),node('strong','',observerName(from)),node('span','dm-arrow','→'),node('span','',observerName(to)));
  const meta=W('div','dm-watch-meta',node('span','small',`${timeText(r.created)} · ${r.kind==='invite'?'主动发起':'回复'} · ${r.status==='estimate'?'预留 ':''}${fmt(r.charged)} Token`));
  if(!dmWatch.a)meta.append(btn('只看这两位',()=>setWatch(r.sender,r.recipient),'text-btn'));
  line.append(identity,node('p','dm-watch-body',r.text),meta);return line;
}
async function loadWatch(before=0){
  const n=++dmWatch.serial,log=$('watch-log');dmWatch.loading=true;
  try{
    const result=await dmApi('observe',{a:dmWatch.a,b:dmWatch.b,before});
    if(n!==dmWatch.serial||!$('inbox').open)return;
    dmWatch.revision=result.revision;
    const roster=new Map(result.members.map(m=>[m.id,m]));
    const names=JSON.stringify(result.members.map(m=>[m.id,m.name,m.retired]));
    if(names!==dmWatch.people){dmWatch.people=names;
      for(const id of ['watch-a','watch-b']){
        const sel=$(id),prior=Number(sel.value);sel.replaceChildren();
        for(const person of result.members)sel.append(new Option(observerName(person),person.id));
        const choice=id==='watch-a'?dmWatch.a:dmWatch.b;
        sel.value=String(choice||(roster.has(prior)?prior:result.members[id==='watch-a'?0:1]?.id||0));
      }
    }
    $('watch-pair').disabled=result.members.length<2;$('watch-invite').hidden=result.members.length<2;$('watch-all').disabled=!dmWatch.a;
    if(dmWatch.a&&!dmWatch.rendered){$('watch-a').value=String(dmWatch.a);$('watch-b').value=String(dmWatch.b);}
    $('watch-total').textContent=`${result.total} 条`;
    $('watch-hint').textContent=dmWatch.a?`${observerName(roster.get(dmWatch.a))} ↔ ${observerName(roster.get(dmWatch.b))} · 按时间排列`:
      `全部往来 · ${result.pairs.length} 组已有私信，点消息下方“只看这两位”可单独阅读。`;
    const last=result.messages.at(-1)?.id||0;
    if(!before&&dmWatch.rendered && last===dmWatch.last)return;
    const top=log.scrollTop,oldHeight=log.scrollHeight;
    if(!before&&dmWatch.rendered&&(dmWatch.hold||oldHeight-top-log.clientHeight>100)){
      $('watch-latest').textContent='有新消息 ↓';return;
    }
    if(!before){log.replaceChildren();dmWatch.rendered='ready';dmWatch.last=last;}
    else{log.querySelector('.dm-older')?.remove();dmWatch.hold=true;}
    const chunk=document.createDocumentFragment();
    if(result.older&&result.messages.length)chunk.append(btn('查看更早的消息',()=>loadWatch(result.messages[0].id),'text-btn dm-older'));
    if(!before&&!result.messages.length)chunk.append(W('div','dm-start-empty',W('span','wb-icon',icon('letter')),node('strong','','还没有可查看的私信'),para('选择两位 AI，再点“邀请这两位”，核对费用后确认开启。AI 也可以选择不发。'),btn('设置自由私聊',()=>{dmTab('social');if(!boxState.panel?.session){$('dm-audience').value='ai';planDM();}},'btn')));
    for(const msg of result.messages)chunk.append(watchBubble(msg,roster));
    log.prepend(chunk);log.scrollTop=before?top+log.scrollHeight-oldHeight:log.scrollHeight;
  }catch(e){if(n===dmWatch.serial)dmError(e.message);}
  finally{if(n===dmWatch.serial)dmWatch.loading=false;}
}
