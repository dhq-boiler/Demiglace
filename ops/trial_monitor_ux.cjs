const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,owner,confirmed,rollback,timing,creationGap}=JSON.parse(require('fs').readFileSync(0,'utf8'))
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
   const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:390,height:844},reducedMotion:'reduce'})
   page.setDefaultTimeout(9000)
   const errors=[]
   page.on('pageerror',e=>errors.push(e.message))
   await page.goto(url+'/members.html#issues')
   await page.fill('#key',owner)
   await page.press('#key','Enter')
   await page.waitForSelector('#home:not([inert])')
   if(timing){
     await page.click('#menuToggle')
     await page.click('#railNav .displayToggle')
     await page.click('#railNav a[data-page="cloud"]')
     await page.click('#quoteHistory')
     await page.locator('#quoteArchive button').last().click()
     const card=page.locator('#quoteOutput .quoteBest')
     const details=card.locator('details')
     await details.locator('summary').click()
     for(const mobile of [true,false]){
       if(!mobile){
         await page.setViewportSize({width:1360,height:900})
         await page.emulateMedia({reducedMotion:'no-preference'})
       }
       const text=await details.innerText()
       assert(text.includes('模擬試行の送信から回収確認まで '+timing.seconds+' 秒 / 回'))
       assert(text.includes('見積上の課金時間 '+Math.ceil(timing.seconds/60)*60+' 秒 / 回'))
       assert(text.includes('参照した模擬試行 '+timing.attempt))
       assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
       await card.screenshot({path:'artifacts/quote-timing-'+(mobile?'mobile':'desktop')+'.png',animations:'disabled'})
     }
     assert.deepEqual(errors,[])
     console.log('PASS timing provenance on mobile and desktop')
     return
   }
   await page.click('#menuToggle')
   await page.click('#railNav .displayToggle')
   await page.click('#railNav a[data-page="trialBudget"]')
   const history=page.locator('#budgetHistory article')
   await history.waitFor()
   if(creationGap){
     for(const mobile of [true,false]){
       if(!mobile){
         await page.setViewportSize({width:1360,height:900})
         await page.emulateMedia({reducedMotion:'no-preference'})
       }
       assert.match(await history.locator('.trialInterruption').innerText(),/VMの起動結果が不明/)
       assert.equal(await history.getByRole('button',{name:'模擬回収を確認'}).count(),0)
       assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
       await history.screenshot({path:'artifacts/56-wire-gap-'+(mobile?'mobile':'desktop')+'.png'})
     }
     assert.deepEqual(errors,[])
     console.log('PASS unknown launch on mobile and desktop')
     return
   }
   if(rollback){
     assert.match(await page.innerText('#dutyAction'),/閲覧のみ/)
     assert.match(await page.innerText('#trialSummary'),/送信履歴と保管庫が一致しない/)
     assert.equal(await history.locator('.quoteChecks button').count(),0)
     assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
     await page.screenshot({path:'artifacts/dispatch-rollback.png',fullPage:true})
     assert.deepEqual(errors,[])
     console.log('PASS mobile dispatch freeze notice and controls')
     return
   }
   assert((await history.innerText()).includes(confirmed?'独立監視で回収確認':'手動で実行枠を解放できません'))
   assert.equal(await history.getByRole('button',{name:'模擬回収を確認'}).count(),0)
   assert.equal(await history.getByLabel('模擬実績（円）').count(),confirmed?1:0)
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await page.screenshot({path:'artifacts/monitor-'+(confirmed?'confirmed':'blocked')+'.png',fullPage:true})
   assert.deepEqual(errors,[])
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
