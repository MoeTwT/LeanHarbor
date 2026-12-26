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
    const url = 'http://127.0.0.1:'+process.argv[2]+'/?lang=';
    await p.goto(url+'zh');
    await p.fill('#signin input', process.env.TEST_PASSWORD);
    await p.click('#signin button');
    await p.click('#edit');
    assert.equal(await p.inputValue('#verifyMode'), 'full');
    assert.equal(await p.inputValue('#queuePolicy'), 'hybrid');
    await p.keyboard.press('Escape');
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
    await p.waitForSelector('[data-seq="7"]');
    assert.equal(await rows.count(), 7);
    assert((await rows.nth(1).innerText()).includes('Mini'));
    assert((await rows.nth(3).innerText()).includes('<Core>'));
    await snap('queue');
    await p.click('[data-seq="6"] [data-action="top"]');
    await p.waitForSelector('#queueJobs article:nth-child(2)[data-seq="6"]');
    await p.click('[data-seq="7"] [data-action="cancel"]');
    await p.waitForSelector('[data-seq="7"]',{state:'detached'});
    await p.click('#closeQueue');
    await p.selectOption('#theme','light');
    await p.goto(url+'en');
    await p.setViewportSize({width:360,height:800});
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
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode=1; });
