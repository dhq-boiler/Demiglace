'use strict'
const assert = require('node:assert/strict')
const { chromium } = require('playwright-core')
const { link, key, lang } = JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const source = new URL(link)
assert.equal(source.hostname,'127.0.0.1')
assert.equal(source.protocol,'https:')

;(async () => {
  const browser = await chromium.launch({channel:'chrome'})
  try {
    const narrow = lang === 'en'
    const ctx = await browser.newContext({
      ignoreHTTPSErrors:true,viewport:{width:narrow?360:1360,height:900},
      reducedMotion:narrow?'reduce':'no-preference'
    })
    ctx.setDefaultTimeout(14000)
    const errors = []
    await ctx.route('**/*',route=>{
      if(new URL(route.request().url()).origin === source.origin) return route.continue()
      errors.push('off-site request')
      return route.abort()
    })
    await ctx.addInitScript(language=>{
      localStorage.setItem('demiglace.language',language)
      localStorage.setItem('demiglace.theme',language==='ja'?'light':'dark')
    },lang)
    const page = await ctx.newPage()
    page.on('pageerror',()=>errors.push('script error'))
    await page.goto(link)
    await page.fill('#key',key)
    await page.press('#key','Enter')
    const checks = page.locator('#rechecks .reviewChecks')
    await checks.locator('.checkStatus.inconclusive').waitFor()
    assert.equal(await checks.locator('.checkStatus.pass').count(),2)
    assert.equal(await page.locator('#sampleGuide').isVisible(),false)
    assert.equal(await checks.locator('details[open]').count(),0)
    await checks.locator('summary').nth(1).press('Enter')
    const text = await checks.locator('details[open] p').innerText()
    assert.match(text,/Pen.*Bag.*Book/)
    assert.match(text,narrow?/comma/:/カンマ/)
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1))
    await page.locator('#workflow button').first().press('Enter')
    await page.locator('#move[open]').waitFor()
    await page.selectOption('#action','return')
    await page.fill('#reason',narrow?'Check a quoted product name.':'カンマを含む商品名を検証する。')
    await page.press('#applyMove','Enter')
    await page.locator('#move').waitFor({state:'hidden'})
    await page.locator('#workflow p').filter({hasText:narrow?'quoted product':'カンマ'}).waitFor()
    assert.deepEqual(errors,[])
    console.log('PASS G2 '+lang+' real member UI, independent evidence, no scripted answer, keyboard return')
  } finally {
    await browser.close()
  }
})().catch(error=>{console.error(error);process.exitCode=1})
