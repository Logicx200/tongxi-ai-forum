'use strict';
// 所有材料仅在用户选择文件或粘贴文本后读入。临时预览不进 localStorage 或聊天请求。
const fileLimit=5*1024*1024, charLimit=120000, maxDocs=3;
const extAllowed=/\.(txt|md|markdown|csv|tsv|json|jsonl|log|docx|pptx|xlsx|pdf)$/i;
let materialDraft=[], fileEpoch=0, planEpoch=0, fileBusy=false, fileTimer=0, planReady=false, noteCount=0, readingEpoch=0;
function charsOf(s){return Array.from(s).length;}
function payloadFiles(){return materialDraft.map(doc=>({name:doc.name,text:doc.input.value.trim()}));}
function resetMaterials(){
  ++fileEpoch;++planEpoch;clearTimeout(fileTimer);fileBusy=false;noteCount=0;materialDraft=[];
  $('file-input').value='';$('file-cards').replaceChildren();$('file-error').textContent='';$('file-status').textContent='';
  $('file-policy').value='once';$('file-drop').classList.remove('over');refreshPlan();
}
function fileButtons(){
  const full=materialDraft.length>=maxDocs;
  $('paste-doc').disabled=$('file-drop').disabled=fileBusy||full;
  $('file-drop').hidden=full;$('files-count').textContent=materialDraft.length?`${materialDraft.length} / ${maxDocs}`:'可选';
}
function refreshPlan(){
  clearTimeout(fileTimer);const n=++planEpoch;planReady=false;fileButtons();
  $('material-options').hidden=!materialDraft.length;
  $('share-files').checked=false;
  if(!materialDraft.length){$('file-plan').textContent='';return;}
  const docs=payloadFiles();
  const count=docs.reduce((sum,d)=>sum+charsOf(d.text),0);
  const plan=$('file-plan');plan.classList.remove('warn');
  if(count>charLimit||docs.some(d=>!d.text)){
    plan.classList.add('warn');plan.textContent=count>charLimit?'材料合计超过 12 万字。请删减后再创建。':'请填入附件文字，或移除空附件。';return;
  }
  plan.textContent=`共 ${fmt(count)} 字 · 正在本地计算分段…`;
  fileTimer=setTimeout(async()=>{
    try{
      const r=await api('attachment_plan',{attachments:docs,attachment_mode:$('file-policy').value});
      if(n!==planEpoch)return;
      const info=r.materials;
      const how=info.parts===1?(info.mode==='once'?'每位 AI 首次发言时附上一次。':'每次发言都附上。'):
        `各 AI 每次最多收到一段，${info.mode==='once'?'全部发完后不再重复。':'发完后从头循环。'}`;
      const rounds=info.parts>1?`每位 AI 至少发言 ${info.parts} 次才能接收全部材料。`:'';
      plan.textContent=`合计 ${fmt(info.chars)} 字 · ${info.parts} 段。${how}${rounds}不额外调用 AI。额度不足时会跳过材料。`;
      planReady=true;
    }catch(err){if(n===planEpoch){plan.classList.add('warn');plan.textContent=err.message;}}
  },260);
}
function addDoc(doc){
  const panel=node('details','file-card'),head=node('summary'),title=node('span','file-name',doc.name),count=node('span','small');
  const inside=node('div','doc-edit'), label=node('label','','文字预览 · 可直接修改或删减');
  const input=node('textarea');input.rows=5;input.spellcheck=false;input.value=doc.text;input.placeholder='在这里粘贴要发给本帖 AI 的内容…';
  const row={name:doc.name,input};
  function update(){count.textContent=`${fmt(charsOf(input.value.trim()))} 字`;}
  input.oninput=()=>{update();refreshPlan();};update();
  const remove=button('text-btn danger','移除附件',()=>{materialDraft=materialDraft.filter(d=>d!==row);panel.remove();$('file-error').textContent='';refreshPlan();});
  const top=node('div','row between');top.append(node('span','small',doc.note||'以下文字按原样分享。'),remove);
  title.title=doc.name;head.append(icon('paperclip'),title,count);label.append(input);inside.append(top,label);panel.append(head,inside);panel.open=true;
  materialDraft.push(row);$('file-cards').append(panel);refreshPlan();return input;
}
async function readChosen(files){
  if(fileBusy||!files.length||editingTopic)return;
  const epoch=fileEpoch;
  $('file-error').textContent='';
  if(files.length+materialDraft.length>maxDocs){$('file-error').textContent='本帖最多 3 个附件，请减少选择数量。';return;}
  fileBusy=true;fileButtons();const errors=[];
  try{
    for(const f of files){
      if(epoch!==fileEpoch)return;
      $('file-status').textContent=`本机提取中：${f.name}`;
      try{
        if(!extAllowed.test(f.name))throw Error('暂不支持此文件格式。扫描件或图片请先提取文字。');
        if(!f.size||f.size>fileLimit)throw Error('文件为空或大于 5 MiB。');
        const res=await fetch('/api/extract',{method:'POST',cache:'no-store',headers:{'X-Tongxi':'local-ui','Content-Type':'application/octet-stream','X-Tongxi-Filename':encodeURIComponent(f.name)},body:f});
        const d=await res.json();if(epoch!==fileEpoch)return;
        if(!res.ok)throw Error(d.error||'本机读取失败。');
        addDoc(d);
      }catch(e){errors.push(`${f.name}：${e.message}`);}
    }
  }finally{
    if(epoch===fileEpoch){fileBusy=false;$('file-status').textContent='';$('file-error').textContent=errors.join('\n');fileButtons();}
  }
}
function approvedFiles(){
  if(fileBusy)throw Error('附件正在提取，请稍候。');
  if(!materialDraft.length)return {};
  if(!planReady){$('file-plan').scrollIntoView({block:'center'});throw Error('请先处理附件提示，等待本地分段完成。');}
  if(!$('share-files').checked){$('share-files').focus();throw Error('请核对预览并勾选附件分享确认。');}
  return {attachments:payloadFiles(),attachment_mode:$('file-policy').value,share_attachments:true};
}
$('file-drop').onclick=()=>$('file-input').click();
$('file-input').onchange=e=>{const files=Array.from(e.target.files);e.target.value='';readChosen(files);};
$('paste-doc').onclick=()=>{
  if(fileBusy||materialDraft.length>=maxDocs)return;
  const input=addDoc({name:`补充材料-${++noteCount}.txt`,text:'',note:'仅粘贴需要讨论的文字。'});input.focus();
};
$('file-policy').onchange=refreshPlan;
$('new-topic').addEventListener('close',resetMaterials);
for(const type of ['dragover','drop'])document.addEventListener(type,e=>{
  if(e.dataTransfer?.types.includes('Files'))e.preventDefault();
});
const dropZone=$('file-drop');
dropZone.addEventListener('dragover',e=>{e.preventDefault();dropZone.classList.add('over');});
dropZone.addEventListener('dragleave',()=>dropZone.classList.remove('over'));
dropZone.addEventListener('drop',e=>{e.preventDefault();dropZone.classList.remove('over');readChosen(Array.from(e.dataTransfer.files));});

function showMaterialsHeader(t){
  const a=t.materials;$('materials-open').hidden=!a;
  $('materials-label').textContent=a?`本帖附件 ${a.files} 份 · ${fmt(a.chars)} 字 · ${a.parts} 段`:'';
}
function progressLabel(t,m){
  const sent=m.material_sent||0, a=t.materials;
  if(a.mode==='loop')return `附件 · 已发送 ${sent} 次${a.parts>1?` · 下次第 ${sent%a.parts+1} 段`:''}`;
  return `附件 · 已发送 ${Math.min(sent,a.parts)} / ${a.parts} 段`;
}
function materialWarning(t){
  const a=t?.materials;
  if(!a)return '';
  const repeat=a.mode==='once'?'每位 AI 分段提供一遍，已发完的不重复。':'每次调用都将尽量附上材料，多段循环。';
  return `\n\n附件：${a.files} 份，共 ${fmt(a.chars)} 字、${a.parts} 段。${repeat}文件名和文字可能发往对应服务商，增加输入用量；单次最多一段。`;
}
function materialStamp(t,p){
  const sent=p.material_note==='sent',summary={done:'本席材料已发完',closing:'收尾未附材料',budget:'余额不足，未附材料'};
  const label=sent?`已附材料 · 第 ${p.material_part}/${t.materials.parts} 段`:summary[p.material_note];
  const b=button('text-btn material-stamp',label||'查看附件',()=>openMaterials(p.material_part||0));b.prepend(icon('paperclip'));
  if(!sent)b.classList.add('muted');return b;
}
async function openMaterials(part=0){
  const t=current(),a=t.materials;if(!a)return;
  const ticket=++readingEpoch;
  $('reading-title').textContent=part?`本帖附件 · 第 ${part} 段`:'本帖附件';
  $('reading-meta').textContent=`${t.title} · ${a.files} 份 · ${fmt(a.chars)} 字 · ${a.parts} 段 · ${a.mode==='once'?'每位 AI 发送一遍':'循环提供'}`;
  $('reading-list').replaceChildren(node('p','small','加载本地副本…'));
  $('reading-members').replaceChildren();
  for(const mid of t.seats){
    const m=topicMember(mid,t),row=node('div','row between read-person');
    row.append(displayName(m),node('span','small',progressLabel(t,m)));$('reading-members').append(row);
  }
  $('reading-dialog').showModal();
  try{
    const response=await api('documents',{id:t.id,part});if(ticket!==readingEpoch||!$('reading-dialog').open)return;
    const list=$('reading-list');list.replaceChildren();
    if(part)list.append(button('text-btn read-everything','查看本帖全部材料',()=>{$('reading-dialog').close();openMaterials(0);}));
    for(const doc of response.attachments){
      const panel=node('details','read-doc'),header=node('summary');
      header.append(icon('paperclip'),node('span','file-name',`[${doc.ref}] ${doc.name}`),node('span','small',`${fmt(charsOf(doc.text))} 字`));
      panel.append(header,node('div','file-copy',doc.text));panel.open=true;list.append(panel);
    }
  }catch(e){if(ticket===readingEpoch)$('reading-list').replaceChildren(node('p','form-error',e.message));}
}
$('reading-dialog').addEventListener('close',()=>{if(!$('reading-dialog').open){++readingEpoch;$('reading-list').replaceChildren();$('reading-members').replaceChildren();}});
$('materials-open').onclick=()=>openMaterials(0);
