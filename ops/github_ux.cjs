const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,key,reader,project,number}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [token,width] of [[key,1280],[key,360],[reader,390]]){
      const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:820},
        reducedMotion:width<500?'reduce':'no-preference'})
      p.on('pageerror',e=>console.error(e.message))
      p.setDefaultTimeout(9000)
      await p.goto('https://127.0.0.1:'+port+'/projects/'+project+'/issues/'+number)
      await p.fill('#key',token)
      await p.press('#key','Enter')
      await p.click('#gitCount')
      assert.match(await p.innerText('#gitCount'),/コード変更.*PR 1 件/)
      assert.equal(await p.getByText('差分を見る ↗').getAttribute('href'),'https://github.com/demo/test/pull/4/files')
      const check=p.getByRole('button',{name:'PRを照合'})
      if(token===reader){
        assert.equal(await p.locator('#gitProgress .pullProgress').count(),0)
        assert.equal(await check.count(),0)
        assert(!await p.isVisible('#gitAttach'))
      }else{
        await check.click()
        await p.waitForSelector('.pullResult strong')
        await p.waitForSelector('#gitProgress .pullProgress[data-state=pending]')
        assert.match(await p.innerText('.pullResult'),/未統合.*時点.*main.*b{40}/s)
        assert(await p.locator('#gitPanel').evaluate(e=>e.scrollWidth<=e.clientWidth))
        const retry=p.getByRole('button',{name:'再照合',exact:true})
        await retry.click()
        await p.waitForSelector('.pullResult:has-text("再検証が必要")')
        await retry.click()
        await p.waitForSelector('.pullResult:has-text("未確認")')
        await p.waitForSelector('#gitProgress .pullProgress[data-state=unconfirmed]')
        assert.equal(await p.locator('.pullResult code').count(),0)
      }
      await p.click('#issueNav a[data-target="query"]')
      if(token===reader)assert(!await p.isVisible('#pullQueue'))
      else{
        await p.click('#pullQueue summary')
        await p.waitForSelector('#pullRows .pullResult')
        assert.match(await p.innerText('#pullRows'),/PR #4.*未確認/)
        assert(await p.locator('#pullQueue').evaluate(e=>e.scrollWidth<=e.clientWidth))
        await p.click('#pullRows button')
        await p.waitForSelector('#gitPanel[open]')
      }
      await p.close()
    }
    console.log('PASS #88 Chrome PR changes, failed refresh, narrow/reduced motion, reader')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
