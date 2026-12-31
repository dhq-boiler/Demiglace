const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,project,number,owner,mode}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'}),errors=[]
  try{
    for(const width of [1280,360]){
      const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:900},reducedMotion:width===360?'reduce':'no-preference'})
      p.setDefaultTimeout(8000)
      p.on('pageerror',e=>errors.push(e.message))
      await p.goto('https://127.0.0.1:'+port+'/projects/'+project+'/issues/'+number)
      await p.fill('#key',owner)
      await p.press('#key','Enter')
      if(!mode.startsWith('inspection')){
        const more=p.locator('#issueNav .displayToggle')
        await more.click()
        assert.equal(await more.getAttribute('aria-expanded'),'true')
      }
      const panel=p.locator('#'+(mode==='inspectionFailed'?'inspection':mode)+'Panel')
      await panel.locator(':scope > summary').click()
      const click=name=>panel.getByRole('button',{name,exact:true}).click()
      await panel.getByText('最新の状態に更新',{exact:true}).waitFor()
      assert.equal(await panel.locator(':scope > div:last-child').evaluate(x=>getComputedStyle(x).animationName),width===360?'none':'reveal')
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if(mode==='translation'){
        const request=panel.getByRole('button',{name:/Request translation/})
        await panel.getByText('10件まで登録可能',{exact:true}).first().waitFor()
        await panel.getByText('Up to 10 items',{exact:true}).waitFor()
        assert(await request.isDisabled())
        await panel.getByRole('checkbox').check()
        assert(await request.isEnabled())
        await panel.getByLabel(/Translate to/).selectOption('fr')
        assert(await request.isDisabled())
        await panel.getByLabel(/Source/).selectOption('body')
        assert(await panel.getByRole('checkbox').isChecked()===false)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      }
      if(mode==='drill'){
        await click('演習を開始')
        await click('検知を実行')
        await click('影響確認を実行')
        await panel.getByText(/判断と引き継ぎ内容が不足/).first().waitFor()
        await click('中断')
        await click('再開')
        await panel.locator('textarea').fill('監視の観点を見直す')
        await click('未確認で終了して環境を破棄')
        await panel.getByText('改善候補　監視の観点を見直す').waitFor()
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      }
      if(mode==='effort'){
        assert((await panel.innerText()).includes('経過 70分'))
        await panel.getByRole('button',{name:'訂正',exact:true}).first().click()
        await panel.getByRole('button',{name:'訂正を保存',exact:true}).waitFor()
        await panel.getByLabel('課題種別').selectOption('bug')
        await click('期間と種別で集計')
        await panel.getByText(/現在の対象 3件/).waitFor()
        assert((await panel.locator('table').innerText()).includes('20分'))
      }
      if(mode==='procedure'){
        await panel.getByText(/実測「2」/).waitFor()
        assert(!(await panel.innerText()).includes('実測「0」'))
      }
      if(mode==='inspectionFailed'){
        assert.match(await panel.getByRole('status').innerText(),/未確認.*分析失敗/)
        assert(!(await panel.innerText()).includes('指摘なし'))
      }
      if(mode==='inspection'){
        assert.equal(await panel.locator('article').count(),3)
        await click('発議の理由に引き継ぐ')
        await p.locator('dialog[open] textarea').first().waitFor()
        assert((await p.locator('dialog[open] textarea').first().inputValue()).includes('登録前の送信禁止を追記'))
      }
      await p.close()
    }
    assert.deepEqual(errors,[])
    console.log('PASS tool UI '+mode+' desktop, narrow, reduced motion')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
