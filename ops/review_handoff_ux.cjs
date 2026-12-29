const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,key,project,issue}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const base='https://127.0.0.1:'+port+'/projects/'+project
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'}),errors=[]
  try{
    for(const width of [1360,360]){
      const en=width===360
      const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:930},
        colorScheme:en?'dark':'light',reducedMotion:en?'reduce':'no-preference'})
      p.setDefaultTimeout(10000)
      p.on('pageerror',e=>errors.push(e.message))
      if(en)await p.addInitScript(()=>localStorage.setItem('demiglace.language','en'))
      async function fits(name){
        await p.evaluate(()=>document.fonts.ready)
        await p.screenshot({path:'artifacts/review-handoff-'+width+'-'+name+'.png'})
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name)
      }
      await p.goto(base+'/issues/'+issue)
      await p.fill('#key',key)
      await p.press('#key','Enter')
      const role=p.locator('#workflow .reviewTransferRoles')
      await role.waitFor()
      const names=await role.innerText()
      assert(names.includes('demiglace-pmo')&&names.includes('demiglace-builder')&&names.includes(en?'Implementer':'実装責任者'),names)
      assert(await p.locator('#report [name=assignee]').isDisabled())
      assert(await p.locator('#report [name=type]').isDisabled())
      assert.equal(await p.locator('#reviewHandoff').count(),0)
      await p.locator('#workflow button').first().click()
      assert.deepEqual(await p.locator('#action option').evaluateAll(rows=>rows.map(r=>r.value)),['return'])
      assert.match(await p.locator('#move #explanation').innerText(),/demiglace-builder/)
      await p.keyboard.press('Escape')
      await role.scrollIntoViewIfNeeded()
      await fits('detail')
      await p.goto(base+'/issues')
      await p.locator('.ticket .reviewTransferRoles').first().waitFor()
      await fits('board')
      await p.goto(base+'/charter')
      const editor=p.locator('#handoffCharter')
      await editor.getByRole('button').first().waitFor()
      await editor.getByRole('button').first().click()
      const transfer=p.locator('#reviewHandoffEnabled'),start=p.locator('#startReviewEnabled')
      await transfer.waitFor()
      assert(await transfer.isChecked()&&await start.isChecked())
      await transfer.focus()
      await p.keyboard.press('Space')
      assert(await start.isDisabled()&&!(await start.isChecked()))
      await p.keyboard.press('Space')
      assert(await start.isEnabled()&&!(await start.isChecked()))
      await fits('editor')
      await p.close()
      console.log('PASS G5',width,'review roles, locked assignment, keyboard settings and responsive layout')
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
