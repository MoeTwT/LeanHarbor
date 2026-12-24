'use strict';
const $ = id => document.getElementById(id);
const icons = {
  plus: 'M12 5v14M5 12h14', close: 'M5 5l14 14M5 19L19 5',
  arrow: 'M4 12h16m-6-6 6 6-6 6', logout: 'M10 4H4v16h6M8 12h13m-5-5 5 5-5 5',
  repo: 'M19 17H7a3 3 0 0 0 0 6h12V2H7a3 3 0 0 0-3 3v15M9 6h6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  branch: 'M6 3v14m0-2c0-6 12-1 12-8M9 19a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  check: 'm5 12 5 5L20 7', pass:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',
  fail:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v6m0 4v-.5',
  running:'M3 12h4l3-9 4 18 3-9h4',
  play:'M6 4v16l13-8z', pause:'M8 5v14m8-14v14',
  settings:'M3 7h4m6 0h8M3 17h8m6 0h4M13 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0M17 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  copy:'M9 9h12v12H9zM5 15H3V3h12v2', filter:'M3 5h18l-7 8v6l-4 2v-8z',
  down:'M12 3v13m-6-6 6 6 6-6M5 21h14', download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  commit:'M2 12h5m10 0h5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2'
};
const icon = name => '<svg width="17" height="17" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="none" aria-hidden="true"><path d="'+icons[name]+'"/></svg>';
document.querySelectorAll('[data-icon]').forEach(el => el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));
const esc = text => String(text).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const names = {PASS:'已通过',FAIL:'验证失败',RUNNING:'验证中',PAUSED:'已暂停',ERROR:'同步失败',STALE:'同步超时',PENDING:'排队中',WAIT:'等待同步'};
const stages = [['checkout','检出代码'],['toolchain','Lean 环境'],['cache','依赖检查'],['targets','检查目标'],['build','构建验证']];
const problem = p => ['FAIL','ERROR','STALE'].includes(p.state);
const badge = p => '<span class="badge '+esc(p.state)+'"><i></i>'+esc(names[p.state] || '未知')+'</span>';
const short = sha => sha ? sha.slice(0,8) : '—';
const fmt = sec => new Date(sec*1000).toLocaleTimeString('zh-CN',{hour12:false});
const elapsed = sec => sec < 60 ? sec+' 秒' : Math.floor(sec/60)+' 分 '+sec%60+' 秒';
let rows=[], selected='', timer, sequence=0, editing='', toastTimer, raw='', rendered=null;
const current = () => rows.find(p=>p.id===selected);
const toggle = (el,on) => el.setAttribute('aria-pressed',String(on));
const pressed = el => el.getAttribute('aria-pressed')==='true';
function toast(text) {
  $('toast').textContent=text; $('toast').hidden=false;
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,2800);
}
function lock(message='') {
  clearTimeout(timer); sequence++; $('login').hidden=false; $('session').hidden=true;
  document.querySelector('main').hidden=true; $('editor').close(); $('loginError').textContent=message;
  rows=[]; selected=''; raw=''; rendered=null; $('logs').textContent='';
}
async function post(action, data={}) {
  const res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-LeanHarbor':'1'},body:JSON.stringify(data)});
  const result=await res.json();
  if(res.status===401 && action!=='login') lock('登录已过期，请重新登录');
  if(!res.ok) throw Error(result.error || '请求失败，请重试');
  return result;
}
async function refresh() {
  clearTimeout(timer);
  const seq=++sequence, id=selected;
  try {
    const res=await fetch('/api/state?id='+encodeURIComponent(id),{signal:AbortSignal.timeout(10000)});
    const data=await res.json();
    if(seq!==sequence) return;
    if(!res.ok) return lock(data.error);
    $('login').hidden=true; $('session').hidden=false; document.querySelector('main').hidden=false;
    $('online').innerHTML='<i></i> 实时更新'; $('online').className='';
    rows=data.projects;
    if(rows.length && !current()) { select(rows[0].id); return; }
    $('updated').textContent='每 2 秒刷新 · 更新于 '+fmt(data.now);
    $('empty').hidden=!!rows.length; $('layout').hidden=!rows.length;
    renderSummary(); renderList();
    if(current()) renderDetail(current(),data);
  } catch(e) {
    if(seq!==sequence) return;
    $('online').textContent='连接中断 · 正在重试'; $('online').className='danger';
    $('updated').textContent='连接中断，当前为上次获取的结果';
    if(document.querySelector('main').hidden) $('login').hidden=false;
  } finally {
    if(seq===sequence) timer=setTimeout(refresh,2000);
  }
}
function select(id) {
  selected=id; rendered=null; raw=''; $('logs').textContent='读取日志…';
  toggle($('errors'),false); toggle($('follow'),true);
  if(current()) {
    renderList();
    renderDetail(current(),{log:'',now:Math.floor(Date.now()/1000)});
  }
  refresh();
}
function renderSummary() {
  const items=[['repo','仓库分支',rows.length],['running','验证中',rows.filter(p=>p.state==='RUNNING').length],
    ['pass','已通过',rows.filter(p=>p.state==='PASS').length],['fail','需要处理',rows.filter(problem).length]];
  $('summary').innerHTML=items.map(([key,label,n])=>'<div><span class="tile '+key+'">'+icon(key)+'</span><section>'+label+'<b>'+n+'</b></section></div>').join('');
}
function renderList() {
  const query=$('search').value.trim().toLowerCase();
  const list=rows.filter(p=>(p.repo+' '+p.branch).toLowerCase().includes(query));
  $('count').textContent=rows.length;
  const html=list.map(p=>'<button class="repoItem '+(p.id===selected?'active':'')+'" data-id="'+esc(p.id)+'"><div><strong>'+esc(p.repo)+'</strong>'+badge(p)+'</div><small>'+icon('branch')+esc(p.branch)+'<code>'+esc(short(p.source.sha))+'</code></small></button>').join('');
  if($('repos').innerHTML!==html) $('repos').innerHTML=html||'<p>没有匹配的仓库</p>';
}
function renderDetail(p,data) {
  const r=p.result, s=p.source;
  $('info').innerHTML='<h2>'+esc(p.repo)+'</h2>'+badge(p);
  $('meta').innerHTML='<span>'+icon('branch')+esc(p.branch)+'</span><code>'+icon('commit')+esc(short(s.sha))+'</code><span>'+icon('clock')+(s.timestamp?'同步检查 '+fmt(s.timestamp):'尚未同步')+'</span>';
  $('pause').innerHTML=icon(p.paused?'play':'pause')+(p.paused?'恢复监控':'暂停监控');
  $('run').disabled=p.paused||p.state==='RUNNING';
  const relevant=['RUNNING','FAIL','PASS'].includes(p.state);
  const flow=stages.filter(([key])=>!(key==='targets' && p.targets) && !(key==='cache' && p.mathlib_cache==='no'));
  const at=p.state==='PASS'?flow.length:relevant?flow.findIndex(([k])=>k===r.stage):-1;
  $('stages').innerHTML=flow.map(([key,name],i)=>{
    const phase=i<at?'complete':i===at?(problem(p)?'failed':'busy'):'';
    return '<div class="'+phase+'"><span>'+(i<at?icon('check'):phase==='failed'?icon('close'):i+1)+'</span>'+name+'</div>';
  }).join('');
  const previous=data.log && !relevant ? '上一轮验证日志 · '+short(r.sha)+'\n' : '';
  raw=((s.message?'ERROR  '+s.message+'\n\n':'')+previous+data.log).replace(/\x1b\[[0-9;?]*[a-zA-Z]/g,'').replace(/\r\n?/g,'\n');
  const progress=[...raw.matchAll(/\[(\d+)\/(\d+)\]/g)].pop();
  const duration=relevant&&r.started ? elapsed(Math.max(0,(p.state==='RUNNING'?data.now:r.timestamp)-r.started)):'';
  $('duration').textContent=(p.state==='RUNNING'&&progress?'Lake '+progress[1]+'/'+progress[2]+' · ':'')+duration;
  $('logsha').textContent=r.sha?'日志提交 '+short(r.sha)+' · 第 '+r.attempt+' 次验证':'暂无验证记录';
  if(raw!==rendered) renderLogs();
  if(s.message && pressed($('follow'))) $('terminal').scrollTop=0;
}
function renderLogs() {
  rendered=raw;
  const lines=raw.split('\n'), only=pressed($('errors'));
  const isError=t=>/(\berror\b|\bfail(ed|ure)?\b|^✖|fatal:|\bexception\b)/i.test(t);
  const isWarning=t=>/warning:|sorry|^⚠/i.test(t);
  let context=-1;
  const content=lines.map((line,i)=>{
    const kind=isError(line)?'bad':isWarning(line)?'warn':/^(PASS|✔|Build completed)/.test(line)?'good':line.startsWith('$')?'cmd':'';
    if(kind==='bad'||kind==='warn') context=i+6;
    if(only&&i>context) return '';
    return '<span class="'+kind+'">'+esc(line)+'</span>\n';
  }).join('');
  $('logs').innerHTML=content.trim()?content:only?'当前日志没有错误或警告':'等待验证日志…';
  if(pressed($('follow'))) $('terminal').scrollTop=$('terminal').scrollHeight;
}
async function mutate(action,data) {
  const result=await post(action,data);
  $('editor').close(); $('search').value='';
  select(action==='remove'?'':result.id);
  toast(({add:'仓库已添加',edit:'设置已保存',pause:'已暂停后续任务',resume:'已恢复监控',remove:'已移除仓库',run:'已请求同步并重新验证'})[action]);
}
function editor(p) {
  editing=p?.id||''; $('settings').reset(); $('formError').textContent='';
  $('formTitle').textContent=p?'编辑仓库':'添加仓库'; $('remove').hidden=!p;
  if(p) for(const el of $('settings').elements) if(el.name) el.value=p[el.name];
  $('editor').showModal();
}
$('settings').onsubmit=async e=>{
  e.preventDefault(); const data=Object.fromEntries(new FormData(e.target));
  data.repo=data.repo.trim().replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/,'');
  try {await mutate(editing?'edit':'add',{...data,id:editing});}
  catch(err){$('formError').textContent=err.message;}
};
$('signin').onsubmit=async e=>{
  e.preventDefault();
  try {await post('login',{password:e.target.password.value});e.target.reset();refresh();}
  catch(err){$('loginError').textContent=err.message;}
};
$('exit').onclick=async()=>{try{await post('logout');location.reload();}catch(e){toast(e.message);}};
$('search').oninput=renderList;
$('repos').onclick=e=>{const b=e.target.closest('button');if(b) select(b.dataset.id);};
$('start').onclick=$('add').onclick=()=>editor();
$('edit').onclick=()=>editor(current());
document.querySelectorAll('.close').forEach(btn=>btn.onclick=()=>$('editor').close());
$('remove').onclick=()=>{if(confirm('移除这个仓库的监控？正在运行的验证会完成，本地缓存和远程仓库将保留。')) mutate('remove',{id:editing}).catch(e=>toast(e.message));};
$('pause').onclick=()=>mutate(current().paused?'resume':'pause',{id:selected}).catch(e=>toast(e.message));
$('run').onclick=()=>mutate('run',{id:selected}).catch(e=>toast(e.message));
$('errors').onclick=()=>{toggle($('errors'),!pressed($('errors')));renderLogs();};
$('follow').onclick=()=>{toggle($('follow'),!pressed($('follow')));renderLogs();};
$('copy').onclick=async()=>{
  try {
    const text=$('logs').innerText;
    if(navigator.clipboard) await navigator.clipboard.writeText(text);
    else {
      const sel=getSelection();sel.selectAllChildren($('logs'));
      if(!document.execCommand('copy')) throw Error();
      sel.removeAllRanges();
    }
    toast('日志已复制');
  }catch{toast('无法复制，请下载日志');}
};
$('download').onclick=()=>{
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([raw],{type:'text/plain'}));
  link.download=current().repo.replace('/','-')+'-'+short(current().result.sha)+'.log';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);
};
refresh();
