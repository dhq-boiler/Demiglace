'use strict'
const assert = require('node:assert/strict')
const {chromium} = require('playwright-core')
const {url, project, key, flow, tag, reopen, closed, revision} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'))
assert.equal(new URL(url).hostname, '127.0.0.1')
const pick = '#statePicks [data-state=unfinished]'
const tickets = '#results .ticket'

;(async () => {
  const browser = await chromium.launch({channel:'chrome'})
  const errors = []
  try {
    let version = revision
    for (const [width,lang,theme,motion] of [[1360,'ja','light','no-preference'],[360,'en','dark','reduce']]) {
      const ctx = await browser.newContext({ignoreHTTPSErrors:true,viewport:{width,height:890},reducedMotion:motion})
      ctx.setDefaultTimeout(12000)
      await ctx.addInitScript(([language,color]) => {
        if (top !== window) return
        localStorage.setItem('demiglace.language',language)
        localStorage.setItem('demiglace.theme',color)
      },[lang,theme])
      async function transition(action) {
        const response = await ctx.request.post(url+'/api/projects/'+project+'/issues/'+reopen+'/transition',{
          headers:{Authorization:'Bearer '+key},data:{revision:version,action,flowRevision:flow,reason:'Synthetic list change'}})
        assert.equal(response.status(),200)
        const data = await response.json()
        assert.equal(data.revision,++version)
      }
      for (const guest of [false,true]) {
        const p = await ctx.newPage()
        p.on('pageerror',e=>errors.push(e.message))
        await p.goto(url+(guest?'/public/dogfooding#/issues':'/projects/'+project+'/issues'))
        if(!guest){
          await p.fill('#key',key)
          await p.press('#key','Enter')
          await p.waitForSelector('#home:not([inert]) #results .ticket')
        }
        await p.waitForSelector(tickets)
        const count = () => p.locator(tickets).count()
        const total = guest?7:8
        const active = total-3
        assert.equal(await p.getAttribute('html','lang'),lang)
        assert.equal(await p.inputValue('#statusFilter'),'')
        assert.equal(await count(),total)
        assert.equal((await p.innerText('#results')).includes('Internal only'),!guest)
        assert.equal(await p.innerText(pick+' span'),String(active))
        const options = await p.locator('#statusFilter option').allTextContents()
        assert.equal(new Set(options).size,options.length)
        assert.match(options[1],lang==='ja'?/未完了（終了状態を除く）/:/Incomplete/)
        await p.press(pick,'Enter')
        assert.equal(await p.inputValue('#statusFilter'),'unfinished')
        assert.equal(await p.getAttribute(pick,'aria-pressed'),'true')
        assert.equal(await count(),active)
        assert.doesNotMatch(await p.innerText('#results'),/released|obsolete|archived/)
        assert.match(await p.innerText('#results'),/Routing/)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await p.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity)
          .map(a=>a.finished.catch(()=>{}))))
        await p.screenshot({path:'artifacts/197-'+(guest?'public':'member')+'-'+width+'.png'})
        await p.press('#boardView','Enter')
        await p.waitForSelector('#results.kanban')
        assert.equal(await count(),active)
        assert.equal(await p.locator('#results .lane').count(),4)
        assert.doesNotMatch(await p.innerText('#results'),/Archived|Obsolete/)
        const select = await p.isVisible('#statusFilter')
        if(select) await p.selectOption('#statusFilter','done')
        else await p.press('#statePicks [data-state=done]','Enter')
        assert.equal(await count(),1)
        if(select) await p.selectOption('#statusFilter','unfinished')
        else await p.press(pick,'Enter')
        assert.equal(await p.getAttribute(pick,'aria-pressed'),'true')
        await p.selectOption('#tagFilter',guest?'tag:Frontend':tag)
        await p.selectOption('#priorityFilter','high')
        await p.fill('#query','not-in-this-project')
        assert.equal(await count(),0)
        assert(await p.innerText('#results'))
        await p.fill('#query','Alpha')
        assert.equal(await count(),1)
        assert.match(await p.innerText('#results'),/Alpha build/)
        console.log('PASS G2 G3',guest?'public':'member',width,'count, list, board, 0 and 1 results with combined filters')
        await p.focus(pick)
        await transition('reopen')
        if(guest) await p.evaluate(()=>window.refreshGuest())
        await p.waitForFunction(()=>document.querySelectorAll('#results .ticket').length===2)
        assert.equal(await p.inputValue('#statusFilter'),'unfinished')
        assert.equal(await p.inputValue('#query'),'Alpha')
        assert.equal(await p.innerText(pick+' span'),String(active+1))
        assert.equal(await p.evaluate(sel=>document.activeElement===document.querySelector(sel),pick),true)
        await transition('go:'+closed)
        if(guest) await p.evaluate(()=>window.refreshGuest())
        await p.waitForFunction(()=>document.querySelectorAll('#results .ticket').length===1)
        assert.equal(await p.innerText(pick+' span'),String(active))
        await p.press('#resetFilters','Enter')
        assert.equal(await p.inputValue('#statusFilter'),'')
        assert.equal(await count(),total)
        assert.equal(await p.locator('#results .lane').count(),7)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        console.log('PASS G4 G5',guest?'public':'member',width,'live reopen and close, focus, visibility, reset,',lang,theme,motion)
        await p.close()
      }
      await ctx.close()
    }
    assert.deepEqual(errors,[])
  } finally { await browser.close() }
})().catch(e=>{console.error(e);process.exitCode=1})
