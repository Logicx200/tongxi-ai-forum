'use strict';
// 只有用户点击才测试。后台使用固定的短消息，测试不发布、不取名、不改变成员配置。
let probePending=false, probeGeneration=0, probeDraft='', probeTotal=0, lockedWidgets=[];
function memberPayload(){
  const d={forget:$('forget').checked};
  if(currentMember)d.id=currentMember.id;
  else if(probeDraft)d.draft=probeDraft;
  for(const k of ['endpoint','key','model','param','effort'])d[k]=$(k).value.trim();
  for(const k of ['quota','output'])d[k]=Number($(k).value);
  return d;
}
function updateMemberCost(m){
  const local=m&&selected&&current().seats.includes(m.id)?`本帖使用 ${fmt(m.spent)} / ${fmt(m.topic_quota)} Token · `:'';
  $('spent').textContent=m?`${local}历史聊天 ${fmt(m.chat_history)} · 测试另计 ${fmt(m.probe_spent)} Token`:
    probeTotal?`本次测试另计 ${fmt(probeTotal)} Token，不占任何帖子额度`:'';
}
function probeNote(){
  const limit=Math.min(256,Number($('output').value)||256);
  $('test-note').textContent=`真实短请求，输出上限 ${limit} Token，可能计费。测试另计，不保存密钥或配置。`;
}
function setProbePending(on){
  probePending=on;
  $('test-label').textContent=on?'测试中…':'测试请求';
  $('probe-card').setAttribute('aria-busy',String(on));
  if(on){
    lockedWidgets=Array.from($('config').querySelectorAll('input,textarea,select,button:not([data-close])')).filter(n=>!n.disabled);
    lockedWidgets.forEach(n=>{n.disabled=true;});
  }else{
    lockedWidgets.forEach(n=>{n.disabled=false;});lockedWidgets=[];
  }
}
function resetProbe(){
  ++probeGeneration;probeDraft='';probeTotal=0;setProbePending(false);
  $('probe-result').hidden=true;$('probe-result').replaceChildren();probeNote();
}
function showProbe(kind,title,info){
  const el=$('probe-result');el.className='probe-'+kind;
  el.replaceChildren(node('strong','',title),node('p','',info));el.hidden=false;
  el.scrollIntoView({block:'nearest'});
}
function invalidateResult(){
  if(!probePending){$('probe-result').hidden=true;probeNote();}
}
for(const k of ['endpoint','key','model','effort','param','output','quota','catalog-options','forget']){
  $(k).addEventListener('input',invalidateResult);
  $(k).addEventListener('change',invalidateResult);
}
$('config').addEventListener('close',resetProbe);
$('test-request').onclick=async()=>{
  if(probePending)return;
  $('member-error').textContent='';
  const d=memberPayload();
  if(state.run){showProbe('warn','未发送','请先暂停讨论并等待当前发言结束。');return;}
  if(!d.endpoint||!d.model){showProbe('warn','未发送','请先填入接口地址并选择模型 ID。');return;}
  if(!$('member-form').reportValidity())return;
  if(d.forget||(!d.key&&!currentMember?.ready)){showProbe('warn','未发送','请填写 API Key，或取消勾选“清除密钥”。');return;}
  if(!d.key&&currentMember&&d.endpoint!==currentMember.endpoint){showProbe('warn','未发送','地址已改变，请为新地址重新填入密钥。');return;}
  if(d.key&&typedFor&&typedFor!==d.endpoint){showProbe('warn','未发送','请确认新地址后重新填入密钥。');return;}
  clearTimeout(catalogTimer);
  if($('catalog-load').disabled){showProbe('warn','未发送','正在读取模型列表，请等列表加载完成后再测。');return;}
  const ticket=++probeGeneration;
  setProbePending(true);
  showProbe('waiting','正在请求 '+d.model,'等待接口返回文字。关闭窗口不会取消已发出的请求。');
  try{
    const r=await api('test_request',d);
    if(ticket!==probeGeneration)return;
    if(!d.id && r.draft){probeDraft=r.draft;probeTotal+=r.charged;}
    const timing=r.ms<1000?`${r.ms} ms`:`${(r.ms/1000).toFixed(2)} 秒`;
    const charge=`${r.estimated?'预留记账':'接口用量'} ${fmt(r.charged)} Token`;
    const tip=r.estimated?' 未获得可靠用量，预留额不等于实际费用。':'';
    showProbe(r.ok?'ok':'error',`${r.ok?'测试成功':'测试失败'} · ${timing} · ${charge}`,r.message+tip);
    await refresh();
    if(ticket===probeGeneration)updateMemberCost(d.id?state.members.find(m=>m.id===d.id):null);
  }catch(e){
    if(ticket===probeGeneration)showProbe('warn','测试未完成',e.message);
  }finally{if(ticket===probeGeneration)setProbePending(false);}
};

// 删除行为与关闭服务、清除密钥分开；明确展示席位以及对现有帖子的影响。
$('remove-member').onclick=()=>{
  const m=currentMember;
  if(!m||probePending)return;
  if(state.run||state.testing){$('member-error').textContent='请先暂停并等待当前请求结束。';return;}
  const affected=state.topics.filter(t=>t.seats.includes(m.id));
  const readOnly=affected.filter(t=>t.seats.length<=2).length;
  const summary=affected.length?`将从 ${affected.length} 个帖子移除，${readOnly} 个帖子将因不足两位成员转为只读。`:'该成员未加入任何帖子。';
  clearTimeout(catalogTimer);
  $('confirm').classList.add('member-removal');
  confirmBox('确认删除成员',`${who(m)}\n模型：${m.model}\n\n${summary}\n\n将清除这位成员的密钥和调用配置。旧帖的署名、发言、引用和用量记录保留。此操作无法在页面撤销。`,'确认删除',async()=>{
    const r=await api('remove_member',{id:m.id,confirm:true});
    $('key').value='';resetView();await refresh();
    editMember(state.members.find(person=>person.id!==m.id)?.id||0);
    $('confirm').addEventListener('close',()=>toast(`已删除${seatLabel(m)}${r.read_only?`，${r.read_only} 个帖子仅供查看`:''}。`),{once:true});
  });
};
$('confirm').addEventListener('close',()=>{$('confirm').classList.remove('member-removal');});

// 只显示保存状态，不请求解密后的值，也不使用浏览器持久存储。
function keyLabel(m){
  return {saved:'已加密记住',temporary:'仅本次可用',locked:'密文未解锁',missing:'待填密钥'}[m?.key_state]||'待填密钥';
}
function configureVault(m){
  const locked=m?.key_state==='locked';
  $('remember').checked=locked || (state.vault_available && m?.key_state!=='temporary');
  $('forget-label').hidden=!(m?.ready||locked);
  vaultHint();
}
function vaultHint(){
  const m=currentMember, remember=$('remember'),forget=$('forget').checked,info=$('vault-info');
  const locked=m?.key_state==='locked', typed=!!$('key').value;
  const changed=!!m && $('endpoint').value.trim()!==m.endpoint;
  remember.disabled=!state.vault_available || forget || (locked&&!typed);
  let warn=false;
  if(forget){info.textContent='点击保存后，这个席位的本机密文和内存密钥都会清除。';warn=true;}
  else if(changed&&!typed&&(m.ready||locked)){info.textContent='地址变更不能沿用原密钥。若留空保存，将移除旧地址的密钥。';warn=true;}
  else if(locked&&!typed){info.textContent='当前 Windows 用户无法解锁此密钥。原密文会保留，可重新填写并保存。';warn=true;}
  else if(!state.vault_available){info.textContent='此环境不支持 Windows 加密。只能在本次运行使用，不会明文保存。';warn=true;}
  else if(!remember.checked){info.textContent=m?.key_state==='saved'?'保存后移除已存密文，仅本次运行保留密钥。':'仅本次运行有效，重启后需要重填。';warn=true;}
  else if(!typed&&m?.key_state==='saved'){info.textContent='已加密记住 · 留空不变。使用同一 Windows 账户重启时自动恢复。';}
  else{info.textContent='点击“保存成员”后由 Windows 当前用户加密保管，下次启动自动恢复。';}
  info.classList.toggle('warn',warn);
}
$('remember').addEventListener('change',vaultHint);
$('endpoint').addEventListener('change',vaultHint);
function buildBudgets(t){
  const host=$('budget-rows');host.replaceChildren();$('budget-box').open=false;
  for(const m of (t?t.seats.map(member):state.members)){
    const row=node('label','budget-row'),identity=node('span','budget-identity');
    const spent=t?m.spent:0;
    identity.append(displayName(m),node('span','small',`本帖已用 ${fmt(spent)} · 默认 ${fmt(m.quota)}${t&&m.budget_stop?' · '+budgetStatus(m.budget_stop):''}`));
    const input=node('input');input.type='number';input.min='1';input.max='100000000';input.step='1';
    input.dataset.seat=String(m.id);input.value=t?.quotas?.[m.id]??'';input.placeholder=String(m.quota);
    input.setAttribute('aria-label',seatLabel(m)+' 的本帖额度');
    row.append(identity,input);host.append(row);
  }
  syncBudgetRows();
}
function syncBudgetRows(){
  const chosen=new Set(editingTopic?editingTopic.seats:[...$('choices').querySelectorAll(':checked')].map(n=>Number(n.value)));
  for(const el of $('budget-rows').querySelectorAll('input')){
    el.disabled=el.parentElement.hidden=!chosen.has(Number(el.dataset.seat));
  }
  $('budget-count').textContent=`${chosen.size} 位 · Token`;
}
function readBudgets(){
  const quotas={};
  for(const el of $('budget-rows').querySelectorAll('input:not(:disabled)'))quotas[el.dataset.seat]=el.value?Number(el.value):null;
  return quotas;
}
$('budget-box').addEventListener('invalid',()=>{$('budget-box').open=true;},true);
