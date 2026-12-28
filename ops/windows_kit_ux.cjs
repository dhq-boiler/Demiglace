const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,key,device,starter,playback}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const p=await browser.newPage({ignoreHTTPSErrors:true})
    p.setDefaultTimeout(8000)
    p.on('pageerror',e=>console.error(e.message))
    p.on('dialog',d=>d.accept())
    await p.goto(url+'/members.html#issues')
    await p.fill('#key',key)
    await p.press('#key','Enter')
    await p.waitForSelector('#home:not([inert])')
    if(starter){
      await p.click('#railNav a[data-page="devices"]')
      await p.click('#issueCode')
      const download=p.waitForEvent('download')
      await p.click('#kitStarter')
      const file=await download
      assert.equal(file.suggestedFilename(),'Start-Demiglace.zip')
      await file.saveAs(starter)
      assert(!require('node:fs').readFileSync(starter,'utf8').includes(await p.textContent('#pairCode')))
      console.log('PASS Windows Kit browser download without device code')
      return
    }
    await p.click('#railNav a[data-page="issues"]')
    await p.click('#results .issueLink')
    if(playback){
      await p.click('#issueNav a[data-target="playVersion"]')
      await p.click('#latestBatch')
      const panel=p.locator('#batchInfo .movie')
      await panel.waitFor()
      const open=panel.getByRole('button',{name:'録画を見る',exact:true})
      if(playback==='missing'){
        await panel.getByText('録画の原本を確認できません',{exact:true}).waitFor()
        assert.match(await panel.innerText(),/管理者に証跡 ID を伝え/)
        assert.doesNotMatch(await panel.innerText(),/閲覧許可|録画済み/)
        assert.equal(await open.count(),0)
        for(const width of [375,1360]){
          await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
          await p.setViewportSize({width,height:850})
          await panel.scrollIntoViewIfNeeded()
          const bounds=await panel.boundingBox()
          assert(bounds.x>=0 && bounds.x+bounds.width<=width+1)
          assert(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
        }
        console.log('PASS missing original shows recovery guidance without playback at 375 and 1360')
      }else{
        assert.equal(playback,'restored')
        await open.click()
        await p.waitForFunction(()=>document.querySelector('#batchInfo video')?.readyState>=2)
        assert.equal(await panel.locator('video').getAttribute('data-step-ms'),'125')
        console.log('PASS restored MP4 plays with its step time without replay')
      }
      return
    }
    await p.click('#issueNav a[data-target="recipeSummary"]')
    await p.click('#kitRecipe')
    await p.waitForSelector('#fixedEnv input[name=fixtureHash]')
    await p.click('#saveRecipe')
    await p.click('#publishRecipe')
    await p.waitForSelector('#playVersion option',{state:'attached'})
    await p.click('#issueNav a[data-target="playVersion"]')
    await p.waitForSelector('#enqueue')
    assert(await p.isDisabled('#enqueue'))
    await p.selectOption('#playDevice',device)
    await p.selectOption('#attempts','2')
    assert.match(await p.textContent('#agentNote'),/Windows Kit/)
    const pending=p.waitForResponse(r=>r.url().endsWith('/queue')&&r.request().method()==='POST')
    await p.click('#enqueue')
    assert.equal((await pending).status(),200)
    console.log('PASS browser kit template, publication, target selection and two requests')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
