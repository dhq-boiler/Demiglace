const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,owner,project,legacy}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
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
        if(legacy){
          assert.equal(await lists.count(),3)
          assert.deepEqual(await lists.first().locator('bdi').allTextContents(),legacy)
          assert.equal(await lists.first().locator('strong').count(),1)
          const dots=await lists.first().locator('.tagChip .tagDot').evaluateAll(nodes=>nodes.map(x=>getComputedStyle(x).backgroundColor))
          assert.deepEqual(dots,['rgb(17, 68, 170)','rgb(153, 119, 0)','rgb(34, 136, 51)','rgb(221, 68, 119)'])
          assert.equal(await lists.nth(1).locator('bdi').innerText(),'feature')
          assert.equal(await lists.nth(2).locator('bdi').innerText(),'security')
          assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
          await lists.first().evaluate(row=>row.scrollIntoView({block:'center',behavior:'instant'}))
          await page.locator('#entries').evaluate(root=>Promise.all(root.getAnimations({subtree:true}).map(a=>a.finished)))
          if(!process.env.DG_TEST_UUID)await page.screenshot({path:'artifacts/155-upgrade-'+mode.lang+'.png'})
          const appearance=chip=>{
            const css=getComputedStyle(chip)
            return ['color','backgroundColor','border','borderRadius','padding','fontWeight','fontSize','lineHeight','gap']
              .map(k=>css[k]).concat(getComputedStyle(chip.querySelector('.tagDot')).backgroundColor)
          }
          const history=await lists.first().locator('.tagChip').last().evaluate(appearance)
          await page.goto(url+'/projects/'+project+'/issues')
          const ticket=page.locator('#results .ticket .tagChip').filter({hasText:'testing'}).first()
          await ticket.waitFor()
          assert.deepEqual(history,await ticket.evaluate(appearance))
          console.log('PASS legacy chips match list',mode.lang,mode.width)
          break
        }
        assert.equal(await lists.count(),4)
        assert(await lists.locator('bdi').evaluateAll(badges=>badges.length>3&&badges.every(b=>
          b.matches('.tagGroup .tagChip bdi')&&getComputedStyle(b.previousElementSibling).backgroundColor==='rgb(68, 119, 102)')))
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
        if(!process.env.DG_TEST_UUID)await page.screenshot({path:'artifacts/145-'+(isPublic?'public':'member')+'-'+mode.lang+'.png'})
        console.log('PASS Chrome',isPublic?'public':'member',mode.lang,mode.theme,mode.width,mode.motion)
      }
      await page.close()
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
