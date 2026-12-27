const {chromium}=require('playwright-core')
const {X509Certificate,createHash}=require('crypto')
const assert=require('node:assert/strict')
const fs=require('fs')
const {keys,cert,url,target}=JSON.parse(fs.readFileSync(0,'utf8'))
const pin=createHash('sha256').update(new X509Certificate(fs.readFileSync(cert)).publicKey.export({type:'spki',format:'der'})).digest('base64')
const p95=a=>a.slice().sort((a,b)=>a-b)[Math.ceil(a.length*.95)-1]
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin]})
 const pages=await Promise.all(keys.map(async key=>{
   const p=await browser.newPage()
   p.setDefaultTimeout(60000)
   await p.goto(url+'/members.html#issues')
   await p.fill('#key',key)
   return p
 }))
 const all=fn=>Promise.all(pages.map(fn))
 try{
   const initial=await all(async p=>{
     const t=performance.now()
     await p.click('#login button')
     await p.waitForFunction(()=>document.querySelector('#matches').textContent.includes('10000')&&!document.querySelector('#home').inert)
     return Math.round(performance.now()-t)
   })
   console.log('login to list ms',initial)
   const primary=pages[0]
   assert.equal(await primary.locator('#results .ticket').count(),40)
   const more=primary.getByRole('button',{name:/一覧の続きを表示/})
   await more.focus()
   await primary.keyboard.press('Enter')
   assert.equal(await primary.locator('#results .ticket').count(),80)
   assert.match(await primary.evaluate(()=>document.activeElement.textContent),/^#9960　/)
   await primary.fill('#query','00001')
   assert.equal(await primary.locator('#results .ticket').count(),1)
   await primary.fill('#query','')
   await primary.emulateMedia({reducedMotion:'reduce'})
   await primary.click('#boardView')
   const lane=primary.locator('#results .lane.open')
   assert.equal(await lane.locator('.ticket').count(),40)
   await lane.getByRole('button',{name:/未対応の続きを表示/}).press('Enter')
   assert.equal(await lane.locator('.ticket').count(),80)
   assert.equal(await primary.evaluate(()=>document.getAnimations().length),0)
   await primary.click('#listView')
   await primary.emulateMedia({reducedMotion:'no-preference'})
   const sizes=await primary.evaluate(async()=>{
      const results=[]
      for(const query of ['?page=0','?page=0&pages=25','?page=249&pages=25']){
        const data=await api(issueRoot()+query)
        results.push([data.items.length,data.items.at(-1).number,data.more])
      }
      return results
   })
   assert.deepEqual(sizes,[[40,40,true],[1000,1000,true],[40,10000,false]])
   console.log('PASS keyboard pagination, kanban, reduced motion, filter and API boundaries')
   await all(p=>p.evaluate(async id=>{await openReport(id)},target))
   const durations={list:[],enqueue:[]}
   for(let i=0;i<20;i++){
     for(const action of ['list','enqueue']){
       const times=await all(p=>p.evaluate(async action=>{
         const t=performance.now()
         const previous=shownBatch?.id
         el(action==='list'?'loadIssues':'enqueue').click()
         if(!busy)throw Error('action disabled')
         while(busy){
           if(performance.now()-t>15000)throw Error('action timeout')
           await new Promise(resolve=>setTimeout(resolve,5))
         }
         if(el('message').classList.contains('error'))throw Error(el('message').textContent)
         if(action==='list'){
           if(refs.length!==10000||refs[0].number!==10000||refs.at(-1).number!==1||
              !el('results').querySelector('.issueLink'))throw Error('list missing')
         }else{
           if(shownBatch.state!=='waiting'||previous===shownBatch.id)throw Error('not accepted')
         }
         await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
         return performance.now()-t
       },action))
       durations[action].push(...times)
       console.log(action,i+1,JSON.stringify(times.map(n=>Number(n.toFixed(2)))))
       if(action==='enqueue')await all(p=>p.evaluate(async()=>{
         el('cancelBatch').click()
         const deadline=performance.now()+15000
         while(busy && performance.now()<deadline)await new Promise(resolve=>setTimeout(resolve,5))
         if(busy||shownBatch.state!=='cancelled'||el('enqueue').disabled)throw Error('cancel failed')
       }))
     }

   }
   for(const [action,samples] of Object.entries(durations)){
      console.log(action,samples.length,'p95 ms',p95(samples))
      if(p95(samples)>2000)process.exitCode=1
   }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
