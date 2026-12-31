const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,key,device,starter,playback,variant='Original',version=1,stepMs=125}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const labels={Original:'不具合版',Fixed:'修正版',Exit:'異常終了版',OriginalTrace:'不具合版（発生行を記録）',FixedTrace:'修正版（例外を確認）',
  OriginalLayout:'不具合版（画面外描画）',FixedLayout:'修正版（画面外描画）'}
const offscreen=variant.endsWith('Layout')
const label=labels[variant]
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
    await p.click('#railNav .displayToggle')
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
      if(await p.inputValue('#playVersion')!==String(version))await p.selectOption('#playVersion',String(version))
      await p.locator('#playBuild').filter({hasText:label}).waitFor()
      await p.click('#latestBatch')
      if(playback==='incompatible'){
        const reason=p.locator('#playStatus').filter({hasText:'指定端末で診断用シンボルを確認できません'})
        await reason.waitFor()
        assert.match(await reason.innerText(),/診断対応の Windows Kit.+予約を取り消して/)
        await p.setViewportSize({width:375,height:850})
        assert(await reason.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
        console.log('PASS incompatible Kit shows recovery steps without claiming')
        return
      }
      const panel=p.locator('#batchInfo .movie')
      await panel.waitFor()
      const open=panel.getByRole('button',{name:offscreen?'合成動画を見る':'録画を見る',exact:true})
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
        if(variant==='Exit'){
          assert.match(await panel.innerText(),/部分録画/)
          assert.match(await p.innerText('#batchInfo'),/実行 失敗 ／ 判定不能 ／ 回収 回収済み/)
        }else if(offscreen){
          assert.match(await panel.innerText(),/画面外描画.+合成画面の動画/s)
          assert.match(await panel.innerText(),/動画保存済み/)
          assert.doesNotMatch(await panel.innerText(),/録画済み/)
        }else assert.match(await panel.innerText(),/録画済み/)
        if(variant==='OriginalTrace'||variant==='OriginalLayout'){
          const actual=await p.innerText('#batchInfo')
          assert.match(actual,/Original\/Draft\.cs 4 行/)
          assert.match(actual,/Original\.Draft\.Save/)
          assert.doesNotMatch(actual,/Program\.cs|\\Users\\/)
        }
        if(variant==='FixedTrace'||variant==='FixedLayout'){
          assert.match(await p.innerText('#batchInfo'),/今回未再現/)
          assert.doesNotMatch(await p.innerText('#batchInfo'),/Draft\.Save|InvalidOperationException/)
        }
        await open.click()
        await p.waitForFunction(()=>document.querySelector('#batchInfo video')?.readyState>=2)
        assert.equal(await panel.locator('video').getAttribute('data-step-ms'),String(stepMs))
        await panel.locator('video').evaluate(video=>video.pause())
        await panel.getByRole('button',{name:/保存へ移動/}).click()
        await p.waitForFunction(ms=>Math.abs(document.querySelector('#batchInfo video').currentTime-ms/1000)<.01,stepMs)
        console.log('PASS',variant,'restored MP4 plays and seeks to its step without replay')
        if(offscreen){
          const english=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:375,height:850},reducedMotion:'reduce'})
          english.setDefaultTimeout(9000)
          await english.addInitScript(()=>{
            localStorage.setItem('demiglace.language','en')
            localStorage.setItem('demiglace.theme','dark')
          })
          await english.goto(url+'/members.html#issues')
          await english.fill('#key',key)
          await english.press('#key','Enter')
          await english.waitForSelector('#home:not([inert])')
          await english.click('#menuToggle')
          await english.click('#railNav a[data-page="issues"]')
          await english.click('#results .issueLink')
          await english.click('#issueNav a[data-target="playVersion"]')
          if(await english.inputValue('#playVersion')!==String(version))await english.selectOption('#playVersion',String(version))
          const sample=variant==='OriginalLayout'?'Original (offscreen)':'Fixed (offscreen)'
          await english.locator('#playBuild').filter({hasText:sample}).waitFor()
          const hint=await english.innerText('#agentNote')
          assert(hint.includes(sample)&&hint.includes('does not record the desktop'))
          assert.doesNotMatch(hint,/[ぁ-んア-ヶ一-鿿]/)
          await english.click('#latestBatch')
          await english.getByRole('button',{name:'View simulated video',exact:true}).first().waitFor()
          assert.equal(await english.getByRole('button',{name:'Watch recording',exact:true}).count(),0)
          assert(await english.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
          await english.close()
          console.log('PASS',variant,'English offscreen sample and playback controls at 375px')
        }
      }
      return
    }
    await p.click('#issueNav a[data-target="recipeSummary"]')
    const choices=p.locator('#kitSamples')
    assert.deepEqual(await choices.locator('option').allTextContents(),Object.values(labels))
    for(const width of [375,1360]){
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      await p.setViewportSize({width,height:850})
      await p.selectOption('#kitVariant',variant==='Exit'?'Fixed':'Exit')
      await p.selectOption('#kitVariant',variant)
      assert.match(await p.innerText('#kitHint'),{Original:/失敗/,Fixed:/無題/,Exit:/判定不能/,
        OriginalLayout:/保存失敗と発生行.+画面外描画/,FixedLayout:/無題.+画面外描画/,
        OriginalTrace:/メソッド名と行番号.+診断対応/,FixedTrace:/例外が発生しない.+診断対応/}[variant])
      assert.equal(await p.locator('#kitHint span').evaluate(el=>getComputedStyle(el).animationName),width===375?'none':'reveal')
      const bounds=await choices.boundingBox()
      assert(bounds.x>=0 && bounds.x+bounds.width<=width+1)
      assert(await choices.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
    }
    await p.click('#kitRecipe')
    await p.locator('#recipeMeta').filter({hasText:label}).waitFor()
    assert.equal(await p.inputValue('#recipeForm [name=restore]'),'ResetFixture / '+variant.replace(/(Trace|Layout)$/,''))
    assert.equal((await p.inputValue('#recipeForm [name=tools]')).includes('Portable PDB'),/(Trace|Layout)$/.test(variant))
    await p.click('#saveRecipe')
    await p.click('#publishRecipe')
    await p.waitForSelector('#playVersion option[value="'+version+'"]',{state:'attached'})
    await p.click('#issueNav a[data-target="playVersion"]')
    assert.equal(await p.inputValue('#playVersion'),String(version))
    await p.waitForSelector('#enqueue')
    assert(await p.isDisabled('#enqueue'))
    if(offscreen){
      assert.equal(await p.locator('#playDevice option').count(),2)
      assert.match(await p.textContent('#agentNote'),/デスクトップは録画しません/)
      assert.doesNotMatch(await p.textContent('#agentNote'),/対象ウィンドウだけを/)
    }
    await p.selectOption('#playDevice',device)
    assert.equal(await p.locator('#attempts option').count(),variant==='Exit'?1:10)
    await p.selectOption('#attempts',variant==='Original'?'2':'1')
    assert.match(await p.textContent('#agentNote'),/Windows Kit/)
    assert((await p.textContent('#agentNote')).includes(label))
    const pending=p.waitForResponse(r=>r.url().endsWith('/queue')&&r.request().method()==='POST')
    await p.click('#enqueue')
    assert.equal((await pending).status(),200)
    console.log('PASS browser kit template, publication, target selection, 375/1360 and motion settings',variant)
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
