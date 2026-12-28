const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {port,owner,auditor,attempt,phase,delayed}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert(Number.isInteger(port))

async function inspect(browser,width){
  const mobile=width===375
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:920},
    reducedMotion:mobile?'reduce':'no-preference'})
  p.setDefaultTimeout(8000)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  await p.goto('https://127.0.0.1:'+port+'/members.html#issues')
  await p.fill('#key',mobile?auditor:owner)
  await p.press('#key','Enter')
  await p.waitForSelector('#home:not([inert])')
  if(phase==='held')await p.clock.install()
  await p.evaluate(skew=>{
    const original=Date.now
    Date.now=()=>original()+skew
  },phase==='watching'?86400000:-86400000)
  if(mobile)await p.click('#menuToggle')
  const request=p.waitForResponse(r=>r.url().endsWith('/cloud/rehearsals/history?withRecovery=true'))
  await p.click('#railNav a[data-page="trialBudget"]')
  const response=await request
  assert.equal(response.status(),200)
  const data=await response.json()
  const row=p.locator('#budgetHistory article[data-attempt="'+attempt+'"]')
  const panel=row.locator('.trialTiming')
  const status=panel.getByRole('status')
  await panel.waitFor()
  assert.equal(await panel.evaluate(x=>getComputedStyle(x).transitionDuration==='0s'),mobile)
  assert.equal(await row.getByRole('button',{name:'模擬回収を確認'}).count(),0)
  assert.equal(await row.getByLabel('模擬実績（円）').count(),!mobile&&phase==='pending'?1:0)
  if(mobile)assert.equal(await row.locator('.quoteChecks button').count(),0)
  const log=row.locator('.recoveryLog')
  if(phase==='held'){
    assert.equal(await status.innerText(),'送信前')
    assert.match(await panel.innerText(),/送信期限/)
    const confirm=row.getByRole('button',{name:'模擬送信の条件を確認する'})
    const cancel=row.getByRole('button',{name:'予約を取り消す'})
    assert.equal(await confirm.count(),mobile?0:1)
    if(!mobile)assert(await confirm.isEnabled())
    await p.clock.fastForward(62000)
    assert.equal(await status.innerText(),'最新の状態を確認してください')
    if(!mobile)assert(await confirm.isDisabled()&&await cancel.isEnabled())
  }else if(phase==='watching'){
    assert.equal(await status.innerText(),'回収確認待ち')
    assert.equal(await log.count(),0)
    assert(Date.parse(data.asOf)<Date.parse(data.items[0].trial.deadline))
    await panel.getByText('最新の状態を確認してください').waitFor({timeout:21000})
    assert.match(await panel.innerText(),/表示中に期限を迎えました/)
    assert.equal(await log.count(),0)
    await p.click('#trialReload')
    await row.getByText('回収期限を超過',{exact:true}).first().waitFor()
  }else{
    const warnings=data.items[0].recoveryWarnings
    assert.equal(warnings.length,delayed?2:1)
    if(phase==='blocked'){
      assert.equal(await status.innerText(),'回収期限を超過')
      assert.match(await row.innerText(),/手動で実行枠を解放できません/)
      assert(await log.isVisible())
    }else{
      assert.equal(await status.innerText(),'独立監視で回収確認 ・ 期限超過の記録あり')
      assert.equal(await panel.evaluate(x=>x.classList.contains('attention')),false)
      assert.equal(await log.isVisible(),false)
      const summary=row.locator('summary')
      assert((await summary.innerText()).includes('警告 '+warnings.length+' 件'))
      await summary.focus()
      await summary.press('Enter')
      await log.waitFor()
      assert.equal(await log.evaluate(x=>getComputedStyle(x).animationName==='none'),mobile)
    }
    assert.deepEqual(await log.locator('li span').allTextContents(),warnings.map(w=>w.label))
    assert.deepEqual(await log.locator('time').evaluateAll(nodes=>nodes.map(x=>x.dateTime)),warnings.map(w=>w.at))
    assert.match(await log.innerText(),/初回記録（日本時間）/)
  }
  assert(!/undefined|Invalid Date/.test(await row.innerText()))
  assert(await row.locator('.trialMeta span').evaluateAll(items=>items.length>=3&&items.every(el=>{
    return el.offsetHeight<parseFloat(getComputedStyle(el).lineHeight)*1.5
  })))
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  assert(await row.evaluate(x=>x.scrollWidth<=x.clientWidth+1))
  const height=Math.ceil((await row.boundingBox()).height)+170
  if(height>920)await p.setViewportSize({width,height})
  await row.evaluate(x=>x.scrollIntoView({block:'center',behavior:'instant'}))
  await row.screenshot({path:'artifacts/57-recovery-'+(delayed?'delayed-':'')+phase+'-'+width+'.png',animations:'disabled'})
  assert.deepEqual(errors,[])
  console.log('PASS recovery status, clock skew, permissions and layout',phase,width)
  await p.close()
}

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await Promise.all([1360,375].map(width=>inspect(browser,width)))
  }finally{
    await browser.close()
  }
})().catch(error=>{console.error(error);process.exitCode=1})
