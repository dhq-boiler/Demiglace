const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const [project,port,dir]=process.argv.slice(2)
const reviewProject=process.env.DG_TEST_UUID?.replaceAll('-','').toLowerCase()
assert((/^dgux[a-f0-9]{32}$/.test(project)||
  (/^dgtest[a-f0-9]{32}$/.test(project)&&project==='dgtest'+reviewProject))&&dir&&/^\d+$/.test(port))
const url='https://127.0.0.1:'+port
const key=execFileSync('docker',['compose','-p',project,'exec','-T','web','dotnet','Demiglace.dll','user','create-admin','restorecheck'],{encoding:'utf8'}).trim()

async function hold(p,path){
  let release,arrive
  const arrived=new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('No request for '+path)),15000)
    arrive=()=>{clearTimeout(timer);resolve()}
  })
  const wait=new Promise(resolve=>{release=resolve})
  await p.route(url+path,async route=>{
    arrive()
    await wait
    await route.continue()
  },{times:1})
  return {arrived,release}
}

async function snapshot(p){
  return p.evaluate(async()=>{
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
    return {visible:window.visiblePanels(),loginTitle:/ログイン|Sign in|Log in/i.test(document.title)}
  })
}

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  try{
    for(const width of [1360,360]){
      const en=width===360
      const context=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width,height:850},
        reducedMotion:en?'reduce':'no-preference',colorScheme:en?'dark':'light'})
      context.setDefaultTimeout(15000)
      context.on('weberror',e=>errors.push(e.error().message))
      await context.addInitScript(language=>{
        if(window!==top||location.protocol!=='https:')return
        localStorage.setItem('demiglace.language',language)
        window.visiblePanels=()=>['#login','#key','.welcome','#home','#user','#logout','#railNav'].filter(s=>{
          const el=document.querySelector(s)
          return el&&el.getClientRects().length&&getComputedStyle(el).visibility==='visible'
        })
        const seen=window.loginFrames=new Set()
        function frame(){
          for(const s of window.visiblePanels())if(['#login','#key','.welcome'].includes(s))seen.add(s)
          if(/ログイン|Sign in|Log in/i.test(document.title))seen.add('title')
          requestAnimationFrame(frame)
        }
        requestAnimationFrame(frame)
      },en?'en':'ja')
      const p=await context.newPage()
      const create=async(path,data)=>{
        const response=await p.request.post(url+'/api/projects'+path,{data,headers:{Authorization:'Bearer '+key}})
        assert.equal(response.status(),200)
        return (await response.json()).id
      }
      const root='/'+await create('',{name:'非公開テスト '+width})
      await create(root+'/issues',{fields:{title:'メンバー用の件名'}})
      const base=url+'/projects'+root
      const ready=async(page,heading='#issues h2')=>{
        await page.waitForSelector('#home:not([inert]) '+heading)
        await snapshot(page)
        assert.deepEqual(await page.evaluate(()=>[...window.loginFrames]),[],'unexpected sign-in frame')
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      }
      await p.goto(base+'/issues')
      await p.fill('#key',key)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert]) #issues')
      const script=await hold(p,'/workspace.js')
      const auth=await hold(p,'/api/projects')
      const catalog=await hold(p,'/api/projects/catalog')
      const loading=p.reload({waitUntil:'commit'})
      await script.arrived
      await loading
      await p.waitForSelector('#login',{state:'attached'})
      const before=await snapshot(p)
      assert.equal((await p.innerText('#sessionPending')).trim(),en?'Loading…':'読み込み中…')
      assert.equal(await p.locator('#sessionPending').evaluate(e=>getComputedStyle(e).animationName),en?'none':'showPending')
      assert(await p.evaluate(()=>document.querySelector('main').inert))
      script.release()
      await auth.arrived
      if(process.env.DG_RESTORE_SHOTS){
        await p.locator('#sessionPending').evaluate(e=>Promise.all(e.getAnimations().map(a=>a.finished)))
        await p.screenshot({path:'artifacts/172-loading-'+width+'.png'})
      }
      const during=await snapshot(p)
      auth.release()
      await catalog.arrived
      const after=await snapshot(p)
      catalog.release()
      for(const [phase,state] of Object.entries({before,during,after}))console.log(width,phase,JSON.stringify(state))
      for(const state of [before,during,after])assert.deepEqual(state,{visible:[],loginTitle:false})
      await ready(p)
      console.log('PASS G2 no sign-in screen or account data during script, session and catalog delays',width)
      await p.evaluate(()=>{window.sameDocument=true})
      await p.press('#projectOverview','Enter')
      const issuesLink=p.locator('#overviewLinks a[href$="/issues"]')
      await issuesLink.waitFor({state:'visible'})
      await issuesLink.press('Enter')
      await ready(p)
      assert(await p.evaluate(()=>window.sameDocument))
      assert.equal(p.url(),base+'/issues')
      await p.goBack()
      await issuesLink.waitFor({state:'visible'})
      await p.goForward()
      await ready(p)
      if(en)await p.click('#menuToggle')
      await p.click('#railNav a[data-page="projectHub"]')
      await p.waitForSelector('#projectHub #title')
      assert(await p.evaluate(()=>window.sameDocument))
      for(const [path,target] of [['/issues/1','#issueHeading'],['/charter','#charterHeading'],['/issues','#issues h2']]){
        await p.goto(base+path)
        await ready(p,target)
        assert.equal(p.url(),base+path)
        await p.reload()
        await ready(p,target)
        assert.equal(p.url(),base+path)
      }
      console.log('PASS G1 dashboard and sidebar stay in the same document; history, deep links and reload',width)
      const tab=await context.newPage()
      await tab.goto(base+'/issues')
      await tab.waitForSelector('#key')
      assert(await tab.isHidden('#home'))
      assert(await tab.isHidden('#sessionRestore'))
      await tab.evaluate(()=>sessionStorage.setItem('demiglace.session','{'))
      await tab.reload()
      await tab.waitForSelector('#key')
      await tab.addInitScript(()=>{
        if(window===top)Object.defineProperty(window,'sessionStorage',{get(){throw new DOMException('blocked','SecurityError')}})
      })
      await tab.reload()
      await tab.waitForSelector('#key')
      await tab.close()
      await p.bringToFront()
      const session=()=>p.evaluate(()=>JSON.parse(sessionStorage.getItem('demiglace.session'))?.id)
      const original=await session()
      for(const endpoint of ['/api/projects','/api/projects/catalog']){
        await p.route(url+endpoint,route=>endpoint.endsWith('catalog')?route.fulfill({status:503}):route.abort(),{times:1})
        await p.reload()
        await p.waitForSelector('#sessionFailure')
        assert.equal(await session(),original)
        assert.deepEqual(await snapshot(p),{visible:[],loginTitle:false})
        assert.equal(p.url(),base+'/issues')
        assert.equal(await p.evaluate(()=>document.activeElement?.id),'sessionRetry')
        assert.equal(await p.textContent('#sessionRetry'),en?'Reload':'再読み込み')
        assert.match(await p.innerText('#sessionFailure'),en?/connection/:/接続/)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await Promise.all([p.waitForEvent('domcontentloaded'),p.keyboard.press('Enter')])
        await ready(p)
        assert.equal(await session(),original)
      }
      console.log('PASS G4 separate tab, blocked storage, network failure and partial 503 retry with the original session and route',width)
      const end=await p.request.delete(url+'/api/projects/session',{headers:{Authorization:'Session '+original}})
      assert(end.ok())
      await p.reload()
      await p.waitForSelector('#login:not([inert]) #key')
      assert(await p.isHidden('#home'))
      assert(await p.isHidden('#sessionRestore'))
      assert.match(await p.innerText('#message.error'),en?/expired/i:/有効期限/)
      assert.equal(await session(),undefined)
      await p.fill('#key',key)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert]) #issues')
      assert.notEqual(await session(),original)
      if(en)await p.click('#menuToggle')
      await p.click('#logout')
      await p.waitForSelector('#login:not([inert]) #key')
      assert.equal(await session(),undefined)
      assert(await p.isHidden('#home'))
      assert.equal(await p.textContent('#user'),'')
      console.log('PASS G3 signed out, malformed storage, expired session, sign-in and logout',width)
      assert.deepEqual(await p.evaluate(()=>[document.documentElement.lang,document.documentElement.dataset.theme]),en?['en','dark']:['ja','light'])
      console.log('PASS G5 language, theme, keyboard, fit and motion preference',width)
      await p.fill('#key',key)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert]) #issues')
      const renewed=await session()
      await p.route(url+'/workspace.js',route=>route.abort(),{times:1})
      await p.reload()
      await p.waitForSelector('#sessionFailure')
      assert.deepEqual(await snapshot(p),{visible:[],loginTitle:false})
      assert(await p.isHidden('#sessionSignOut'))
      await Promise.all([p.waitForEvent('domcontentloaded'),p.press('#sessionRetry','Enter')])
      await ready(p)
      assert.equal(await session(),renewed)
      await p.route(url+'/api/projects',route=>route.abort(),{times:1})
      await p.reload()
      await p.waitForSelector('#sessionFailure')
      if(process.env.DG_RESTORE_SHOTS)await p.screenshot({path:'artifacts/172-offline-'+width+'.png'})
      await p.press('#sessionSignOut','Enter')
      await p.waitForSelector('#login:not([inert]) #key')
      assert.equal(await session(),undefined)
      assert.equal((await p.request.get(url+'/api/projects',{headers:{Authorization:'Session '+renewed}})).status(),401)
      console.log('PASS recovery after missing router script; explicit sign-out during recovery revokes the session',width)
      await context.close()
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
