const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,owner,project}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  try{
    for(const mode of [
      {lang:'ja',theme:'light',width:1280,motion:'no-preference'},
      {lang:'en',theme:'dark',width:360,motion:'reduce'}
    ]){
      const page=await browser.newPage({ignoreHTTPSErrors:true,locale:mode.lang,
        viewport:{width:mode.width,height:850},colorScheme:mode.theme,reducedMotion:mode.motion})
      page.on('pageerror',error=>errors.push(error.message))
      await page.addInitScript(lang=>localStorage.setItem('demiglace.language',lang),mode.lang)
      for(const isPublic of [false,true]){
        const path=isPublic?'/public/dogfooding#/issues/1/timeline':'/projects/'+project+'/issues/1/timeline'
        await page.goto(url+path)
        if(!isPublic){
          await page.locator('#key').fill(owner)
          await page.locator('#key').press('Enter')
        }
        const lists=page.locator('#entries .timelineTags')
        await lists.first().waitFor()
        assert.equal(await lists.count(),4)
        const first=mode.lang==='ja'?'追加したタグ':'Tag added'
        const removed=mode.lang==='ja'?'解除したタグ':'Tag removed'
        assert.equal(await lists.first().locator('strong').innerText(),first)
        assert.equal(await lists.nth(2).locator('strong').first().innerText(),removed)
        assert.equal(await lists.nth(2).locator('bdi').first().innerText(),'操作画面')
        assert.equal(await page.locator('html').getAttribute('lang'),mode.lang)
        assert.equal(await page.locator('html').getAttribute('data-theme'),mode.theme)
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        assert(await lists.evaluateAll(rows=>rows.every(row=>row.scrollWidth<=row.clientWidth)))
        for(const name of ['animationName','color']){
          const value=await lists.first().evaluate((row,property)=>getComputedStyle(property==='color'
            ?row.querySelector('strong'):row.closest('.eventRow'))[property],name)
          if(name==='animationName')assert.equal(value,mode.motion==='reduce'?'none':'reveal')
          else assert.equal(value,await lists.first().evaluate(row=>getComputedStyle(row.closest('.eventRow')).color))
        }
        await lists.first().locator('..').evaluate(row=>row.scrollIntoView({block:'center',behavior:'instant'}))
        await page.screenshot({path:'artifacts/145-'+(isPublic?'public':'member')+'-'+mode.lang+'.png'})
        console.log('PASS Chrome',isPublic?'public':'member',mode.lang,mode.theme,mode.width,mode.motion)
      }
      await page.close()
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
