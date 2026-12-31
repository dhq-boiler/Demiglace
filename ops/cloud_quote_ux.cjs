const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,owner,auditor}=JSON.parse(require('fs').readFileSync(0,'utf8'))
// A review suite is hashed before and after execution. Keep its captures in memory.
const shotPath=name=>process.env.DG_TEST_UUID?undefined:'artifacts/'+name+'.png'
assert(Number.isInteger(port))
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  for(const mobile of [false,true]){
   const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:mobile?375:1360,height:900},
     reducedMotion:mobile?'reduce':'no-preference'})
   p.setDefaultTimeout(9000)
   await p.clock.install()
   const errors=[]
   p.on('pageerror',e=>errors.push(e.message))
   const nav=async key=>{
     if(mobile)await p.click('#menuToggle')
     await p.click('#railNav a[data-page="'+key+'"]')
   }
   const ready=()=>p.waitForSelector('#home:not([inert])')
   await p.goto('https://127.0.0.1:'+port+'/members.html')
   await p.fill('#key',mobile?auditor:owner)
   await p.press('#key','Enter')
   await ready()
   if(!mobile && await p.textContent('#heading')!=='A08 料金比較'){
     await nav('projectHub')
     await p.locator('#projects .item').filter({hasText:'A08 料金比較'}).locator('button').click()
     await ready()
   }
   assert(await p.evaluate(()=>{const ids=[...document.querySelectorAll('[id]')].map(n=>n.id);return ids.length===new Set(ids).size}))
   await nav('cloud')
   const limits=await p.evaluate(()=>{
     const at='2026-12-31T23:50:00+09:00'
     const q={at,input:{fxAt:at,ledger:{month:'2026-12-01'},demand:{deadline:'2027-01-01T01:00:00+09:00'}}}
     const best={upperSeconds:300,rate:{expires:'2027-01-01T00:02:00+09:00'}}
     const deadline=(action,saved={})=>new Date(quoteDeadline(q,best,saved,action)).toISOString()
     return [deadline(true),deadline(false),deadline(true,{confirmation:{},deadline:'2026-12-31T23:52:00+09:00'})]
   })
   assert.deepEqual(limits,['2026-12-31T14:55:00.000Z','2026-12-31T15:02:00.000Z','2026-12-31T14:52:00.000Z'])
   if(process.env.DG_TEST_PUBLIC_RATES==='1'){
     await p.locator('#publicRates>summary').click()
     await p.click('#readRates')
     await ready()
     await p.locator('#rateCatalogs summary').filter({hasText:'Standard_D2s_v5'}).click()
     assert((await p.innerText('#rateCatalogs')).includes('japaneast'))
     assert((await p.innerText('#rateCatalogs')).includes('未取得'))
     assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
     await p.locator('#rateCatalogs').scrollIntoViewIfNeeded()
     await p.screenshot({path:shotPath('public-'+(mobile?'mobile':'desktop')),animations:'disabled'})
     await p.locator('#publicRates>summary').click()
   }
   const output=p.locator('#quoteOutput')
   let unreserved
   if(!mobile){
     const submit=async text=>{
       await p.click('#quoteSubmit')
       await ready()
       await output.waitFor()
       assert((await output.locator('h3').textContent()).includes(text))
     }
     await submit('Azure　15 円')
     const act=async label=>{
       await p.getByRole('button',{name:label,exact:true}).click()
       await ready()
     }
     await act('模擬予約する')
     assert.equal(await p.locator('#budgetHistory article').count(),3,await p.innerText('#message')+' '+await p.innerText('#trialSummary'))
     await p.locator('#budgetHistory article').first().waitFor()
     assert((await p.innerText('#trialSummary')).includes('2,985 円'))
     await act('同じ模擬単価で再計算して送信を記録')
     await act('起動結果が不明')
     const historyPath='/cloud/rehearsals/history?withRecovery=true'
     const blockedResponse=p.waitForResponse(r=>r.url().endsWith(historyPath) && r.ok())
     await act('回収未確認を記録')
     const blockedHistory=await (await blockedResponse).json()
     assert((await p.innerText('#trialSummary')).includes('回収未確認'))
     await p.screenshot({path:shotPath('trial-desktop'),animations:'disabled'})
     await act('模擬回収を確認')
     await p.getByLabel('模擬実績（円）').fill('0')
     await act('精算を確定')
     assert((await p.innerText('#budgetHistory')).includes('見積との差 -15 円'))
     await nav('cloud')
     await output.getByText('精算済み ・ この見積は再予約できません。').waitFor()
     assert.equal(await output.getByText('模擬予約する').count(),0)
     assert((await output.textContent()).includes('GPU 不足'))
     await p.locator('#quoteSettings summary').click()
     await p.fill('#quoteExtraY','8')
     await submit('AWS　20 円')
     await p.getByText('再見積の元を開く').click()
     await ready()
     assert((await output.textContent()).includes('Azure　15 円'))
     assert((await output.innerText()).includes('精算済み ・ この見積は再予約できません。'))
     assert.equal(await output.getByText('模擬予約する').count(),0)
     await act('直近の試算に戻る')
     assert((await output.innerText()).includes('AWS　20 円'))
     assert(await output.getByText('模擬予約する').isVisible())
     unreserved=await output.getAttribute('data-quote')
     assert((await output.innerText()).includes('操作期限'))
     const stoppedTrials=[
       [blockedHistory,'新規予約を停止中 ・ 回収未確認'],
       [{...blockedHistory,summary:{...blockedHistory.summary,own:null},items:[],total:0},'他のプロジェクトが実行枠を使用中'],
       [{...blockedHistory,summary:{...blockedHistory.summary,busy:false,own:null,dispatchBlocked:true},items:[],total:0},'予約と手動操作を停止中'],
     ]
     const rehearsalRoute=/\/cloud\/rehearsals(?:\/history\?withRecovery=true)?$/
     for(const [history,reason] of stoppedTrials){
       const requests=[]
       await p.route(rehearsalRoute,route=>{
         const request=route.request()
         const historyRequest=request.url().endsWith(historyPath)
         requests.push([request.method(),historyRequest])
         if(request.method()==='POST')return route.fulfill({status:409})
         return route.fulfill({json:historyRequest?history:history.summary})
       })
       try{
         await act('模擬予約する')
         assert.deepEqual(requests,[['GET',false],['GET',true]],reason)
         await p.locator('#trialSummary .trialStop').filter({hasText:reason}).waitFor()
       }finally{
         await p.unroute(rehearsalRoute)
       }
       await nav('cloud')
       await ready()
     }
     console.log('PASS blocked reservation shows the reason without submitting a reservation request')
     await p.selectOption('#quoteMode','Y')
     await p.uncheck('#quoteFreeY')
     await submit('選定できる候補がありません')
     assert.equal(await output.locator('.priceDeadline').count(),0)
     assert((await output.textContent()).includes('空き・割当枠なし'))
     await p.check('#quoteFreeY')
     await p.fill('#quoteCount','2')
     await submit('Azure　46 円')
     await p.locator('#quoteSettings summary').click()
   }else{
     assert(await p.isHidden('#quoteForm'))
   }
   await p.click('#quoteHistory')
   await ready()
   await p.getByText('さらに前の見積').click()
   await ready()
   assert(await p.locator('#quoteArchive button').count()>12)
   assert((await p.locator('#quoteArchive button').last().textContent()).includes('Azure'))
   await p.locator('#quoteArchive button').last().click()
   await ready()
   assert((await output.textContent()).includes('Azure　46 円'))
   await output.locator('.quoteBest summary').click()
   assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
   if(mobile)assert.equal(await output.evaluate(x=>getComputedStyle(x).animationName),'none')
   assert(await p.isHidden('#quoteArchive'))
   assert(await output.locator('article').first().evaluate(x=>x.classList.contains('quoteBest')))
   await p.evaluate(()=>Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{}))))
   await output.scrollIntoViewIfNeeded()
   await p.screenshot({path:shotPath('quote-'+(mobile?'mobile':'desktop'))})
   if(!mobile){
     await p.evaluate(id=>openQuote(id),unreserved)
     await output.locator('.requiresFreshQuote').waitFor()
     await ready()
     assert(await output.locator('.requiresFreshQuote').isEnabled())
   }
   const amount=await output.locator('h3').textContent()
   const status=output.locator('.priceDeadline')
   assert(!(await status.innerText()).includes('期限切れ'))
   await p.clock.fastForward(13*60000)
   assert((await status.innerText()).includes('期限切れ'))
   assert.equal(await output.locator('h3').textContent(),amount)
   if(mobile){
     assert.equal(await output.locator('.requiresFreshQuote').count(),0)
     assert.equal(await status.evaluate(x=>getComputedStyle(x).transitionDuration),'0s')
   }else{
     assert(await output.locator('.requiresFreshQuote').isDisabled())
     await p.evaluate(id=>openQuote(id),unreserved)
     await ready()
     assert(await output.locator('.requiresFreshQuote').isDisabled())
   }
   assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await output.evaluate(x=>x.scrollIntoView({block:'start',behavior:'instant'}))
   await p.screenshot({path:shotPath('quote-expired-'+(mobile?'mobile':'desktop')),animations:'disabled'})
   console.log('PASS saved price preserved at expiration, reservation gated, mobile='+mobile)
   if(mobile){
     await nav('trialBudget')
     await p.locator('#budgetHistory article').first().waitFor()
     assert((await p.innerText('#budgetHistory')).includes('精算済み'))
     assert.equal(await p.locator('#budgetHistory .quoteChecks button').count(),0)
     assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
     assert.equal(await p.locator('#budgetHistory article').first().evaluate(x=>getComputedStyle(x).animationName),'none')
     await p.screenshot({path:shotPath('trial-mobile')})
   }
   assert.deepEqual(errors,[])
   await p.close()
  }
  console.log('PASS cloud quote admin desktop and mobile auditor, manual, refresh, history and reduced motion')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
