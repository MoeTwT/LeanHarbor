'use strict';
const $ = id => document.getElementById(id);
const icons = {
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  history:'M3 4v6h6M3 10a9 9 0 1 1 2 8M12 7v5l4 2',
  refresh:'M4 4v5h5M4 9a8.5 8.5 0 0 1 15-2M20 20v-5h-5M20 15a8.5 8.5 0 0 1-15 2',
  next:'m9 6 6 6-6 6',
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
const names = {INTERRUPTED:'已中断',PASS:'已通过',FAIL:'验证失败',RUNNING:'验证中',PAUSED:'已暂停',ERROR:'同步失败',STALE:'同步超时',PENDING:'排队中',WAIT:'等待同步'};
const stages = [['checkout','检出代码'],['toolchain','Lean 环境'],['cache','依赖检查'],['targets','检查目标'],['build','构建验证'],['audit','证明审计'],['done','已完成']];
const checkProgress = stage => /^checks:(\d+\/\d+)$/.exec(stage)?.[1];
const checkLines = text => (text||'').split('\n').filter(line=>line.trim()).length;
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
  resetHistory(); $('nav').hidden=true;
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
    $('nav').hidden=false; $('login').hidden=true; $('session').hidden=false; document.querySelector('main').hidden=false;
    $('online').innerHTML='<i></i> 实时更新'; $('online').className='';
    rows=data.projects;
    if(rows.length && !current()) { select(rows[0].id); return; }
    $('updated').textContent='每 2 秒刷新 · 更新于 '+fmt(data.now);
    $('empty').hidden=!!rows.length; $('layout').hidden=!rows.length;
    renderSummary(); renderMetrics(data.metrics, data.now); renderList();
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
  if(p.has_token) $('meta').insertAdjacentHTML('beforeend','<span class="credentialStatus">已配置分支令牌</span>');
  const behind = r.sha && s.sha && r.sha!==s.sha;
  const pending = Math.max(0, (p.pending || 0) - (p.state==='RUNNING' ? 1 : 0));
  $('queue').hidden=!pending&&!behind;
  const previousLabel=p.state==='RUNNING'?'正在验证 ':'当前日志对应 ';
  $('queue').textContent=[behind?previousLabel+short(r.sha)+'，分支最新提交 '+short(s.sha):'',pending?pending+' 个提交等待验证':''].filter(Boolean).join(' · ');
  $('pause').innerHTML=icon(p.paused?'play':'pause')+(p.paused?'恢复监控':'暂停监控');
  $('run').disabled=p.paused||p.state==='RUNNING';
  const relevant=p.state==='RUNNING'||(!behind && ['FAIL','PASS'].includes(p.state));
  const flow=stages.filter(([key])=>key!=='done'
    && !(key==='targets' && p.targets) && !(key==='cache' && p.mathlib_cache==='no'));
  const checks=relevant && checkProgress(r.stage);
  if(p.checks || checks) flow.push(['checks','自定义验证']);
  const at=p.state==='PASS'?flow.length:relevant?flow.findIndex(([k])=>k===(checks?'checks':r.stage)):-1;
  $('stages').innerHTML=flow.map(([key,name],i)=>{
    const phase=i<at?'complete':i===at?(problem(p)?'failed':'busy'):'';
    return '<div class="'+phase+'"><span>'+(i<at?icon('check'):phase==='failed'?icon('close'):i+1)+'</span>'+name+'</div>';
  }).join('');
  const previous=data.log && !relevant ? '上一轮验证日志 · '+short(r.sha)+' · '+(names[r.state]||'')+'\n' : '';
  raw=((s.message?'ERROR  '+s.message+'\n\n':'')+previous+data.log).replace(/\x1b\[[0-9;?]*[a-zA-Z]/g,'').replace(/\r\n?/g,'\n');
  const progress=[...raw.slice(Math.max(0,raw.lastIndexOf('\n$ '))).matchAll(/\[(\d+)\/(\d+)\]/g)].pop();
  const duration=relevant&&r.started ? elapsed(Math.max(0,(p.state==='RUNNING'?data.now:r.timestamp)-r.started)):'';
  $('duration').textContent=(checks?'自定义验证 '+checks+' · ':p.state==='RUNNING'&&progress?'Lake '+progress[1]+'/'+progress[2]+' · ':'')+duration;
  $('logsha').textContent=r.sha?'日志提交 '+short(r.sha)+' · 第 '+r.attempt+' 次验证':'暂无验证记录';
  if(raw!==rendered) renderLogs();
  if(s.message && pressed($('follow'))) $('terminal').scrollTop=0;
}
function renderLogs() {
  rendered=raw;
  $('logs').innerHTML=logMarkup(raw,pressed($('errors')));
  if(pressed($('follow'))) $('terminal').scrollTop=$('terminal').scrollHeight;
}
function logMarkup(raw,only) {
  const lines=raw.split('\n');
  const isError=t=>/(\berror\b|\bfail(ed|ure)?\b|^✖|fatal:|\bexception\b)/i.test(t);
  const isWarning=t=>/warning:|sorry|^⚠/i.test(t);
  let context=-1;
  const content=lines.map((line,i)=>{
    const kind=isError(line)?'bad':isWarning(line)?'warn':/^(PASS|✔|Build completed)/.test(line)?'good':line.startsWith('$')?'cmd':'';
    if(kind==='bad'||kind==='warn') context=i+6;
    if(only&&i>context) return '';
    return '<span class="'+kind+'">'+esc(line)+'</span>\n';
  }).join('');
  return content.trim()?content:only?'当前日志没有错误或警告':'等待验证日志…';
}
async function mutate(action,data) {
  const result=await post(action,data);
  $('editor').close(); $('search').value='';
  select(action==='remove'?'':result.id);
  toast(({add:'仓库已添加',edit:'设置已保存',pause:'已暂停后续任务',resume:'已恢复监控',remove:'已移除仓库',run:'已请求同步并重新验证'})[action]);
}
const repoName = value => value.trim().replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/,'');
const safeTransport = location.protocol==='https:' || ['localhost','127.0.0.1','[::1]'].includes(location.hostname);
function credentialStatus() {
  const project=rows.find(p=>p.id===editing);
  const sameRepo=project?.repo.toLowerCase()===repoName($('settings').elements.repo.value).toLowerCase();
  const configured=sameRepo && project?.has_token;
  $('removeToken').hidden=!configured;
  if(!configured) $('clearToken').checked=false;
  const clear=$('clearToken').checked;
  const input=$('githubToken');
  if(clear) input.value='';
  input.disabled=clear;
  input.placeholder=configured?'留空保留，输入新令牌可替换':'github_pat_…';
  $('tokenState').textContent=clear?'待删除':input.value?'待保存':configured?'已配置':project?.has_token?'更换仓库后不沿用':'可选';
  $('tokenState').className=configured&&!clear?'credentialStatus':'';
}
function checkCount() {
  const count=checkLines($('checks').value);
  $('checkCount').textContent=count?count+' 步':'可选';
}
function validateChecks(text) {
  if(text.length>8192 || checkLines(text)>64) throw Error('自定义验证最多 64 步，合计不超过 8192 个字符。');
  if(/github_pat_|ghp_/i.test(text)) throw Error('验证步骤不能包含 GitHub 令牌。');
}
let importing=0;
$('importChecks').onclick=()=>$('checksFile').click();
$('checksFile').onchange=async e=>{
  const file=e.target.files[0];
  if(!file) return;
  e.target.value='';
  const seq=++importing;
  $('formError').textContent='';
  try {
    if(file.size>32768) throw Error('文件过大，请导入最多 8192 个字符的 UTF-8 文本。');
    const text=(await file.text()).replace(/\r\n?/g,'\n').trim();
    if(seq!==importing || !$('editor').open) return;
    if(!text || /[\u0000\ufffd]/.test(text)) throw Error('请使用非空的 UTF-8 文本文件。');
    validateChecks(text);
    if($('checks').value.trim() && !confirm('用文件内容替换当前的验证步骤？')) return;
    $('checks').value=text;
    checkCount();
    $('checks').focus();
  } catch(err) {
    if(seq===importing) $('formError').textContent=err.message;
  }
};
$('checks').oninput=checkCount;
$('settings').elements.repo.oninput=()=>{
  $('githubToken').value='';
  credentialStatus();
};
$('clearToken').onchange=$('githubToken').oninput=credentialStatus;
$('editor').onclose=()=>{
  importing++;
  $('settings').reset();
};
function editor(p) {
  editing=p?.id||''; $('settings').reset(); $('formError').textContent='';
  $('formTitle').textContent=p?'编辑仓库':'添加仓库'; $('remove').hidden=!p;
  if(p) for(const el of $('settings').elements) if(el.name) el.value=p[el.name]??'';
  $('unsafeToken').hidden=safeTransport;
  $('credentials').open=false;
  $('extraChecks').open=!!p?.checks;
  credentialStatus(); checkCount();
  $('editorFields').scrollTop=0;
  $('editor').showModal();
}
$('settings').onsubmit=async e=>{
  e.preventDefault(); const data=Object.fromEntries(new FormData(e.target));
  data.repo=repoName(data.repo);
  data.clear_token=$('clearToken').checked;
  const token=$('githubToken').value.trim();
  $('formError').textContent='';
  try {
    if([data.repo,data.branch,data.targets].some(value=>/(github_pat_|ghp_)[a-zA-Z0-9_]{20,}/.test(value)))
      throw Error('请仅在「私有仓库令牌」中填写令牌。');
    validateChecks(data.checks);
    if(token && !data.clear_token) {
      if(!/^(github_pat_|ghp_)[a-zA-Z0-9_]{20,250}$/.test(token)) throw Error('请使用 GitHub 个人访问令牌，建议创建只读的细粒度令牌。');
      if(!safeTransport && !confirm('当前 HTTP 连接未加密，网络中的其他人可能读取你的 GitHub 令牌。确定继续发送？')) return;
      data.github_token=token;
    }
    $('saveProject').disabled=true;
    $('githubToken').value='';
    credentialStatus();
    await mutate(editing?'edit':'add',{...data,id:editing});
  } catch(err) {
    $('formError').textContent=err.message+(data.github_token?' 请重新输入令牌。':'');
  } finally {
    $('saveProject').disabled=false;
  }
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

function renderMetrics(metrics, now) {
  const pending=rows.reduce((n,p)=>n+(p.paused?0:Math.max(0,(p.pending||0)-(p.state==='RUNNING'?1:0))),0);
  const queue='<span class="queueCount">'+icon('clock')+' 等待验证 <b>'+pending+'</b></span>';
  if(!metrics || now-metrics.timestamp>90) {
    $('metrics').innerHTML=queue+'<span>暂无验证节点数据</span>';
    return;
  }
  const cpu=metrics.cpu_percent;
  const bytes=n=> n>=2**40 ? (n/2**40).toFixed(1)+' TiB'
    : n>=2**30 ? (n/2**30).toFixed(1)+' GiB' : (n/2**20).toFixed(0)+' MiB';
  const meter=(name,value,label)=>'<span>'+name+'<progress aria-label="'+name+'" value="'+Math.max(0,Math.min(value||0,100))+'" max="100"></progress><b>'+label+'</b></span>';
  const usage=(name,used,total)=>meter(name,total?used/total*100:0,total?bytes(used)+' / '+bytes(total):'—');
  $('metrics').innerHTML=queue+meter('CPU',cpu,Number.isFinite(cpu)?cpu.toFixed(1)+'%':'—')+
    usage('内存',metrics.memory_used,metrics.memory_total)+usage('磁盘',metrics.disk_used,metrics.disk_total);
}

// History pagination and filters survive navigation back to the live workspace.
const PAGE_SIZE=20;
let offset=0, branches=[], historyTimer, historySeq=0, detailSeq=0, detailTimer, detailRun;
const localTime=sec=>sec?new Date(sec*1000).toLocaleString('sv-SE',{hour12:false}):'—';
function duration(ms) {
  if(!Number.isFinite(ms)) return '—';
  if(ms<1000) return ms+' 毫秒';
  if(ms<60000) return (ms/1000).toFixed(1)+' 秒';
  return elapsed(Math.floor(ms/1000));
}
function viewHistory(on) {
  $('workspace').hidden=on;
  $('history').hidden=!on;
  $('historyNav').setAttribute('aria-current',on?'page':'false');
  $('dashboardNav').setAttribute('aria-current',on?'false':'page');
  document.title=(on?'验证历史':'验证工作台')+' · LeanHarbor';
  clearTimeout(historyTimer); historySeq++;
  if(on) loadHistory();
}
function resetHistory() {
  viewHistory(false);
  $('runDetail').close();
  $('historyList').textContent='';
  historySeq++; detailSeq++;
  branches=[]; offset=0;
  setFilters();
}
function populateOptions(id,label,values,chosen) {
  const el=$(id);
  const items=[...new Set([...values,chosen].filter(Boolean))].sort();
  const options='<option value="">'+label+'</option>'+items.map(name=>'<option value="'+esc(name)+'">'+esc(name)+'</option>').join('');
  if(el.innerHTML!==options) el.innerHTML=options;
  el.value=chosen;
}
function setOptions(repo=$('repoFilter').value,branch=$('branchFilter').value) {
  populateOptions('repoFilter','全部仓库',branches.map(p=>p.repo),repo);
  populateOptions('branchFilter','全部分支',branches.filter(p=>!repo||p.repo===repo).map(p=>p.branch),branch);
}
function setFilters(project={}) {
  setOptions(project.repo||'',project.branch||'');
  $('statusFilter').value='';
  $('shaFilter').value='';
  offset=0;
}
async function getJSON(path) {
  const response=await fetch('/api/history'+path,{signal:AbortSignal.timeout(12000)});
  if(response.status===401) lock('登录已过期，请重新登录');
  const data=await response.json();
  if(!response.ok) throw Error(data.error||'无法读取记录，请稍后重试');
  return data;
}
function runRow(r) {
  const subject=r.subject||'无提交说明';
  const cause=r.state==='FAIL' && r.summary ? '<small class="cause" title="'+esc(r.summary)+'">'+esc(r.summary)+'</small>':'';
  return '<button class="runGrid historyRow" data-run="'+esc(r.id)+'">'+badge(r)+
    '<span class="runRepo"><b>'+esc(r.repo)+'</b><small>'+icon('branch')+esc(r.branch)+'</small></span>'+
    '<span class="runCommit"><span title="'+esc(subject)+'">'+esc(subject)+'</span><code>'+esc(short(r.sha))+'</code>'+cause+'</span>'+
    '<time>'+localTime(r.started)+'</time>'+
    '<span class="runTime">'+duration(r.duration_ms)+'</span><span class="runAttempt">第 '+esc(r.attempt)+' 次</span>'+icon('next')+'</button>';
}
function scheduleHistory(delay=0) {
  clearTimeout(historyTimer); historySeq++;
  offset=0; historyTimer=setTimeout(loadHistory,delay);
}
async function loadHistory() {
  clearTimeout(historyTimer);
  if($('history').hidden) return;
  const seq=++historySeq;
  let nextDelay=6000;
  try {
    const query=new URLSearchParams({limit:PAGE_SIZE,offset});
    for(const [key,id] of Object.entries({repo:'repoFilter',branch:'branchFilter',sha:'shaFilter',state:'statusFilter'})) {
      const value=$(id).value.trim();
      if(value) query.set(key,value);
    }
    if(query.has('sha')&&!/^[0-9a-f]{1,40}$/i.test(query.get('sha'))) throw Error('提交号只能包含 0–9、a–f');
    const result=await getJSON('?'+query);
    if(seq!==historySeq) return;
    const {runs,total}=result;
    if(total<=offset && offset>0) {
      offset=Math.max(0,Math.ceil(total/PAGE_SIZE)-1)*PAGE_SIZE;
      return loadHistory();
    }
    branches=[...result.branches,...rows];
    setOptions();
    $('historyError').hidden=true;
    $('historyUpdated').textContent='按开始时间倒序 · 更新于 '+fmt(Date.now()/1000);
    const content=runs.map(runRow).join('')||'<div class="noRuns">'+icon('history')+'<h2>暂无匹配的验证记录</h2><p>可以调整筛选条件，或在工作台发起一次验证。</p></div>';
    if(content!==$('historyList').innerHTML) {
      const focused=document.activeElement?.dataset?.run;
      $('historyList').innerHTML=content;
      if(focused) [...$('historyList').children].find(node=>node.dataset.run===focused)?.focus({preventScroll:true});
    }
    $('pageTotal').textContent='共 '+total+' 条记录';
    $('pageNumber').textContent=(Math.floor(offset/PAGE_SIZE)+1)+' / '+Math.max(1,Math.ceil(total/PAGE_SIZE));
    $('previousPage').disabled=offset===0;
    $('nextPage').disabled=offset+PAGE_SIZE>=total;
    if(runs.some(r=>r.state==='RUNNING')) nextDelay=2000;
  } catch(err) {
    if(seq!==historySeq) return;
    $('historyError').textContent='历史记录加载失败 · '+err.message;
    $('historyError').hidden=false;
    $('historyList').textContent='';
    $('pageTotal').textContent=''; $('pageNumber').textContent='';
    $('previousPage').disabled=$('nextPage').disabled=true;
  } finally {
    if(seq===historySeq) historyTimer=setTimeout(loadHistory,nextDelay);
  }
}
$('dashboardNav').onclick=()=>viewHistory(false);
$('historyNav').onclick=()=>viewHistory(true);
$('branchHistory').onclick=()=>{setFilters(current()); viewHistory(true);};
$('reloadHistory').onclick=loadHistory;
$('resetFilters').onclick=()=>{setFilters();scheduleHistory();};
$('repoFilter').onchange=()=>{setOptions($('repoFilter').value,'');scheduleHistory();};
$('branchFilter').onchange=$('statusFilter').onchange=()=>scheduleHistory();
$('shaFilter').oninput=()=>scheduleHistory(270);
$('previousPage').onclick=()=>{offset=Math.max(0,offset-PAGE_SIZE);loadHistory();};
$('nextPage').onclick=()=>{offset+=PAGE_SIZE;loadHistory();};

function showSection(active) {
  for(const key of ['log','diagnostics','audit']) {
    $(key+'Section').hidden=key!==active;
    toggle($(key+'Tab'),key===active);
  }
}
function historicalLog() {
  const text=String(detailRun?.log||'').replace(/\x1b\[[0-9;?]*[a-zA-Z]/g,'').replace(/\r\n?/g,'\n');
  if(text) $('historyLogs').innerHTML=logMarkup(text,pressed($('historicalErrors')));
  else $('historyLogs').textContent=detailRun?.state==='RUNNING'?'等待验证日志…':'本次验证未记录日志。';
}
function renderDiagnostics(run) {
  const items=run.diagnostics||[];
  $('diagnosticsTab').textContent='问题定位'+(items.length?' · '+items.length:'');
  $('diagnosticsSection').innerHTML=items.map(d=>
    '<article class="issue"><b class="'+(d.level==='warning'?'warning':'danger')+'">'+esc(d.level)+'</b> '+
    '<code>'+esc(d.file)+':'+esc(d.line)+':'+esc(d.column)+'</code><pre>'+esc(d.message)+'</pre></article>').join('')
    || '<p class="message">'+esc(run.summary||'没有定位到具体源码行，可查看本次验证日志。')+'</p>';
}
function checksReport(checks) {
  if(!Array.isArray(checks) || !checks.length) return '';
  const passed=checks.filter(c=>c.state==='PASS').length;
  const labels={PASS:'通过',FAIL:'失败',SKIP:'跳过'};
  return '<details class="checkReport"><summary>自定义验证 · '+passed+' / '+checks.length+' 步通过</summary>'+
    checks.map(c=>'<div><span class="badge '+esc(c.state)+'">'+esc(labels[c.state]||'未知')+'</span><code>'+
      esc(c.command)+'</code></div>').join('')+'</details>';
}
function renderAudit(audit) {
  const panel=$('auditSection');
  if(!audit) {
    panel.innerHTML=detailRun?.state==='RUNNING'?'<p class="message">验证仍在进行，结束后可查看审计报告。</p>':'<p class="message">本次验证没有审计数据，请查看验证日志。</p>';
    return;
  }
  const kernel={passed:'已通过',failed:'失败',disabled:'已关闭',unavailable:'工具不可用'};
  const list=audit.theorems||[];
  const stats=[['定理',audit.theorem_count],['未完成定理',audit.unfinished_count],['依赖公理',audit.axioms.length],['内核复检',kernel[audit.leanchecker]||'未执行']];
  panel.innerHTML='<div class="auditStats">'+stats.map(([label,n])=>'<div>'+label+'<b>'+esc(n)+'</b></div>').join('')+'</div>'+
    checksReport(audit.checks)+
    (audit.errors||[]).map(err=>'<p class="danger message">'+esc(err)+'</p>').join('')+
    ((audit.unfinished_definitions||[]).length?'<p class="danger message">未完成定义 · '+esc(audit.unfinished_definitions.join(' · '))+'</p>':'')+
    '<details class="axioms"><summary>查看公理及模块清单</summary><b>项目声明的公理</b><p>'+esc((audit.declared_axioms||[]).join(' · ')||'无')+
    '</p><b>定理依赖的公理</b><p>'+esc(audit.axioms.join(' · ')||'无')+'</p><b>已审计模块</b><p>'+esc(audit.modules.join(' · ')||'无')+'</p></details>';
  if(!list.length) return;
  panel.insertAdjacentHTML('beforeend','<h3>定理依赖图</h3><p>箭头从定理指向它所使用的定理。点击相邻节点可继续查看。</p>'+
    '<div class="graphTools"><input id="theoremQuery" type="search" placeholder="查找定理" aria-label="查找定理">'+
    '<select id="theoremChoice" aria-label="选择定理"></select><label><input id="unfinished" type="checkbox">仅未完成</label></div>'+
    '<div id="graph"></div>');
  const byName=new Map(list.map((t,index)=>[t.name,index]));
  function show(index) {
    const current=list[index];
    if(!current) { $('graph').innerHTML='<p class="message">没有匹配的定理。</p>'; return; }
    const incoming=list.filter(t=>t.dependencies.includes(current.name)).map(t=>t.name);
    const side=(label,links)=>'<div><h4>'+label+' · '+links.length+'</h4>'+
      (links.map(link=>byName.has(link)?'<button data-node="'+byName.get(link)+'">'+esc(link)+'</button>':'<span>'+esc(link)+'</span>').join('')||'<small>无</small>')+'</div>';
    $('graph').innerHTML='<div class="graphNodes">'+side('引用它的定理',incoming)+icon('arrow')+
      '<div class="selectedNode"><small>'+esc(current.module)+'</small><b>'+esc(current.name)+'</b>'+
      (current.unfinished?'<span class="danger">未完成</span>':'')+'</div>'+icon('arrow')+side('直接依赖',current.dependencies)+'</div>'+
      '<p>此定理依赖的公理 · '+esc(current.axioms.join(' · ')||'无')+'</p>';
  }
  function choices(index) {
    const q=$('theoremQuery').value.trim().toLowerCase();
    const options=list.map((t,i)=>((!$('unfinished').checked||t.unfinished)&&t.name.toLowerCase().includes(q))
      ?'<option value="'+i+'">'+esc(t.name)+(t.unfinished?' · 未完成':'')+'</option>':'').join('');
    $('theoremChoice').innerHTML=options;
    if(index!==undefined) $('theoremChoice').value=index;
    show($('theoremChoice').value);
  }
  $('graph').onclick=e=>{
    const node=e.target.closest('[data-node]');
    if(!node) return;
    $('theoremQuery').value=''; $('unfinished').checked=false;
    choices(node.dataset.node);
  };
  $('theoremChoice').onchange=()=>show($('theoremChoice').value);
  $('theoremQuery').oninput=$('unfinished').onchange=()=>choices();
  choices();
}

function renderRun(run) {
  const checks=checkProgress(run.stage);
  const stage=checks?'自定义验证 '+checks:stages.find(([id])=>id===run.stage)?.[1]||run.stage||'—';
  $('runTitle').innerHTML=esc(run.repo)+' '+badge(run);
  $('runMeta').innerHTML='<div class="subject">'+esc(run.subject||'无提交说明')+'</div>'+
    '<div class="shaLine"><span>'+icon('branch')+esc(run.branch)+'</span><code>'+esc(run.sha)+'</code></div>'+
    '<div class="timeLine"><span>开始 '+localTime(run.started)+'</span><span>结束 '+localTime(run.finished)+'</span>'+
    '<span>耗时 '+duration(run.duration_ms)+'</span><span>第 '+esc(run.attempt)+' 次验证</span><span>'+esc(stage)+'</span></div>';
  $('exportReport').disabled=false;
  $('runBody').hidden=false;
  historicalLog();
  renderDiagnostics(run);
  renderAudit(run.audit);
}
async function loadRun(id) {
  const seq=++detailSeq;
  try {
    const run=await getJSON('/'+encodeURIComponent(id));
    if(seq!==detailSeq || !$('runDetail').open) return;
    detailRun=run; $('runError').hidden=true;
    renderRun(run);
    if(run.state==='RUNNING') detailTimer=setTimeout(()=>loadRun(id),2000);
  } catch(err) {
    if(seq!==detailSeq || !$('runDetail').open) return;
    $('runError').hidden=false;
    $('runError').textContent='读取验证详情失败 · '+err.message;
  }
}
function downloadReport(data,extension,type) {
  const url=URL.createObjectURL(new Blob([data],{type}));
  const link=document.createElement('a');
  link.href=url; link.download=detailRun.repo.replace('/','-')+'-'+short(detailRun.sha)+'-'+detailRun.id+'.'+extension;
  link.click(); setTimeout(()=>URL.revokeObjectURL(url),2000);
}
$('historyList').onclick=e=>{
  const button=e.target.closest('[data-run]');
  if(!button) return;
  $('runTitle').textContent='读取验证记录…';
  $('runMeta').textContent='';
  $('runBody').hidden=true; $('runError').hidden=true;
  $('diagnosticsTab').textContent='问题定位';
  $('exportReport').disabled=true; toggle($('historicalErrors'),false);
  showSection('log'); $('runDetail').showModal(); loadRun(button.dataset.run);
};
$('closeDetail').onclick=()=>$('runDetail').close();
$('runDetail').onclose=()=>{
  clearTimeout(detailTimer); detailSeq++; detailRun=null;
  for(const id of ['runTitle','runMeta','historyLogs','diagnosticsSection','auditSection']) $(id).textContent='';
};
$('exportReport').onclick=()=>downloadReport(JSON.stringify(detailRun,null,2),'json','application/json');
$('saveLog').onclick=()=>downloadReport(detailRun.log||'','log','text/plain');
$('historicalErrors').onclick=()=>{toggle($('historicalErrors'),!pressed($('historicalErrors'))); historicalLog();};
for(const key of ['log','diagnostics','audit']) $(key+'Tab').onclick=()=>showSection(key);
refresh();
