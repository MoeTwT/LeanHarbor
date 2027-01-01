const {chromium} = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const p = await browser.newPage({colorScheme:'dark', viewport:{width:1440,height:990}});
    p.setDefaultTimeout(7000);
    const errors = [];
    p.on('pageerror', e => errors.push(e.message));
    p.on('dialog', d => d.accept());
    const snap = async name => {
      if (process.env.SCREENSHOTS) await p.screenshot({path:process.env.SCREENSHOTS+'/'+name+'.png'});
    };
    // Keep every cache request in the browser fixture, including unexpected retries.
    const cacheRequests=[], cacheReplies=[];
    await p.route('**/api/cache*', route=>{
      const req=route.request();
      if(req.method()!=='POST' || req.headers()['x-leanharbor']!=='1') errors.push('Invalid cache request');
      cacheRequests.push(req.postDataJSON());
      return route.fulfill({json:cacheReplies.shift() || {state:'error'}});
    });
    const cacheTests = async mobile => {
      const id=await p.getAttribute('.repoItem.active','data-id');
      const state=s=>p.waitForSelector('#cacheStatus[data-state="'+s+'"]',{state:'attached'});
      const blocked=async()=>{
        assert(await p.isHidden('#cacheUsage'));
        for(const button of ['#clearBuildCache','#clearProjectCache','#confirmCacheClear'])
          assert(await p.isDisabled(button),button);
      };
      const fits=selector=>p.locator(selector).evaluate(el=>el.scrollWidth<=el.clientWidth+1);
      const gib=2**30, usage={total:21*gib,build:6*gib,dependencies:12*gib,other:3*gib,
        toolchains:9*gib,variants:2,free:48*gib,capacity:128*gib};
      const checkUsage=async values=>{
        await p.waitForSelector('#cacheUsage');
        for(const [field,value] of Object.entries(values)) {
          const text=await p.innerText('#cache'+field[0].toUpperCase()+field.slice(1));
          const expected=field==='variants'?String(value):value?(value/gib).toFixed(1)+' GiB':'0 B';
          assert.equal(text,expected,field);
        }
      };
      const scan='a'.repeat(32), clear='b'.repeat(32), token='c'.repeat(64), nextToken='d'.repeat(64);
      const poll=request=>({id,action:'status',request});
      cacheReplies.push({state:'pending',request:scan},{state:'scanning',request:scan},
        {state:'ready',request:scan,usage,token});
      await p.click('#openCache');
      await state('scanning');
      await blocked();
      await state('ready');
      const identity=await p.innerText('#cacheIdentity');
      assert(identity.includes('Example/Arithmetic') && identity.includes('main'));
      await checkUsage(usage);
      assert(await fits('html') && await fits('#cacheDialog') && await fits('#cacheUsage'));
      await snap(mobile?'cache113-mobile':'cache113');
      const build='#clearBuildCache', project='#clearProjectCache';
      await p.click(mobile?build:project);
      await p.waitForSelector('#cacheConfirmation');
      assert((await p.innerText('#cacheEstimate')).includes(mobile?'6.0 GiB':'21.0 GiB'));
      assert((await p.innerText('#cacheWarning')).includes(mobile?'.lake/build':'依赖'));
      await p.click('#cancelCacheClear');
      await p.waitForSelector('#cacheConfirmation',{state:'hidden'});
      await p.click(mobile?project:build);
      await p.waitForSelector('#cacheConfirmation');
      const scope=mobile?'project':'build', freed=mobile?usage.total:usage.build;
      assert((await p.innerText('#cacheEstimate')).includes(mobile?'21.0 GiB':'6.0 GiB'));
      assert((await p.innerText('#cacheWarning')).includes(mobile?'dependencies':'.lake/build'));
      assert(await fits('#cacheDialog') && await fits('#cacheConfirmation'));
      assert.deepEqual(cacheRequests.splice(0),[{id,action:'scan'},poll(scan),poll(scan)]);
      const remaining={...usage,total:usage.total-freed,build:0,free:usage.free+freed};
      if(mobile) Object.assign(remaining,{dependencies:0,other:0,variants:0});
      cacheReplies.push({state:'pending',request:clear},{state:'clearing',request:clear},
        {state:'done',request:clear,freed,usage:remaining,token:nextToken});
      await p.click('#confirmCacheClear');
      await state('clearing');
      await blocked();
      await state('done');
      assert.deepEqual(cacheRequests.splice(0),[{id,action:'clear',scope,token},poll(clear),poll(clear)]);
      assert((await p.innerText('#cacheStatus')).includes(mobile?'21.0 GiB':'6.0 GiB'));
      await checkUsage(remaining);
      assert(await p.isDisabled(build));
      assert.equal(await p.isDisabled(project),mobile);
      if(!mobile) {
        const retry='e'.repeat(32);
        cacheReplies.push({state:'pending',request:retry},{state:'stale',request:retry});
        await p.click(project);
        assert((await p.innerText('#cacheEstimate')).includes('15.0 GiB'));
        await p.click('#confirmCacheClear');
        await state('stale');
        assert.deepEqual(cacheRequests.splice(0),[{id,action:'clear',scope:'project',token:nextToken},poll(retry)]);
        assert((await p.innerText('#cacheStatus')).includes('已失效'));
        await blocked();
      }
      const failure=mobile?'offline':'busy';
      if(!mobile) {
        await p.click('#closeCache');
        await p.locator('.repoItem').filter({hasText:'Example/Proofs'}).click();
      }
      const scanId=await p.getAttribute('.repoItem.active','data-id');
      if(!mobile) assert.notEqual(scanId,id);
      cacheReplies.push({state:failure});
      await p.click(mobile?'#refreshCache':'#openCache');
      await state(failure);
      assert.equal(await p.innerText('#cacheRepo'),mobile?'Example/Arithmetic':'Example/Proofs');
      assert((await p.innerText('#cacheStatus')).toLowerCase().includes(mobile?'offline':'忙'));
      await blocked();
      assert.deepEqual(cacheRequests.splice(0),[{id:scanId,action:'scan'}]);
      await p.click('#closeCache');
      await p.waitForSelector('#cacheDialog',{state:'hidden'});
      if(!mobile) await p.locator('.repoItem').filter({hasText:'Example/Arithmetic'}).click();
    };
    const proofTests = async mobile => {
      const fits = selector=>p.locator(selector).evaluate(el=>el.scrollWidth<=el.clientWidth+1);
      await p.click('#historyNav');
      const openAudit = async title => {
        await p.locator('.historyRow').filter({hasText:title}).click();
        await p.click('#auditTab');
        await p.waitForSelector('#proofReport');
      };
      await p.click('#startCompare');
      const choose=title=>p.locator('.historyRow').filter({hasText:title}).click();
      await choose('Establish the bound');
      await p.waitForSelector('#clearCompareBase');
      assert((await p.innerText('#compareChoice')).includes('11111111'));
      await choose('Change the bound');
      const bound='#compareResults details[data-name="Arithmetic.bound"]';
      await p.waitForSelector(bound);
      assert((await p.innerText('#compareHead')).includes('22222222'));
      assert((await p.innerText('#compareMetrics')).includes('31'));
      await p.click(bound+' > summary');
      assert((await p.innerText(bound)).includes('n ≤ n + 1'));
      assert((await p.innerText(bound)).includes('n ≤ n + 2'));
      assert(await fits('#compareDialog') && await fits('#compareScroll'));
      await p.locator('#compareScroll').evaluate(el=>el.scrollTop=0);
      await snap(mobile?'compare71-mobile':'compare71');
      if(mobile) {
        await p.locator(bound).evaluate(el=>el.scrollIntoView({block:'start'}));
        await snap('compare71-detail');
      }
      await p.click('#compareNext');
      await p.waitForSelector('#comparePrev:enabled');
      await p.click('#comparePrev');
      await p.waitForSelector(bound);
      await p.selectOption('#compareStatus','type');
      await p.waitForSelector(bound);
      assert.equal(await p.locator('#compareResults details[data-name]').count(),1);
      await p.selectOption('#compareStatus','added');
      await p.waitForSelector('#compareResults details[data-name="Aux.gap"]');
      await p.fill('#compareQuery','Aux.induction');
      await p.waitForFunction(()=>document.querySelectorAll('#compareResults details[data-name]').length===1);
      await p.click('#swapCompare');
      await p.waitForSelector('#compareResults .compareEmpty');
      assert((await p.innerText('#compareHead')).includes('11111111'));
      await p.selectOption('#compareStatus','removed');
      await p.waitForSelector('#compareResults details[data-name="Aux.induction"]');
      await p.click('#closeCompare');
      await p.click('#stopCompare');
      await openAudit('Change the bound');
      await p.click('#runExecution > summary');
      assert((await p.innerText('#runExecution')).includes('abc12345'));
      assert((await p.innerText('#runExecution')).includes(mobile?'Reused':'已复用'));
      assert(await fits('#runExecution'));
      await p.locator('#runExecution').evaluate(el=>el.scrollIntoView({block:'center'}));
      await snap(mobile?'timings80-mobile':'timings80');
      await p.click('#runExecution > summary');
      assert.equal(await p.locator('#lockBaseline').count(),0);
      assert.equal(await p.locator('.proofIssues li').count(),3);
      assert.equal(await p.locator('#guardChanges details[open] pre').count(),2);
      assert((await p.innerText('#guardChanges')).includes('n ≤ n + 2'));
      assert((await p.innerText('#coverageReport')).includes('Extra.lean'));
      assert((await p.innerText('#axiomReport')).includes('Arithmetic.bound → Arithmetic.assumeBound'));
      assert((await p.innerText('#runFailure')).includes(mobile?'Proof safeguards failed':'证明保护检查未通过'));
      assert(await fits('#runDetail') && await fits('#proofReport'));
      await p.locator('#proofReport').evaluate(el=>el.scrollIntoView({block:'start'}));
      await snap(mobile?'proof62-mobile':'proof62');
      await p.click('#openTheorems');
      assert.equal(await p.getAttribute('#theoremTab','aria-pressed'),'true');
      const waitCount=total=>p.waitForFunction(n=>document.querySelector('#theoremCount')?.textContent.endsWith(' / '+n),total);
      await waitCount(31);
      await p.click('#theoremNext');
      await p.waitForSelector('#theoremNext:disabled');
      await p.click('#theoremPrev');
      await p.waitForSelector('#theoremPrev:disabled');
      await p.selectOption('#theoremStatus','main');
      await waitCount(3);
      await p.click('#theoremResults [data-node="Arithmetic.bound"]');
      await p.waitForSelector('#theoremTree [data-node="Arithmetic.step"]');
      assert((await p.innerText('#theoremSummary')).includes('n ≤ n + 2'));
      assert((await p.getAttribute('#theoremSummary a','href')).endsWith('/'+'2'.repeat(40)+'/Arithmetic.lean#L42'));
      await p.selectOption('#theoremStatus','all');
      await waitCount(31);
      await p.fill('#theoremQuery','not-in-index');
      await waitCount(0);
      await p.fill('#theoremQuery','0 < n');
      await waitCount(3);
      await p.fill('#theoremQuery','');
      await waitCount(31);
      await p.selectOption('#theoremModule','Aux');
      await waitCount(3);
      await p.click('#theoremResults [data-node="Aux.conclusion"]');
      await p.waitForSelector('#theoremTree [data-node="Aux.gap"]');
      assert((await p.innerText('#theoremBlockers')).includes('Aux.conclusion → Aux.induction → Aux.gap'));
      assert(await fits('#runDetail') && await fits('#theoremSection'));
      await p.locator('.axiomPaths summary').click();
      assert((await p.innerText('.axiomPaths')).includes('Aux.gap → sorryAx'));
      if (!mobile) await p.setViewportSize({width:1440,height:1170});
      await p.locator(mobile?'#theoremDetail':'#runDetail').evaluate(el=>{
        if(el.id==='runDetail') el.scrollTop=0;
        else el.scrollIntoView({block:'start'});
      });
      await snap(mobile?'theorems63-mobile':'theorems63');
      if (!mobile) await p.setViewportSize({width:1440,height:990});
      await p.click('#theoremBlockers [data-node="Aux.gap"]');
      await p.waitForFunction(()=>document.querySelector('#theoremSummary h3')?.textContent.includes('Aux.gap'));
      await p.selectOption('#theoremDirection','dependents');
      await p.waitForSelector('#theoremTree [data-node="Aux.conclusion"]');
      await p.selectOption('#theoremDepth','1');
      await p.waitForSelector('#theoremTree [data-node="Aux.conclusion"]',{state:'detached'});
      await p.waitForSelector('#theoremTree [data-node="Aux.induction"]');
      await p.selectOption('#theoremStatus','direct');
      await waitCount(1);
      await p.click('#openReports');
      await p.waitForSelector('#createShare:enabled');
      assert(await fits('#reportDialog'));
      assert(await p.isChecked('#redactReport'));
      const downloadText=async selector=>{
        const pending=p.waitForEvent('download');
        await p.click(selector);
        const file=await pending;
        return {name:file.suggestedFilename(),text:require('node:fs').readFileSync(await file.path(),'utf8')};
      };
      for(const format of ['html','md','json','svg']) {
        const file=await downloadText('[data-format="'+format+'"]');
        assert.equal(file.name,'LeanHarbor-redacted.'+format);
        assert(file.text.length>100 && !file.text.includes('Arithmetic'));
        if(format==='json') assert.equal(JSON.parse(file.text).report.scope,'redacted');
      }
      await p.uncheck('#redactReport');
      const privateFile=await downloadText('[data-format="json"]');
      const saved=JSON.parse(privateFile.text).report;
      assert.equal(saved.scope,'private');
      assert.equal(saved.summary.theorem_count,31);
      assert.equal(JSON.parse(saved.environment.manifest).name,'Arithmetic');
      assert.equal(saved.environment.toolchain,'leanprover/lean4:v4.37.1');
      await p.fill('#shareHours','721');
      assert(!await p.locator('#shareHours').evaluate(e=>e.validity.valid));
      await p.fill('#shareHours','24');
      await p.click('#createShare');
      await p.waitForSelector('[data-revoke]:enabled');
      const url=await p.inputValue('#reportUrl'), badge=await p.inputValue('#badgeUrl');
      assert(url.startsWith(new URL(p.url()).origin+'/s/'));
      assert.equal(badge,url+'/badge.svg');
      assert(await fits('#reportDialog') && await fits('#newShare'));
      const guest=await browser.newContext();
      const view=await guest.newPage();
      const page=await view.goto(url);
      assert.equal(page.status(),200);
      assert(!(await view.content()).includes('Arithmetic'));
      assert.equal(await view.locator('button,input,script').count(),0);
      const svg=await guest.request.get(badge);
      assert.equal(svg.status(),200);
      assert((await svg.text()).includes('<svg'));
      if(!mobile) {
        await p.click('[data-copy="badgeUrl"]');
        await p.waitForSelector('#shareCopied:not(:empty)');
        assert.equal(await p.evaluate(()=>navigator.clipboard.readText()),badge);
      }
      await p.click('#closeReports');
      await p.waitForFunction(()=>!document.querySelector('#reportUrl').value);
      await p.click('#openReports');
      await p.waitForSelector('[data-revoke]:enabled');
      assert(await p.isChecked('#redactReport'));
      assert(await p.isHidden('#newShare'));
      await snap(mobile?'reports90-mobile':'reports90');
      await p.click('[data-revoke]');
      await p.waitForSelector('[data-revoke]',{state:'detached'});
      for(const link of [url,badge]) assert.equal((await guest.request.get(link)).status(),404);
      await guest.close();
      await p.click('#rawReport > summary');
      const data=JSON.parse((await downloadText('#exportReport')).text);
      assert.equal(data.audit.theorems.length,31);
      await p.click('#closeReports');
      await p.click('#closeDetail');
      await openAudit('Establish the bound');
      await p.click('#lockBaseline');
      await p.waitForSelector('#guardChanges .proofGood');
      await p.click('#closeDetail');
      await p.click('#dashboardNav');
      await p.click('#edit');
      await p.click('#proofSettings > summary');
      assert((await p.innerText('#baselineId')).includes('11111111'));
      await p.click('#baselineHistory > summary');
      await p.waitForSelector('#baselineEvents code');
      assert((await p.innerText('#baselineEvents')).includes('Arithmetic.bound'));
      assert((await p.innerText('#baselineEvents')).includes('dashboard-admin'));
      assert(await fits('#baselineEvents'));
      await p.click('#baselineHistory > summary');
      assert.equal(await p.inputValue('#axiomPolicy'),'main');
      assert.equal(await p.inputValue('#coveragePolicy'),'all');
      const fields=p.locator('#settings [name=repo], #settings [name=branch], #mainTheorems, #protectedDefinitions');
      assert.equal(await fields.evaluateAll(els=>els.filter(e=>e.readOnly).length),4);
      assert(await fits('#editorFields'));
      await p.locator('#proofSettings').evaluate(el=>el.scrollIntoView({block:'start'}));
      await snap(mobile?'settings62-mobile':'settings62');
      await p.click('#unlockBaseline');
      await p.waitForSelector('#baselineLine',{state:'hidden'});
      assert(await fields.evaluateAll(els=>els.every(e=>!e.readOnly)));
      await p.keyboard.press('Escape');
    };
    const resources = async mobile => {
      assert.equal(await p.inputValue('#warningPolicy'),'project');
      assert((await p.innerText('#warningPolicy')).includes(mobile?'All sources':'全部警告'));
      if(mobile) await p.selectOption('#warningPolicy','all');
      await p.click('#resourceSettings > summary');
      assert.equal(await p.inputValue('#scheduleTimezone'),'UTC');
      assert.equal(await p.inputValue('#checkpointMode'),'off');
      await p.fill('#scheduleTimezone','Asia/Taipei');
      await p.fill('#scheduleStart','22:00');
      assert(!await p.locator('#scheduleEnd').evaluate(el=>el.validity.valid));
      await p.fill('#scheduleEnd','06:00');
      assert(await p.locator('#scheduleEnd').evaluate(el=>el.validity.valid));
      await p.fill('#maxCpuPercent','75');
      await p.fill('#minMemoryMib','4096');
      await p.fill('#nightBuildThreads','4');
      await p.fill('#nightReplayThreads','2');
      await p.selectOption('#checkpointMode','reuse');
      assert.equal(await p.innerText('#resourceState'),mobile?'Custom':'已自定义');
      assert(await p.locator('#editorFields').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      await p.locator('#resourceSettings').evaluate(el=>el.scrollIntoView({block:'start'}));
      await snap(mobile?'resources80-mobile':'resources80');
      if(mobile) {
        await p.click('#saveProject');
        await p.waitForSelector('#editor',{state:'hidden'});
        await p.reload();
        await p.click('#edit');
        assert.equal(await p.inputValue('#scheduleTimezone'),'Asia/Taipei');
        assert.equal(await p.inputValue('#scheduleEnd'),'06:00');
        assert.equal(await p.inputValue('#nightReplayThreads'),'2');
        assert.equal(await p.inputValue('#checkpointMode'),'reuse');
        assert.equal(await p.inputValue('#warningPolicy'),'all');
        assert(!await p.isVisible('#scheduleWait'));
      }
      await p.keyboard.press('Escape');
    };
    const url = 'http://127.0.0.1:'+process.argv[2]+'/?lang=';
    await p.goto(url+'zh');
    await p.fill('#signin input', process.env.TEST_PASSWORD);
    await p.click('#signin button');
    await p.waitForSelector('#auditProgress .replayPanel');
    assert((await p.innerText('#logs')).includes('fast fail True'));
    assert.equal(await p.locator('#logs .good').filter({hasText:'Cache.Warning:c.o'}).count(),1);
    await p.click('#errors');
    assert.equal(await p.innerText('#logs'),'当前日志没有错误或警告');
    await p.click('#errors');
    assert((await p.innerText('#logs')).includes('Cache.Warning:c.o'));
    assert((await p.innerText('#metrics')).includes('9.3 GiB / 12.0 GiB'));
    const memory = await p.innerText('#auditProgress .replayPanel');
    assert(memory.includes('9.3 GiB') && memory.includes('12.0 GiB') && !memory.includes('9.9 GiB'));
    const auditUI=await p.evaluate(()=>{
      const sample={map_count:65512,peak_map_count:65525,max_map_count:65530};
      const progress=document.createElement('div');
      renderAuditProgress(progress,{state:'RUNNING',stage:'audit',audit_progress:{phase:'theorems',resources:sample}},0);
      const panel=document.getElementById('auditSection'),saved=[...panel.childNodes];
      renderAudit({declarations_complete:false,theorem_count:0,unfinished_count:0,modules:['Example'],axioms:[],resources:sample});
      const report=panel.textContent;
      renderAudit({declarations_complete:false,warnings:{policy:'project',project:2,dependency:31,unknown:1,blocking:3}});
      const warningPanel=panel.textContent;
      const issues=diagnosticMarkup(['project','dependency','unknown','<script>'].map(origin=>({
        level:'warning',file:'Example.lean',line:2,column:4,origin,message:'deprecated'
      })));
      panel.replaceChildren(...saved);
      return {report,warningPanel,issues,live:progress.textContent,replay:replayPanel(sample,true),location:issueLocation({file:'',line:0,column:0}),
        legacy:incompleteAudit({theorem_count:3,ok:false})};
    });
    for(const text of [auditUI.live,auditUI.report,auditUI.replay])
      assert(text.includes('65512') && text.includes('65525') && text.includes('65530'));
    assert(auditUI.report.includes('未知') && auditUI.report.includes('计划检查的模块') && !auditUI.report.includes('已审计模块'));
    assert(!auditUI.live.includes('最后输出的模块') && !auditUI.legacy && auditUI.location==='运行时异常');
    for(const text of [auditUI.live,auditUI.report,auditUI.replay]) assert(text.includes('85%'));
    assert(!auditUI.report.includes('构建警告'));
    for(const label of ['项目源码','第三方依赖','来源不明']) assert(auditUI.issues.includes(label));
    assert(!auditUI.issues.includes('<script>'));
    for(const label of ['构建警告','项目源码2','第三方依赖31','来源不明1','阻止通过3']) assert(auditUI.warningPanel.includes(label));
    const batchUI=await p.evaluate(()=>{
      const box=document.createElement('div');
      const batches={completed:2,total:5,modules_completed:42,modules_total:100,retries:1};
      const run={state:'RUNNING',stage:'audit',audit_progress:{phase:'theorems',current:3,total:4,speed:2,eta:1,batches}};
      renderAuditProgress(box,run,0);
      const live=box.textContent;
      run.audit_progress={phase:'loading',batches:{...batches,total:6,retries:2}};
      renderAuditProgress(box,run,0);
      const split=box.textContent;
      const failure=failureMarkup({failure:{kind:'memory_mapping',stage:'audit',peak_map_count:52867,max_map_count:65530},
        audit:{batches}});
      return {live,split,failure,invalid:auditBatches({...batches,modules_completed:105})};
    });
    for(const text of [batchUI.live,batchUI.split]) assert(text.includes('42.00%') && text.includes('已审计模块 42 / 100'));
    assert(batchUI.live.includes('本批 3 / 4 个定理') && batchUI.live.includes('本批预计剩余'));
    assert(batchUI.split.includes('已完成批次 2 / 6') && batchUI.split.includes('重试 2'));
    assert(batchUI.failure.includes('内存映射失败') && batchUI.failure.includes('52867 / 65530') && batchUI.failure.includes('已完成批次 2 / 5'));
    assert.equal(batchUI.invalid,null);
    const warningUI=await p.evaluate(()=>{
      const source='OAI/Some Path.lean',files=[source];
      const text=['$ lake build','⚠ [2/3] Built OAI.Module (3.0s)',
        'warning: ./'+source+':1:2: deprecated','Hint: Replace the deprecated name:',
        source+':2:3: warning(linter): unused','error: '+source+':2:4: failed','⊢ False',
        'warning: Local.lean:1:1: project','warning: unknown','warning: '+source+':3:4: sorryAx',
        'uncaught exception: mapping','Build completed successfully','$ other','warning: '+source+':4:1: custom'].join('\n');
      const tail='partial\n'+text.slice(13);
      const clipped=foldDependencyWarnings(tail,files,true,'audit');
      const run={id:'test',execution:{dependency_warning_files:files,warnings:{policy:'project'}}};
      const button=document.createElement('button'),log=document.createElement('pre');
      log.innerHTML=logView(text,run,button,false);
      const compact=log.textContent,caption=button.textContent;
      button.setAttribute('aria-expanded','true');
      log.innerHTML=logView(text,run,button,false);
      const expanded=log.textContent;
      const box=document.createElement('div');
      box.innerHTML=diagnosticMarkup(['dependency','project','unknown','dependency','dependency'].map((origin,i)=>({
        level:i===3?'error':'warning',origin,proof_sensitive:i===4,message:'issue '+i,file:source
      })),run);
      const folded=box.querySelector('details');
      return {compact,expanded,caption,original:text,open:folded.open,clipped,
        indexes:[...folded.querySelectorAll('button')].map(b=>b.dataset.issue),
        legacy:foldDependencyWarnings(text,[]).text,truncated:foldDependencyWarnings(text.slice(13),files).count,
        strict:dependencyWarningFiles({execution:{dependency_warning_files:files,warnings:{policy:'all'}}}).length};
    });
    assert(warningUI.caption.includes('展开第三方警告 · 2'));
    for(const text of ['deprecated','unused','Built OAI']) assert(!warningUI.compact.includes(text));
    for(const text of ['failed','⊢ False','project','unknown','sorryAx','uncaught exception','custom']) assert(warningUI.compact.includes(text));
    assert.equal(warningUI.expanded.trim(),warningUI.original);
    assert.equal(warningUI.legacy,warningUI.original);
    assert.equal(warningUI.clipped.count,2);
    assert(warningUI.clipped.text.startsWith('partial') && warningUI.clipped.text.includes('custom'));
    assert(!warningUI.open && !warningUI.truncated && !warningUI.strict);
    assert.deepEqual(warningUI.indexes,['0']);
    // Severity comes from the record, not the module, path or quoted message.
    const logCases={
      good:['✔ [1/4] Built Cache.Warning:c.o (618ms)','✔ [3/4] Replayed Demo.Error',
        '[4/4] Built Test.SorryAx','PASS  Demo.Failure'],
      cmd:['$ lake build Demo.Failure Test.Sorry'],
      '':['[Run] Mode daily | targets Demo.Error | strict True | replay no | fast fail False',
        '→ Example/Error  main','[1/2] Building Demo.Error','ℹ [1/4] Built Mathlib.Lean.Exception',
        'info: Test.lean:1:0: Demo.Error','Demo/Error.lean:1:0: info: warning: example',
        'trace: ./Error.lean','OAI/Error.lean','Mathlib.Lean.Exception','Cache.Warning:c.o',
        'Demo.SorryAx','./Example/Sorry.lean','Compiled src/fail/Foo.lean',
        '12 passed, 0 failed','failed: 0','passed 570 cached 534 failed 0 blocked 0','No error found'],
      warn:['⚠ [2/4] Built Demo.Error','warning: Error.lean:1:2: failed to simplify',
        'Dir with spaces/Exception.lean:2:1: warning(linter): unused','declaration uses `sorry`',
        'warning: declaration depends on sorryAx'],
      bad:['✖ [1/4] Building Cache.Warning','error(lean.unknownIdentifier): Warning.lean:1:2: unknown name',
        'Cache/Warning.lean:1:3: error: unsolved goals','uncaught exception: mapping failed',
        '[Audit] Fast fail: unfinished declaration. Remaining checks skipped.',
        'FAIL  Strict warning policy','fatal: checkout failed','check failed: 1','0 failed, 1 error',
        'FAIL  Warning.lean:2:3: warning: blocked','[Audit] Import mapping failed. Retrying.',
        'passed 0 failed 1 blocked 0','failed 0.5 seconds after launch']
    };
    for(const [kind,lines] of Object.entries(logCases)) {
      const actual=await p.evaluate(lines=>lines.map(logLineKind),lines);
      lines.forEach((line,i)=>assert.equal(actual[i],kind,line));
    }
    const diagnosticLines=['Error.lean:1:12: warning: Variable name `x` is not explicitly referenced.',
      'Hint: Prefix the name with `_` to silence this warning:',
      'error: Warning.lean:3:5: unsolved goals','R : Rows sorry','⊢ Wrapper.error R',
      'warning: Warning.lean:4:1: declaration uses `sorry`'];
    for(const only of [true,false]) {
      const result=await p.evaluate(({lines,only})=>{
        const box=document.createElement('pre');
        box.innerHTML=logMarkup(lines.join('\n'),only);
        return {text:box.textContent,classes:[...box.children].map(span=>span.className)};
      },{lines:diagnosticLines,only});
      assert.equal(result.text,diagnosticLines.join('\n')+'\n');
      assert.deepEqual(result.classes,['warn','','bad','','','warn']);
    }
    const planUI=await p.evaluate(()=>{
      const box=document.createElement('details');
      box.innerHTML='<summary></summary><div></div>';
      const resource_plan={configured_build_threads:8,configured_replay_threads:null,build_threads:3,replay_threads:1,
        cpu_count:4,memory_limit_bytes:12*2**30,available_memory_bytes:7*2**30,max_map_count:65530,
        inspector:'native',reasons:['cpu_limit','memory_limit','low_memory','<script>']};
      renderExecution(box,{run_id:'live',execution:{resource_plan}});
      const live=box.textContent;
      renderExecution(box,{id:'old',execution:{}});
      const legacy=box.textContent;
      renderExecution(box,{id:'past',execution:{resource_plan}});
      return {live,legacy,history:box.textContent,threshold:[84,85,undefined].map(map_count=>mappingWarning({map_count,max_map_count:100}))};
    });
    assert.equal(planUI.live,planUI.history);
    for(const label of ['构建线程 3 (上限 8)','复检线程 1 (自动)','12.0 GiB','7.0 GiB','65530','本地编译审计器','CPU 配额限制','可用内存限制','可用内存偏低']) assert(planUI.live.includes(label));
    assert(!planUI.live.includes('<script>')&&!planUI.legacy.includes('资源分配'));
    const frozen=await p.evaluate(()=>{
      const box=document.createElement('details');
      box.innerHTML='<summary></summary><div></div>';
      renderExecution(box,{id:'scope',admission:{job_id:'a'.repeat(32),scope_digest:'b'.repeat(64),
        scope:{baseline_revision:'c'.repeat(64)},limits:{lean_num_threads:6}},limits:{lean_num_threads:1},
        execution:{resource_plan:{tightened:['lean_num_threads']}}});
      return box.textContent;
    });
    assert(frozen.includes('入队基准') && frozen.includes('cccccccc') && frozen.includes('6 → 1'));
    assert(!planUI.threshold[0]&&planUI.threshold[1]&&!planUI.threshold[2]);
    await p.click('#aboutNav');
    const specFile=p.waitForEvent('download');
    await p.click('#apiSpec');
    const spec=JSON.parse(require('node:fs').readFileSync(await (await specFile).path(),'utf8'));
    assert.equal(spec.info.version,'1.1.4');
    assert(spec.paths['/verify'].post);
    assert.equal(await p.innerText('#appVersion'),'v1.1.4');
    await snap('about100');
    await p.click('#dashboardNav');
    await p.click('#liveExecution > summary');
    assert((await p.innerText('#liveExecution')).includes('1234abcd'));
    assert((await p.innerText('#liveExecution')).includes('检查点已保存'));
    await p.click('#liveExecution > summary');
    await p.click('#edit');
    assert.equal(await p.inputValue('#verifyMode'), 'full');
    assert.equal(await p.inputValue('#queuePolicy'), 'hybrid');
    await resources(false);
    await p.click('#run');
    await p.selectOption('#runMode','paper');
    assert(await p.isVisible('#runFailFast'));
    await snap('modes');
    await p.selectOption('#runMode','quick');
    assert(!await p.isVisible('#runFailFast'));
    await p.fill('#runTargets','Mini');
    await p.click('#submitRun');
    await p.waitForSelector('#runDialog', {state:'hidden'});
    await p.click('#openQueue');
    const rows = p.locator('#queueJobs article');
    await p.waitForSelector('[data-seq="10"]');
    assert.equal(await rows.count(), 7);
    assert((await rows.nth(1).innerText()).includes('Mini'));
    assert((await rows.nth(3).innerText()).includes('<Core>'));
    await snap('queue');
    await p.click('[data-seq="6"] [data-action="top"]');
    await p.waitForSelector('#queueJobs article:nth-child(2)[data-seq="6"]');
    await p.click('[data-seq="10"] [data-action="cancel"]');
    await p.waitForSelector('[data-seq="10"]',{state:'detached'});
    await p.click('#closeQueue');
    await p.selectOption('#theme','light');
    await p.goto(url+'en');
    assert(await p.evaluate(()=>resourcePlan({build_threads:2,reasons:['memory_unknown']}).includes('Available memory unknown') &&
      resourcePlan({inspector:'native'}).includes('Native inspector') && mappingWarning({peak_map_count:86,max_map_count:100}).includes('Process mappings')));
    assert(await p.evaluate(()=>warningSummary({policy:'all',blocking:2}).includes('All sources') &&
      issueOrigin({level:'warning',origin:'dependency'})==='Dependency' && issueOrigin({level:'warning'})==='Unknown source'));
    await p.setViewportSize({width:360,height:800});
    await p.click('#edit');
    await resources(true);
    await p.click('#openQueue');
    await p.waitForSelector('[data-seq="6"]');
    assert.equal(await p.getAttribute('html','data-theme'),'light');
    assert(await p.evaluate(()=>['html','#queueDialog','#queueJobs'].every(s=>{
      const e=document.querySelector(s);return e.scrollWidth<=e.clientWidth+1;
    })));
    await snap('mobile');
    await p.click('#clearQueue');
    await p.waitForFunction(()=>document.querySelectorAll('#queueJobs article').length===1);
    await p.click('[data-seq="1"] [data-action="cancel"]');
    await p.waitForSelector('[data-seq="1"] [data-action="cancel"]:disabled');
    await p.click('#closeQueue');
    await p.locator('.repoItem').filter({hasText:'Example/Arithmetic'}).click();
    await p.click('#openDiagnostics');
    await p.waitForSelector('.issueGoal');
    assert.equal(await p.innerText('.issueGoal'), '⊢ a + 1 ≤ n');
    assert((await p.innerText('#runFailure')).includes('Lean'));
    assert.equal(await p.locator('.issueSource').first().getAttribute('href'),
      'https://github.com/Example/Arithmetic/blob/1742a8be'+'1'.repeat(32)+'/Arithmetic/Bounds.lean#L42');
    assert(await p.evaluate(()=>document.querySelector('#runDetail').scrollWidth<=document.querySelector('#runDetail').clientWidth+1));
    await snap('diagnostics-mobile');
    await p.click('#logTab');
    assert((await p.innerText('#historyLogs')).includes('Cache.Warning:c.o'));
    await p.click('#historicalErrors');
    const filtered=await p.innerText('#historyLogs');
    for(const text of ['unsolved goals','⊢ a + 1 ≤ n','unused variable','FAIL  Build failed']) assert(filtered.includes(text));
    for(const text of ['fast fail','Cache.Warning:c.o','Arithmetic.Exception']) assert(!filtered.includes(text));
    await p.click('#closeDetail');
    await cacheTests(true);
    await proofTests(true);
    await p.setViewportSize({width:1440,height:990});
    await p.selectOption('#theme','dark');
    await p.goto(url+'zh');
    await p.locator('.repoItem').filter({hasText:'Example/Arithmetic'}).click();
    await p.click('#openDiagnostics');
    await p.waitForSelector('.issueGoal');
    await snap('diagnostics');
    await p.context().grantPermissions(['clipboard-read','clipboard-write']);
    await p.locator('.copyIssue').first().click();
    await p.waitForSelector('.issueFeedback');
    const copied = await p.evaluate(()=>navigator.clipboard.readText());
    assert(copied.includes('1742a8be') && copied.includes('hn : 0 < n') && copied.includes('⊢ a + 1 ≤ n'));
    await p.click('#closeDetail');
    await cacheTests(false);
    await proofTests(false);
    assert(await p.evaluate(()=>{
      const project={schedule_start:'22:00',schedule_end:'06:00',schedule:{
        allowed:false, reason:'window', timezone:'Asia/Taipei', local_time:'15:00'
      }};
      const box=document.querySelector('#scheduleWait');
      renderSchedule(project,1);
      if(box.hidden || !box.textContent.includes('22:00–06:00')) return false;
      renderSchedule({...project,paused:true},1);
      if(!box.hidden) return false;
      renderSchedule(project,0);
      return box.hidden;
    }));
    assert.deepEqual(cacheRequests, []);
    assert.deepEqual(cacheReplies, []);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode=1; });
