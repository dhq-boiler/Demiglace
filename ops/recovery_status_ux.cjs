const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {port,owner,auditor,attempt,phase,delayed}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert(Number.isInteger(port))

async function inspect(browser,width,english=false){
  const mobile=width===375
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:920},
    reducedMotion:mobile?'reduce':'no-preference'})
  p.setDefaultTimeout(8000)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  if(english)await p.addInitScript(()=>{
    localStorage.setItem('demiglace.language','en')
    localStorage.setItem('demiglace.theme','dark')
  })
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
  const more=p.locator('#railNav .displayToggle[aria-expanded=false]')
  if(await more.isVisible())await more.press('Enter')
  const request=p.waitForResponse(r=>r.url().endsWith('/cloud/rehearsals/history?withRecovery=true'))
  await p.click('#railNav a[data-page="trialBudget"]')
  const response=await request
  assert.equal(response.status(),200)
  const data=await response.json()
  const row=p.locator('#budgetHistory article[data-attempt="'+attempt+'"]')
  const panel=row.locator('.trialTiming')
  const status=panel.getByRole('status')
  await panel.waitFor()
  const comparison=panel.locator('.trialDuration')
  if(['pending','settled'].includes(phase)){
    const {expectedSeconds,upperSeconds,elapsedSeconds}=data.items[0].recoveryTiming
    assert.equal(expectedSeconds,32)
    assert.equal(upperSeconds,34)
    assert(elapsedSeconds>34)
    assert.deepEqual(await comparison.locator('dt').allTextContents(),english?
      ['Estimate at dispatch','Dispatch to cleanup','Difference','Time limit']:
      ['送信時の見積','送信から回収確認','見積との差','上限時間'])
    assert.deepEqual(await comparison.locator('dd').allTextContents(),
      [32,elapsedSeconds,'+'+(elapsedSeconds-32)].map(x=>x+(english?' sec':' 秒')).concat(
        english?'34 sec ('+(elapsedSeconds-34)+' sec over)':'34 秒（'+(elapsedSeconds-34)+' 秒超過）'))
    assert.equal(await comparison.locator('dd.attention').count(),1)
    assert(await comparison.locator('.trialOver').evaluate(n=>
      n.clientHeight<=Math.ceil(parseFloat(getComputedStyle(n).lineHeight))&&n.scrollWidth<=n.clientWidth))
    assert.match(await p.locator('#budgetHistory .trialTimeBasis').innerText(),
      english?/Boot time is not measured.*actual charges/:/起動時間は未測定.*実請求/)
    assert.equal(await comparison.evaluate(x=>getComputedStyle(x).animationName==='none'),mobile)
  }else{
    assert.equal(await comparison.count(),0)
    assert.equal(await p.locator('#budgetHistory .trialTimeBasis').count(),0)
  }
  assert.equal(await panel.evaluate(x=>getComputedStyle(x).transitionDuration==='0s'),mobile)
  assert.equal(await row.getByRole('button',{name:english?'Confirm simulated cleanup':'模擬回収を確認'}).count(),0)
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
  }else if(english){
    assert.equal(phase,'settled')
    assert.equal(await status.innerText(),'Cleanup verified independently · Deadline exceeded earlier')
    assert(!await log.isVisible())
    await row.locator('summary').press('Enter')
    await log.waitFor()
    assert.deepEqual(await log.locator('li span').allTextContents(),
      delayed?['Cleanup deadline unknown after dispatch','Cleanup overdue']:['Cleanup overdue'])
    assert((await log.innerText()).includes('First warning recorded (JST)'))
    assert.match(await row.innerText(),/Create permission/)
    assert(await log.evaluate(el=>{
      const style=getComputedStyle(el)
      const luminance=color=>color.match(/[0-9]+/g).slice(0,3).map(n=>n/255)
        .map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
        .reduce((total,v,i)=>total+v*[.2126,.7152,.0722][i],0)
      return (luminance(style.color)+.05)/(luminance(style.backgroundColor)+.05)>=4.5
    }))
    assert.doesNotMatch(await row.innerText(),/[あ-んア-ヶ一-鿿]/)
    assert.equal(await row.locator('.quoteChecks button').count(),0)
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
  if(phase==='settled'){
    const trial=data.items.find(x=>x.trial.attempt===attempt).trial
    const times=panel.locator('.trialMeta time')
    assert.deepEqual(await times.evaluateAll(nodes=>nodes.map(x=>x.dateTime)),[trial.confirmedAt,trial.deadline])
    assert(await times.evaluateAll((nodes,stack)=>nodes.every(el=>{
      const [label,value]=Array.from(el.children,x=>x.getBoundingClientRect())
      return stack?value.top>=label.bottom:Math.abs(value.top-label.top)<1
    }),mobile))
    const replay=await p.evaluate(()=>{
      const duration=elapsedSeconds=>trialDuration({expectedSeconds:32,upperSeconds:34,elapsedSeconds})
      return [31,32,34,35].map(s=>{
        const facts=duration(s)
        return [facts.querySelectorAll('dd')[2].textContent,facts.querySelectorAll('dd.attention').length]
      })
    })
    assert.deepEqual(replay,[-1,0,'+2','+3'].map((x,i)=>[x+(english?' sec':' 秒'),Number(i===3)]))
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
  await row.screenshot({path:require('node:path').join(process.env.DG_TIMING_SHOTS||'artifacts',
    '57-recovery-'+(english?'en-':'')+(delayed?'delayed-':'')+phase+'-'+width+'.png'),animations:'disabled'})
  if(phase==='settled'){
    const legacy=structuredClone(data)
    delete legacy.items[0].recoveryTiming
    delete legacy.items[0].trial.actualYen
    await p.route('**/cloud/rehearsals/history?withRecovery=true',r=>r.fulfill({json:legacy}))
    await p.click('#trialReload')
    await panel.getByText(english?'Time from dispatch to cleanup was not measured.':
      '送信から回収確認までの時間は未測定です。').waitFor()
    assert.equal(await comparison.count(),0)
    assert.match(await row.locator('strong.trialMeta').innerText(),
      english?/Difference from estimate Unable to calculate/:/見積との差 算出不可/)
  }
  assert.deepEqual(errors,[])
  console.log('PASS recovery status, clock skew, permissions and layout',phase,width,english?'en':'ja')
  await p.close()
}

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await Promise.all([1360,375].map(width=>inspect(browser,width)))
    if(phase==='settled')await Promise.all([1360,375].map(width=>inspect(browser,width,true)))
  }finally{
    await browser.close()
  }
})().catch(error=>{console.error(error);process.exitCode=1})
