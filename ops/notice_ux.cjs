const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,key,project,save}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 const errors=[]
 async function verify(width){
   const reduced=width===320
   const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:850},reducedMotion:reduced?'reduce':'no-preference'})
   p.on('pageerror',e=>errors.push(e.message))
   p.setDefaultTimeout(11000)
   await p.goto('https://127.0.0.1:'+port+'/projects/'+project+'/issues/new')
   const close=p.getByRole('button',{name:'通知を閉じる'})
   await p.fill('#key','wrong')
   await p.press('#key','Enter')
   await p.waitForSelector('#message.error')
   await close.click()
   assert(await p.locator('#key').evaluate(el=>el===document.activeElement))
   await p.fill('#key',key)
   await p.press('#key','Enter')
   await p.waitForSelector('#home:not([inert]) #report')
   await p.fill('#report [name=title]','通知試験 '+width)
   const submit=async()=>{
     await p.click('#quickSave')
     await p.waitForSelector('#message:text("保存しました")')
     await close.waitFor()
   }
   await submit()
   await p.mouse.move(width-1,500)
   await p.evaluate(()=>window.scrollTo(0,0))
   assert(await close.evaluate(el=>{
     const outer=el.parentElement.getBoundingClientRect(),inner=el.getBoundingClientRect()
     return outer.right-inner.right<24 && inner.right<=outer.right && inner.top>=outer.top && inner.width>=36 &&
       el.parentElement.scrollWidth<=el.parentElement.clientWidth
   }))
   if(save)await p.screenshot({path:'artifacts/86-'+width+'.png'})
   await close.focus()
   await p.keyboard.press('Enter')
   assert(await close.isHidden())
   assert.equal(await p.textContent('#message'),'')
   assert.equal(await p.locator('#notice').evaluate(el=>el.offsetHeight),0)
   await submit()
   await p.mouse.move(width-1,500)
   await p.evaluate(()=>{
     window.exits=[]
     const animate=Element.prototype.animate
     Element.prototype.animate=function(frames,opts){
       if(this.id==='notice')window.exits.push(opts.duration)
       return animate.call(this,frames,opts)
     }
   })
   const start=Date.now()
   await p.waitForSelector('#message:empty',{state:'attached'})
   assert(Date.now()-start>=5400)
   assert.deepEqual(await p.evaluate(()=>window.exits),reduced?[]:[220])
   assert(await close.isHidden())
   await p.click('#workflow button')
   await p.selectOption('#action','start')
   await p.click('#applyMove')
   await p.getByRole('button',{name:'確認待ちに進む'}).click()
   await p.click('#applyMove')
   await p.getByRole('button',{name:'要件適合チェックを依頼'}).click()
   await p.waitForSelector('#message:text("チェック依頼を登録しました")')
   const registered=Date.now()
   await p.hover('#message')
   assert(await close.isVisible())
   assert(await close.locator('svg path').evaluate(path=>getComputedStyle(path).stroke!=='none'&&path.getBoundingClientRect().width>0))
   await p.waitForSelector('#message:empty',{state:'attached',timeout:8500})
   const elapsed=Date.now()-registered
   assert(elapsed>=5400&&elapsed<8500)
   assert(await close.isHidden())
   console.log('PASS request banner '+width+'px, stationary pointer, '+elapsed+'ms')
   if(!reduced){
     await p.evaluate(()=>{
       setNotice('先の通知')
       const animate=Element.prototype.animate
       Element.prototype.animate=function(frames,opts){
         const exit=animate.call(this,frames,opts)
         if(this.id==='notice')setTimeout(()=>setNotice('次の通知'),50)
         return exit
       }
     })
     await p.waitForSelector('#message:text("次の通知")')
     await close.focus()
     await p.waitForTimeout(6300)
     assert.equal(await p.textContent('#message'),'次の通知')
     await close.click()
   }
   await p.close()
 }
 try{
   await Promise.all([verify(1360),verify(320)])
   assert.deepEqual(errors,[])
   console.log('PASS notice dismissal: real issue saves, right aligned close, keyboard, error focus and no gap')
   console.log('PASS notice timeout: automatic exit, request banner under stationary pointer, desktop animation, reduced motion, replacement and focus pause')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
