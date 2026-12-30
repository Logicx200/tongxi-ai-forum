'use strict';
// 历史楼层使用发表时的署名；席位和账本与显示名无关。
function signer(id,name){
  const m=member(id);
  if(!m)return {id,name:`席位 ${id}`,model:'历史成员',pending_name:true};
  return name&&id>0?{...m,name,pending_name:false}:m;
}
function topicMember(id,t=current()){
  const m=signer(id,t.aliases?.[id]);
  // 新帖第一次发言前只显示席号；不让长期昵称看起来像已在本帖选好的名字。
  if(id>0 && !m.retired && t.naming==='topic' && !t.aliases?.[id])return {...m,name:seatLabel(m),pending_name:true};
  return m;
}
function updateNamingHint(){
  $('naming-hint').textContent=$('naming').value==='topic'?
    '每位 AI 在本帖首次发言时自取一次新名，之后所有轮次和指定回复都沿用。新开另一个帖子才重新取名。':
    '沿用成员的长期昵称。还没有昵称的 AI 会在首次发言时取名。';
}
$('naming').onchange=updateNamingHint;
function updateBudgetHint(){
  const base=Number($('output').value)||0,add=Number($('headroom').value)||0;
  let n=Math.max(8,Math.min(220,Math.floor((base-32)/3)));
  if(['high','xhigh'].includes($('effort').value)||/gemini/i.test($('model').value))n=Math.max(8,Math.floor(n*.72));
  $('effective-output').textContent=`实际请求上限 ${fmt(base+add)} Token`;
  $('length-guidance').textContent=`正文优先，建议约 ${n} 字以内。${base<384?'小预算不要求摘要。':'摘要可省略。'}由接口实际执行。`;
}
for(const id of ['output','headroom','effort','model','catalog-options']){
  $(id).addEventListener('input',updateBudgetHint);
  $(id).addEventListener('change',()=>queueMicrotask(updateBudgetHint));
}
const reasonLabels={length:'达到输出上限',stop:'正常结束',unknown:'未报告停止原因',tools:'返回工具调用',filtered:'内容被拦截',network:'请求未正常返回',error:'上游生成错误'};
function diagText(p){
  const parts=[reasonLabels[p.finish]||'旧记录无停止信息'];
  if(p.input_tokens!=null)parts.push(`输入 ${fmt(p.input_tokens)}`);
  if(p.output_tokens!=null)parts.push(`输出 ${fmt(p.output_tokens)}`);
  if(p.thought_tokens!=null)parts.push(`推理 ${fmt(p.thought_tokens)}`);
  if(p.requested)parts.push(`请求上限 ${fmt(p.requested)}`);
  return parts.join(' · ');
}
function budgetStatus(reason){
  return {closing:'已收尾',exhausted:'额度用尽',low:'余额不足',project:'工程限额'}[reason]||'已跳过';
}
function lastFailure(p){
  const d=node('details','diagnosis failure');
  d.append(node('summary','','本帖上次请求未发布'),node('p','',diagText(p)));
  if(p.finish==='length')d.append(node('p','','建议降低推理强度，或在成员设置中增加额外生成余量。'));
  return d;
}
function usageDetails(t,p,opened){
  const d=node('details','diagnosis');d.dataset.ref=`usage-${t.id}-${p.turn}`;
  d.append(node('summary','','生成详情'),node('p','',diagText(p)),
    node('p','small',p.thought_tokens==null?'接口未报告推理用量，不代表用量为零。':'推理用量可能属于已报告输出的一部分，不重复加算。'));
  if(p.work_bytes!=null)d.append(node('p','small',p.work_bytes?`附加工程资料 ${fmt(p.work_bytes)} 字节${p.work_read?' · 已发送 '+p.work_read:''}`:'本次为普通发言，预算不足或已收尾，未附工程资料。'));
  if(p.balance_before!=null){
    const phase={normal:'正常发言',reduced:'按余额缩短',closing:'最后一句'}[p.stage]||'发言';
    const after=Math.max(0,p.balance_before-p.charged);
    d.append(node('p','small',`${phase} · 调用前余 ${fmt(p.balance_before)}，结算后余 ${fmt(after)} / ${fmt(p.topic_limit)} Token`));
  }
  d.open=opened.has(d.dataset.ref);return d;
}

// 打开输入框立即请求暂停；在途回复完成后才允许用户追加楼层，不自动续跑。
let composer=null;
function syncComposer(t,run,other){
  const unavailable=!online||!!other||!!state.testing||!!t.read_only;
  $('speak').hidden=$('quick-speak').hidden=t===example||!!t.read_only;
  $('speak').disabled=$('quick-speak').disabled=unavailable;
  $('speak-label').textContent=run?'暂停并插话':'我要发言';
  $('quick-speak').textContent=run?'插话':'发言';
  if(!composer||!$('human-dialog').open)return;
  const wait=!!state.run||composer.pausing||!online||state.testing||selected!==composer.id;
  $('human-send').disabled=!!(wait||composer.sending||t.read_only);
  $('human-state').textContent=composer.sending?'正在写入本帖…':!online?'未连接本机服务，请检查启动窗口。':
    composer.pausing?'正在暂停，可以先输入…':run?.busy&&run.paused?'已停止派发，等当前 AI 返回后即可发表。':
    state.run?'讨论正在运行，请先暂停后再发表。':state.testing?'请等待测试请求结束。':'讨论已暂停，可以直接发表。';
}
async function openComposer(p=null){
  const t=current();if(!selected||t.read_only||state.run&&state.run.id!==selected)return;
  const local={id:t.id,turn:p?.turn||null,nonce:crypto.randomUUID(),pausing:true,sending:false};
  composer=local;
  $('human-title').textContent=p?'我来回复':state.run?'暂停并插话':'我要发言';
  $('human-topic').textContent=t.title;$('human-text').value='';$('human-count').textContent='0 / 2000';$('human-error').textContent='';
  $('human-quote').hidden=!p;
  if(p){$('human-target').textContent=`回复 #${two(p.turn)} · @${who(signer(p.member,p.signed_name))}`;$('human-excerpt').textContent=p.body;}
  $('human-dialog').showModal();$('human-text').focus();syncComposer(t,state.run,false);
  try{
    await api('pause',{id:t.id});
    if(composer!==local)return;
    local.pausing=false;await refresh();
  }catch(e){if(composer===local){$('human-error').textContent=e.message;$('human-state').textContent='未确认暂停，请关闭后重试。';}}
}
$('speak').onclick=$('quick-speak').onclick=()=>openComposer();
$('human-dialog').addEventListener('close',()=>{composer=null;$('human-text').value='';});
$('cancel-quote').onclick=()=>{if(composer&&!composer.sending){composer.turn=null;$('human-quote').hidden=true;}};
$('human-text').oninput=()=>{$('human-count').textContent=`${$('human-text').value.length} / 2000`;};
$('human-text').onkeydown=e=>{if(!e.isComposing&&e.ctrlKey&&e.key==='Enter'&&!$('human-send').disabled){e.preventDefault();$('human-form').requestSubmit();}};
$('human-form').onsubmit=async e=>{
  e.preventDefault();const local=composer;
  if(!local||local.sending||$('human-send').disabled)return;
  const text=$('human-text').value.trim();
  if(!text){$('human-error').textContent='请输入发言内容。';return;}
  local.sending=true;$('human-error').textContent='';syncComposer(current(),state.run,false);
  try{
    const r=await api('human',{id:local.id,text,reply_to:local.turn,nonce:local.nonce});
    if(composer!==local)return;
    $('human-dialog').close();resetView();await refresh();
    toast(`已发表 #${two(r.turn)}，讨论仍暂停。可继续讨论或指定 AI 回复。`);
    $('feed').lastElementChild?.scrollIntoView({block:'center',behavior:'smooth'});
  }catch(err){if(composer===local)$('human-error').textContent=err.message;}
  finally{local.sending=false;if(composer===local)syncComposer(current(),state.run,false);}
};
