const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const [project,port,dir]=process.argv.slice(2)
assert(/^dg(?:ux|test)[a-f0-9]{32}$/.test(project)&&dir&&/^\d+$/.test(port))
const url='https://127.0.0.1:'+port
const key=execFileSync('docker',['compose','-p',project,'exec','-T','web','dotnet','Demiglace.dll','user','create-admin','focuscheck'],{encoding:'utf8'}).trim()
;(async()=>{
  const b=await chromium.launch({channel:'chrome'})
  const errors=[]
  try{
    for(const width of [1360,360]){
      const p=await b.newPage({ignoreHTTPSErrors:true,viewport:{width,height:900},reducedMotion:width===360?'reduce':'no-preference'})
      p.setDefaultTimeout(9500)
      p.on('pageerror',e=>errors.push(e.message))
      const create=async(path,data)=>{
        const res=await p.request.post(url+'/api/projects'+path,{data,headers:{Authorization:'Bearer '+key}})
        assert.equal(res.status(),200)
        return (await res.json()).id
      }
      const root='/'+await create('',{name:'読み込み確認 '+width})
      await create(root+'/issues',{fields:{title:'キーボードで操作する'}})
      const base=url+'/projects'+root
      const ring=selector=>p.locator(selector).first().evaluate(el=>{
        const css=getComputedStyle(el)
        return document.activeElement===el&&el.matches(':focus-visible')&&css.outlineStyle!=='none'&&parseFloat(css.outlineWidth)>0
      })
      await p.goto(base+'/issues')
      await p.fill('#key','invalid')
      await p.press('#key','Enter')
      await p.waitForSelector('#message.error')
      assert(await ring('#message'),'login error')
      await p.fill('#key',key)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert]) #issues')
      for(const [suffix,heading] of [['/charter','#charterHeading'],['/issues/1','#issueHeading'],['/issues','#issues h2']]){
        const ready='#home:not([inert]) '+heading
        await p.goto(base+suffix)
        await p.waitForSelector(ready)
        assert(await p.locator(heading).first().evaluate(h=>h===document.activeElement),'direct link '+suffix)
        await p.keyboard.press('Tab')
        await p.reload()
        await p.waitForSelector(ready)
        assert.equal(await p.evaluate(()=>performance.getEntriesByType('navigation')[0].type),'reload')
        assert.equal(new URL(p.url()).pathname,'/projects'+root+suffix)
        if(process.env.DG_FOCUS_SHOTS&&suffix==='/charter')await p.screenshot({path:'artifacts/focus-'+process.env.DG_FOCUS_SHOTS+'-'+width+'.png',animations:'disabled'})
        assert(!await ring(heading),'reload ring '+suffix+' '+width)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await p.keyboard.press('Tab')
        assert(await ring(':focus'),'Tab after reload '+suffix)
      }
      await p.keyboard.press('/')
      assert(await ring('#query'),'search input')
      if(await p.isVisible('#menuToggle'))await p.press('#menuToggle','Enter')
      await p.press('#railNav .displayToggle','Enter')
      await p.press('#railNav .documentGroup summary','Enter')
      await p.press('#railNav a[data-page=charter]','Enter')
      await p.waitForSelector('#charterHeading')
      assert(await ring('#charterHeading'),'keyboard navigation')
      await p.close()
      console.log('PASS focus '+width+' reload only on charter, issue and list, direct link, Tab, search, keyboard link and login error')
    }
    assert.deepEqual(errors,[])
  }finally{await b.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
