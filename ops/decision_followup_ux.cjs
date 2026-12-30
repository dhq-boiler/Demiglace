'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const data=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const base='https://127.0.0.1:'+data.port+'/projects/'+data.project
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  async function login(path,narrow){
    const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:narrow?360:1360,height:900},
      reducedMotion:narrow?'reduce':'no-preference'})
    p.setDefaultTimeout(10000)
    p.on('pageerror',e=>errors.push(e.message))
    p.on('dialog',d=>d.accept())
    await p.addInitScript(en=>{
      if(window===top){
        localStorage.setItem('demiglace.language',en?'en':'ja')
        localStorage.setItem('demiglace.theme',en?'dark':'light')
      }
    },narrow)
    await p.goto(base+path)
    await p.fill('#key',data.key)
    await p.press('#key','Enter')
    await p.waitForSelector('#home:not([inert])')
    return p
  }
  async function shot(page,area,tag){
    await area.scrollIntoViewIfNeeded()
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    assert(await area.evaluate(n=>n.scrollWidth<=n.clientWidth+1))
    if(process.env.DG_FOLLOWUP_SHOTS)await area.screenshot({path:'artifacts/184-'+tag+'.png',animations:'disabled'})
  }
  try{
    for(const narrow of [true,false]){
      const p=await login('/judges/',narrow)
      const card=p.locator('#wordmarkRequest')
      const radios=card.locator('input[type=radio]')
      await radios.first().waitFor()
      const check=card.locator('.allowFollowup')
      assert.equal(await check.count(),0)
      await radios.first().check()
      assert(!await check.isChecked())
      await check.focus()
      await p.keyboard.press('Space')
      assert(await check.isChecked())
      const scope=card.locator('.followupConsent')
      assert((await scope.textContent()).includes('検索語を保持'))
      assert(!(await scope.textContent()).includes('合成非送信メモ'))
      assert((await scope.innerText()).includes(narrow?'this decision only':'この決定だけ'))
      assert.equal(await scope.evaluate(n=>getComputedStyle(n).animationName),narrow?'none':'revealFollowup')
      await shot(p,card,'choice-'+(narrow?'en':'ja'))
      await radios.last().check()
      assert(!await check.isChecked())
      assert(!(await scope.textContent()).includes('検索語を保持'))
      await radios.first().check()
      await check.check()
      if(!narrow){
        await card.locator('button.primary').click()
        const active=p.locator('#decisionFollowups [data-request="'+data.choice+'"][data-state="queued"]')
        await active.waitFor()
        await active.locator('button').click()
        await p.waitForSelector('#decisionFollowups [data-request="'+data.choice+'"][data-state="cancelled"]',{state:'attached'})
        await p.locator('#decisionFollowups summary').click()
        const link=p.locator('#decisionFollowups a[href$="/issues/'+data.task+'/timeline"]')
        await link.click()
        const origin=p.locator('#followupOrigin')
        await origin.waitFor()
        assert((await origin.innerText()).includes('着手・初動計画'))
        const source=origin.locator('a')
        assert.equal(await source.getAttribute('href'),'/projects/'+data.project+'/judges/'+data.source)
        await source.click()
        await p.waitForSelector('#wordmarkRequest [data-state="reported"]')
      }
      await p.goto(base+'/basic-design#history/5')
      await p.locator('#basicDoc .docVote button.primary').click()
      const dialog=p.locator('#docDialog')
      const allow=dialog.locator('.allowFollowup')
      assert(!await allow.isChecked())
      await allow.check()
      assert((await dialog.locator('.followupPreview').innerText()).includes('requirements v2'))
      assert(!(await dialog.innerText()).includes('Synthetic private'))
      await shot(p,dialog,'document-'+(narrow?'en':'ja'))
      await p.keyboard.press('Escape')
      await p.locator('#basicDoc .docVote button.primary').click()
      assert(!await allow.isChecked())
      if(!narrow){
        await allow.check()
        await dialog.locator('#sendDoc').click()
        const task=p.locator('#basicDoc .followupRow')
        await task.waitFor()
        assert.equal(await task.getAttribute('data-state'),'queued')
        await task.locator('button').click()
        await p.waitForSelector('#basicDoc [data-state="cancelled"]')
      }
      await p.close()
    }
    assert.deepEqual(errors,[])
    console.log('PASS G5 consent, option changes, final vote, cancellation, links, keyboard, light/JA, 360px dark/EN and reduced motion')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
