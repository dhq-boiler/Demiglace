'use strict'
const assert=require('node:assert/strict')

module.exports=async function proposalDiff(page){
  const original=Array.from({length:100},(_,i)=>'説明 '+(i+1))
  original[1]='送料は100円、上限は30件。'
  original[98]='受付を開始する。'
  const proposal=original.slice()
  proposal[1]='送料は150円、上限は40件。'
  proposal[98]='受付を終了する。'
  const example='<img src="https://example.invalid/image"> [図](javascript:alert(1))'
  let external=0,mutations=0
  await page.route('https://example.invalid/**',route=>{external++;return route.abort()})
  await page.route(url=>url.pathname.endsWith('/documents'),async route=>{
    if(route.request().method()!=='GET'){mutations++;return route.abort()}
    const response=await route.fetch(),data=await response.json()
    const change=data.change
    change.before=structuredClone(data.current)
    for(const [i,[before,after]] of [
      [original.join('\n'),proposal.join('\n')],
      ['A\nB\nC','A\n'+example+'\nB\nC'],
      ['表題\n\n'+('長い段落'.repeat(1000))+'甲\n終','表題\n'+('長い段落'.repeat(1000))+'乙\n終']
    ].entries()){
      const doc=change.before[i]
      doc.body=before
      change.changes.find(c=>c.kind===doc.kind).body=after
    }
    await route.fulfill({response,json:data})
  })
  try{
    for(const [width,lang,theme] of [[1360,'ja','light'],[360,'en','dark']]){
      const en=lang==='en'
      await page.evaluate(([lang,theme])=>{
        localStorage.setItem('demiglace.language',lang)
        localStorage.setItem('demiglace.theme',theme)
      },[lang,theme])
      await page.setViewportSize({width,height:840})
      await page.emulateMedia({reducedMotion:en?'reduce':'no-preference'})
      await page.reload()
      await page.getByRole('tab',{name:en?'Proposal history':'発議履歴'}).click()
      const groups=page.locator('#specDoc .docReview')
      async function expand(i){
        const grid=groups.nth(i).locator('.docCompare')
        const toggle=grid.locator('..').locator('summary').first()
        await toggle.press('Enter')
        await grid.locator('.diffBody').waitFor()
        assert(await grid.evaluate(e=>e.scrollWidth<=e.clientWidth+1))
        return grid
      }
      const g=await expand(0)
      assert.equal(await g.locator('.diffHunk').count(),2)
      assert.deepEqual(await g.locator('.diffHunk .minus .diffNumber').allTextContents(),['2','99'])
      assert.deepEqual(await g.locator('.diffHunk .plus .diffNumber').allTextContents(),['2','99'])
      assert.equal(await g.locator('.diffSame mark').count(),0)
      assert.deepEqual(await g.locator('.diffHunk').first().locator('.minus mark').allTextContents(),['0','3'])
      assert.deepEqual(await g.locator('.diffHunk').first().locator('.plus mark').allTextContents(),['5','4'])
      assert.deepEqual(await g.locator('.diffTitles span').allTextContents(),['−2','+2'])
      const position=g.locator('[role=status]')
      const prev=g.getByRole('button',{name:en?'Previous change':'前の変更'})
      const next=g.getByRole('button',{name:en?'Next change':'次の変更'})
      const full=g.getByRole('button',{name:en?'Show all lines':'全文を表示',exact:true})
      assert(await prev.isDisabled())
      assert.equal(await position.innerText(),(en?'Change':'変更')+' 1 / 2')
      const layout=await g.locator('.diffHunk').first().evaluate(e=>{
        const rect=side=>e.querySelector('.'+side).getBoundingClientRect()
        return [rect('minus').top===rect('plus').top,getComputedStyle(e,'::before').transitionDuration]
      })
      assert.equal(layout[0],!en)
      assert.equal(layout[1]==='0s',en)
      if(!process.env.DG_TEST_UUID)await g.screenshot({path:'artifacts/182-'+lang+'.png',animations:'disabled'})
      await next.press('Enter')
      assert(await next.evaluate(e=>e===document.activeElement))
      assert.match(await position.innerText(),/2 \/ 2$/)
      assert(await next.isDisabled())
      await full.press('Space')
      const body=g.locator('.diffBody')
      assert(await body.evaluate(e=>e.scrollTop>0))
      assert.equal(await g.locator('.diffSame').count(),98)
      assert.equal(await g.locator('.diffGap').count(),0)
      for(const [side,expected] of [['first',original],['last',proposal]])
        assert.deepEqual(await g.locator('.diffRow .diffLine:'+side+'-child .diffText').allTextContents(),expected)
      await body.evaluate(el=>{el.scrollTop=0})
      await g.locator('.diffHunk[aria-current] .minus .diffNumber').filter({hasText:/^2$/}).waitFor()
      await next.press('Enter')
      await prev.press('Space')
      assert.match(await position.innerText(),/1 \/ 2$/)
      assert(await body.evaluate(e=>e.scrollTop<50))
      await g.getByRole('button',{name:en?'Show changes only':'変更周辺を表示'}).click()
      assert.equal(await g.locator('.diffGap').count(),1)
      const added=await expand(1)
      assert.equal(await added.locator('.diffHunk .minus').count(),0)
      assert.equal(await added.locator('.diffHunk .plus .diffText').textContent(),example)
      assert.equal(await added.locator('img,a,script').count(),0)
      const long=await expand(2)
      assert.equal(await long.locator('.plus mark').textContent(),'乙')
      assert(await long.locator('.diffBody').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
      await page.setViewportSize({width:320,height:760})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      assert(await page.locator('#specDoc .diffBody').evaluateAll(rows=>rows.every(row=>row.scrollWidth<=row.clientWidth+1)))
      console.log('PASS #182 G1-G5 separate changes, line numbers, text-only content, full context, keyboard and layout',lang,width,theme)
    }
    assert.equal(external,0)
    assert.equal(mutations,0)
  }finally{await page.close()}
}
