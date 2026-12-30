const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,key,reader,project,save}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 const url='https://127.0.0.1:'+port+'/projects/'+project
 async function open(token,width){
   const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:850},reducedMotion:width<500?'reduce':'no-preference'})
   p.setDefaultTimeout(9000)
   await p.goto(url)
   await p.fill('#key',token)
   await p.press('#key','Enter')
   await p.waitForSelector('#home:not([inert]) #openProjectTimeline')
   return p
 }
 try{
   const p=await open(key,1360)
   await p.click('#overviewLinks [href$="/settings"]')
   await p.click('#renameProject')
   await p.waitForSelector('#projectRename')
   assert(await p.isDisabled('#submitProjectName'))
   const file=p.locator('#logoFile')
   await p.waitForSelector('#logoFile:enabled')
   await file.setInputFiles({name:'broken.png',mimeType:'image/png',buffer:Buffer.from('bad')})
   await p.waitForSelector('#logoStatus:text("読み取れません")')
   assert(await p.isDisabled('#saveLogo'))
   const image=await p.evaluate(()=>{
     const canvas=document.createElement('canvas')
     canvas.width=80;canvas.height=40
     const ctx=canvas.getContext('2d')
     ctx.fillStyle='#146b56'
     ctx.fillRect(0,0,80,40)
     return canvas.toDataURL().split(',')[1]
   })
   async function upload(){
     await file.setInputFiles({name:'logo.png',mimeType:'image/png',buffer:Buffer.from(image,'base64')})
     await p.waitForSelector('#saveLogo:enabled')
     await p.click('#saveLogo')
     await p.waitForSelector('#logoStatus:text("ロゴを保存しました")')
   }
   await upload()
   const verify=async (tab,selector)=>{
     await tab.waitForSelector(selector,{state:'attached'})
     await tab.waitForFunction(sel=>!document.querySelector(sel).hidden,selector)
     assert.deepEqual(await tab.locator(selector).evaluate(c=>{
       const ctx=c.getContext('2d')
       return [ctx.getImageData(48,5,1,1).data[3],...ctx.getImageData(48,48,1,1).data]
     }),[0,20,107,86,255])
   }
   await verify(p,'#projectLogo')
   await verify(p,'#projects canvas')
   p.once('dialog',d=>d.accept())
   await p.click('#removeLogo')
   await p.waitForSelector('#logoStatus:text("ロゴを解除しました")')
   assert(await p.isHidden('#projectLogo'))
   assert(await p.isHidden('#projects canvas'))
   await p.setViewportSize({width:320,height:840})
   assert(await p.locator('#projectHistory').evaluate(e=>e.scrollWidth<=e.clientWidth))
   await upload()
   await p.setViewportSize({width:1360,height:850})
   await p.fill('#nextProjectName','  新しい <img> 名前  ')
   await p.click('#submitProjectName')
   await p.waitForSelector('#projectHistoryStatus:text("保存しました")')
   assert.equal(await p.textContent('#heading'),'新しい <img> 名前')
   assert.equal(await p.locator('#projectEvents img').count(),0)
   assert.match(await p.textContent('#projectEvents'),/owner.*変更前　Synthetic変更後　新しい <img> 名前/)
   if(save)await p.screenshot({path:'artifacts/85-wide.png'})
   await p.keyboard.press('Escape')
   await p.waitForSelector('#projectHistory',{state:'hidden'})
   assert.equal(p.url(),url+'/settings')
   assert.match(await p.textContent('#projects'),/新しい <img> 名前/)
   const r=await open(reader,320)
   await verify(r,'#projectLogo')
   await verify(r,'#projects canvas')
   assert(await r.isHidden('#renameProject'))
   console.log('PASS project logo UI: preview, save, remove, invalid image, scaled pixels, list and mobile reader')
   await r.click('#openProjectTimeline')
   await r.waitForSelector('#projectEvents li')
   assert(await r.isHidden('#projectRename'))
   assert.deepEqual(await r.locator('#projectEvents li strong').allTextContents(),['プロジェクトを作成','プロジェクト名を変更'])
   assert(await r.locator('#projectHistory').evaluate(e=>e.scrollWidth<=e.clientWidth))
   if(save)await r.screenshot({path:'artifacts/85-narrow.png'})
   console.log('PASS project name UI: manager, escaped history, stable URL and read-only mobile')
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
