const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,project,owner,key}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const errors=[]
    for(const lang of ['ja','en']){
      const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:lang==='ja'?1280:360,height:780},
        reducedMotion:lang==='en'?'reduce':'no-preference',colorScheme:lang==='en'?'dark':'light'})
      page.on('pageerror',e=>errors.push(e.message))
      page.setDefaultTimeout(10000)
      await page.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
      if(lang==='ja'){
        await page.goto(url+'/projects'+project+'/issues')
        await page.fill('#key',owner)
        await page.press('#key','Enter')
        await page.click('#guestLocales')
        await page.click('#localeDesk [data-key="'+key+'"] button')
        assert.deepEqual(await page.locator('#localeDesk .localePair pre').first().waitFor().then(()=>page.locator('.localePair pre').allTextContents()),
          ['合成課題','Sample ticket','合成本文','Sample description'])
        page.once('dialog',d=>d.accept())
        await page.click('#localeDesk .primary')
        await page.locator('#localeDesk').getByText('公開中',{exact:true}).first().waitFor()
      }
      await page.goto(url+'/public/dogfooding#/issues')
      if(lang==='en'){
        await page.getByText(/Sample ticket/).first().waitFor({state:'attached'})
        await page.locator('#results').getByText(/Sample ticket/).click()
        await page.locator('#info').getByText('Sample description').waitFor()
        await page.click('#showOriginal')
        await page.locator('#info').getByText('合成本文').waitFor()
        await page.click('#showOriginal')
        await page.locator('#info').getByText('Sample description').waitFor()
      }else await page.locator('#results').getByText(/合成課題/).waitFor()
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.close()
    }
    assert.deepEqual(errors,[])
    console.log('PASS admin comparison and approval, English rendering and original fallback, narrow and wide')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
