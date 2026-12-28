const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {base,project,reader,uri,child}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const width of [1280,360]){
      const compact=width===360
      const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:860},
        reducedMotion:compact?'reduce':'no-preference'})
      const errors=[],calls=[]
      page.on('pageerror',error=>errors.push(error.message))
      page.on('request',req=>calls.push([req.method(),new URL(req.url()).pathname]))
      page.setDefaultTimeout(9000)
      await page.addInitScript(denied=>{
        Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{
          if(denied)throw Error('denied')
          window.copied=text
        }}})
      },compact)
      const issue=base+'/projects'+project+'/issues/'
      await page.goto(issue+'3')
      await page.fill('#key',reader)
      await page.press('#key','Enter')
      await page.locator('#issueHeading').filter({hasText:'#3　'}).waitFor()
      const panel=page.locator('#workThreads')
      assert(!await panel.isVisible())
      assert(!calls.some(([,path])=>path.endsWith('/thread-t3.js')||path.includes('/trace/')))
      await page.goto(issue+'1')
      await panel.waitFor()
      assert(!calls.some(([,path])=>path.endsWith('/thread-t3.js')))
      await page.locator('#workThreads>summary').click()
      const main=panel.locator('.threadRow').filter({hasText:/子スレッド/})
      const original=panel.locator('.threadRow').filter({hasNotText:/子スレッド/})
      await main.waitFor()
      assert.equal(await panel.locator('.threadRow').count(),2)
      assert.match(await panel.innerText(),/照合できない/)
      assert.equal(await main.evaluate(e=>getComputedStyle(e).animationName),compact?'none':'reveal')
      for(const [row,expected] of [[original,uri],[main,child]]){
        await row.getByRole('button',{name:/リンクをコピー/}).click()
        if(compact)assert.equal(await row.locator('textarea').inputValue(),expected)
        else assert.equal(await page.evaluate(()=>window.copied),expected)
      }
      await main.locator('summary').click()
      await main.getByText('ほかの課題はありません。').waitFor()
      await original.locator('summary').click()
      const next=original.locator('.issueLink')
      await next.waitFor()
      assert.match(await next.innerText(),/#2\s+issue 2/)
      assert(await panel.evaluate(e=>e.scrollWidth<=e.clientWidth))
      if(!process.env.DG_TEST_UUID)await panel.screenshot({path:'artifacts/102-threads-'+width+'.png',animations:'disabled'})
      await next.click()
      await page.waitForURL(issue+'2')
      assert.equal(await panel.locator('.threadRow').count(),0)
      await panel.locator(':scope > summary').click()
      await panel.locator('.threadRow').first().waitFor()
      assert.equal(await panel.locator('.threadRow').count(),2)
      assert.equal(await panel.getByText(/子スレッド/).count(),0)
      await panel.evaluate(e=>e.scrollIntoView({block:'center'}))
      if(!process.env.DG_TEST_UUID)await panel.screenshot({path:'artifacts/102-optional-'+width+'.png',animations:'disabled'})
      await page.goto(issue+'4')
      await page.locator('#issueHeading').filter({hasText:'#4　'}).waitFor()
      assert(!await panel.isVisible())
      await page.route('**/thread-t3.js',route=>route.abort())
      await page.goto(issue+'1')
      await panel.locator(':scope > summary').click()
      await panel.getByText(/連携機能を読み込めません/).waitFor()
      await page.locator('#issueNav a[data-target="comments"]').click()
      await page.waitForURL(issue+'1/timeline')
      await page.locator('#entries .eventRow').first().waitFor()
      assert(!await panel.isVisible())
      assert(!calls.some(([method,path])=>method!=='GET'&&path.includes('/trace/')))
      assert.deepEqual(errors,[])
      await page.close()
      console.log('PASS reader, optional provider, direct and delegated links, related navigation, copy and reduced motion',width)
    }
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
