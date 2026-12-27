const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {key,port}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:850},
        reducedMotion:width===390?'reduce':'no-preference'})
      page.setDefaultTimeout(12000)
      await page.goto('https://127.0.0.1:'+port+'/#issues')
      await page.fill('#key',key)
      await page.press('#key','Enter')
      await page.waitForSelector('#home:not([inert]) #issues')
      const card=page.locator('#results .ticket').filter({hasText:'工数検証'})
      assert.equal(await card.locator('.issueHours').innerText(),width===390?
        '見積 未入力 ／ 残 0時間':'見積 12.5時間 ／ 残 0時間')
      await card.locator('.issueLink').click()
      const estimate=page.locator('#fields [name=estimateHours]')
      const remaining=page.locator('#fields [name=remainingHours]')
      await estimate.waitFor()
      assert.equal(await estimate.inputValue(),width===390?'':'12.5')
      assert.equal(await remaining.inputValue(),'0')
      await estimate.fill('12.5')
      if(width===1440)await remaining.fill('3.25')
      await page.click('#saveIssue')
      await page.waitForSelector('#home:not([inert]) #report')
      await page.reload()
      await page.waitForSelector('#home:not([inert]) #report')
      assert.equal(await estimate.inputValue(),'12.5')
      assert.equal(await remaining.inputValue(),width===390?'0':'3.25')
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      console.log('PASS hours UI',width,'list, edit, reload')
      await page.close()
    }
  }finally{await browser.close()}
})()
