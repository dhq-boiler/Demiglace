'use strict'
;(() => {
  const root=document.documentElement
  const landing=root.hasAttribute('data-directory')
  const cards=document.getElementById('dirCards')
  const notice=document.getElementById('dirNotice')
  const count=document.getElementById('dirCount')
  const refresh=document.getElementById('dirRefresh')
  const login=document.getElementById('login')
  const heading=document.getElementById('dirHeading')
  const t=(ja,en)=>root.lang==='ja'?ja:en
  let projects,request
  const node=(tag,label,style)=>{
    const element=document.createElement(tag)
    if(label!==undefined)element.textContent=label
    if(style)element.className=style
    return element
  }
  function icon(path){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
    svg.setAttribute('viewBox','0 0 24 24')
    svg.setAttribute('aria-hidden','true')
    const line=document.createElementNS(svg.namespaceURI,'path')
    line.setAttribute('d',path)
    svg.append(line)
    return svg
  }
  function card(project){
    const item=node('li'),link=node('a','','dirCard')
    link.href=project.path
    const top=node('span')
    top.append(icon('M3 19V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18'),node('span','Public','dirTag'))
    const title=node('strong',project.names?.[root.lang]||project.name)
    title.dir='auto'
    title.translate=false
    const footer=node('span')
    const open=node('b',t('開く','Open'))
    open.append(icon('M4 12h16m-6-6 6 6-6 6'))
    const n=project.issues
    footer.append(node('span',t('公開課題 '+n+'件',n+' public '+(n===1?'issue':'issues'))),open)
    link.append(top,title,footer)
    item.append(link)
    return item
  }
  function draw(){
    const rows=projects||[]
    const focus=cards.contains(document.activeElement)?document.activeElement.getAttribute('href'):null
    cards.replaceChildren(...rows.map(card))
    cards.hidden=!rows.length
    if(!landing){
      heading.textContent=t('公開プロジェクト','Public projects')
      heading.hidden=cards.hidden
      return
    }
    document.title=t('公開プロジェクト','Public projects')+' | Demiglace'
    count.hidden=!projects
    count.textContent=String(rows.length)
    notice.hidden=!!rows.length
    notice.querySelector('p').textContent=rows.length?'':projects?
      t('現在、公開中のプロジェクトはありません。','There are no public projects right now.'):
      request?t('公開プロジェクトを確認しています…','Checking public projects…'):
      t('一覧を取得できませんでした。更新してもう一度お試しください。','Could not load projects. Select Refresh to try again.')
    if(focus)([...cards.querySelectorAll('a')].find(a=>a.getAttribute('href')===focus)||refresh).focus({preventScroll:true})
  }
  function clear(){
    request?.abort()
    request=projects=null
    cards.replaceChildren()
    cards.hidden=true
    if(landing)count.hidden=true
    else heading.hidden=true
  }
  async function load(){
    if(document.hidden||request||login?.hidden)return
    const previous=projects
    const controller=request=new AbortController()
    refresh?.setAttribute('aria-disabled','true')
    if(!projects)draw()
    try{
      const response=await fetch(landing?location.pathname:'/public-projects',{
        headers:{Accept:'application/json'},cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',
        credentials:landing&&location.pathname==='/'?'omit':'same-origin',
        signal:AbortSignal.any([controller.signal,AbortSignal.timeout(8000)])
      })
      if(!response.ok||!response.headers.get('content-type')?.startsWith('application/json'))throw Error()
      const rows=await response.json()
      if(!Array.isArray(rows)||rows.some(row=>typeof row.name!=='string'||typeof row.path!=='string'||
        !/^\/public\/[a-z][a-z0-9-]{0,39}$/.test(row.path)||!Number.isSafeInteger(row.issues)||row.issues<0))throw Error()
      if(request===controller && JSON.stringify(projects)!==JSON.stringify(rows))projects=rows
    }catch{
      if(request===controller)projects=null
    }finally{
      if(request===controller){
        request=null
        refresh?.removeAttribute('aria-disabled')
        if(!projects||projects!==previous)draw()
      }
    }
  }
  addEventListener('dg-language',draw)
  if(landing){
    refresh.hidden=false
    refresh.onclick=load
  }else{
    new MutationObserver(()=>login.hidden?clear():load()).observe(login,{attributes:true,attributeFilter:['hidden']})
  }
  addEventListener('pagehide',clear)
  addEventListener('pageshow',event=>{if(event.persisted)load()})
  document.addEventListener('visibilitychange',()=>document.hidden?clear():load())
  setInterval(load,60000)
  load()
})()
