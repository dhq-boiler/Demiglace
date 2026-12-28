const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,project,owner,member,mode}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  const click=(page,name)=>page.getByRole('button',{name,exact:true}).click()
  async function open(width){
    const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:900},
      reducedMotion:width<500?'reduce':'no-preference'})
    page.setDefaultTimeout(10000)
    page.on('pageerror',e=>errors.push(e.message))
    await page.goto('https://127.0.0.1:'+port+'/projects/'+project+'/requirements-spec')
    await page.fill('#key',mode==='setup'?owner:member)
    await page.press('#key','Enter')
    await page.waitForSelector('#home:not([inert])')
    await page.waitForSelector('#specDoc .gitStatus')
    return page
  }
  async function check(page){
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  }
  try{
    if(mode==='setup'){
      const p=await open(1280)
      await click(p,'Git の参照先を設定')
      assert(await p.isDisabled('#sendDoc'))
      await click(p,'変更点を確認')
      await p.waitForSelector('#sendDoc:enabled')
      assert.equal(await p.locator('.gitPreview .gitDiff').count(),6)
      await p.locator('.gitPreview .gitDiff summary').first().click()
      await p.locator('.gitPreview mark').last().waitFor()
      await p.locator('.gitSettings select').first().selectOption('docs/requirements/limits.md')
      assert(await p.isDisabled('#sendDoc'))
      await p.locator('.gitSettings select').first().selectOption('docs/requirements')
      await click(p,'変更点を確認')
      await p.fill('#docInputs textarea','注文の仕様を Git で管理する')
      await p.click('#sendDoc')
      await p.locator('#specDoc .docChange .docState').filter({hasText:'影響分析待ち'}).waitFor()
      await check(p)
    }else if(mode==='read'){
      for(const width of [1280,360]){
        const p=await open(width)
        const current=p.locator('#specDoc .docSheet').first()
        const toc=current.locator('.gitToc')
        assert.equal(await toc.locator('button').count(),2)
        assert.equal(await current.locator('.docBody').evaluate(e=>getComputedStyle(e).animationName),width<500?'none':'reveal')
        await current.frameLocator('iframe').locator('#markdownPreview').getByText('注文の受付',{exact:true}).waitFor()
        await check(p)
        if(!process.env.DG_TEST_UUID)await p.screenshot({path:'artifacts/107-'+width+'.png',animations:'disabled'})
        await toc.getByText('件数の上限').click()
        await current.frameLocator('iframe').locator('#markdownPreview').getByText('11件目は追加できません。').waitFor()
        await current.getByText('原文を見る',{exact:true}).click()
        assert((await current.locator('.gitPage pre').textContent()).includes('11件目'))
        await current.locator('.docTrace>summary').click()
        await current.locator('.traceRow>summary').click()
        await current.getByText('文書ごとの記載と行番号を見る').click()
        await current.getByText(/docs\/design\/処理\.md　3行目/).waitFor()
        await check(p)
        if(width<500)await p.click('#menuToggle')
        await p.click('#railNav a[data-page=basicDoc]')
        await p.waitForSelector('#basicDoc .gitReader')
        await check(p)
        if(width<500)await p.click('#menuToggle')
        await p.click('#railNav a[data-page=detailDoc]')
        await p.waitForSelector('#detailDoc .gitReader')
        assert.equal(await p.locator('#detailDoc .gitToc button').count(),3)
        await check(p)
        await p.close()
      }
    }else if(mode==='publish'){
      const p=await open(360)
      await click(p,'統合を確認して反映')
      await p.click('#sendDoc')
      await p.locator('#specDoc .docState').filter({hasText:'承認済み'}).waitFor()
      await check(p)
    }else{
      const p=await open(360)
      await p.locator('#specDoc .gitOffline').getByText(/承認済みの保存版を表示中/).waitFor()
      await p.getByText('前の発議',{exact:true}).click()
      await p.locator('#specDoc .docChange').getByText('承認済み',{exact:true}).waitFor()
      await p.locator('#specDoc .docChange').getByText(/この版を読む/).click()
      await p.locator('#specDoc .docChange .gitToc').getByText('件数の上限').click()
      await p.frameLocator('#specDoc .docChange iframe').locator('#markdownPreview').getByText('31件目は追加できません。').waitFor()
      await check(p)
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
