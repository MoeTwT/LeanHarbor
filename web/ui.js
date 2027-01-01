'use strict';
const $ = id => document.getElementById(id);
const icons = {
  compare:'M4 5a2 2 0 1 0 4 0a2 2 0 1 0-4 0M16 19a2 2 0 1 0 4 0a2 2 0 1 0-4 0M6 7v8q0 4 4 4h2m-3-3 3 3-3 3M18 17V9q0-4-4-4h-2m3-3-3 3 3 3',
  swap:'M4 8h16l-4-4M20 16H4l4 4',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
  queue:'M9 5h12M9 12h12M9 19h12M3 5h1m-1 7h1m-1 7h1',
  storage:'M3 13 6 4h12l3 9v7H3zM3 13h18M15 16.5h.1m2.9 0h.1',
  top:'M4 4h16M12 21V8m-6 6 6-6 6 6', up:'M12 21V4m-7 7 7-7 7 7',
  external:'M5 19 19 5M6 5h13v13',
  about:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.5',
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
const names = {
  CANCELLED:tr('已取消','Cancelled'),INTERRUPTED:tr('已中断','Interrupted'),PASS:tr('已通过','Passed'),FAIL:tr('验证失败','Failed'),
  RUNNING:tr('验证中','Running'),PAUSED:tr('已暂停','Paused'),ERROR:tr('同步失败','Sync failed'),
  STALE:tr('同步超时','Sync timeout'),PENDING:tr('排队中','Queued'),WAIT:tr('等待同步','Awaiting sync')
};
const stages = [
  ['checkout',tr('检出代码','Checkout')],['toolchain',tr('Lean 环境','Toolchain')],['cache',tr('依赖检查','Dependencies')],
  ['targets',tr('检查目标','Targets')],['build',tr('构建验证','Build')],['audit',tr('声明检查','Declarations')],
  ['replay',tr('内核复检','Replay')],['strict',tr('严格检查','Strict')],['done',tr('已完成','Done')]
];
const checkProgress = stage => /^checks:(\d+\/\d+)$/.exec(stage)?.[1];
const checkLines = text => (text||'').split('\n').filter(line=>line.trim()).length;
const checkerModes = {inherit:tr('继承容器设置','Container default'),auto:tr('自动','Auto'),yes:tr('强制开启','Required'),no:tr('关闭','Off')};
const attemptLabel = n => tr('第 '+n+' 次验证','Attempt '+n);
const problem = p => ['FAIL','ERROR','STALE'].includes(p.state);
function badge(p) {
  const manual=p.state==='WAIT' && p.source?.sha && p.queue_policy==='manual';
  const name=manual?tr('待手动验证','Manual run needed'):names[p.state];
  return '<span class="badge '+esc(p.state)+'"><i></i>'+esc(name||tr('未知','Unknown'))+'</span>';
}
const short = sha => sha ? sha.slice(0,8) : '—';
const fmt = sec => new Date(sec*1000).toLocaleTimeString(tr('zh-CN','en-GB'),{hourCycle:'h23'});
const elapsed = sec => sec >= 3600 ? Math.floor(sec/3600)+tr(' 小时 ','h ')+Math.floor(sec%3600/60)+tr(' 分 ','m ')+sec%60+tr(' 秒','s') : sec < 60 ? sec+tr(' 秒','s') : Math.floor(sec/60)+tr(' 分 ','m ')+sec%60+tr(' 秒','s');
let rows=[], selected='', timer, sequence=0, editing='', toastTimer, raw='', rendered=null;
const current = () => rows.find(p=>p.id===selected);
const toggle = (el,on) => el.setAttribute('aria-pressed',String(on));
const pressed = el => el.getAttribute('aria-pressed')==='true';
function toast(text) {
  $('toast').textContent=text; $('toast').hidden=false;
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,2800);
}
function lock(message='') {
  closeCache();
  $('queueDialog').close(); $('runDialog').close();
  resetHistory(); $('nav').hidden=true;
  clearTimeout(timer); sequence++; $('login').hidden=false; $('session').hidden=true;
  document.querySelector('main').hidden=true; $('editor').close(); $('timeDialog').close(); $('loginError').textContent=message;
  rows=[]; selected=''; raw=''; rendered=null; $('logs').textContent='';
  delete $('logs')._original;
  delete $('logs')._warningKey;
}
async function post(action, data={}, signal) {
  const res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-LeanHarbor':'1'},body:JSON.stringify(data),signal});
  const result=await res.json();
  if(res.status===401 && action!=='login') lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
  if(!res.ok) throw Error(localizeError(result.error) || tr('请求失败，请重试','Request failed. Please try again.'));
  return result;
}
async function refresh() {
  clearTimeout(timer);
  const seq=++sequence, id=selected;
  try {
    const res=await fetch('/api/state?id='+encodeURIComponent(id),{signal:AbortSignal.timeout(10000)});
    const data=await res.json();
    if(seq!==sequence) return;
    if(!res.ok) return lock(localizeError(data.error));
    $('nav').hidden=false; $('login').hidden=true; $('session').hidden=false; document.querySelector('main').hidden=false;
    $('online').innerHTML='<i></i> '+tr('实时更新','Live'); $('online').className='';
    rows=data.projects;
    if(cacheView && !cacheCurrent(cacheView)) closeCache();
    if(rows.length && !current()) { select(rows[0].id); return; }
    $('updated').textContent=tr('每 2 秒刷新 · 更新于 ','Refreshes every 2 seconds · Updated ')+fmt(data.now);
    $('empty').hidden=!!rows.length; $('layout').hidden=!rows.length;
    renderAbout(data.about);
    renderSummary(); renderMetrics(data.metrics, data.now, data.verifier_memory); renderList();
    if(current()) renderDetail(current(),data);
    else $('auditProgress').hidden=$('transfer').hidden=true;
  } catch(e) {
    if(seq!==sequence) return;
    $('online').textContent=tr('连接中断 · 正在重试','Disconnected · Retrying'); $('online').className='danger';
    $('auditProgress').hidden=$('transfer').hidden=true;
    $('updated').textContent=tr('连接中断，当前为上次获取的结果','Disconnected. Showing the last available results.');
    if(document.querySelector('main').hidden) $('login').hidden=false;
  } finally {
    if(seq===sequence) timer=setTimeout(refresh,2000);
  }
}
function select(id) {
  if(id!==selected) closeCache();
  if(id!==selected) $('dependencies').open=false;
  selected=id; rendered=null; raw=''; $('logs').textContent=tr('读取日志…','Loading logs…');
  toggle($('errors'),false); toggle($('follow'),true);
  if(current()) {
    renderList();
    renderDetail(current(),{log:'',now:Math.floor(Date.now()/1000)});
  }
  refresh();
}
function renderSummary() {
  const items=[['repo',tr('仓库分支','Branches'),rows.length],['running',tr('验证中','Running'),rows.filter(p=>p.state==='RUNNING').length],
    ['pass',tr('已通过','Passed'),rows.filter(p=>p.state==='PASS').length],['fail',tr('需要处理','Needs attention'),rows.filter(problem).length]];
  $('summary').innerHTML=items.map(([key,label,n])=>'<div><span class="tile '+key+'">'+icon(key)+'</span><section>'+label+'<b>'+n+'</b></section></div>').join('');
}
function renderList() {
  const query=$('search').value.trim().toLowerCase();
  const list=rows.filter(p=>(p.repo+' '+p.branch).toLowerCase().includes(query));
  $('count').textContent=rows.length;
  const html=list.map(p=>'<button class="repoItem '+(p.id===selected?'active':'')+'" data-id="'+esc(p.id)+'"><div><strong>'+esc(p.repo)+'</strong>'+badge(p)+'</div><small>'+icon('branch')+esc(p.branch)+'<code>'+esc(short(p.source.sha))+'</code></small></button>').join('');
  if($('repos').innerHTML!==html) $('repos').innerHTML=html||'<p>'+tr('没有匹配的仓库','No matching repositories')+'</p>';
}
function byteSize(value) {
  const units=['B','KiB','MiB','GiB','TiB'];
  let index=0;
  while(value>=1024 && index<units.length-1) { value/=1024; index++; }
  return value.toFixed(index?1:0)+' '+units[index];
}
function renderTransfer(p) {
  const r=p.result, d=r.download, panel=$('transfer');
  const active=p.state==='RUNNING' && r.state==='RUNNING' && p.source.state==='SYNC';
  const lean=d?.kind==='lean' && r.stage==='toolchain' && d.unit==='bytes';
  const mathlib=d?.kind==='mathlib' && r.stage==='cache' && d.unit==='files';
  panel.hidden=!active || !(lean || mathlib);
  if(panel.hidden) return;
  const phase=d.phase==='extracting'?tr('解压中','Extracting'):d.phase==='waiting'?tr('检查中','Checking'):tr('下载中','Downloading');
  $('transferTitle').textContent=(lean?tr('Lean 工具链','Lean toolchain'):tr('Mathlib 缓存','Mathlib cache'))+' · '+phase;
  const valid=n=>Number.isFinite(n) && n>=0;
  const known=valid(d.current) && valid(d.total) && d.total>0 && d.current<=d.total;
  const bar=$('transferBar');
  if(known) {
    bar.max=d.total;
    bar.value=d.current;
    const percent=Math.floor(d.current*1000/d.total)/10;
    $('transferPercent').textContent=percent+'%';
  } else {
    bar.removeAttribute('value');
    $('transferPercent').textContent='';
  }
  const parts=[];
  const fileUnit=n=>tr(' 个文件',n===1?' file':' files');
  if(valid(d.current)) {
    if(lean) parts.push(byteSize(d.current)+(known?' / '+byteSize(d.total):''));
    else parts.push((d.phase==='extracting'?tr('已解压 ','Extracted '):tr('已尝试 ','Attempted '))+d.current+(known?' / '+d.total:'')+fileUnit(known?d.total:d.current));
  } else if(valid(d.total) && d.total>0) {
    parts.push(tr('共 ','Total ')+(lean?byteSize(d.total):d.total+fileUnit(d.total)));
  }
  if(d.phase==='downloading' && !valid(d.total)) parts.push(tr('总量未知','Total unknown'));
  if(mathlib && valid(d.success) && d.phase!=='extracting') parts.push(tr('成功 '+d.success+' 个',d.success+' succeeded'));
  if(!d.stalled && valid(d.speed) && d.speed>0) {
    parts.push(lean?byteSize(d.speed)+'/s':d.speed.toFixed(1)+tr(' 个/秒',' files/s'));
  }
  if(!d.stalled && known && valid(d.eta) && d.eta>0) parts.push(tr('预计剩余 ','ETA ')+elapsed(Math.ceil(d.eta)));
  $('transferInfo').textContent=parts.join(' · ');
  $('transferWarning').hidden=!d.stalled;
  panel.classList.toggle('stalled',!!d.stalled);
}
const auditPhases = {
  starting:tr('准备声明检查','Preparing declaration checks'),
  loading:tr('加载 Lean 模块','Loading Lean modules'),
  indexing:tr('扫描声明','Scanning declarations'),
  theorems:tr('检查定理的公理依赖','Checking theorem axioms'),
  writing:tr('写入声明报告','Writing declaration report'),
  replay:tr('内核复检 · leanchecker','Kernel replay · leanchecker'),
  strict:tr('严格检查 · 构建警告','Strict build · checking warnings')
};
function runLimits(limits) {
  if(!limits) return '';
  const seconds=n=>Number.isFinite(n)?n+tr(' 秒','s'):'—';
  const fields=[
    [tr('构建线程','Build threads'),limits.lean_num_threads],
    [tr('复检线程','Replay threads'),limits.replay_threads],
    [tr('总超时','Run timeout'),seconds(limits.timeout_seconds)],
    [tr('复检超时','Replay timeout'),limits.replay_timeout_seconds==null?tr('沿用总超时','Run timeout only'):seconds(limits.replay_timeout_seconds)],
    [tr('预警','Warning'),seconds(limits.replay_warn_seconds)]
  ];
  return '<p class="runLimits">'+fields.map(([label,value])=>'<span>'+label+' '+esc(value??'—')+'</span>').join(' · ')+'</p>';
}
function replayCounts(r) {
  if(!Number.isInteger(r?.modules_total)||r.modules_total<=0) return null;
  const total=r.modules_total, done=r.modules_confirmed, seen=r.modules_seen;
  const valid=x=>Number.isInteger(x)&&x>=0&&x<=total;
  const reported=valid(seen)?tr('已输出 ','Reported ')+seen+' / '+total:tr('项目模块共 ','Project modules ')+total;
  if(!valid(done)) return {total,value:null,text:reported+tr(' · 无法确认通过数量',' · No confirmed count')};
  return {total,value:done,text:tr('已确认通过 ','Confirmed ')+done+' / '+total+
    tr(' 个项目模块 · 未确认 ',' project modules · Unconfirmed ')+(total-done)+' · '+reported};
}
function replayTimeout(r) {
  if(r.deadline==='replay') return tr('达到复检单独时限。请在「资源与超时」中增加或清空复检超时。','Replay deadline reached. Increase or clear Replay timeout under Resources and timeouts.');
  if(r.deadline==='total') return tr('复检时已用完总时限。请在「资源与超时」中增加总超时。','Run deadline reached during replay. Increase Run timeout under Resources and timeouts.');
  return tr('内核复检超时。','Kernel replay timed out.');
}
function mappingWarning(r) {
  if(!Number.isFinite(r.max_map_count)||r.max_map_count<=0) return '';
  const high=n=>Number.isFinite(n)&&n>=r.max_map_count*0.85;
  if(!high(r.map_count)&&!high(r.peak_map_count)) return '';
  return '<p role="status">'+tr('进程映射数已达到上限的 85% 或更高，后续文件映射可能失败。',
    'Process mappings reached at least 85% of the limit. Further file mappings may fail.')+'</p>';
}
function replayPanel(r,live=false,inspector=false) {
  if(!r) return '';
  const counts=replayCounts(r);
  const bytes=n=>Number.isFinite(n)?byteSize(n):'—';
  const percent=n=>Number.isFinite(n)?n.toFixed(1)+'%':'—';
  const peak=tr('峰值 ','peak ');
  const memoryLimit=live && !Number.isFinite(r.memory_limit_bytes)
    ? (r.limit_status==='unlimited'?tr('未设上限','Unlimited'):
       r.limit_status?tr('上限未知','Unknown limit'):tr('暂无数据','No data'))
    : tr('上限 ','limit ')+bytes(r.memory_limit_bytes);
  const stats=[
    [tr('进程 CPU','Process CPU'),percent(r.cpu_percent),peak+percent(r.peak_cpu_percent)],
    [tr('进程 RSS','Process RSS'),bytes(r.rss_bytes),peak+bytes(r.peak_rss_bytes)],
    [tr('容器内存','Container memory'),bytes(r.memory_bytes),memoryLimit]
  ];
  const details=[tr('采样时间 ','Sampled ')+(Number.isFinite(r.sampled_at)?fmt(r.sampled_at):'—')];
  if([r.map_count,r.peak_map_count,r.max_map_count].some(Number.isFinite)) {
    const maps=n=>Number.isFinite(n)?n:'—';
    details.push(tr('进程映射数 ','Process mappings ')+maps(r.map_count)+' · '+peak+maps(r.peak_map_count)+
      ' · vm.max_map_count '+maps(r.max_map_count));
  }
  if(live && Number.isFinite(r.memory_sampled_at) && r.memory_sampled_at!==r.sampled_at)
    details.push(tr('内存采样 ','Memory sampled ')+fmt(r.memory_sampled_at));
  if(!live && Number.isFinite(r.elapsed)) details.push((inspector?tr('声明检查耗时 ','Declaration audit time '):tr('复检耗时 ','Replay time '))+elapsed(r.elapsed));
  if(Number.isFinite(r.announcements)) details.push(tr('模块输出 ','Module announcements ')+r.announcements);
  if(!inspector && Number.isFinite(r.idle)) details.push(tr('未输出新模块 ','No module output for ')+elapsed(r.idle));
  if(Number.isFinite(r.exit_code)) details.push(tr('退出码 ','Exit code ')+r.exit_code);
  return '<div class="replayPanel">'+
    (!live && counts?'<strong>'+esc(counts.text)+'</strong>':'')+
    (!live && r.unseen_sample?.length?'<p>'+tr('未输出的模块（最多 20 个）','Unreported modules (up to 20)')+' · '+esc(r.unseen_sample.join(' · '))+'</p>':'')+
    '<dl>'+stats.map(([label,value,note])=>
    '<div><dt>'+label+'</dt><dd>'+esc(value)+' <small>'+esc(note)+'</small></dd></div>').join('')+'</dl>'+
    '<p>'+esc(details.join(' · '))+'</p>'+mappingWarning(r)+
    (inspector?'':'<p>'+tr('最后输出的模块 ','Last module reported ')+'<code>'+esc(r.last_module||'—')+'</code>'+
    (r.last_module?tr(' · 仅供定位，无法据此判定故障模块。',' · This alone cannot identify a failing module.'):'')+'</p>')+
    (!inspector && r.warned?'<p role="status">'+tr('长时间没有新模块输出。请结合进程采样和日志判断复检状态。','No new module output for an extended period. Check process samples and logs for activity.')+'</p>':'')+
    (!inspector && r.timeout?'<p class="danger">'+esc(replayTimeout(r))+'</p>':'')+'</div>';
}
function auditBatches(b) {
  if(!b) return null;
  const valid=(done,total)=>Number.isSafeInteger(done)&&Number.isSafeInteger(total)&&total>0&&done>=0&&done<=total;
  if(!valid(b.completed,b.total)||!valid(b.modules_completed,b.modules_total)) return null;
  const details=[tr('已审计模块 ','Modules audited ')+b.modules_completed+' / '+b.modules_total,
    tr('已完成批次 ','Batches completed ')+b.completed+' / '+b.total];
  if(Number.isSafeInteger(b.retries)&&b.retries>0) details.push(tr('重试 ','Retries ')+b.retries);
  return {value:b.modules_completed,total:b.modules_total,text:details.join(' · ')};
}
function renderAuditProgress(panel,run,now) {
  const a=run.audit_progress;
  panel.hidden=run.state!=='RUNNING' || !['audit','replay','strict'].includes(run.stage)
    || !a || !Object.hasOwn(auditPhases,a.phase);
  if(panel.hidden) return;
  const title=auditPhases[a.phase];
  const valid=n=>Number.isFinite(n) && n>=0;
  const count=a.phase==='theorems' && valid(a.current);
  const modules=replayCounts(a.replay);
  const batches=run.stage==='audit' && auditBatches(a.batches);
  const overall=modules||batches;
  const current=overall?overall.value:a.current, total=overall?overall.total:a.total;
  const known=(count||overall) && valid(current) && valid(total) && total>0 && current<=total;
  const age=valid(a.updated) && valid(now)?Math.max(0,Math.floor(now-a.updated)):0;
  const stale=age>=30;
  const details=[], times=[];
  if(batches) details.push(batches.text);
  if(count) {
    const knownCount=valid(a.total)&&a.total>0&&a.current<=a.total;
    details.push((batches?tr('本批 ','This batch '):'')+a.current+(knownCount?' / '+a.total:'')+tr(' 个定理',' theorems'));
    if(valid(a.unfinished)) details.push(tr('未完成 ','Unfinished ')+a.unfinished);
    if(!stale && valid(a.speed) && a.speed>0) {
      details.push(a.speed.toLocaleString(undefined,{maximumSignificantDigits:3})+tr(' 个/秒',' theorems/s'));
      if(knownCount && valid(a.eta) && a.eta>0)
        details.push((batches?tr('本批预计剩余 ','Batch ETA '):tr('预计剩余 ','ETA '))+elapsed(Math.ceil(a.eta)));
    }
  }
  if(modules) details.push(modules.text);
  if(valid(a.replay?.budget_seconds)&&valid(a.elapsed)&&!stale) {
    const remaining=Math.max(0,Math.ceil(a.replay.budget_seconds-a.elapsed-age));
    const label=a.replay.deadline==='replay'?tr('复检限时剩余 ','Replay budget left '):tr('总限时剩余 ','Run budget left ');
    times.push(label+elapsed(remaining));
  }
  if(valid(a.elapsed)) times.push(tr('已用时 ','Elapsed ')+elapsed(a.elapsed+(stale?0:age)));
  if(valid(a.updated)) times.push(tr('验证器心跳 ','Worker heartbeat ')+fmt(a.updated));
  if(!a.replay && valid(a.idle)) times.push(tr('距上次进展 ','Since last progress ')+elapsed(a.idle+age));
  // The verifier heartbeat is not evidence of theorem or kernel replay progress.
  panel.classList.toggle('stalled',stale || (a.phase==='replay' && !!a.replay?.warned));
  const percent=known?(Math.round(10000*current/total)/100).toFixed(2)+'%':'';
  const value=known?' max="'+total+'" value="'+current+'"':'';
  panel.innerHTML='<div class="transferHead"><strong>'+icon('running')+esc(title)+'</strong><b>'+percent+'</b></div>'+
    '<progress aria-label="'+esc(title)+'"'+value+'></progress>'+
    (details.length?'<p>'+esc(details.join(' · '))+'</p>':'')+
    '<p class="auditTimes">'+esc(times.join(' · '))+'</p>'+
    (a.phase==='replay'?replayPanel(a.replay,true)+runLimits(run.limits):replayPanel(a.resources,true,true))+
    (stale?'<p role="status">'+tr('心跳已超时，请检查验证容器。','Heartbeat overdue. Check the verifier container.')+'</p>':'');
}
let requestingUpdate=false;
function renderAbout(about={}) {
  const selector=$('aboutProject');
  const options=rows.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.repo+' · '+p.branch)+'</option>').join('');
  if(selector.innerHTML!==options) selector.innerHTML=options;
  selector.value=selected;
  selector.disabled=!rows.length;
  $('noVersions').hidden=!!rows.length;
  $('versions').hidden=!rows.length;
  $('appVersion').textContent=about.version?'v'+about.version:'—';
  $('imageTag').textContent=about.version?'lolipix/leanharbor:'+about.version:'—';
  const busy=about.checking||requestingUpdate;
  $('checkUpdates').disabled=busy||!about.version;
  $('latestRelease').textContent=about.latest?tr('最新发布 v','Latest v')+about.latest:'';
  $('lastCheck').textContent=about.checked_at?tr('上次检查 ','Last checked ')+localTime(about.checked_at):'';
  const unavailable=about.stale||!about.version||(!about.latest&&about.checked_at);
  $('updateState').className=busy?'':unavailable||about.update_available?'warning':'';
  $('updateState').textContent=busy?tr('正在检查…','Checking…'):
    unavailable?tr('暂时无法获取更新','Updates unavailable'):
    !about.latest?tr('尚未检查','Not checked yet'):
    about.update_available?tr('有可用更新','Update available'):tr('已是最新','Up to date');
}
$('aboutProject').onchange=e=>select(e.target.value);
$('checkUpdates').onclick=async()=>{
  requestingUpdate=true;
  $('checkUpdates').disabled=true;
  $('updateState').textContent=tr('正在检查…','Checking…');
  $('updateError').hidden=true;
  try {
    await post('check-updates');
  } catch(err) {
    $('updateError').hidden=false;
    $('updateError').textContent=err.message;
  } finally {
    requestingUpdate=false;
    refresh();
  }
};
const versionStates={
  current:tr('已是最新','Up to date'), available:tr('有可用更新','Update available'),
  ahead:tr('领先于目标版本','Ahead of target'), unknown:tr('版本未知','Unknown version'),
  unavailable:tr('版本查询不可用','Version check unavailable'), unsupported:tr('暂不支持自动试跑','Automatic trials unsupported')
};
const versionPolicies={
  pinned:tr('仅锁定版本','Pinned only'), stable:tr('自动试跑稳定版','Stable trials'),
  preview:tr('自动试跑（含 RC）','Trials including RCs')
};
function replayAdvisory() {
  return '<p class="replayAdvisory">'+tr(
    'Lean v4.36.0 连续复检多个模块时，缓存问题可能导致 LeanChecker 崩溃。建议同时升级 Lean 和 Mathlib 至 v4.37.1 或更新的兼容版本。',
    'A cache issue in Lean v4.36.0 may crash LeanChecker during multi-module replay. Try upgrading Lean and Mathlib together to v4.37.1 or a later compatible release. ')+
    '<a href="https://github.com/leanprover/lean4/pull/16320" target="_blank" rel="noopener noreferrer">'+tr('上游修复','Upstream fix')+' #16320'+icon('external')+'</a></p>';
}
const versionPair=info=>'Lean '+(info.lean||'—')+' · Mathlib '+(info.mathlib||'—');
function renderDependencies(panel,run,branch) {
  const actual=run.dependencies_info;
  const same=actual?.sha && actual.sha===branch?.sha;
  const sections=[];
  function snapshot(label,info) {
    const rows=(info.dependencies||[]).map(d=>'<tr><th scope="row">'+esc(d.name)+'</th><td>'+esc(d.version||'—')+
      '</td><td><code title="'+esc(d.rev||'')+'">'+esc(short(d.rev))+'</code></td></tr>').join('');
    sections.push('<div class="versionLine"><b>'+label+' · '+esc(short(info.sha))+'</b><small>'+esc(versionPair(info))+'</small></div>'+
      (rows?'<table><thead><tr><th>'+tr('依赖','Dependency')+'</th><th>'+tr('版本','Version')+'</th><th>SHA</th></tr></thead><tbody>'+rows+'</tbody></table>':
        '<p>'+tr('未记录依赖项。','No dependencies recorded.')+'</p>'));
  }
  if(actual) snapshot(same?tr('分支与验证提交','Branch and verified commit'):tr('验证检出提交','Verification checkout'),actual);
  if(!same && branch?.dependencies) snapshot(tr('分支版本查询','Branch snapshot'),branch);
  panel.hidden=!sections.length;
  const body=panel.querySelector('div'), html=sections.join('');
  if(body.innerHTML!==html) body.innerHTML=html;
}
function renderVersions(p,now) {
  const v=p.versions||{}, u=p.upgrade;
  const actual=p.result.dependencies_info;
  $('versions').hidden=false;
  $('noVersions').hidden=true;
  $('aboutProject').value=p.id;
  renderDependencies($('dependencies'),p.result,v);
  $('currentVersions').textContent=versionPair(actual||v)+(actual && actual.sha!==v.sha?' · '+tr('验证提交 ','Checkout ')+short(actual.sha):'');
  const stale=(v.stale && v.checked_at) || (v.sha && p.source.sha && v.sha!==p.source.sha);
  const status=stale?tr('上次查询结果','Last known versions'):versionStates[v.status]||versionStates.unknown;
  $('versionStatus').textContent=(actual && actual.sha!==v.sha?tr('分支 · ','Branch · '):'')+status+(v.target?' · '+v.target:'');
  $('versionStatus').className=stale||v.warning||v.status==='unavailable'?'warning':'';
  const policy=versionPolicies[p.version_policy]||versionPolicies.pinned;
  const checked=[v.sha && tr('分支快照 ','Branch snapshot ')+short(v.sha),v.checked_at && localTime(v.checked_at)].filter(Boolean).join(' · ');
  const row=(name,pin,latest)=>'<tr><th scope="row">'+name+'</th><td>'+esc(pin||'—')+'</td><td>'+esc(latest||'—')+'</td></tr>';
  const comparison='<div class="versionLine"><b>'+esc(policy)+'</b><small>'+esc(checked)+'</small></div>'+
    '<table><thead><tr><th>'+tr('组件','Package')+'</th><th>'+tr('仓库版本','Repository')+'</th><th>'+tr('最新版本','Latest')+'</th></tr></thead><tbody>'+
    row('Lean',v.lean,v.latest_lean)+row('Mathlib',v.mathlib,v.latest_mathlib)+'</tbody></table>'+
    (v.warning||actual?.lean==='v4.36.0'?replayAdvisory():'');
  if($('comparison').innerHTML!==comparison) $('comparison').innerHTML=comparison;
  const trial=tr('最近试跑','Last trial');
  $('trialStatus').innerHTML=(v.warning||actual?.lean==='v4.36.0'?'<span class="warning">'+tr('复检风险','Replay advisory')+'</span>':'')+
    (u?trial+badge(u):'');
  $('trial').hidden=!u;
  if(!u) return;
  const checks=checkProgress(u.stage);
  const trialStages={prepare:tr('准备环境','Prepare'),update:tr('更新依赖','Update dependencies')};
  const stage=checks?tr('自定义验证 ','Custom checks ')+checks:trialStages[u.stage]||stages.find(([key])=>key===u.stage)?.[1]||u.stage;
  const end=u.state==='RUNNING'?now:u.finished;
  const details=[stage, u.started && localTime(u.started), end && u.started && elapsed(Math.max(0,end-u.started))];
  $('trialInfo').innerHTML='<div class="versionLine"><b>'+trial+' · '+esc(u.target||'—')+' · '+esc(short(u.sha))+'</b>'+badge(u)+'</div>'+
    '<p>'+esc(details.filter(Boolean).join(' · '))+'</p>'+
    '<p>'+tr('独立环境试跑，不影响锁定版本的验证结果。','This isolated trial does not affect verification of pinned versions.')+'</p>'+
    (u.summary?'<p>'+esc(localizeError(u.summary))+'</p>':'')+diagnosticMarkup(u.diagnostics||[]);
  const log=$('trialLog');
  $('trialLogNotice').hidden=!u.log_truncated;
  log.hidden=!u.log;
  if(log.textContent!==(u.log||'')) {
    const follow=log.scrollTop+log.clientHeight>=log.scrollHeight-4;
    log.textContent=u.log||'';
    if(follow) log.scrollTop=log.scrollHeight;
  }
}
let timeEdit=null, waitingForTime=null, serverOffset=0;
function renderLiveTime(p,now) {
  const r=p.result, t=r.timing;
  serverOffset=now-Date.now()/1000;
  const waiting=waitingForTime?.id===p.id;
  if(waiting) {
    if(r.run_id!==waitingForTime.run_id || r.state!=='RUNNING' && t?.revision!==waitingForTime.revision) {
      toast(tr('任务已结束，未确认调整','Run ended before confirmation'));
      waitingForTime=null;
    } else if(t?.revision>=waitingForTime.revision) {
      toast(t.rejected?tr('时限过短，未应用','Not applied: too little time left'):tr('本次时限已生效','Time limits updated'));
      waitingForTime=null;
    }
  }
  $('liveTime').hidden=r.state!=='RUNNING'||!t||!r.limits;
  if($('liveTime').hidden) return;
  const pending=waitingForTime?.id===p.id;
  $('adjustTime').disabled=pending;
  if($('timeDialog').open && timeEdit?.id===p.id) previewTime();
  $('timeLeft').textContent=pending?tr('等待验证器确认','Awaiting verifier confirmation'):
    tr('本次总时限剩余 ','Run time left ')+elapsed(Math.max(0,Math.ceil(t.started+r.limits.timeout_seconds-now)));
}
function previewTime() {
  const now=Date.now()/1000+serverOffset;
  const total=timeEdit.started+Number($('runSeconds').value)-now;
  const cap=Number($('replaySeconds').value);
  const left=timeEdit.replaying && cap?Math.min(total,timeEdit.replay_started+cap-now):total;
  $('timePreview').textContent=tr('调整后剩余约 ','Time left after change: ')+elapsed(Math.max(0,Math.floor(left)));
}
$('adjustTime').onclick=()=>{
  const p=current(), r=p.result;
  timeEdit={...r.timing,id:p.id,run_id:r.run_id,replaying:r.stage==='replay'};
  $('timeSha').textContent=short(r.sha);
  $('runSeconds').value=r.limits.timeout_seconds;
  $('replaySeconds').value=r.limits.replay_timeout_seconds??'';
  $('timeError').textContent='';
  previewTime();
  $('timeDialog').showModal();
};
$('timeForm').oninput=previewTime;
for(const [id,seconds] of [['plusOne',3600],['plusFour',14400]]) {
  $(id).onclick=()=>{
    for(const field of ['runSeconds','replaySeconds']) {
      if($(field).value) $(field).value=Math.min(604800,Number($(field).value)+seconds);
    }
    previewTime();
  };
}
$('cancelTime').onclick=()=>$('timeDialog').close();
$('timeForm').onsubmit=async e=>{
  e.preventDefault();
  const {id,run_id,revision}=timeEdit;
  $('applyTime').disabled=true;
  try {
    const ack=await post('deadline',{id,run_id,revision,timeout_seconds:Number($('runSeconds').value),
      replay_timeout_seconds:$('replaySeconds').value?Number($('replaySeconds').value):null});
    waitingForTime={id,...ack};
    $('timeDialog').close();
    refresh();
  } catch(err) { $('timeError').textContent=err.message; }
  finally { $('applyTime').disabled=false; }
};
function renderSchedule(p,pending) {
  const box=$('scheduleWait'), d=p.schedule;
  box.hidden=!pending || p.paused || p.state==='RUNNING' || d?.allowed!==false;
  if(box.hidden) return;
  const reason={
    window:tr('等待启动时段','Waiting for start window')+' '+p.schedule_start+'–'+p.schedule_end,
    cpu:tr('等待主机 CPU 使用率降至 ','Waiting for host CPU usage ≤ ')+p.max_cpu_percent+'%',
    memory:tr('等待主机可用内存达到 ','Waiting for available host RAM ≥ ')+p.min_memory_mib+' MiB',
    cpu_unknown:tr('等待主机 CPU 采样','Awaiting a host CPU sample'),
    memory_unknown:tr('等待主机可用内存采样','Awaiting a host memory sample'),
    invalid:tr('请检查调度设置','Check scheduling settings')
  };
  box.textContent=[reason[d.reason]||tr('等待调度','Waiting to start'), d.timezone, d.local_time].filter(Boolean).join(' · ');
}

function resourcePlan(plan) {
  if(!plan || typeof plan!=='object' || Array.isArray(plan)) return '';
  const value=n=>Number.isFinite(n)&&n>0?n:'—';
  const memory=n=>Number.isFinite(n)&&n>=0?byteSize(n):'—';
  const threads=(actual,cap)=>value(actual)+' ('+(cap==null?tr('自动','auto'):tr('上限 ','cap ')+value(cap))+')';
  const reasons={
    cpu_limit:tr('CPU 配额限制','CPU capacity'),
    memory_limit:tr('可用内存限制','Available memory'),
    memory_unknown:tr('可用内存未知','Available memory unknown'),
    low_memory:tr('可用内存偏低','Low available memory')
  };
  const notes=Array.isArray(plan.reasons)?plan.reasons.filter(k=>typeof k==='string'&&Object.hasOwn(reasons,k)).map(k=>reasons[k]):[];
  const fields=[
    tr('构建线程 ','Build threads ')+threads(plan.build_threads,plan.configured_build_threads),
    tr('复检线程 ','Replay threads ')+threads(plan.replay_threads,plan.configured_replay_threads),
    tr('可用 CPU ','Available CPUs ')+value(plan.cpu_count),
    tr('可用内存 ','Available memory ')+memory(plan.available_memory_bytes),
    tr('容器内存上限 ','Container memory limit ')+memory(plan.memory_limit_bytes),
    'vm.max_map_count '+value(plan.max_map_count)
  ];
  if(plan.inspector==='native') fields.push(tr('本地编译审计器','Native inspector'));
  return '<div class="resourcePlan"><strong>'+tr('启动时资源分配','Resource allocation at start')+'</strong>'+
    '<p>'+fields.map(f=>'<span>'+esc(f)+'</span>').join(' · ')+'</p>'+
    (notes.length?'<p>'+tr('调度依据 · ','Scheduling factors · ')+esc(notes.join(' · '))+'</p>':'')+'</div>';
}
function renderExecution(box,run) {
  const x=run?.execution;
  box.hidden=!x;
  if(!x) { box.open=false; return; }
  if(box.dataset.runId!==(run.run_id||run.id)) box.open=false;
  box.dataset.runId=run.run_id||run.id;
  const reused=x.reused||[], saved=x.checkpoints||[], times=x.stage_seconds||{};
  const source=id=>id?' <code title="'+esc(id)+'">'+esc(short(id))+'</code>':'';
  const label=k=>stages.find(([id])=>id===k)?.[1]||(checkProgress(k)?tr('自定义验证 ','Custom checks ')+checkProgress(k):k);
  const info=[];
  if(x.recovered_from) info.push(tr('恢复中断的任务','Recovered run')+source(x.recovered_from));
  else if(run.retry_from) info.push(tr('重试来源','Retry of')+source(run.retry_from));
  if(run.admission) {
    const {job_id,scope_digest,scope,limits}=run.admission;
    info.push(tr('入队任务','Job')+source(job_id),tr('验证范围','Scope')+source(scope_digest));
    if(scope.baseline_revision) info.push(tr('入队基准','Baseline at admission')+source(scope.baseline_revision));
    else info.push(scope.baseline_digest?tr('旧版显式基准','Legacy explicit lock')+source(scope.baseline_digest):
      tr('入队时未锁定基准','No baseline at admission'));
    const labels={lean_num_threads:tr('构建线程','Build threads'),replay_threads:tr('复检线程','Replay threads'),
      timeout_seconds:tr('总时限（秒）','Total timeout (s)'),replay_timeout_seconds:tr('复检时限（秒）','Replay timeout (s)')};
    for(const key of x.resource_plan?.tightened||[]) {
      if(Object.hasOwn(labels,key) && Number.isFinite(limits[key]) && Number.isFinite(run.limits?.[key]))
        info.push(labels[key]+' '+limits[key]+' → '+run.limits[key]);
    }
  } else if(run.verification?.missing_evidence?.includes('job_snapshot')) {
    info.push(tr('入队策略未知','Admission policy unknown'));
  }
  if(x.schedule?.local_time) info.push(esc(x.schedule.timezone)+' '+esc(x.schedule.local_time)+' · '+
    (x.schedule.period==='day'?tr('白天','Day'):tr('夜间','Night')));
  const keys=[...new Set([...Object.keys(times),...reused,...saved])];
  const total=Object.values(times).reduce((sum,t)=>sum+t,0);
  const rows=keys.map(k=>{
    const sec=times[k], reusedStage=reused.includes(k);
    let note='';
    if(reusedStage) note=tr('已复用','Reused')+source(k==='replay'?x.replay_from:x.resumed_from);
    else if(saved.includes(k)) note=tr('检查点已保存','Checkpoint saved');
    const bar=total && sec>0?Math.min(100,100*sec/total):0;
    return '<div class="stageTime"><span>'+esc(label(k))+'</span><meter aria-hidden="true" class="timeTrack" max="100" value="'+bar+'"></meter>'+
      '<b>'+(Number.isFinite(sec)?duration(Math.round(sec*1000)):'—')+'</b>'+
      (note?'<small>'+note+'</small>':'')+'</div>';
  }).join('');
  const summary=box.querySelector('summary');
  const allocation=resourcePlan(x.resource_plan);
  summary.textContent=(allocation?tr('资源分配、阶段耗时与检查点','Resources, stage times and checkpoints'):tr('阶段耗时与检查点','Stage times and checkpoints'))+
    (reused.length?' · '+tr('已复用 ','Reused ')+reused.map(label).join(' / '):'');
  const html=allocation+(info.length?'<p>'+info.join(' · ')+'</p>':'')+rows;
  const body=box.querySelector('div');
  if(body._html!==html) { body.innerHTML=html; body._html=html; }
}
function renderDetail(p,data) {
  const r=p.result, s=p.source;
  $('info').innerHTML='<h2>'+esc(p.repo)+'</h2>'+badge(p);
  $('meta').innerHTML='<span>'+icon('branch')+esc(p.branch)+'</span><code>'+icon('commit')+esc(short(s.sha))+'</code><span>'+icon('clock')+(s.timestamp?tr('同步检查 ','Last checked ')+fmt(s.timestamp):tr('尚未同步','Not synced yet'))+'</span>';
  if(p.proof_baseline) $('meta').insertAdjacentHTML('beforeend','<span class="credentialStatus">'+icon('lock')+tr('证明基准 ','Proof baseline ')+esc(short(p.proof_baseline.sha))+'</span>');
  if(p.has_token) $('meta').insertAdjacentHTML('beforeend','<span class="credentialStatus">'+tr('已配置分支令牌','Branch token set')+'</span>');
  const behind=r.sha && s.sha && r.sha!==s.sha;
  const relevant=p.state==='RUNNING'||(!behind && ['FAIL','PASS','CANCELLED'].includes(p.state));
  const options=(relevant && r.options)||{}, mode=options.mode||p.verify_mode||'inherit';
  const quick=mode==='quick';
  const scope=scopeText(options);
  if(scope && relevant) $('meta').insertAdjacentHTML('beforeend','<span class="modeScope">'+esc(scope)+'</span>');
  if(p.latest_full && p.latest_full.id!==r.run_id) {
    const full=p.latest_full;
    $('meta').insertAdjacentHTML('beforeend','<button class="plain fullResult" data-run="'+esc(full.id)+'">'+tr('最新提交完整验证','Full check at tip')+' · '+esc(names[full.state])+icon('next')+'</button>');
  }
  const policy=checkerModes[p.leanchecker]||checkerModes.inherit;
  const checker=checkerModes[options.leanchecker] || (relevant && checkerModes[r.leanchecker]) ||
      (mode==='daily'?checkerModes.no:['full','paper'].includes(mode)?checkerModes.yes:policy);
  if(!quick) $('meta').insertAdjacentHTML('beforeend','<span>'+tr('内核复检','Kernel replay')+' · '+esc(checker)+'</span>');
  renderLiveTime(p,data.now);
  renderVersions(p,data.now);
  renderTransfer(p);
  renderAuditProgress($('auditProgress'),r,data.now);
  if(p.state!=='RUNNING') $('auditProgress').hidden=true;
  const pending = Math.max(0, (p.pending || 0) - (p.state==='RUNNING' ? 1 : 0));
  renderSchedule(p,pending);
  renderExecution($('liveExecution'),relevant?r:null);
  $('queue').hidden=!pending&&!behind;
  const previousLabel=p.state==='RUNNING'?tr('正在验证 ','Verifying '):tr('当前日志对应 ','Logs for ');
  $('queue').textContent=[behind?previousLabel+short(r.sha)+tr('，分支最新提交 ',', latest commit ')+short(s.sha):'',pending?pending+tr(' 个提交等待验证',pending===1?' commit queued':' commits queued'):''].filter(Boolean).join(' · ');
  $('pause').innerHTML=icon(p.paused?'play':'pause')+(p.paused?tr('恢复监控','Resume monitoring'):tr('暂停监控','Pause monitoring'));
  $('run').disabled=p.paused||!s.sha;
  const flow=stages.filter(([key])=>key!=='done'
    && !(quick && ['audit','replay','strict'].includes(key))
    && !(key==='targets' && (options.targets??p.targets)) && !(key==='cache' && p.mathlib_cache==='no')
    && !(key==='strict' && !(options.strict??(['full','paper'].includes(mode)||p.strict!=='no')) && r.stage!=='strict'));
  const checks=relevant && checkProgress(r.stage);
  if(!quick && (p.checks || checks)) flow.push(['checks',tr('自定义验证','Custom checks')]);
  const at=relevant && p.state==='PASS'?flow.length:relevant?flow.findIndex(([k])=>k===(checks?'checks':r.stage)):-1;
  $('stages').innerHTML=flow.map(([key,name],i)=>{
    let phase=i<at?'complete':i===at?(p.state==='CANCELLED'?'skipped':problem(p)?'failed':'busy'):'';
    if(key==='replay' && r.stage!=='replay') {
      const replay=relevant?r.replay_status:null;
      if(replay==='passed') phase='complete';
      else if(replay==='failed') phase='failed';
      else if(replay==='disabled' || (!replay && checker===checkerModes.no)) {
        phase='skipped'; name=tr('复检关闭','Replay off');
      } else if(replay==='unavailable') {
        phase='skipped'; name=tr('复检不可用','No checker');
      } else if(i<at && replay!=='passed') {
        phase='skipped'; name=tr('复检未知','Replay unknown');
      }
    }
    const marker=phase==='complete'?icon('check'):phase==='failed'?icon('close'):phase==='skipped'?'–':i+1;
    return '<div class="'+phase+'"><span>'+marker+'</span>'+name+'</div>';
  }).join('');
  $('liveLogNotice').hidden=!data.log_truncated;
  $('workspaceFailure').hidden=r.state!=='FAIL' || !r.run_id;
  if(!$('workspaceFailure').hidden) {
    $('failureInfo').innerHTML=failureMarkup(r,short(r.sha));
    const button=$('openDiagnostics'), policy=r.failure?.kind==='policy';
    button.dataset.run=r.run_id;
    button.dataset.target=policy?'audit':'diagnostics';
    button.innerHTML=icon('search')+(policy?tr('证明审计','Proof audit'):tr('问题定位','Diagnostics'));
  }
  const previous=data.log && !relevant ? tr('上一轮验证日志 · ','Previous run · ')+short(r.sha)+' · '+(names[r.state]||'')+'\n' : '';
  raw=((s.message?'ERROR  '+s.message+'\n\n':'')+previous+data.log).replace(/\x1b(?:\[[0-9;?]*[a-zA-Z]|\(B)/g,'').replace(/\r\n?/g,'\n');
  const progress=[...raw.slice(Math.max(0,raw.lastIndexOf('\n$ '))).matchAll(/\[(\d+)\/(\d+)\]/g)].pop();
  const duration=relevant&&r.started ? elapsed(Math.max(0,(p.state==='RUNNING'?data.now:r.timestamp)-r.started)):'';
  $('duration').textContent=(checks?tr('自定义验证 ','Custom checks ')+checks+' · ':p.state==='RUNNING'&&progress?'Lake '+progress[1]+'/'+progress[2]+' · ':'')+duration;
  $('logsha').textContent=r.sha?tr('日志提交 ','Commit ')+short(r.sha)+' · '+attemptLabel(r.attempt):tr('暂无验证记录','No runs yet');
  const key=JSON.stringify([r.run_id,r.stage,data.log_truncated,dependencyWarningFiles(r)]);
  $('logs')._original=data.log;
  if(raw!==rendered || key!==$('logs')._warningKey) {
    $('logs')._warningKey=key;
    renderLogs();
  }
  if(s.message && pressed($('follow'))) $('terminal').scrollTop=0;
}
function renderLogs() {
  rendered=raw;
  $('logs').innerHTML=logView(raw,current()?.result,$('liveWarnings'),pressed($('errors')),!$('liveLogNotice').hidden);
  if(pressed($('follow'))) $('terminal').scrollTop=$('terminal').scrollHeight;
}
function dependencyWarningFiles(run) {
  const execution=run?.execution, files=execution?.dependency_warning_files;
  const warnings=execution?.warnings||run?.audit?.warnings;
  if(!Array.isArray(files) || (warnings?.policy==='all' && run?.options?.strict!==false)) return [];
  return files;
}
function foldDependencyWarnings(text,files,truncated=false,stage='') {
  if(!files.length) return {text,count:0};
  const known=new Set(files), lines=text.split('\n'), visible=[];
  const warning=/^warning(?:\([^()]*\))?:\s*(.+?\.lean):\d+:\d+:/i;
  const reversed=/^(.+?\.lean):\d+:\d+:\s*warning(?:\([^()]*\))?:/i;
  const important=/\b(?:error|uncaught|fatal|exception|fail(?:ed|ure)?|sorry(?:Ax)?|admit)\b|⊢|✖/i;
  // A clipped tail may begin inside a large Lake build. Retain the partial first line.
  const firstBoundary=truncated && lines.find(line=>/^(?:\$ |Build completed|\[\w+\])/.test(line));
  let build=truncated && (stage==='build'||/^Build completed successfully/.test(firstBoundary));
  let count=0,continuation=false;
  for(const [i,line] of lines.entries()) {
    if(i===0 && truncated) {visible.push(line);continue;}
    if(line.startsWith('$ ') || /^(?:Build completed|\[\w+\]|PASS\b|FAIL\b)/.test(line))
      build=/^\$ lake (?:--log-level=warning )?build(?: |$)/.test(line);
    // Fold only explicitly classified Lake output. Preserve unknown and truncated records.
    if(build && line.length<=16384 && !important.test(line)) {
      const match=warning.exec(line)||reversed.exec(line);
      if(match && known.has(match[1].replace(/^(?:\.\/)+/,''))) {
        if(/^⚠\ufe0f?\s*\[\d+\/\d+\] (?:Built|Replayed) /.test(visible.at(-1)) && !important.test(visible.at(-1))) visible.pop();
        count++;
        continuation=true;
        continue;
      }
      if(continuation && /^(?:\s*$|Hint: Replace the deprecated name:|Note: This linter can be disabled with |Instead of assuming it locally, please add a global instance with|\s[^:]*[\u0335\u0332]|\s*\x60instance : )/.test(line)) continue;
    }
    continuation=false;
    visible.push(line);
  }
  return {text:visible.join('\n'),count};
}
function logView(text,run,button,only,truncated=run?.log_truncated) {
  const id=run?.run_id||run?.id;
  if(button._run!==id) {
    button._run=id;
    button.setAttribute('aria-expanded','false');
  }
  const folded=foldDependencyWarnings(text,dependencyWarningFiles(run),truncated,run?.stage);
  button.hidden=!folded.count;
  const open=button.getAttribute('aria-expanded')==='true';
  button.textContent=(open?tr('折叠第三方警告','Collapse dependency warnings'):tr('展开第三方警告','Show dependency warnings'))+' · '+folded.count;
  return logMarkup(open?text:folded.text,only,!open && folded.count>0);
}
function logLineKind(line) {
  // Read the record type before looking at names, command arguments or "fast fail" settings.
  if(line.startsWith('$ ')) return 'cmd';
  if(/^(?:→ |\[Run\] Mode |ℹ|[⠁-⣿]|\[\d+\/\d+\] Building |Building \S+ \()/.test(line)) return '';
  if(/^(?:✔|PASS(?:\s|$)|Build completed successfully\b|\[\d+\/\d+\] (?:Built|Replayed) )/.test(line)) return 'good';
  if(/^(?:✖|(?:FAIL|ERROR)(?:\s|$)|Some required targets logged failures:)/.test(line)) return 'bad';
  if(/^⚠/.test(line)) return 'warn';
  // Lake puts the level first, plain Lean puts it after the source location.
  const level=/^(error|warning|info|trace)(?:\([^()]*\))?:/i;
  const header=level.exec(line) || level.exec(line.replace(/^\S.*?\.lean:\d+:\d+:\s*/i,''));
  if(header) {
    const kind=header[1].toLowerCase();
    return kind==='error'?'bad':kind==='warning'?'warn':'';
  }
  // In free-form output, skip zero counts and components of file or module names.
  const text=line.replace(/\b(?:no (?:error|exception|failure)\b|0 failed(?=\s*(?:[,;.)]|$))|failed(?:[:=]\s*|\s+)0\b(?!\.\d))/gi,'');
  if(/(?:^|[^\w./\\-])(?:error|fail(?:ed|ure)?|exception)\b(?![\\/.-]\w)|\bfatal:/i.test(text)) return 'bad';
  if(/(?:^|\s)warning(?:\([^()]*\))?:|(?:^|[^\w./\\-])sorry(?:Ax)?\b(?![\\/.-]\w)/i.test(line)) return 'warn';
  return '';
}
function logMarkup(raw,only,folded=false) {
  const lines=raw.split('\n');
  // Keep every case, local hypothesis and goal up to the next Lean/Lake record.
  const boundary=/^(?:\$ |→ |[✔✖⚠ℹ⠁-⣿]|\[\d+\/\d+\]|\[(?:Audit|Replay|Limits|Quick|Run|Transfer|Cache|Strict|Check|Resources|Checkpoint)\]|(?:PASS|FAIL|CANCELLED|INTERRUPTED)\b|Audit: |Build completed|Building \S+ \(|Some required targets logged failures:|(?:error|warning|info|trace)(?:\([^()]*\))?:|\S.*\.lean:\d+:\d+:)/i;
  let include=false;
  const content=lines.map(line=>{
    if(boundary.test(line)) include=false;
    // Keep explanatory text and proof context with their diagnostic, without a second alert.
    const context=include && /^(?:Hint: |Note: |⊢ |[\p{L}_][\p{L}\p{N}_'✝]* : )/u.test(line);
    const kind=context?'':logLineKind(line);
    if(kind==='bad'||kind==='warn') include=true;
    if(only && !include) return '';
    return '<span class="'+kind+'">'+esc(line)+'</span>\n';
  }).join('');
  if(content.trim()) return content;
  if(folded) return tr('第三方警告已折叠','Dependency warnings are collapsed');
  return only?tr('当前日志没有错误或警告','No errors or warnings in this log'):tr('等待验证日志…','Waiting for logs…');
}
async function mutate(action,data) {
  const result=await post(action,data);
  $('editor').close(); $('search').value='';
  select(action==='remove'?'':result.id);
  toast(({
    add:tr('仓库已添加','Repository added'),edit:tr('设置已保存','Settings saved'),
    pause:tr('已暂停后续任务','Future runs paused'),resume:tr('已恢复监控','Monitoring resumed'),
    remove:tr('已移除仓库','Repository removed')
  })[action]);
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
  input.placeholder=configured?tr('留空保留，输入新令牌可替换','Leave blank to keep the current token'):'github_pat_…';
  $('tokenState').textContent=clear?tr('待删除','Pending removal')
    :input.value?tr('待保存','Unsaved')
    :configured?tr('已配置','Configured')
    :project?.has_token?tr('更换仓库后不沿用','Token will not carry over'):tr('可选','Optional');
  $('tokenState').className=configured&&!clear?'credentialStatus':'';
}
function checkCount() {
  const count=checkLines($('checks').value);
  $('checkCount').textContent=count?count+tr(' 步',count===1?' step':' steps'):tr('可选','Optional');
}
function validateChecks(text) {
  if(text.length>8192 || checkLines(text)>64) throw Error(tr('自定义验证最多 64 步，合计不超过 8192 个字符。','Custom checks allow up to 64 steps and 8,192 characters in total.'));
  if(/github_pat_|ghp_/i.test(text)) throw Error(tr('验证步骤不能包含 GitHub 令牌。','Remove GitHub tokens from the verification steps.'));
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
    if(file.size>32768) throw Error(tr('文件过大，请导入最多 8192 个字符的 UTF-8 文本。','File too large. Import a UTF-8 text file of up to 8,192 characters.'));
    const text=(await file.text()).replace(/\r\n?/g,'\n').trim();
    if(seq!==importing || !$('editor').open) return;
    if(!text || /[\u0000\ufffd]/.test(text)) throw Error(tr('请使用非空的 UTF-8 文本文件。','Use a non-empty UTF-8 text file.'));
    validateChecks(text);
    if($('checks').value.trim() && !confirm(tr('用文件内容替换当前的验证步骤？','Replace the current checks with the contents of this file?'))) return;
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
const zones=new Set(['UTC',Intl.DateTimeFormat().resolvedOptions().timeZone,...(Intl.supportedValuesOf?.('timeZone')||[])]);
for(const zone of zones) if(zone) $('timezones').append(new Option(zone,zone));
function updateResourceState() {
  const fields=$('resourceSettings').querySelectorAll('input,select');
  const custom=Array.from(fields).some(el=>el.value!==({schedule_timezone:'UTC',checkpoint_mode:'off'}[el.name]||''));
  $('resourceState').textContent=custom?tr('已自定义','Custom'):tr('默认设置','Defaults');
  const a=$('scheduleStart').value,b=$('scheduleEnd').value;
  $('scheduleEnd').setCustomValidity((a||b)&&(!a||!b||a===b)
    ?tr('请填写两个不同的时间，或将两项都留空。','Enter two different times or leave both blank.'):'');
}
$('resourceSettings').oninput=updateResourceState;
$('resourceSettings').addEventListener('invalid',()=>{ $('resourceSettings').open=true; },true);
function updateLimitState() {
  const custom=Array.from($('limits').querySelectorAll('input')).some(el=>el.value!=='');
  $('limitState').textContent=custom?tr('已自定义','Custom'):tr('默认设置','Defaults');
}
$('limits').oninput=updateLimitState;
$('limits').addEventListener('invalid',()=>{ $('limits').open=true; },true);
const proofNames=text=>[...new Set((text||'').split(/\r?\n/).map(x=>x.trim()).filter(Boolean))];
const defaultAxioms='propext\nClassical.choice\nQuot.sound';
let editorBaseline;
function showProofSettings(event) {
  const pinned=!!editorBaseline;
  const names=proofNames($('mainTheorems').value);
  const ax=$('axiomPolicy').value, coverage=$('coveragePolicy').value;
  for(const field of ['repo','branch','main_theorems','protected_definitions'])
    $('settings').elements[field].readOnly=pinned;
  $('quickNotice').hidden=$('verifyMode').value!=='quick';
  $('baselineLine').hidden=!pinned;
  const lockLabel=editorBaseline?.protection==='legacy_explicit'?
    tr('旧版显式基准 · ','Legacy explicit lock · '):tr('基准已锁定 · ','Baseline locked · ');
  $('baselineId').textContent=pinned?lockLabel+short(editorBaseline.sha):'';
  $('guardHint').textContent=pinned?tr('更换仓库、分支或受保护名称前，请先解除锁定。','Unlock before changing the repository, branch or protected names.'):
    tr('保存主定理后运行一次审计。在「验证历史 → 证明审计」中选择可信的通过记录，锁定为基准。','Save your main theorems and run an audit. In History → Proof audit, lock a trusted passing run as the baseline.');
  if(event?.target!==$('allowedAxioms')) $('allowedFields').hidden=ax==='off' && $('allowedAxioms').value===defaultAxioms;
  if(event?.target!==$('requiredModules')) $('requiredFields').hidden=coverage==='report' && !$('requiredModules').value;
  $('proofState').textContent=pinned?tr('已锁定 · ','Locked · ')+short(editorBaseline.sha):
    names.length?names.length+tr(' 个主定理',names.length===1?' main theorem':' main theorems'):
    ax==='off' && coverage==='report'?tr('仅报告','Report only'):tr('已配置','Configured');
}
function editProofSettings(p) {
  editorBaseline=p?.proof_baseline?{...p.proof_baseline,parent:p.baseline_parent,protection:p.baseline_protection}:null;
  $('baselineHistory').open=false;
  $('baselineHistory').hidden=!p?.baseline_parent;
  $('baselineEvents').replaceChildren();
  $('proofSettings').open=false;
  $('axiomPolicy').value=p?.axiom_policy||'off';
  $('allowedAxioms').value=p?.allowed_axioms??defaultAxioms;
  $('coveragePolicy').value=p?.coverage_policy||'report';
  showProofSettings();
}
function validateProofSettings(data) {
  const fail=(id,text)=>{
    $('proofSettings').open=true;
    $(id).focus();
    throw Error(text);
  };
  const main=proofNames(data.main_theorems), defs=proofNames(data.protected_definitions);
  if(!main.length && (data.axiom_policy==='main'||defs.length))
    fail('mainTheorems',tr('请至少填写一个主定理。','Enter at least one main theorem.'));
  if(main.length>32 || defs.length>32)
    fail(main.length>32?'mainTheorems':'protectedDefinitions',tr('主定理和定义各限 32 个。','Enter up to 32 main theorems and 32 definitions.'));
  if(proofNames(data.allowed_axioms).includes('sorryAx'))
    fail('allowedAxioms',tr('白名单中不能包含 sorryAx。','Remove sorryAx from the allowlist.'));
  if(data.coverage_policy==='required' && !proofNames(data.required_modules).length)
    fail('requiredModules',tr('请至少填写一个必审模块。','Enter at least one required module.'));
}
$('proofSettings').oninput=showProofSettings;
async function loadBaseline(id) {
  const res=await fetch('/api/baseline?id='+encodeURIComponent(id),{signal:AbortSignal.timeout(10000)});
  const data=await res.json();
  if(res.status===401) lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
  if(!res.ok) throw Error(localizeError(data.error));
  return data;
}
$('baselineHistory').ontoggle=async()=>{
  if(!$('baselineHistory').open) return;
  const id=editing, el=$('baselineEvents');
  el.textContent=tr('读取中…','Loading…');
  try {
    const {history}=await loadBaseline(id);
    if(editing!==id || !$('baselineHistory').open) return;
    const labels={lock:tr('锁定','Lock'),unlock:tr('解除锁定','Unlock'),
      replace:tr('更换','Replace'),restore:tr('恢复','Restore')};
    el.replaceChildren();
    if(!history.length) el.textContent=tr('旧版基准没有审批记录。','This legacy lock has no approval record.');
    for(const item of history.reverse()) {
      const line=document.createElement('code');
      line.textContent=new Date(item.timestamp*1000).toLocaleString()+' · '+labels[item.action]+' · '+
        short(item.parent_id)+' → '+short(item.revision_id)+' · '+item.actor+' · '+item.reason+
        item.changes.map(c=>'\n'+c.name+' · '+short(c.before)+' → '+short(c.after)).join('');
      el.append(line);
    }
  } catch(err) { if(editing===id) el.textContent=err.message; }
};
$('unlockBaseline').onclick=async()=>{
  const id=editing, baseline=editorBaseline;
  if(!baseline || !confirm(tr('立即解除基准锁定？后续审计只检查声明是否存在，直到重新锁定基准。','Unlock this baseline now? Future audits will only check declaration presence until a new baseline is locked.')+'\n'+baseline.sha)) return;
  $('unlockBaseline').disabled=$('saveProject').disabled=true;
  try {
    await post('baseline',{id,action:'unlock',run_id:baseline.run_id,expected_parent:baseline.parent});
    if(editing===id && editorBaseline===baseline) {
      editorBaseline=null;
      $('baselineHistory').open=false;
      $('formError').textContent='';
      showProofSettings();
    }
    await refresh();
  } catch(err) { if(editing===id) $('formError').textContent=err.message; }
  finally { $('unlockBaseline').disabled=$('saveProject').disabled=false; }
};
function editor(p) {
  editing=p?.id||''; $('settings').reset(); $('formError').textContent='';
  $('formTitle').textContent=p?tr('编辑仓库','Edit repository'):tr('添加仓库','Add repository'); $('remove').hidden=!p;
  if(p) for(const el of $('settings').elements) if(el.name) el.value=p[el.name]??'';
  $('settings').elements.leanchecker.value=p?.leanchecker || 'inherit';
  $('settings').elements.version_policy.value=p?.version_policy || 'pinned';
  $('warningPolicy').value=p?.warning_policy||'project';
  $('verifyMode').value=p?.verify_mode||'inherit';
  $('queuePolicy').value=p?.queue_policy||'all';
  $('failFast').value=p?.fail_fast||'yes';
  editProofSettings(p);
  showPolicy();
  $('unsafeToken').hidden=safeTransport;
  $('credentials').open=false;
  $('scheduleTimezone').value=p?.schedule_timezone||'UTC';
  $('checkpointMode').value=p?.checkpoint_mode||'off';
  $('resourceSettings').open=false; updateResourceState();
  $('limits').open=false; updateLimitState();
  $('extraChecks').open=!!p?.checks;
  credentialStatus(); checkCount();
  $('editorFields').scrollTop=0;
  $('editor').showModal();
}
$('settings').onsubmit=async e=>{
  e.preventDefault(); const data=Object.fromEntries(new FormData(e.target));
  for(const el of document.querySelectorAll('#limits input,#resourceSettings input[type=number]')) if(el.value!=='') data[el.name]=String(el.valueAsNumber);
  data.repo=repoName(data.repo);
  data.clear_token=$('clearToken').checked;
  const token=$('githubToken').value.trim();
  $('formError').textContent='';
  try {
    if([data.repo,data.branch,data.targets].some(value=>/(github_pat_|ghp_)[a-zA-Z0-9_]{20,}/.test(value)))
      throw Error(tr('请仅在「私有仓库令牌」中填写令牌。','Enter tokens only in the private repository token field.'));
    checkCommitTarget(data.targets,rows.find(p=>p.id===editing)?.source?.sha);
    validateProofSettings(data);
    validateChecks(data.checks);
    if(token && !data.clear_token) {
      if(!/^(github_pat_|ghp_)[a-zA-Z0-9_]{20,250}$/.test(token)) throw Error(tr('请使用 GitHub 个人访问令牌，建议创建只读的细粒度令牌。','Use a GitHub personal access token. We recommend a read-only, fine-grained token.'));
      if(!safeTransport && !confirm(tr('当前 HTTP 连接未加密，网络中的其他人可能读取你的 GitHub 令牌。确定继续发送？','This HTTP connection is unencrypted. Others on the network could read your GitHub token. Send it anyway?'))) return;
      data.github_token=token;
    }
    $('saveProject').disabled=true;
    $('githubToken').value='';
    credentialStatus();
    await mutate(editing?'edit':'add',{...data,id:editing});
  } catch(err) {
    $('formError').textContent=err.message+(data.github_token?tr(' 请重新输入令牌。',' Re-enter the token.'):'');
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
$('remove').onclick=()=>{if(confirm(tr('移除这个仓库的监控？正在运行的验证会完成，本地缓存和远程仓库将保留。','Stop monitoring this repository? Active runs will finish. The local cache and remote repository will be kept.'))) mutate('remove',{id:editing}).catch(e=>toast(e.message));};
$('pause').onclick=()=>mutate(current().paused?'resume':'pause',{id:selected}).catch(e=>toast(e.message));
const modes={
  inherit:tr('按配置验证','Configured'),
  quick:tr('快速验证','Quick build'),
  daily:tr('日常验证','Daily'),
  full:tr('完整验证','Full'),
  paper:tr('论文级验证','Paper')
};
const modeHints={
  inherit:tr('使用分支的严格模式和内核复检设置。','Uses the branch settings for strict checks and kernel replay.'),
  quick:tr('仅构建所选目标，跳过声明审计、证明保护、内核复检和自定义步骤。','Builds only the selected targets. Skips the audit, proof safeguards, replay and custom checks.'),
  daily:tr('构建并审计声明，按分支设置执行严格检查和自定义步骤，跳过内核复检。','Builds and audits declarations with branch strictness and custom checks. Skips replay.'),
  full:tr('对所选目标强制执行严格检查和内核复检。','Requires strict checks and kernel replay for the selected targets.'),
  paper:tr('在干净的工作目录中完整验证所选目标，耗时可能更长。','Runs full checks on the selected targets in a clean workspace. This may take longer.')
};
const policies={
  all:tr('逐个验证','Every commit'),
  latest:tr('仅最新提交','Latest only'),
  hybrid:tr('旧提交快速验证','Hybrid'),
  manual:tr('仅手动验证','Manual only')
};
const policyHints={
  latest:tr('有新提交时，取消仍在等待的旧自动任务。','New commits replace older waiting automatic jobs.'),
  hybrid:tr('等待中的旧自动任务仅构建，最新提交使用分支模式。','Older waiting automatic jobs use quick builds. The latest uses the branch mode.'),
  manual:tr('继续同步分支，取消等待中的自动任务。后续验证需手动加入队列。','Sync stays on. Waiting automatic jobs are cancelled. Add new runs manually.')
};
const fastChoices={yes:tr('复检前停止','Stop before replay'),no:tr('继续复检','Continue replay')};
const optionList=choices=>Object.entries(choices).map(([k,v])=>'<option value="'+k+'">'+esc(v)+'</option>').join('');
$('verifyMode').innerHTML=optionList(modes);
$('queuePolicy').innerHTML=optionList(policies);
$('failFast').innerHTML=optionList(fastChoices);
function scopeText(o) {
  if(!o?.mode && !o?.targets) return '';
  return [modes[o.mode],o.targets].filter(Boolean).join(' · ');
}
function showPolicy() {
  $('quickNotice').hidden=$('verifyMode').value!=='quick';
  const mode=$('verifyMode').value, policy=$('queuePolicy').value;
  $('modeHint').textContent=modeHints[mode];
  $('queueHint').textContent=policyHints[policy]||'';
  $('queueHint').hidden=!policyHints[policy];
  $('strictField').hidden=!['inherit','daily'].includes(mode);
  $('replayField').hidden=$('checkerHint').hidden=mode!=='inherit';
  const fields=$('settings').elements;
  $('fastField').hidden=!canStop(mode,{strict:fields.strict.value,leanchecker:fields.leanchecker.value});
}
function canStop(mode,p) {
  return ['full','paper'].includes(mode) || (mode==='inherit' && p.strict!=='no' && p.leanchecker!=='no');
}
for(const field of ['verify_mode','queue_policy','strict','leanchecker']) $('settings').elements[field].onchange=showPolicy;
let startProject;
function previewRun() {
  const mode=$('runMode').value || startProject.verify_mode || 'inherit';
  $('runHint').textContent=modeHints[mode];
  $('runFastField').hidden=!canStop(mode,startProject);
}
$('runMode').onchange=previewRun;
$('run').onclick=()=>{
  startProject=current();
  $('runForm').reset();
  const p=startProject, branch=tr('跟随分支','Branch default');
  $('startSha').textContent=short(p.source.sha);
  $('startBranch').textContent=p.repo+' · '+p.branch;
  $('runMode').innerHTML=optionList({'':branch+' · '+modes[p.verify_mode||'inherit'],quick:modes.quick,daily:modes.daily,full:modes.full,paper:modes.paper});
  $('runTargets').placeholder=p.targets?branch+' · '+p.targets:tr('留空沿用分支目标','Leave blank for branch targets');
  $('runFailFast').innerHTML=optionList({'':branch+' · '+fastChoices[p.fail_fast||'yes'],...fastChoices});
  $('startError').textContent='';
  previewRun();
  $('runDialog').showModal();
};
$('cancelRunDialog').onclick=()=>$('runDialog').close();
function checkCommitTarget(target,sha) {
  const value=(target||'').trim().toLowerCase();
  if(/^[0-9a-f]{7,40}$/.test(value)&&sha?.toLowerCase().startsWith(value))
    throw Error(tr('构建目标与提交号相同。请清空分支构建目标以使用默认目标，或填写完整的 Lake 目标名。','Build target matches the commit SHA. Clear the branch target or use a qualified Lake target.'));
}
$('runForm').onsubmit=async e=>{
  e.preventDefault();
  const data={id:startProject.id,sha:startProject.source.sha};
  if($('runMode').value) data.mode=$('runMode').value;
  if($('runTargets').value.trim()) data.targets=$('runTargets').value.trim();
  if(!$('runFastField').hidden && $('runFailFast').value) data.fail_fast=$('runFailFast').value==='yes';
  $('submitRun').disabled=true;
  try {
    if(data.sha!==current()?.source.sha || data.id!==selected) throw Error(tr('分支已更新，请重新打开验证窗口。','The branch changed. Reopen the run dialog.'));
    if(/github_pat_|ghp_/i.test(data.targets||'')) throw Error(tr('构建目标不能包含令牌。','Remove tokens from build targets.'));
    checkCommitTarget(data.targets||startProject.targets,data.sha);
    await post('run',data);
    $('runDialog').close();
    refresh();
    toast(tr('已加入验证队列','Added to the verification queue'));
  } catch(err) { $('startError').textContent=err.message; }
  finally { $('submitRun').disabled=false; }
};

// Bind a preview to one dialog, branch and request. A late poll cannot authorize a new cleanup.
let cacheView=null;
function cacheCurrent(view) {
  const p=current();
  return !!view && view===cacheView && $('cacheDialog').open && !$('session').hidden &&
    p?.id===view.id && p.repo===view.repo && p.branch===view.branch;
}
function closeCache() {
  clearTimeout(cacheView?.timer);
  cacheView=null;
  if($('cacheDialog').open) $('cacheDialog').close();
}
function cacheStatus(state,message,retry=false) {
  const status=$('cacheStatus');
  status.dataset.state=state;
  status.classList.toggle('warning',retry);
  status.textContent=message;
  status.hidden=false;
  $('refreshCache').hidden=!retry && state!=='ready' && state!=='done';
  $('cacheUsage').hidden=true;
  $('cacheConfirmation').hidden=true;
  $('clearBuildCache').disabled=$('clearProjectCache').disabled=$('confirmCacheClear').disabled=true;
}
function cacheFailure(state) {
  const errors={
    busy:tr('验证器正忙，请稍后重新扫描。','The verifier is busy. Rescan in a moment.'),
    offline:tr('验证器已离线，恢复连接后请重新扫描。','The verifier is offline. Rescan once it reconnects.'),
    stale:tr('缓存预览已失效，请重新扫描。','The cache preview has expired. Rescan before clearing.'),
    error:tr('无法确认缓存状态，请重新扫描。','Could not verify the current cache state. Rescan to try again.')
  };
  cacheStatus(state,errors[state],true);
}
function showCacheUsage(view,{state,usage,token,freed}) {
  const bytes=['total','build','dependencies','other','toolchains','free','capacity'];
  const valid=n=>Number.isSafeInteger(n) && n>=0;
  if(!usage || !bytes.every(key=>valid(usage[key])) || !valid(usage.variants) ||
     usage.build>usage.total || usage.free>usage.capacity || typeof token!=='string' || !token)
    return cacheFailure('error');
  const result=valid(freed)?tr('已清理 ','Cleared ')+byteSize(freed):tr('已完成清理。','Cleanup complete.');
  cacheStatus(state,state==='done'?result:usage.total?'':tr('此分支没有可清理的缓存。','This branch has no cache to clear.'));
  for(const key of bytes) $('cache'+key[0].toUpperCase()+key.slice(1)).textContent=byteSize(usage[key]);
  $('cacheVariants').textContent=usage.variants;
  let offset=0;
  const parts=$('cacheBar').children;
  [usage.build,usage.dependencies,usage.other].forEach((value,i)=>{
    const width=usage.total?100*value/usage.total:0;
    parts[i].setAttribute('x',offset);
    parts[i].setAttribute('width',width);
    offset+=width;
  });
  view.usage=usage;
  view.token=token;
  $('clearBuildCache').disabled=!usage.build;
  $('clearProjectCache').disabled=!usage.total;
  $('cacheUsage').hidden=false;
}
async function requestCache(view,params) {
  if(!cacheCurrent(view)) return;
  try {
    const data=await post('cache',{id:view.id,...params},AbortSignal.timeout(15000));
    if(!cacheCurrent(view)) return;
    const state=data.state;
    if(['busy','offline','stale','error'].includes(state)) return cacheFailure(state);
    if(view.request && data.request!==view.request) return cacheFailure('stale');
    if(!view.request) {
      if(state!=='pending' || typeof data.request!=='string' || !/^[a-f0-9]{32}$/.test(data.request))
        return cacheFailure('error');
      view.request=data.request;
    }
    if(state===(view.clearing?'done':'ready')) return showCacheUsage(view,data);
    if(!['pending','scanning','clearing'].includes(state)) return cacheFailure('error');
    const waiting=view.clearing?
      tr('正在清理，关闭窗口不会取消操作。','Clearing cache. Closing this window will not cancel cleanup.'):
      tr('正在统计磁盘占用…','Measuring disk usage…');
    cacheStatus(state,waiting);
    view.timer=setTimeout(()=>requestCache(view,{action:'status',request:view.request}),2000);
  } catch {
    if(cacheCurrent(view)) cacheFailure('error');
  }
}
function startCache(params) {
  const {id,repo,branch}=current();
  clearTimeout(cacheView?.timer);
  const view=cacheView={id,repo,branch,clearing:params.action==='clear'};
  cacheStatus('pending',view.clearing?tr('正在提交清理请求…','Requesting cleanup…'):tr('正在请求扫描…','Requesting a scan…'));
  $('cacheDialog').scrollTop=0;
  requestCache(view,params);
}
$('openCache').onclick=()=>{
  const p=current();
  if(!p || $('session').hidden || $('cacheDialog').open) return;
  $('cacheRepo').textContent=p.repo;
  $('cacheBranch').textContent=p.branch;
  $('cacheDialog').showModal();
  startCache({action:'scan'});
};
$('closeCache').onclick=closeCache;
$('cacheDialog').onclose=()=>{ if(!$('cacheDialog').open) closeCache(); };
$('refreshCache').onclick=()=>{
  if(cacheCurrent(cacheView) && !$('refreshCache').hidden) startCache({action:'scan'});
};
function previewCacheClear(scope) {
  const view=cacheView, build=scope==='build';
  if(!cacheCurrent(view) || !view.token || $('cacheUsage').hidden) return;
  const estimate=build?view.usage.build:view.usage.total;
  if(!estimate) return;
  view.scope=scope;
  $('cacheScope').textContent=build?tr('清理编译产物？','Clear build outputs?'):tr('清理全部项目缓存？','Clear all project cache?');
  $('cacheWarning').textContent=build?
    tr('只删除此分支所有目标根目录下的 .lake/build。下次验证时将重新编译。',
       'Only the root .lake/build directory of each target on this branch will be removed. The next run will rebuild the project.'):
    tr('将删除此分支所有目标的工作副本、依赖和编译产物。下次验证需要重新下载并构建。',
       'All checkouts, dependencies and build outputs for this branch will be removed. The next run will download and rebuild them.');
  $('cacheEstimate').textContent=byteSize(estimate);
  $('cacheUsage').hidden=$('cacheStatus').hidden=$('refreshCache').hidden=true;
  $('cacheConfirmation').hidden=$('confirmCacheClear').disabled=false;
  $('cacheDialog').scrollTop=0;
  $('cancelCacheClear').focus();
}
$('clearBuildCache').onclick=()=>previewCacheClear('build');
$('clearProjectCache').onclick=()=>previewCacheClear('project');
$('cancelCacheClear').onclick=()=>{
  if(!cacheCurrent(cacheView) || !cacheView.scope) return;
  const build=cacheView.scope==='build';
  delete cacheView.scope;
  $('cacheConfirmation').hidden=$('confirmCacheClear').disabled=true;
  $('cacheUsage').hidden=$('cacheStatus').hidden=$('refreshCache').hidden=false;
  $(build?'clearBuildCache':'clearProjectCache').focus();
};
$('confirmCacheClear').onclick=()=>{
  const view=cacheView;
  if(!cacheCurrent(view) || !view.token || !view.scope || $('cacheConfirmation').hidden || $('confirmCacheClear').disabled) return;
  startCache({action:'clear',scope:view.scope,token:view.token});
};

let queueProject, queueTimer, queueVersion=0, queueRows=[], queueBusy=false, queueHTML='';
const queueActions={top:tr('置顶','Move to top'),up:tr('上移','Move up'),down:tr('下移','Move down'),cancel:tr('取消任务','Cancel job')};
function renderQueue(jobs) {
  queueRows=jobs;
  const waiting=jobs.filter(job=>job.state!=='RUNNING');
  $('queueCount').textContent=waiting.length+tr(' 个等待中',' waiting');
  $('clearQueue').disabled=!waiting.length;
  const html=jobs.map(j=>{
    const active=j.state==='RUNNING';
    const label=j.cancel_requested?tr('正在取消','Cancelling'):active?names.RUNNING:j.state==='REQUESTED'?tr('待同步','Awaiting sync'):names.PENDING;
    const action=(key,disabled=false)=>{
      const text=queueActions[key]+' · '+short(j.sha);
      return '<button class="plain'+(key==='cancel'?' danger':'')+'" data-action="'+key+'" title="'+esc(text)+'" aria-label="'+esc(text)+'"'+(disabled?' disabled':'')+'>'+icon(key==='cancel'?'close':key)+'</button>';
    };
    const controls=active?'':action('top',j===waiting[0])+action('up',j===waiting[0])+action('down',j===waiting.at(-1));
    const options={mode:queueProject.verify_mode||'inherit',targets:queueProject.targets,...j.options};
    return '<article data-seq="'+j.seq+'"><div class="jobInfo"><div><span class="badge '+(active?'RUNNING':'PENDING')+'">'+label+'</span><code>'+esc(short(j.sha))+'</code>'+
      '<small>'+esc(j.request?tr('手动','Manual'):tr('自动','Auto'))+'</small></div>'+
      (j.subject?'<strong title="'+esc(j.subject)+'">'+esc(j.subject)+'</strong>':'')+
      '<small>'+esc(scopeText(options))+'</small></div><div class="jobActions">'+controls+action('cancel',j.cancel_requested)+'</div></article>';
  }).join('')||'<p class="emptyQueue">'+tr('暂无验证任务','No active or waiting jobs')+'</p>';
  if(queueHTML!==html) {
    queueHTML=html;
    $('queueJobs').innerHTML=html;
  }
}
async function loadQueue() {
  clearTimeout(queueTimer);
  const version=++queueVersion;
  try {
    const response=await fetch('/api/queue?id='+encodeURIComponent(queueProject.id),{signal:AbortSignal.timeout(10000)});
    if(response.status===401) return lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
    const data=await response.json();
    if(version!==queueVersion || !$('queueDialog').open) return;
    if(!response.ok) throw Error(localizeError(data.error));
    renderQueue(data.jobs);
    if($('queueError').dataset.offline) $('queueError').textContent='';
  } catch(err) {
    if(version===queueVersion) {
      $('queueError').dataset.offline='true';
      $('queueError').textContent=err.message;
    }
  } finally {
    if(version===queueVersion && $('queueDialog').open) queueTimer=setTimeout(loadQueue,2000);
  }
}
$('openQueue').onclick=()=>{
  queueProject=current();
  queueHTML='';
  $('queueBranch').textContent=[queueProject.repo,queueProject.branch,policies[queueProject.queue_policy||'all']].join(' · ');
  $('queueError').textContent=$('queueJobs').textContent='';
  $('queueCount').textContent=tr('读取队列…','Loading queue…');
  $('clearQueue').disabled=true;
  $('queueDialog').showModal();
  loadQueue();
};
$('closeQueue').onclick=()=>$('queueDialog').close();
$('queueDialog').onclose=()=>{ clearTimeout(queueTimer); queueVersion++; };
async function changeQueue(action,job) {
  if(queueBusy) return;
  const data={id:queueProject.id,action};
  if(job) {
    data.seq=job.seq;
    if(job.state==='RUNNING') data.run_id=job.run_id;
  }
  if(action==='clear' && !confirm(tr('取消此分支的所有等待任务？正在验证的任务会继续。','Cancel all waiting jobs on this branch? Running jobs will continue.'))) return;
  if(action==='cancel' && !confirm((data.run_id?tr('停止正在运行的验证？','Stop the running verification?'):tr('取消这个等待任务？','Cancel this waiting job?'))+' '+short(job.sha))) return;
  queueBusy=true;
  clearTimeout(queueTimer);
  const version=++queueVersion;
  $('queueJobs').inert=true;
  $('clearQueue').disabled=true;
  $('queueError').textContent='';
  delete $('queueError').dataset.offline;
  try {
    await post('queue',data);
    refresh();
  } catch(err) {
    if(version===queueVersion) $('queueError').textContent=err.message;
  } finally {
    queueBusy=false;
    $('queueJobs').inert=false;
    if(version===queueVersion && $('queueDialog').open) loadQueue();
  }
}
$('queueJobs').onclick=e=>{
  const button=e.target.closest('[data-action]');
  if(!button) return;
  const job=queueRows.find(j=>j.seq===Number(button.closest('[data-seq]').dataset.seq));
  if(job) changeQueue(button.dataset.action,job);
};
$('clearQueue').onclick=()=>changeQueue('clear');

for(const [button,render] of [[$('liveWarnings'),renderLogs],[$('historyWarnings'),historicalLog]]) {
  button.onclick=()=>{
    button.setAttribute('aria-expanded',String(button.getAttribute('aria-expanded')!=='true'));
    render();
  };
}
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
    toast(tr('日志已复制','Log copied'));
  }catch{toast(tr('无法复制，请下载日志','Copy failed. Download the log instead.'));}
};
$('download').onclick=()=>{
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([$('logs')._original??raw],{type:'text/plain'}));
  link.download=current().repo.replace('/','-')+'-'+short(current().result.sha)+'.log';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);
};

function renderMetrics(metrics, now, memory) {
  const bytes=n=> n>=2**40 ? (n/2**40).toFixed(1)+' TiB'
    : n>=2**30 ? (n/2**30).toFixed(1)+' GiB' : (n/2**20).toFixed(0)+' MiB';
  const meter=(name,value,label)=>'<span>'+name+'<progress aria-label="'+name+'" value="'+Math.max(0,Math.min(value||0,100))+'" max="100"></progress><b>'+label+'</b></span>';
  const usage=(name,used,total)=>meter(name,total?used/total*100:0,total?bytes(used)+' / '+bytes(total):'—');
  const name=tr('验证容器内存','Verifier memory');
  const fresh=!!memory; // The server validates freshness once for both live views.
  const hasUsage=fresh && Number.isFinite(memory.memory_bytes) && memory.memory_bytes>=0;
  const limited=fresh && memory.limit_status==='limited' && Number.isFinite(memory.memory_limit_bytes) && memory.memory_limit_bytes>0;
  const fallback=!fresh?tr('暂无数据','No data'):
    memory.limit_status==='unlimited'?tr('未设上限','Unlimited'):
    limited?byteSize(memory.memory_limit_bytes):tr('上限未知','Unknown limit');
  const verifier=hasUsage && limited
    ? meter(name,memory.memory_bytes/memory.memory_limit_bytes*100,byteSize(memory.memory_bytes)+' / '+byteSize(memory.memory_limit_bytes))
    : '<span class="verifierMemory">'+name+' <b>'+(hasUsage?byteSize(memory.memory_bytes)+' / ':limited?'— / ':'')+fallback+'</b></span>';
  const pending=rows.reduce((n,p)=>n+(p.paused?0:Math.max(0,(p.pending||0)-(p.state==='RUNNING'?1:0))),0);
  const queue='<span class="queueCount">'+icon('clock')+' '+tr('等待验证','Queued')+' <b>'+pending+'</b></span>';
  if(!metrics || now-metrics.timestamp>90) {
    $('metrics').innerHTML=queue+verifier+'<span>'+tr('暂无验证节点数据','No verifier metrics available')+'</span>';
    return;
  }
  const cpu=metrics.cpu_percent;
  $('metrics').innerHTML=queue+meter('CPU',cpu,Number.isFinite(cpu)?cpu.toFixed(1)+'%':'—')+
    usage(tr('主机内存','Host memory'),metrics.memory_used,metrics.memory_total)+verifier+usage(tr('磁盘','Disk'),metrics.disk_used,metrics.disk_total);
}

// History pagination and filters survive navigation back to the live workspace.
const PAGE_SIZE=20;
let offset=0, branches=[], historyTimer, historySeq=0, detailSeq=0, detailTimer, detailRun;
const localTime=sec=>sec?new Date(sec*1000).toLocaleString('sv-SE',{hour12:false}):'—';
function duration(ms) {
  if(!Number.isFinite(ms)) return '—';
  if(ms<1000) return ms+tr(' 毫秒',' ms');
  if(ms<60000) return (ms/1000).toFixed(1)+tr(' 秒','s');
  return elapsed(Math.floor(ms/1000));
}
function showPage(page) {
  for(const [panel,nav] of [['workspace','dashboardNav'],['history','historyNav'],['about','aboutNav']]) {
    $(panel).hidden=panel!==page;
    $(nav).setAttribute('aria-current',panel===page?'page':'false');
    if(panel===page) document.title=$(nav).textContent+' · LeanHarbor';
  }
  window.scrollTo(0,0);
  clearTimeout(historyTimer); historySeq++;
  if(page==='history') loadHistory();
}
function resetHistory() {
  showPage('workspace');
  clearPlan=null;
  $('clearDialog').close();
  $('reportDialog').close();
  $('runDetail').close();
  $('compareDialog').close();
  historyRuns=[];
  setComparing(false);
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
  populateOptions('repoFilter',tr('全部仓库','All repositories'),branches.map(p=>p.repo),repo);
  populateOptions('branchFilter',tr('全部分支','All branches'),branches.filter(p=>!repo||p.repo===repo).map(p=>p.branch),branch);
}
function setFilters(project={}) {
  setOptions(project.repo||'',project.branch||'');
  $('statusFilter').value='';
  $('shaFilter').value='';
  offset=0;
}
async function getJSON(path,timeout=12000) {
  const response=await fetch('/api/history'+path,{signal:AbortSignal.timeout(timeout)});
  if(response.status===401) lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
  const data=await response.json();
  if(!response.ok) throw Error(localizeError(data.error)||tr('无法读取记录，请稍后重试','Could not fetch records. Please try again later.'));
  return data;
}
// A comparison follows two immutable run IDs, even across filters and pages.
let historyRuns=[], comparing=false, compareBase=null, compareHead=null;
let compareOffset=0, compareTimer, compareRequest;
const compareLimit=20;
const compareLabels={
  all:tr('变化及待确认','Changes and unknowns'), added:tr('新增','Added'), removed:tr('移除','Removed'),
  changed:tr('已修改','Changed'), type:tr('命题变化','Type changed'), proof:tr('证明变化','Proof changed'),
  closed:tr('不再依赖 sorry','No longer uses sorry'), reopened:tr('新增 sorry 依赖','Now uses sorry'),
  axioms:tr('公理变化','Axioms changed'), dependencies:tr('依赖变化','Dependencies changed'),
  main:tr('主定理','Main theorems'), unknown:tr('待确认','Unknown'), unchanged:tr('未变化','Unchanged')
};
function disabledComparison(r) {
  if(r.has_audit===false||r.state==='RUNNING'||r.options?.mode==='quick') return tr('请选择已结束且有声明审计的记录','Choose a finished run with a declaration audit');
  if(compareBase && (r.repo!==compareBase.repo||r.branch!==compareBase.branch))
    return tr('请选择同一仓库和分支','Choose the same repository and branch');
  return '';
}
function setComparing(on,base=null) {
  comparing=on; compareBase=base;
  toggle($('startCompare'),on);
  $('compareChoice').hidden=!on;
  $('clearCompareBase').hidden=!base;
  $('comparePrompt').textContent=base?
    tr('基准 ','Base ')+base.repo+' · '+base.branch+' · '+short(base.sha)+' · '+attemptLabel(base.attempt)+
      tr('。请选择同一分支的另一条审计记录。','. Select another audited run on this branch.'):
    tr('先选择一条有声明审计的记录作为比较基准。','Select an audited run as the base for comparison.');
  if(historyRuns.length) $('historyList').innerHTML=historyRuns.map(runRow).join('');
}
function chooseRun(id) {
  const run=historyRuns.find(r=>r.id===id);
  if(!run||disabledComparison(run)) return;
  if(!compareBase||compareBase.id===id) {
    setComparing(true,compareBase?null:run);
    [...$('historyList').children].find(node=>node.dataset.run===id)?.focus({preventScroll:true});
    return;
  }
  compareHead=run;
  $('compareQuery').value='';
  $('compareStatus').innerHTML=optionList(compareLabels);
  $('compareDialog').showModal();
  showComparison();
}
function compareRunCard(run,label) {
  return '<div><b>'+label+'</b><code title="'+esc(run.sha)+'">'+esc(short(run.sha))+'</code>'+badge(run)+'</div>'+
    '<strong>'+esc(run.subject||tr('无提交说明','No commit message'))+'</strong>'+
    '<small>'+localTime(run.started)+' · '+esc(attemptLabel(run.attempt))+'</small>';
}
function showComparison() {
  $('compareScroll').scrollTop=0;
  $('compareBranch').textContent=compareBase.repo+' · '+compareBase.branch;
  $('compareBase').innerHTML=compareRunCard(compareBase,tr('基准','Base'));
  $('compareHead').innerHTML=compareRunCard(compareHead,tr('对比','Head'));
  $('compareOverview').hidden=$('compareFilters').hidden=true;
  compareOffset=0;
  loadComparison();
}
function compareMetric(label,before,after,format=String) {
  const show=n=>Number.isFinite(n)?format(n):'—';
  const delta=Number.isFinite(before)&&Number.isFinite(after)?after-before:null;
  const diff=delta===null?'—':delta===0?'0':(delta>0?'+':'−')+format(Math.abs(delta));
  return '<div><small>'+label+'</small><strong>'+esc(diff)+'</strong><span>'+esc(show(before))+
    icon('arrow')+esc(show(after))+'</span></div>';
}
function compareLists(label,change) {
  if(!change || (!change.added.length&&!change.removed.length)) return '';
  const lines=(names,sign,cls)=>names.length?'<div class="'+cls+'">'+names.map(n=>
    '<code>'+sign+' '+esc(n)+'</code>').join('')+'</div>':'';
  return '<details class="compareChanges"><summary>'+label+' · +'+change.added.length+' / −'+change.removed.length+
    '</summary>'+lines(change.removed,'−','minus')+lines(change.added,'+','plus')+'</details>';
}
function compareOverview(data) {
  const {base:b,head:h}=data;
  const metric=(key,label,fmt)=>compareMetric(label,b[key],h[key],fmt);
  $('compareMetrics').innerHTML=metric('theorem_count',tr('定理','Theorems'))+
    metric('unfinished_count',tr('未完成证明','Unfinished'))+
    metric('declared_axiom_count',tr('项目声明的公理','Declared axioms'))+
    metric('module_count',tr('已审计模块','Audited modules'))+
    metric('duration_ms',tr('验证耗时','Duration'),duration)+
    metric('peak_rss_bytes',tr('复检进程峰值 RSS','Peak replay RSS'),byteSize);
  const warnings={
    scope:tr('构建目标不同。','Build targets differ.'),modules:tr('审计模块不同。','Audited modules differ.'),
    coverage:tr('有源码未纳入审计。','Some sources were not audited.'),
    mode:tr('验证模式不同。','Verification modes differ.'),
    toolchain:tr('Lean 版本不同，编译后的表达式可能变化。','Lean versions differ and may affect compiled expressions.'),
    main:tr('监控的主定理不同。','The watched main theorems differ.'),
    partial:tr('部分记录缺少可比的指纹，无法确认命题或证明是否相同。','Missing fingerprints prevent some type or proof comparisons.')
  };
  const notes=data.warnings.map(code=>warnings[code]).filter(Boolean);
  if(data.warnings.some(k=>['scope','modules','coverage'].includes(k)))
    notes.push(tr('新增和移除仅表示审计清单的变化。','Additions and removals refer only to the audited lists.'));
  $('compareWarnings').hidden=!notes.length;
  $('compareWarnings').textContent=notes.join(' ');
  const scope=r=>[r.toolchain,modes[r.mode]||r.mode,
    r.targets==null?tr('目标未知','Targets unknown'):r.targets.join(' ')||tr('默认目标','Default targets')].filter(Boolean).join(' · ');
  $('compareScope').innerHTML='<details class="compareChanges"><summary>'+tr('验证范围','Verification scope')+
    '</summary><code>'+tr('基准','Base')+' · '+esc(scope(b))+'</code><code>'+tr('对比','Head')+' · '+esc(scope(h))+'</code></details>'+
    compareLists(tr('公理声明','Declared axioms'),data.declared_axioms)+compareLists(tr('模块','Modules'),data.modules);
  $('compareOverview').hidden=$('compareFilters').hidden=false;
  for(const option of $('compareStatus').options)
    option.textContent=compareLabels[option.value]+' ('+data.counts[option.value]+')';
}
// Highlight only the differing display range. Fingerprints determine the verdict.
function compareType(text,other) {
  if(!other||text===other) return esc(text);
  const a=Array.from(text),b=Array.from(other);
  let start=0,end=0;
  while(start<a.length && a[start]===b[start]) start++;
  while(end<Math.min(a.length,b.length)-start && a[a.length-1-end]===b[b.length-1-end]) end++;
  const tail=a.length-end;
  if(tail===start) return esc(text);
  return esc(a.slice(0,start).join(''))+'<mark>'+esc(a.slice(start,tail).join(''))+'</mark>'+esc(a.slice(tail).join(''));
}
function compareSide(row,run,label,other,typeChanged) {
  if(!row) return '<div><b>'+label+'</b><p>'+tr('该记录中未审计此定理','Not in this audit')+'</p></div>';
  const location=esc((row.source||row.module||'—')+(row.line?':'+row.line:''));
  const link=row.source_url?.startsWith('https://github.com/'+run.repo+'/blob/'+run.sha+'/')
    ?'<a class="issueSource" href="'+esc(row.source_url)+'" target="_blank" rel="noopener noreferrer">'+location+icon('external')+'</a>':location;
  const list=(title,names)=>names?.length?'<p>'+title+' · '+esc(names.join(' · '))+'</p>':'';
  return '<div><b>'+label+' · '+esc(short(run.sha))+'</b><p>'+link+'</p>'+
    (row.type?'<pre>'+compareType(row.type,typeChanged && other?.type)+(row.type_truncated?' …':'')+'</pre>':'<p>'+tr('无命题文本','Type unavailable')+'</p>')+
    (row.unfinished?'<small class="danger">'+tr('依赖 sorry','Uses sorry')+'</small>':'')+
    (!other?list(tr('公理','Axioms'),row.axioms)+list(tr('直接依赖','Direct dependencies'),row.dependencies):'')+'</div>';
}
function compareItem(item) {
  const label=k=>k==='module'?tr('模块变化','Module changed'):compareLabels[k];
  const changes=item.changes.length?item.changes:[item.status];
  const both=item.before&&item.after;
  const evidence=value=>value===true?tr('已变化','Changed'):value===false?tr('未变化','Unchanged'):tr('待确认','Unknown');
  return '<details class="compareItem" data-name="'+esc(item.name)+'"><summary><code>'+esc(item.name)+'</code>'+
    '<span class="diffTags">'+(item.is_main?'<span class="diffTag main">'+tr('主定理','Main theorem')+'</span>':'')+
    changes.map(k=>'<span class="diffTag '+esc(k)+'">'+esc(label(k))+'</span>').join('')+'</span></summary>'+
    '<div class="compareEvidence">'+(both?'<p>'+tr('命题结构','Type structure')+' · '+evidence(item.type_changed)+
      '　'+tr('证明项','Proof term')+' · '+evidence(item.proof_changed)+'</p>':'')+
    '<div class="compareSides">'+compareSide(item.before,compareBase,tr('基准','Base'),item.after,item.type_changed)+
    compareSide(item.after,compareHead,tr('对比','Head'),item.before,item.type_changed)+'</div>'+
    compareLists(tr('公理依赖','Axiom dependencies'),item.axioms)+
    compareLists(tr('直接依赖','Direct dependencies'),item.dependencies)+'</div></details>';
}
function cancelComparison() {
  clearTimeout(compareTimer);
  compareRequest?.abort();
  compareRequest=null;
}
function loadComparison(delay=0) {
  cancelComparison();
  const request=compareRequest=new AbortController();
  const params=new URLSearchParams({base:compareBase.id,head:compareHead.id,q:$('compareQuery').value.trim(),
    status:$('compareStatus').value,limit:compareLimit,offset:compareOffset});
  $('compareResults').textContent='';
  $('compareCount').textContent=tr('正在比较…','Comparing…');
  $('compareError').hidden=$('retryCompare').hidden=true;
  $('comparePrev').disabled=$('compareNext').disabled=true;
  compareTimer=setTimeout(async()=>{
    const timeout=setTimeout(()=>request.abort(),30000);
    try {
      const response=await fetch('/api/compare?'+params,{signal:request.signal});
      if(request!==compareRequest) return;
      if(response.status===401) return lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
      if(response.status===404) throw Error(tr('记录不存在，请重新选择。','Run not found. Select another run.'));
      if(response.status===400) throw Error(tr('请选择同一分支中两条已完成声明审计的记录。','Choose two runs with declaration audits on the same branch.'));
      const data=await response.json();
      if(request!==compareRequest) return;
      if(!response.ok||data.base?.id!==compareBase.id||data.head?.id!==compareHead.id||
         data.base.sha!==compareBase.sha||data.head.sha!==compareHead.sha) throw Error();
      if($('compareOverview').hidden) compareOverview(data);
      $('compareCount').textContent=(data.total?(data.offset+1)+'–'+(data.offset+data.items.length):'0')+' / '+data.total;
      $('comparePrev').disabled=!data.offset;
      $('compareNext').disabled=data.offset+data.items.length>=data.total;
      $('compareResults').innerHTML=data.items.map(compareItem).join('')||
        '<p class="compareEmpty">'+tr('没有符合条件的定理。','No matching theorems.')+'</p>';
    } catch(err) {
      if(request!==compareRequest) return;
      $('compareCount').textContent='';
      $('compareError').textContent=err.name==='Error'&&err.message?err.message:tr('比较失败，请重试。','Could not compare these runs. Try again.');
      $('compareError').hidden=$('retryCompare').hidden=false;
    } finally { clearTimeout(timeout); }
  },delay);
}
$('startCompare').onclick=()=>setComparing(!comparing);
$('clearCompareBase').onclick=()=>setComparing(true);
$('stopCompare').onclick=()=>setComparing(false);
$('closeCompare').onclick=()=>$('compareDialog').close();
$('compareDialog').onclose=()=>{
  cancelComparison();
  compareHead=null;
  for(const key of ['compareResults','compareMetrics','compareWarnings','compareBranch','compareBase','compareHead','compareScope','compareError'])
    $(key).textContent='';
};
$('swapCompare').onclick=()=>{
  [compareBase,compareHead]=[compareHead,compareBase];
  setComparing(true,compareBase);
  showComparison();
};
$('compareQuery').oninput=()=>{compareOffset=0; loadComparison(230);};
$('compareStatus').onchange=()=>{compareOffset=0; loadComparison();};
$('comparePrev').onclick=()=>{compareOffset=Math.max(0,compareOffset-compareLimit); loadComparison();};
$('compareNext').onclick=()=>{compareOffset+=compareLimit; loadComparison();};
$('retryCompare').onclick=()=>loadComparison();

function runRow(r) {
  const subject=r.subject||tr('无提交说明','No commit message');
  const scope=scopeText(r.options);
  const summary=[failureTitle(r.failure),localizeError(r.summary)].filter(Boolean).join(' · ');
  const cause=r.state==='FAIL' && summary ? '<small class="cause" title="'+esc(summary)+'">'+esc(summary)+'</small>':'';
  const chosen=compareBase?.id===r.id;
  const reason=comparing && disabledComparison(r);
  const attrs=!comparing?'':reason?' disabled title="'+esc(reason)+'"':' aria-pressed="'+chosen+'"';
  return '<button class="runGrid historyRow" data-run="'+esc(r.id)+'"'+attrs+'>'+badge(r)+
    '<span class="runRepo"><b>'+esc(r.repo)+'</b><small>'+icon('branch')+esc(r.branch)+'</small></span>'+
    '<span class="runCommit"><span title="'+esc(subject)+'">'+esc(subject)+'</span><code>'+esc(short(r.sha))+'</code>'+(scope?'<small title="'+esc(scope)+'">'+esc(scope)+'</small>':'')+cause+'</span>'+
    '<time>'+localTime(r.started)+'</time>'+
    '<span class="runTime">'+duration(r.duration_ms)+'</span><span class="runAttempt">'+tr('第 '+esc(r.attempt)+' 次','#'+esc(r.attempt))+'</span>'+icon(!comparing?'next':chosen?'check':'plus')+'</button>';
}
function scheduleHistory(delay=0) {
  clearTimeout(historyTimer); historySeq++;
  offset=0; historyTimer=setTimeout(loadHistory,delay);
}
function historyFilters() {
  const filters={};
  for(const [key,id] of Object.entries({repo:'repoFilter',branch:'branchFilter',sha:'shaFilter',state:'statusFilter'})) {
    const value=$(id).value.trim();
    if(value) filters[key]=value;
  }
  if($('shaFilter').value&&!/^[0-9a-f]{1,40}$/i.test(filters.sha||'')) throw Error(tr('提交号只能包含 0–9、a–f','Use only 0–9 and a–f for the commit SHA.'));
  return filters;
}
// Bind each preview to the selected scope. A late response must never enable another deletion.
let clearPlan=null, clearFilters={};
function previewFailed(err) {
  clearPlan=null;
  $('clearScope').disabled=$('cancelClear').disabled=false;
  $('clearError').textContent=err.message;
  $('clearError').hidden=$('retryPreview').hidden=false;
  $('clearCount').textContent=tr('请重新预览删除范围','Review the scope again');
  $('confirmClear').hidden=true;
}
async function previewClear() {
  const all=$('clearScope').value==='all';
  const filters=all?{}:clearFilters;
  const plan=clearPlan={filters};
  const labels={repo:tr('仓库','Repository'),branch:tr('分支','Branch'),state:tr('结果','Result'),sha:tr('SHA 前缀','SHA prefix')};
  $('clearCriteria').innerHTML=all?tr('所有仓库、分支与提交','Every repository, branch and commit'):
    Object.entries(filters).map(([k,v])=>'<span>'+labels[k]+' · <b>'+esc(k==='state'?names[v]:v)+'</b></span>').join('');
  $('clearCount').textContent=tr('正在统计可删除的记录…','Counting eligible records…');
  $('clearError').hidden=$('retryPreview').hidden=true;
  $('confirmClear').hidden=false;
  $('confirmClear').disabled=true;
  try {
    const {count,token}=await post('history/preview',{filters});
    if(plan!==clearPlan) return;
    if(!Number.isSafeInteger(count)||count<0||(count>0&&(!token||typeof token!=='string')))
      throw Error(tr('删除预览无效','Invalid deletion preview.'));
    $('clearCount').textContent=count?tr('将删除 '+count+' 条历史记录',count+(count===1?' record will be deleted':' records will be deleted')):
      tr('没有可删除的记录','No records to delete');
    if(count) {
      plan.token=token;
      $('confirmClear').disabled=false;
    }
  } catch(err) {
    if(plan===clearPlan) previewFailed(err);
  }
}
$('clearHistory').onclick=()=>{
  try {
    clearFilters=historyFilters();
  } catch(err) {
    $('historyError').textContent=err.message;
    $('historyError').hidden=false;
    $('shaFilter').focus();
    return;
  }
  const filtered=Object.keys(clearFilters).length>0;
  $('clearScope').options[0].disabled=!filtered;
  $('clearScope').value=filtered?'filtered':'all';
  $('clearScope').disabled=$('cancelClear').disabled=false;
  $('clearDialog').showModal();
  previewClear();
};
$('clearScope').onchange=$('retryPreview').onclick=previewClear;
$('cancelClear').onclick=()=>{clearPlan=null; $('clearDialog').close();};
$('clearDialog').oncancel=e=>{
  if($('cancelClear').disabled) e.preventDefault();
  else clearPlan=null;
};
$('confirmClear').onclick=async()=>{
  const plan=clearPlan;
  if(!plan?.token||!$('clearDialog').open||$('confirmClear').disabled) return;
  $('clearScope').disabled=$('confirmClear').disabled=$('cancelClear').disabled=true;
  $('clearCount').textContent=tr('正在删除…','Deleting…');
  try {
    const {deleted}=await post('history/clear',plan);
    if(plan!==clearPlan) return;
    clearPlan=null;
    $('clearDialog').close();
    if(deleted && comparing) setComparing(false);
    if(deleted) refresh();
    toast(tr('已删除 '+deleted+' 条历史记录','Deleted '+deleted+(deleted===1?' record':' records')));
    scheduleHistory();
  } catch(err) {
    if(plan===clearPlan) previewFailed(err);
  }
};
async function loadHistory() {
  clearTimeout(historyTimer);
  if($('history').hidden) return;
  const seq=++historySeq;
  let nextDelay=6000;
  try {
    const query=new URLSearchParams({limit:PAGE_SIZE,offset,...historyFilters()});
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
    $('historyUpdated').textContent=tr('按开始时间倒序 · 更新于 ','Newest first · Updated ')+fmt(Date.now()/1000);
    historyRuns=runs;
    const content=runs.map(runRow).join('')||'<div class="noRuns">'+icon('history')+'<h2>'+tr('暂无匹配的验证记录','No matching runs')+'</h2><p>'+tr('可以调整筛选条件，或在工作台发起一次验证。','Adjust the filters or start a run from the dashboard.')+'</p></div>';
    if(content!==$('historyList').innerHTML) {
      const focused=document.activeElement?.dataset?.run;
      $('historyList').innerHTML=content;
      if(focused) [...$('historyList').children].find(node=>node.dataset.run===focused)?.focus({preventScroll:true});
    }
    $('pageTotal').textContent=tr('共 '+total+' 条记录',total+(total===1?' run':' runs'));
    $('pageNumber').textContent=(Math.floor(offset/PAGE_SIZE)+1)+' / '+Math.max(1,Math.ceil(total/PAGE_SIZE));
    $('previousPage').disabled=offset===0;
    $('nextPage').disabled=offset+PAGE_SIZE>=total;
    if(runs.some(r=>r.state==='RUNNING')) nextDelay=2000;
  } catch(err) {
    if(seq!==historySeq) return;
    $('historyError').textContent=tr('历史记录加载失败 · ','Could not load history · ')+err.message;
    $('historyError').hidden=false;
    historyRuns=[];
    $('historyList').textContent='';
    $('pageTotal').textContent=''; $('pageNumber').textContent='';
    $('previousPage').disabled=$('nextPage').disabled=true;
  } finally {
    if(seq===historySeq) historyTimer=setTimeout(loadHistory,nextDelay);
  }
}
$('dashboardNav').onclick=()=>showPage('workspace');
$('historyNav').onclick=()=>showPage('history');
$('aboutNav').onclick=$('versionLink').onclick=()=>showPage('about');
$('branchHistory').onclick=()=>{setFilters(current()); showPage('history');};
$('reloadHistory').onclick=loadHistory;
$('resetFilters').onclick=()=>{setFilters();scheduleHistory();};
$('repoFilter').onchange=()=>{setOptions($('repoFilter').value,'');scheduleHistory();};
$('branchFilter').onchange=$('statusFilter').onchange=()=>scheduleHistory();
$('shaFilter').oninput=()=>scheduleHistory(270);
$('previousPage').onclick=()=>{offset=Math.max(0,offset-PAGE_SIZE);loadHistory();};
$('nextPage').onclick=()=>{offset+=PAGE_SIZE;loadHistory();};

function showSection(active) {
  for(const key of ['log','diagnostics','audit','theorem']) {
    $(key+'Section').hidden=key!==active;
    toggle($(key+'Tab'),key===active);
  }
  if(active==='theorem' && detailRun) showTheorems(detailRun);
}
function historicalLog() {
  $('historyLogNotice').hidden=!detailRun?.log_truncated;
  const text=String(detailRun?.log||'').replace(/\x1b(?:\[[0-9;?]*[a-zA-Z]|\(B)/g,'').replace(/\r\n?/g,'\n');
  $('historyWarnings').hidden=true;
  if(text) $('historyLogs').innerHTML=logView(text,detailRun,$('historyWarnings'),pressed($('historicalErrors')));
  else $('historyLogs').textContent=detailRun?.state==='RUNNING'?tr('等待验证日志…','Waiting for logs…'):tr('本次验证未记录日志。','No log was recorded for this run.');
}
const failureTitles={
  policy:tr('证明保护检查未通过','Proof safeguards failed'),
  timeout:tr('验证超时','Verification timed out'),
  memory_mapping:tr('内存映射失败','Memory mapping failed'),
  mapping_limit:tr('进程映射数已达到上限','Process mapping limit reached'),
  memory_allocation:tr('内存分配失败','Memory allocation failed'),
  oom:tr('容器内存不足','Out of memory in the container'),
  segfault:tr('进程崩溃 · 疑似段错误','Process crash · possible segmentation fault'),
  killed:tr('进程被终止','Process killed'),
  crash:tr('进程崩溃','Process crashed'),
  lean_error:tr('Lean 编译错误','Lean compilation error'),
  unfinished:tr('存在未完成的证明或定义','Unfinished proof or definition'),
  replay_rejected:tr('内核拒绝声明','Kernel rejected a declaration'),
  replay_incomplete:tr('内核复检未完成','Kernel replay incomplete'),
  strict:tr('严格检查未通过','Strict checks failed'),
  setup:tr('环境准备失败','Setup failed'),
  custom:tr('自定义验证失败','Custom check failed'),
  other:tr('验证失败 · 原因未确定','Verification failed · cause unknown')
};
function failureTitle(f) {
  if(!f) return '';
  if(f.kind==='timeout' && f.deadline==='replay') return tr('内核复检超时','Kernel replay timed out');
  if(f.kind==='timeout' && f.deadline==='total') return tr('已用完验证总时限','Total verification time limit reached');
  return Object.hasOwn(failureTitles,f.kind)?failureTitles[f.kind]:failureTitles.other;
}
function failureMarkup(run,sha) {
  const f=run.failure||{}, stage=f.stage||run.stage;
  const evidence=[sha,checkProgress(stage)?tr('自定义验证 ','Custom check ')+checkProgress(stage):stages.find(([k])=>k===stage)?.[1]||stage];
  if(Number.isInteger(f.exit_code)) evidence.push(tr('退出码 ','Exit ')+f.exit_code);
  if(f.signal) evidence.push(f.signal_inferred?tr('疑似 ','possible ')+f.signal:f.signal);
  if(f.oom_kill_delta>0) evidence.push('cgroup oom_kill +'+f.oom_kill_delta);
  const batches=stage==='audit' && auditBatches(run.audit?.batches||run.audit_progress?.batches);
  if(batches) evidence.push(batches.text);
  if(Number.isFinite(f.requested_bytes)) evidence.push(tr('申请 ','Requested ')+byteSize(f.requested_bytes));
  if(Number.isFinite(f.peak_map_count)&&Number.isFinite(f.max_map_count))
    evidence.push(tr('采样映射峰值 ','Peak sampled mappings ')+f.peak_map_count+' / '+f.max_map_count);
  const message={
    policy:tr('打开「证明审计」查看未通过的规则。','Open Proof audit to see the failed rules.'),
    memory_mapping:tr('请核对进程映射数、宿主机 vm.max_map_count 和内存使用情况。仅凭映射失败无法确定原因。','Check process mappings, host vm.max_map_count and memory usage. Mapping failure alone does not establish the cause.'),
    mapping_limit:tr('采样时进程映射数已达到宿主机 vm.max_map_count。请结合系统日志确认失败原因。','The sampled mapping count reached the host vm.max_map_count. Check system logs to confirm the cause.'),
    memory_allocation:tr('请核对容器和宿主机的内存限制及系统日志。分配失败并不代表进程被 OOM 终止。','Check container and host memory limits and system logs. Allocation failure alone does not establish an OOM kill.'),
    oom:tr('命令执行期间，容器发生了 OOM 终止事件。计数器不能确定被终止的进程。','The container recorded an OOM kill during this command. The counter does not identify the victim.'),
    killed:tr('无法仅凭退出状态确定终止原因，请核对宿主机日志。','The exit status alone cannot explain the kill. Check the host logs.'),
    segfault:tr('退出状态与段错误相符，具体原因需结合崩溃日志判断。','The status suggests a segmentation fault. Check the crash log to determine the cause.'),
    replay_incomplete:tr('复检未完成，无法据此判定证明有误。','An incomplete replay cannot establish that the proof is invalid.')
  }[f.kind];
  return '<div class="failureSummary"><strong>'+icon('fail')+esc(failureTitle(f))+'</strong>'+
    '<small>'+esc(evidence.filter(Boolean).join(' · '))+'</small>'+
    (message?'<p>'+esc(message)+'</p>':'')+'</div>';
}
const truncatedLabel=tr('这条诊断已截断。','This diagnostic was truncated.');
function issueLocation(d) {
  if(!d.file) return tr('运行时异常','Runtime exception');
  return d.file+':'+d.line+':'+d.column;
}
function issueOrigin(d) {
  if(!d.origin && d.level!=='warning') return '';
  if(d.origin==='project') return tr('项目源码','Project');
  if(d.origin==='dependency') return tr('第三方依赖','Dependency');
  return tr('来源不明','Unknown source');
}
function issueText(d,run) {
  return [run.repo+' @ '+run.sha,issueOrigin(d),issueLocation(d)+': '+d.level+': '+d.message,d.context,
    d.truncated?truncatedLabel:''].filter(Boolean).join('\n');
}
function diagnosticMarkup(items,run) {
  const primary=new Map(), dependencies=new Map();
  let count=0;
  const all=(run?.execution?.warnings||run?.audit?.warnings)?.policy==='all' && run?.options?.strict!==false;
  items.forEach((d,index)=>{
    const fold=!all && d.level==='warning' && d.origin==='dependency' && !d.proof_sensitive &&
      !/\b(?:sorry(?:Ax)?|admit)\b/i.test(d.message+'\n'+(d.context||''));
    if(fold) count++;
    const groups=fold?dependencies:primary;
    if(!groups.has(d.file)) groups.set(d.file,[]);
    groups.get(d.file).push({d,index});
  });
  const labels={error:tr('错误','Error'),warning:tr('警告','Warning'),info:tr('信息','Info')};
  const cardsFor=groups=>[...groups].sort((a,b)=>Number(b[1].some(x=>x.d.level==='error'))-Number(a[1].some(x=>x.d.level==='error'))).map(([file,issues])=>{
    const heading='<h3>'+esc(file||tr('运行时异常','Runtime exception'))+' <small>'+issues.length+'</small></h3>';
    const cards=issues.map(({d,index})=>{
      const path=issueLocation(d), location='<code>'+esc(path)+'</code>';
      const link=run && d.source_url?.startsWith('https://github.com/'+run.repo+'/blob/'+run.sha+'/');
      const source=link?'<a class="issueSource" href="'+esc(d.source_url)+'" target="_blank" rel="noopener noreferrer" title="'+tr('在 GitHub 查看此提交','View this commit on GitHub')+'">'+location+icon('external')+'</a>':location;
      const copy=run?'<button class="plain copyIssue" data-issue="'+index+'" aria-label="'+esc(tr('复制诊断 ','Copy diagnostic ')+path)+'">'+icon('copy')+tr('复制诊断','Copy diagnostic')+'</button>':'';
      const context=d.context?'<pre class="issueContext" tabindex="0">'+d.context.split('\n').map(line=>
        /^\s*⊢/.test(line)?'<span class="issueGoal">'+esc(line)+'</span>':esc(line)).join('\n')+'</pre>':'';
      const origin=issueOrigin(d);
      const badge=origin?'<small>'+esc(origin)+'</small>':'';
      const goals=d.goals?.length;
      const count=goals?'<small>'+goals+tr(' 个证明目标',goals===1?' goal':' goals')+'</small>':'';
      return '<article class="issue"><div class="issueHead"><b class="'+(d.level==='warning'?'warning':d.level==='info'?'info':'danger')+'">'+esc(labels[d.level]||d.level)+'</b>'+badge+source+count+copy+'</div>'+
        '<pre class="issueMessage">'+esc(d.message)+'</pre>'+context+
        (d.truncated?'<p class="issueTruncated warning">'+truncatedLabel+'</p>':'')+'</article>';
    }).join('');
    return '<div class="issueGroup">'+heading+cards+'</div>';
  }).join('');
  return cardsFor(primary)+(count?'<details class="dependencyIssues"><summary>'+
    tr('第三方依赖警告','Dependency warnings')+' · '+count+'</summary>'+cardsFor(dependencies)+'</details>':'');
}
function renderDiagnostics(run) {
  const items=run.diagnostics||[];
  $('diagnosticsTab').textContent=tr('问题定位','Diagnostics')+(items.length?' · '+items.length:'');
  const warnings=run.execution?.warnings||run.audit?.warnings;
  const summary=warnings && (warnings.dependency||warnings.project||warnings.unknown)?warningSummary(warnings):'';
  const content=summary+(diagnosticMarkup(items,run)
    || '<p class="message">'+esc(localizeError(run.summary)||tr('没有定位到具体源码行，可查看本次验证日志。','No source line identified. See the log for details.'))+'</p>');
  const panel=$('diagnosticsSection');
  if(panel._renderedIssues!==content) {
    const expanded=panel.querySelector('.dependencyIssues')?.open;
    panel.innerHTML=content;
    if(expanded) panel.querySelector('.dependencyIssues')?.setAttribute('open','');
    panel._renderedIssues=content;
  }
}
$('diagnosticsSection').onclick=async event=>{
  const button=event.target.closest('.copyIssue');
  const item=button && detailRun?.diagnostics?.[button.dataset.issue];
  if(!item) return;
  const text=issueText(item,detailRun);
  const feedback=document.createElement('span');
  feedback.className='issueFeedback';
  feedback.setAttribute('role','status');
  button.closest('.issue').querySelector('.issueFeedback')?.remove();
  button.closest('.issue').append(feedback);
  try {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // The LAN dashboard can run on HTTP, without the async Clipboard API.
      const field=document.createElement('textarea');
      field.className='copyField';
      field.readOnly=true; field.value=text;
      $('runDetail').append(field);
      try {
        field.select();
        if(!document.execCommand('copy')) throw Error();
      } finally { field.remove(); button.focus({preventScroll:true}); }
    }
    feedback.textContent=tr('已复制提交、位置和诊断内容','Copied commit, source location and diagnostic');
  } catch {
    feedback.textContent=tr('复制失败，请手动选择诊断内容。','Copy failed. Select the diagnostic text manually.');
  }
  setTimeout(()=>feedback.remove(),3000);
};
function checksReport(checks) {
  if(!Array.isArray(checks) || !checks.length) return '';
  const passed=checks.filter(c=>c.state==='PASS').length;
  const labels={PASS:tr('通过','Passed'),FAIL:tr('失败','Failed'),SKIP:tr('跳过','Skipped')};
  return '<details class="checkReport"><summary>'+tr('自定义验证','Custom checks')+' · '+passed+' / '+checks.length+tr(' 步通过',' passed')+'</summary>'+
    checks.map(c=>'<div><span class="badge '+esc(c.state)+'">'+esc(labels[c.state]||tr('未知','Unknown'))+'</span><code>'+
      esc(c.command)+'</code></div>').join('')+'</details>';
}
function proofList(label,values,problem=false) {
  if(!values?.length) return '';
  return '<details class="proofList"'+(problem?' open':'')+'><summary'+(problem?' class="danger"':'')+'>'+label+' · '+values.length+'</summary>'+
    '<div>'+values.map(value=>'<code>'+esc(value)+'</code>').join('')+'</div></details>';
}
function statementMarkup(row,label) {
  if(!row) return '';
  return '<div class="proofStatement"><small>'+label+' · <code title="'+esc(row.fingerprint)+'">'+esc(row.fingerprint?.slice(0,12))+'</code></small>'+
    '<pre>'+esc(row.type)+(row.kind==='definition'?' :=\n'+esc(row.value):'')+'</pre></div>';
}
function guardChanges(guard) {
  const labels={missing:tr('缺失','Missing'),changed:tr('已变化','Changed'),
    unchanged:tr('一致','Unchanged'),unbaselined:tr('仅监控','Monitored')};
  return (guard.changes||[]).map((change,i)=>{
    const changed=change.status==='changed', failed=changed||change.status==='missing';
    const kind=change.kind==='definition'?tr('定义','Definition'):tr('定理','Theorem');
    return '<details class="protectedName"'+(failed||(!i&&!guard.baseline_sha)?' open':'')+'><summary>'+
      '<span class="'+(failed?'danger':change.status==='unchanged'?'proofGood':'')+'">'+labels[change.status]+'</span> '+
      kind+' · <code>'+esc(change.name)+'</code></summary>'+
      (failed?statementMarkup(change.before,tr('基准','Baseline')):'')+
      statementMarkup(change.after,tr('本次','This run'))+'</details>';
  }).join('');
}
function proofPanel(audit,run) {
  if(!audit.policy?.guard || !audit.policy.axioms || !audit.policy.coverage) return '';
  const {guard:g,axioms:a,coverage:c,violations}=audit.policy;
  const project=rows.find(p=>p.repo===run.repo && p.branch===run.branch);
  const pinned=project?.proof_baseline;
  const names=proofNames(project?.main_theorems),defs=proofNames(project?.protected_definitions);
  const statements=audit.statements||[];
  const canLock=run.state==='PASS' && audit.ok && run.options?.mode!=='quick' && names.length &&
    names.length+defs.length===statements.length && statements.every(row=>
      (row.kind==='theorem'?names:defs).includes(row.name));
  const issues=violations||[], blocked=a.blocked||[];
  const axScope={off:tr('仅报告','Report only'),main:tr('主定理','Main theorems'),all:tr('所有定理','All theorems')};
  const covScope={report:tr('仅报告','Report only'),required:tr('必审模块','Required modules'),all:tr('全部源码','All included sources')};
  const watched=g.changes?.length;
  const covered=c.source_count?Math.min(100,c.audited_count/c.source_count*100):0;
  const status=issues.length?tr('有未通过的规则','Rules failed'):
    watched||a.policy!=='off'||c.policy!=='report'?tr('已通过','Passed'):tr('仅报告','Report only');
  const livePin=pinned && pinned.run_id===run.id;
  return '<section id="proofReport"><div class="proofHeading"><b>'+tr('证明保护','Proof safeguards')+'</b>'+
    '<span class="'+(issues.length?'danger':'proofGood')+'">'+status+'</span></div>'+
    (issues.length?'<ul class="proofIssues">'+issues.map(issue=>'<li>'+esc(localizeError(issue))+'</li>').join('')+'</ul>':'')+
    (watched?'<div id="guardChanges"><div class="proofHeading"><b>'+tr('受保护声明','Protected declarations')+' · '+watched+'</b>'+
      (g.baseline_sha?'<span>'+tr('对比基准 ','Compared with ')+esc(short(g.baseline_sha))+'</span>':'')+
      (livePin?'<span class="proofGood">'+icon('lock')+tr('当前基准','Current baseline')+'</span>':
        canLock?'<button class="outline" id="lockBaseline" data-parent="'+esc(project.baseline_parent||'')+'">'+icon('lock')+
          (pinned?tr('审阅新基准','Review replacement'):tr('锁定为基准','Lock as baseline'))+'</button>':'')+
      '</div><p id="baselineError" class="error" role="alert"></p><div id="baselineReview"></div>'+guardChanges(g)+'</div>':'')+
    '<details id="axiomReport"'+(blocked.length||a.missing_theorems?.length?' open':'')+'><summary>'+
      tr('公理白名单','Axiom allowlist')+' · '+axScope[a.policy]+'<span'+(blocked.length?' class="danger"':'')+'>'+
      (blocked.length?tr('未获准 ','Blocked ')+blocked.length:tr('使用 ','Used ')+a.used.length)+'</span></summary>'+
      proofList(tr('未获准公理','Blocked axioms'),blocked,true)+proofList(tr('缺失的主定理','Missing main theorems'),a.missing_theorems,true)+
      (a.affected_count?'<p>'+tr('受影响定理 ','Affected theorems ')+a.affected_count+'</p>':'')+
      (a.examples||[]).map(x=>'<code class="axiomExample">'+esc(x.path?.length?x.path.join(' → '):
        x.theorem+tr(' 依赖 ',' depends on ')+x.axiom)+'</code>').join('')+
      (a.policy!=='off'?(a.allowed?.length?proofList(tr('允许的公理','Allowed axioms'),a.allowed):
        '<p>'+tr('不允许依赖任何公理。','No axioms allowed.')+'</p>'):'')+
      proofList(tr('实际依赖','Axioms used'),a.used)+proofList(tr('项目声明','Declared in project'),a.declared)+'</details>'+
    '<details id="coverageReport"'+(c.missing?.length||c.ambiguous?.length||c.missing_required?.length?' open':'')+'><summary>'+
      tr('源码覆盖','Source coverage')+' · '+covScope[c.policy]+'<span>'+c.audited_count+' / '+c.source_count+'</span></summary>'+
      '<div class="coverageTrack"><progress max="100" value="'+covered+'" aria-label="'+tr('源码覆盖','Source coverage')+'"></progress>'+
      '<small>'+tr('源码文件 ','Sources ')+c.source_count+tr(' · 已编译 ',' · Compiled ')+c.compiled_count+tr(' · 已审计 ',' · Audited ')+c.audited_count+'</small></div>'+
      proofList(tr('缺失的必审模块','Missing required modules'),c.missing_required,c.policy!=='report')+
      proofList(tr('未覆盖源码','Uncovered sources'),c.missing,c.policy==='all')+
      proofList(tr('匹配不明确','Ambiguous sources'),c.ambiguous,c.policy==='all')+
      proofList(tr('必审模块','Required modules'),c.required)+proofList(tr('已排除','Excluded'),c.excluded)+'</details></section>';
}
$('auditSection').addEventListener('click',async event=>{
  const button=event.target.closest('#lockBaseline');
  if(!button || button.disabled) return;
  const run=detailRun, project=rows.find(p=>p.repo===run.repo && p.branch===run.branch);
  const parent=button.dataset.parent||null, pinned=project?.proof_baseline;
  const stale=localizeError('Baseline changed. Refresh and try again.');
  if(!project || parent!==project.baseline_parent) {
    $('baselineError').textContent=stale;
    return;
  }
  const review=$('baselineReview');
  $('baselineError').textContent='';
  try {
    if(pinned && !$('baselineReason')) {
      button.disabled=true;
      const {active,expected_parent}=await loadBaseline(project.id);
      if(detailRun!==run || !button.isConnected) return;
      if(!active || parent!==expected_parent) throw Error(stale);
      const changes=run.audit.statements.map(after=>{
        const before=active.statements.find(row=>row.name===after.name && row.kind===after.kind);
        return {name:after.name,kind:after.kind,before,after,
          status:before?.fingerprint===after.fingerprint?'unchanged':'changed'};
      });
      review.innerHTML='<b>'+tr('更换基准','Replace baseline')+' · '+esc(short(active.sha))+' → '+esc(short(run.sha))+
        '</b>'+guardChanges({changes,baseline_sha:active.sha})+
        '<label>'+tr('更换原因','Reason for replacement')+'<input id="baselineReason" maxlength="512" required></label>';
      button.textContent=tr('确认更换基准','Confirm replacement');
      button.disabled=false;
      $('baselineReason').focus();
      return;
    }
    const data={id:project.id,run_id:run.id,action:pinned?'replace':'lock',expected_parent:parent};
    if(pinned) {
      data.reason=$('baselineReason').value.trim();
      if(!data.reason) { $('baselineReason').value=''; $('baselineReason').reportValidity(); return; }
    } else if(!confirm(tr('将本次声明锁定为可信基准？以后验证发现声明缺失或发生变化时将失败。','Trust these declarations as the baseline? Missing or changed declarations will fail future audits.')+
      '\n'+run.repo+' · '+run.branch+'\n'+run.sha+'\n\n'+run.audit.statements.map(s=>s.name).join('\n'))) return;
    button.disabled=true;
    const result=await post('baseline',data);
    const p=rows.find(row=>row.id===project.id);
    if(p) Object.assign(p,result);
    review.replaceChildren();
    if(detailRun===run && button.isConnected) {
      $('baselineError').textContent='';
      const label=document.createElement('span');
      label.className='proofGood'; label.textContent=tr('当前基准','Current baseline');
      button.replaceWith(label);
    }
    refresh();
  } catch(err) {
    if(detailRun===run && button.isConnected) {
      $('baselineError').textContent=err.message;
      button.disabled=false;
    }
  }
});
function incompleteAudit(audit) {
  // Older reports also preallocated empty lists before starting the inspector.
  return audit?.declarations_complete===false || (audit?.declarations_complete!==true &&
    audit?.ok!==true && !audit?.theorem_count && !audit?.theorems?.length);
}
function warningSummary(w) {
  if(!w || typeof w!=='object' || Array.isArray(w)) return '';
  const count=n=>Number.isSafeInteger(n)&&n>=0?n:'—';
  const policy=w.policy==='project'?tr('项目及来源不明','Project and unknown sources'):
    w.policy==='all'?tr('全部来源','All sources'):tr('未知','Unknown');
  const rows=[[tr('项目源码','Project'),w.project],[tr('第三方依赖','Dependency'),w.dependency],
    [tr('来源不明','Unknown source'),w.unknown],[tr('阻止通过','Blocking'),w.blocking]];
  return '<h3>'+tr('构建警告','Build warnings')+' · '+policy+'</h3><div class="auditStats">'+
    rows.map(([label,n])=>'<div>'+label+'<b>'+count(n)+'</b></div>').join('')+'</div>';
}
function renderAudit(audit) {
  const panel=$('auditSection');
  if(detailRun?.options?.mode==='quick') {
    panel.innerHTML='<p class="message">'+tr('快速验证仅构建，未执行证明审计和保护检查。','Quick builds skip the audit and proof safeguards.')+'</p>'+runLimits(detailRun.limits);
    return;
  }
  if(!audit) {
    panel.innerHTML=detailRun?.state==='RUNNING'?'<p class="message">'+tr('验证仍在进行，结束后可查看审计报告。','Verification is still running. The audit report will appear when it finishes.')+'</p>':'<p class="message">'+tr('本次验证没有审计数据，请查看验证日志。','No audit data for this run. See the log for details.')+'</p>';
    if($('runAuditProgress').hidden) panel.insertAdjacentHTML('beforeend',runLimits(detailRun?.limits));
    return;
  }
  const kernel={cancelled:names.CANCELLED,passed:tr('已通过','Passed'),failed:tr('失败','Failed'),disabled:tr('已关闭','Disabled'),unavailable:tr('工具不可用','Unavailable')};
  const mode=checkerModes[audit.leanchecker_mode];
  const incomplete=incompleteAudit(audit);
  const batches=auditBatches(audit.batches);
  const stat=n=>incomplete || !Number.isFinite(n)?tr('未知','Unknown'):n;
  const stats=[
    [tr('定理','Theorems'),stat(audit.theorem_count)],[tr('未完成定理','Unfinished theorems'),stat(audit.unfinished_count)],
    [tr('依赖公理','Axioms used'),stat(audit.axioms?.length)],
    [tr('内核复检','Kernel replay')+(mode?' · '+mode:''),kernel[audit.leanchecker]||tr('未执行','Not run')]
  ];
  panel.innerHTML='<div class="auditStats">'+stats.map(([label,n])=>'<div>'+esc(label)+'<b>'+esc(n)+'</b></div>').join('')+'</div>'+
    (batches?'<p class="batchSummary">'+esc(batches.text)+'</p>':'')+
    warningSummary(audit.warnings)+
    (audit.toolchain==='v4.36.0' && [139,-11].includes(audit.leanchecker_exit_code??audit.replay?.exit_code)?replayAdvisory():'')+
    (incomplete?'<p class="message">'+tr('声明检查未完成，无法确认定理、公理及模块覆盖情况。','Declaration audit incomplete. Theorems, axioms and module coverage are unconfirmed.')+'</p>':proofPanel(audit,detailRun))+
    (audit.resources?'<h3>'+tr('声明检查','Declaration audit')+'</h3>'+replayPanel(audit.resources,false,true):'')+
    (audit.resources && audit.replay?'<h3>'+tr('内核复检','Kernel replay')+'</h3>':'')+replayPanel(audit.replay)+runLimits(audit.limits||detailRun?.limits)+
    (audit.stopped_early?'<p class="message">'+(audit.policy?.violations?.length?
      tr('证明保护检查未通过，已提前停止。','Stopped early because proof safeguards failed.'):
      tr('发现未完成的证明或定义，已提前停止。','Stopped early after finding unfinished proofs or definitions.'))+'</p>':'')+
    checksReport(audit.checks)+
    (audit.errors||[]).map(err=>'<p class="danger message">'+esc(localizeError(err))+'</p>').join('')+
    ((audit.unfinished_definitions||[]).length?'<p class="danger message">'+tr('未完成定义','Unfinished definitions')+' · '+esc(audit.unfinished_definitions.join(' · '))+'</p>':'')+
    (incomplete?(audit.modules?.length?'<details class="axioms"><summary>'+tr('计划检查的模块','Planned modules')+'</summary><p>'+esc((audit.modules||[]).join(' · '))+'</p></details>':''):
    '<details class="axioms"><summary>'+tr('查看公理及模块清单','Axioms and modules')+'</summary><b>'+tr('项目声明的公理','Axioms declared by the project')+'</b><p>'+esc((audit.declared_axioms||[]).join(' · ')||tr('无','None'))+
    '</p><b>'+tr('定理依赖的公理','Axioms used by theorems')+'</b><p>'+esc((audit.axioms||[]).join(' · ')||tr('无','None'))+'</p><b>'+tr('已审计模块','Audited modules')+'</b><p>'+esc((audit.modules||[]).join(' · ')||tr('无','None'))+'</p></details>');
  if(incomplete || !(audit.theorem_count||audit.theorems?.length)) return;
  panel.insertAdjacentHTML('beforeend','<button class="outline" id="openTheorems">'+icon('branch')+
    tr('浏览定理和依赖关系','Browse theorems and dependencies')+'</button>');
  $('openTheorems').onclick=()=>{ showSection('theorem'); $('theoremTab').focus(); };
}

// Scope every request to the open run, including during debounce and dialog close.
let theoremView;
function closeTheorems() {
  theoremView?.cancel();
  theoremView=null;
  $('theoremSection').onclick=null;
  $('theoremSection').removeAttribute('aria-busy');
  $('theoremSection').replaceChildren();
}
function theoremLabel(row) {
  const tag=(label,cls='')=>'<span class="theoremTag '+cls+'">'+label+'</span>';
  return (row.is_main?tag(tr('主定理','Main')):'')+
    (row.unfinished?tag(row.direct_sorry?tr('直接使用 sorry','Direct sorry'):tr('未完成','Unfinished'),'gap'):'')+
    (row.blocked_axioms?.length?tag(tr('未获准公理','Blocked axiom'),'gap'):'');
}
function theoremLink(name,content,active=false) {
  return '<button data-node="'+esc(name)+'"'+(active?' aria-current="true"':'')+'>'+content+'</button>';
}
function theoremTree(node) {
  const children=node.children||[];
  const body=theoremLink(node.name,'<code>'+esc(node.name)+'</code>'+theoremLabel(node))+
    (node.cycle?'<small>'+tr('循环引用','Cycle')+'</small>':'')+
    (node.truncated?'<small>'+tr('已折叠部分依赖，点击定理继续查看','Partial branch. Select this theorem to explore.')+'</small>':'');
  return '<li>'+body+(children.length?'<ul>'+children.map(theoremTree).join('')+'</ul>':'')+'</li>';
}
function theoremSummary(row,run) {
  const path=row.source+(row.line?':'+row.line:'');
  const source=row.source_url?.startsWith('https://github.com/'+run.repo+'/blob/'+run.sha+'/')
    ?'<a class="issueSource" target="_blank" rel="noopener noreferrer" href="'+esc(row.source_url)+'">'+esc(path)+icon('external')+'</a>'
    :row.source?'<code>'+esc(path)+'</code>':'';
  return '<div class="theoremMeta"><small>'+esc(row.module)+'</small>'+source+'</div>'+
    '<h3><code>'+esc(row.name)+'</code>'+theoremLabel(row)+'</h3>'+
    (row.type?'<pre>'+esc(row.type)+'</pre>'+(row.type_truncated?'<small>'+tr('类型显示已截断','Type truncated')+'</small>':''):'')+
    '<p>'+tr('直接依赖 ','Direct dependencies ')+row.dependency_count+' · '+tr('直接引用它的定理 ','Direct dependents ')+row.dependent_count+'</p>'+
    '<p>'+tr('依赖公理','Axioms used')+' · '+(row.axioms.map(a=>'<code class="'+(row.blocked_axioms.includes(a)?'danger':'')+'">'+esc(a)+'</code>').join(' · ')||tr('无','None'))+'</p>'+
    (row.axiom_paths?.length?'<details class="axiomPaths"><summary>'+tr('公理引用路径','Axiom paths')+' · '+row.axiom_paths.length+'</summary>'+
      row.axiom_paths.map(item=>'<code class="theoremPath">'+esc(item.path.join(' → '))+'</code>').join('')+'</details>':'');
}
function theoremBlockers(data) {
  const list=data.blockers;
  const title=tr('阻塞引理','Blocking lemmas')+' · '+data.blocker_count;
  const unknown=data.unresolved_count;
  return '<h3>'+title+'</h3>'+
    (list.length?'<p>'+tr('按直接使用 sorryAx 的定理所影响的其他项目定理数排序。示例路径从引用者指向依赖。','Ranked by the number of other project theorems affected by a direct use of sorryAx. Example paths run from users to dependencies.')+'</p>':'')+
    (unknown?'<p class="theoremCaution">'+tr('另有 '+unknown+' 个未完成定理，现有记录无法定位其直接使用 sorryAx 的来源。','For '+unknown+' unfinished theorems, the recorded references do not establish a path to a direct use of sorryAx.')+'</p>':'')+
    (!list.length&&!unknown?'<p>'+tr('未发现未完成定理。','No unfinished theorems found.')+'</p>':'')+
    '<ol>'+list.map(b=>'<li>'+theoremLink(b.name,'<code>'+esc(b.name)+'</code><span>'+tr('影响 '+b.affected_count+' 个定理',b.affected_count+' affected')+'</span>')+
      (b.path?.length>1?'<code class="theoremPath">'+esc(b.path.join(' → '))+'</code>':'')+'</li>').join('')+'</ol>'+
    (list.length<data.blocker_count?'<small>'+tr('仅显示前 '+list.length+' 项。','Showing the top '+list.length+'.')+'</small>':'');
}
function showTheorems(run) {
  const panel=$('theoremSection');
  if(theoremView?.id===run.id) return;
  closeTheorems();
  if(incompleteAudit(run.audit) || !(run.audit?.theorem_count||run.audit?.theorems?.length)) {
    panel.textContent=run.state==='RUNNING'?tr('验证结束后可在此查看已审计定理。','Audited theorems will be available when the run finishes.'):
      tr('本次验证没有可浏览的定理记录。','No theorem records are available for this run.');
    return;
  }
  const label=tr('搜索定理名、类型或公理','Search names, types or axioms');
  const options=entries=>Object.entries(entries).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('');
  const main=(run.audit.policy?.guard?.changes||[]).filter(row=>row.kind==='theorem' && row.status!=='missing');
  panel.innerHTML='<div class="theoremFilters"><input id="theoremQuery" type="search" maxlength="256" spellcheck="false" autocomplete="off" aria-label="'+label+'" placeholder="'+label+'">'+
    '<select id="theoremModule" aria-label="'+tr('模块','Module')+'"></select>'+
    '<select id="theoremStatus" aria-label="'+tr('定理筛选','Theorem filter')+'">'+options({
      all:tr('全部定理','All theorems'),main:tr('主定理及其依赖','Main and dependencies'),unfinished:tr('未完成','Unfinished'),
      direct:tr('直接使用 sorry','Direct sorry'),blocked:tr('未获准公理','Blocked axiom'),finished:tr('未依赖 sorry','No sorry dependency')
    })+'</select></div>'+
    (main.length?'<div class="mainLinks"><b>'+tr('主定理','Main theorems')+'</b>'+main.map(row=>theoremLink(row.name,esc(row.name))).join('')+'</div>':'')+
    '<div id="theoremMessage" role="status"></div><button id="theoremRetry" class="outline" hidden>'+tr('重试','Retry')+'</button>'+
    '<div id="theoremContent" hidden><div class="theoremSplit"><div class="theoremIndex">'+
    '<div class="theoremPage"><span id="theoremCount" aria-live="polite"></span><button id="theoremPrev" aria-label="'+tr('上一页','Previous page')+'">'+icon('next')+'</button>'+
    '<button id="theoremNext" aria-label="'+tr('下一页','Next page')+'">'+icon('next')+'</button></div><div id="theoremResults"></div></div>'+
    '<div id="theoremDetail" tabindex="-1"><div id="theoremSummary"></div>'+
    '<div class="treeHeader"><b>'+tr('依赖树','Dependency tree')+'</b><select id="theoremDirection" aria-label="'+tr('依赖方向','Direction')+'">'+
      options({dependencies:tr('它依赖的定理','Dependencies'),dependents:tr('引用它的定理','Dependents')})+'</select>'+
    '<select id="theoremDepth" aria-label="'+tr('展开层数','Tree depth')+'">'+[1,2,3,4,5,6].map(n=>'<option value="'+n+'"'+(n===3?' selected':'')+'>'+tr(n+' 层','Depth '+n)+'</option>').join('')+'</select></div>'+
    '<div id="theoremTree"></div></div></div><div id="theoremBlockers"></div></div>';
  const query=$('theoremQuery'),module=$('theoremModule'),status=$('theoremStatus');
  const direction=$('theoremDirection'),depth=$('theoremDepth'),results=$('theoremResults');
  const msg=$('theoremMessage'),retry=$('theoremRetry'),content=$('theoremContent');
  const limit=25;
  let start=0,selected='',timer,controller;
  function cancel() {
    clearTimeout(timer);
    controller?.abort();
  }
  theoremView={id:run.id,cancel};
  populateOptions('theoremModule',tr('全部模块','All modules'),run.audit.modules||[],'');
  function load(delay=0,jump=false) {
    cancel();
    controller=new AbortController();
    const request=controller, {signal}=request;
    panel.setAttribute('aria-busy','true');
    msg.textContent=tr('正在读取定理…','Loading theorems…');
    retry.hidden=true;
    content.inert=true;
    timer=setTimeout(async()=>{
      const params=new URLSearchParams({id:run.id,q:query.value.trim(),module:module.value,status:status.value,
        offset:start,limit,name:selected,direction:direction.value,depth:depth.value});
      const timeout=setTimeout(()=>request.abort('timeout'),20000);
      try {
        const res=await fetch('/api/theorems?'+params,{signal});
        if(signal.aborted) return;
        if(res.status===401) return lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
        const data=await res.json();
        if(signal.aborted) return;
        if(!res.ok) throw Error(localizeError(data.error));
        populateOptions('theoremModule',tr('全部模块','All modules'),data.modules,module.value);
        $('theoremCount').textContent=(data.total?(start+1)+'–'+(start+data.items.length):'0')+' / '+data.total;
        $('theoremPrev').disabled=start===0;
        $('theoremNext').disabled=start+limit>=data.total;
        const scroll=selected?results.scrollTop:0;
        selected=data.selected?.name||'';
        results.innerHTML=data.items.map(row=>theoremLink(row.name,
          '<code>'+esc(row.name)+'</code><small>'+esc(row.module)+'</small>'+theoremLabel(row),row.name===selected)).join('')||
            '<p class="message">'+tr('没有匹配的定理。','No matching theorems.')+'</p>';
        results.scrollTop=scroll;
        const detail=$('theoremDetail');
        detail.hidden=!data.selected;
        if(data.selected) {
          $('theoremSummary').innerHTML=theoremSummary(data.selected,run);
          $('theoremTree').innerHTML=data.tree?.children?.length?'<ul>'+data.tree.children.map(theoremTree).join('')+'</ul>'+(data.tree.truncated?'<small>'+tr('分支过多，仅显示部分节点。','Only some branches are shown.')+'</small>':''):
            '<p>'+ (direction.value==='dependencies'?tr('没有直接依赖的项目定理。','No direct project dependencies.'):tr('没有其他项目定理直接引用它。','No direct project dependents.'))+'</p>';
          $('theoremTree').scrollTop=0;
        }
        $('theoremBlockers').innerHTML=theoremBlockers(data);
        msg.textContent='';
        content.hidden=content.inert=false;
        if(jump && data.selected) { detail.focus({preventScroll:true}); detail.scrollIntoView({block:'nearest'}); }
      } catch(err) {
        if(!panel.contains(content) || controller!==request || (signal.aborted && signal.reason!=='timeout')) return;
        content.hidden=true;
        retry.hidden=false;
        msg.textContent=tr('无法读取定理，请重试。','Could not load theorems. Please retry.');
      } finally {
        clearTimeout(timeout);
        if(controller===request && panel.contains(content)) panel.setAttribute('aria-busy','false');
      }
    },delay);
  }
  function reset(delay=0) { start=0; selected=''; load(delay); }
  query.oninput=()=>reset(220);
  module.onchange=status.onchange=()=>reset();
  direction.onchange=depth.onchange=()=>load();
  $('theoremPrev').onclick=()=>{start=Math.max(0,start-limit);selected='';load();};
  $('theoremNext').onclick=()=>{start+=limit;selected='';load();};
  retry.onclick=()=>load();
  panel.onclick=event=>{
    const node=event.target.closest('[data-node]');
    if(node) { selected=node.dataset.node; load(0,true); }
  };
  load();
}


function renderRun(run) {
  const checks=checkProgress(run.stage);
  const stage=checks?tr('自定义验证 ','Custom checks ')+checks:stages.find(([id])=>id===run.stage)?.[1]||run.stage||'—';
  const scope=scopeText(run.options||run.audit?.options);
  $('runTitle').innerHTML=esc(run.repo)+' '+badge(run);
  $('runMeta').innerHTML='<div class="subject">'+esc(run.subject||tr('无提交说明','No commit message'))+'</div>'+
    '<div class="shaLine"><span>'+icon('branch')+esc(run.branch)+'</span><code>'+esc(run.sha)+'</code></div>'+
    '<div class="timeLine"><span>'+tr('开始','Started')+' '+localTime(run.started)+'</span><span>'+tr('结束','Finished')+' '+localTime(run.finished)+'</span>'+
    '<span>'+tr('耗时','Duration')+' '+duration(run.duration_ms)+'</span><span>'+esc(attemptLabel(run.attempt))+'</span><span>'+esc(stage)+'</span>'+(scope?'<span class="modeScope">'+esc(scope)+'</span>':'')+'</div>';
  $('runFailure').hidden=!run.failure || run.state!=='FAIL';
  if(!$('runFailure').hidden) $('runFailure').innerHTML=failureMarkup(run);
  $('openReports').disabled=run.state==='RUNNING' || !run.finished;
  $('runBody').hidden=false;
  historicalLog();
  renderExecution($('runExecution'),run);
  renderDependencies($('runDependencies'),run);
  renderDiagnostics(run);
  renderAuditProgress($('runAuditProgress'),run,run.now);
  renderAudit(run.audit);
  if(!$('theoremSection').hidden) showTheorems(run);
}
async function loadRun(id) {
  const seq=++detailSeq;
  try {
    const run=await getJSON('/'+encodeURIComponent(id)+'?summary=1');
    if(seq!==detailSeq || !$('runDetail').open) return;
    detailRun=run; $('runError').hidden=true;
    renderRun(run);
    if(run.state==='RUNNING') detailTimer=setTimeout(()=>loadRun(id),2000);
  } catch(err) {
    if(seq!==detailSeq || !$('runDetail').open) return;
    $('runAuditProgress').hidden=true;
    $('runError').hidden=false;
    $('runError').textContent=tr('读取验证详情失败 · ','Could not load run details · ')+err.message;
  }
}
function downloadReport(data,extension,type,redacted=false) {
  const url=URL.createObjectURL(new Blob([data],{type}));
  const link=document.createElement('a');
  link.href=url; link.download=(redacted?'LeanHarbor-redacted':detailRun.repo.replace('/','-')+'-'+short(detailRun.sha)+'-'+detailRun.id)+'.'+extension;
  link.click(); setTimeout(()=>URL.revokeObjectURL(url),2000);
}
$('openDiagnostics').onclick=$('meta').onclick=$('historyList').onclick=e=>{
  const button=e.target.closest('[data-run]');
  if(!button) return;
  if(comparing && e.currentTarget===$('historyList')) return chooseRun(button.dataset.run);
  $('runTitle').textContent=tr('读取验证记录…','Loading run…');
  $('runMeta').textContent='';
  $('runFailure').hidden=true;
  $('runAuditProgress').hidden=true;
  $('runBody').hidden=true; $('runError').hidden=true;
  $('diagnosticsTab').textContent=tr('问题定位','Diagnostics');
  $('openReports').disabled=true; toggle($('historicalErrors'),false);
  showSection(button.dataset.target||'log');
  $('runDetail').showModal(); $('runDetail').scrollTop=0; loadRun(button.dataset.run);
};
$('closeDetail').onclick=()=>$('runDetail').close();
$('runDetail').onclose=()=>{
  clearTimeout(detailTimer); detailSeq++; detailRun=null;
  closeTheorems();
  $('reportDialog').close();
  delete $('diagnosticsSection')._renderedIssues;
  for(const id of ['runTitle','runMeta','historyLogs','diagnosticsSection','auditSection']) $(id).textContent='';
};
// The server returns bearer URLs only on creation. Keep them in the open dialog only.
let reportRun, shareBusy=false, exporting;
const reporting=run=>reportRun===run && $('reportDialog').open;
function clearShare() {
  $('newShare').hidden=true;
  delete $('newShare').dataset.id;
  $('reportUrl').value=$('badgeUrl').value=$('shareCopied').textContent='';
}
function redactHint() {
  const safe=$('redactReport').checked;
  $('redactHint').classList.toggle('danger',!safe);
  $('redactHint').textContent=safe
    ?tr('仅导出汇总数据，隐藏仓库、提交和定理名称。','Summary only. Hides repository, commit and theorem names.')
    :tr('报告可能包含仓库、定理声明和依赖清单，请仅交给可信审阅者。','May include the repository, statements and dependencies. Send only to trusted reviewers.');
}
$('redactReport').onchange=redactHint;
$('openReports').onclick=()=>{
  if(!detailRun || detailRun.state==='RUNNING' || !detailRun.finished) return;
  reportRun={...detailRun};
  $('reportIdentity').textContent=[reportRun.repo,reportRun.branch,short(reportRun.sha),attemptLabel(reportRun.attempt)].join(' · ');
  $('redactReport').checked=true; redactHint();
  $('rawReport').open=false;
  $('shareHours').value=24;
  $('activeShares').textContent=tr('正在读取…','Loading…');
  $('shareError').textContent=$('exportError').textContent='';
  $('reportDialog').showModal(); $('reportDialog').scrollTop=0;
  updateShares();
};
$('closeReports').onclick=()=>$('reportDialog').close();
$('reportDialog').onclose=()=>{
  clearShare();
  $('reportIdentity').textContent=$('activeShares').textContent='';
  reportRun=exporting=null;
  shareBusy=false;
  setExportBusy(false);
};
function setExportBusy(busy) {
  for(const button of document.querySelectorAll('#reportFormats button, #exportReport')) button.disabled=busy;
}
async function exportFile(format) {
  const run=reportRun;
  if(!run || exporting) return;
  exporting=run;
  setExportBusy(true);
  $('exportError').textContent='';
  try {
    if(format==='raw') {
      const full=await getJSON('/'+encodeURIComponent(run.id),60000);
      if(!reporting(run)) return;
      if(full.id!==run.id || full.sha!==run.sha) throw Error(tr('记录已变化，请重新打开。','Run changed. Reopen the report.'));
      downloadReport(JSON.stringify(full,null,2),'json','application/json');
      return;
    }
    const redacted=$('redactReport').checked;
    const options=new URLSearchParams({format,redacted:redacted?'1':'0'});
    const response=await fetch('/api/export/'+encodeURIComponent(run.id)+'?'+options,{signal:AbortSignal.timeout(60000)});
    if(response.status===401) return lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
    if(!response.ok) throw Error(localizeError((await response.json()).error));
    const data=await response.blob();
    if(reporting(run)) downloadReport(data,format,data.type,redacted || format==='svg');
  } catch(err) {
    if(reporting(run)) $('exportError').textContent=tr('导出报告失败 · ','Could not export report · ')+err.message;
  } finally {
    if(exporting===run) { exporting=null; setExportBusy(false); }
  }
}
$('exportReport').onclick=()=>exportFile('raw');
$('reportFormats').onclick=event=>{
  const button=event.target.closest('[data-format]');
  if(button) exportFile(button.dataset.format);
};
function showShares(items) {
  $('activeShares').innerHTML=items.map(item=>
    '<div class="shareRow"><div><b>'+esc(short(item.id))+'</b><span class="createdAt">'+tr('创建于 ','Created ')+localTime(item.created)+'</span>'+
    '<br>'+tr('到期时间 ','Expires ')+localTime(item.expires)+'</div>'+
    '<button class="outline danger" data-revoke="'+esc(item.id)+'">'+tr('撤销','Revoke')+'</button></div>'
  ).join('')||tr('暂无有效链接','No active links');
  if(!items.some(item=>item.id===$('newShare').dataset.id)) clearShare();
}
async function updateShares(action,id) {
  const run=reportRun;
  if(!run || shareBusy) return;
  shareBusy=true;
  $('shareError').textContent='';
  const busy=value=>{
    for(const btn of document.querySelectorAll('#shareForm button,#activeShares button,#reloadShares')) btn.disabled=value;
  };
  busy(true);
  try {
    if(action==='share') {
      const item=await post('share',{run_id:run.id,hours:Number($('shareHours').value)});
      if(!reporting(run)) return;
      clearShare();
      $('newShare').dataset.id=item.id;
      $('reportUrl').value=new URL(item.path,location.origin).href;
      $('badgeUrl').value=new URL(item.badge_path,location.origin).href;
      $('newShare').hidden=false;
    } else if(action==='revoke') {
      await post('revoke',{run_id:run.id,id});
      if(!reporting(run)) return;
      if($('newShare').dataset.id===id) clearShare();
    }
    const response=await fetch('/api/shares/'+encodeURIComponent(run.id),{signal:AbortSignal.timeout(12000)});
    if(response.status===401) return lock(tr('登录已过期，请重新登录','Session expired. Sign in again.'));
    const data=await response.json();
    if(!response.ok) throw Error(localizeError(data.error));
    if(reporting(run)) showShares(data.shares);
  } catch(err) {
    if(reporting(run)) {
      $('activeShares').textContent='';
      $('shareError').textContent=tr('无法更新分享 · ','Could not update sharing · ')+err.message;
    }
  } finally {
    if(reporting(run)) { shareBusy=false; busy(false); }
  }
}
$('shareForm').onsubmit=event=>{
  event.preventDefault();
  if(!$('newShare').hidden && !confirm(tr('新链接将替换当前显示的链接，原链接仍然有效。继续吗？','A new link will replace the displayed link. The old link will still work. Continue?'))) return;
  updateShares('share');
};
$('reloadShares').onclick=()=>updateShares();
$('activeShares').onclick=event=>{
  const button=event.target.closest('[data-revoke]');
  if(button && confirm(tr('立即停用该报告和徽章的链接？','Disable this report link and its badge now?'))) updateShares('revoke',button.dataset.revoke);
};
$('newShare').onclick=async event=>{
  const button=event.target.closest('[data-copy]');
  if(!button) return;
  const field=$(button.dataset.copy);
  try {
    try { await navigator.clipboard.writeText(field.value); }
    catch {
      field.select();
      if(!document.execCommand('copy')) throw Error();
    }
    $('shareCopied').textContent=tr('链接已复制','Link copied');
  } catch {
    $('shareCopied').textContent=tr('请选择链接并手动复制。','Select the link and copy it manually.');
  }
};
$('saveLog').onclick=()=>downloadReport(detailRun.log||'','log','text/plain');
$('historicalErrors').onclick=()=>{toggle($('historicalErrors'),!pressed($('historicalErrors'))); historicalLog();};
for(const key of ['log','diagnostics','audit','theorem']) $(key+'Tab').onclick=()=>showSection(key);
refresh();
