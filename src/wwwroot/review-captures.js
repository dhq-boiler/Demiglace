'use strict'
function reviewCapture(details,request,path,index,keys){
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const key=request.criteria[index].key
  const stamp=t('第'+request.revision+'版 ・ 試行 '+request.sequence,'Revision '+request.revision+' · Attempt '+request.sequence)
  const missing=t('画像・DB照合結果は未取得','No screenshot or database results captured')
  if(!keys?.includes(key)){
    details.append(node('small',stamp+'　'+(keys?missing:t('画像・DB照合結果の閲覧には機密ファイルの権限が必要です。','File access is required to view captures.'))))
    return
  }
  const open=t('検証時の証跡を見る','View captured evidence')
  const close=t('証跡を閉じる','Close evidence')
  const toggle=node('button',open,'secondary')
  const pane=node('section','','checkCapture')
  pane.setAttribute('aria-label',stamp)
  pane.id='review-proof-'+request.sequence+'-'+index
  toggle.type='button'
  toggle.setAttribute('aria-controls',pane.id)
  toggle.setAttribute('aria-expanded','false')
  pane.hidden=true
  let revision=0,timer
  const currentPath=()=>current&&path===issueRoot()+'/'+current.id+'/rechecks'
  const clear=()=>{
    revision++
    clearTimeout(timer)
    document.removeEventListener('visibilitychange',clear)
    window.removeEventListener('pagehide',clear)
    pane.replaceChildren()
    pane.hidden=true
    toggle.textContent=open
    toggle.setAttribute('aria-expanded','false')
  }
  details.addEventListener('toggle',()=>{if(!details.open)clear()})
  toggle.addEventListener('click',async()=>{
    if(!pane.hidden){clear();return}
    if(!currentPath())return
    const seq=++revision
    toggle.textContent=close
    toggle.setAttribute('aria-expanded','true')
    pane.hidden=false
    const status=node('p',t('証跡を確認中…','Loading evidence…'))
    status.setAttribute('role','status')
    pane.append(status)
    document.addEventListener('visibilitychange',clear)
    window.addEventListener('pagehide',clear)
    const matches=()=>pane.isConnected && details.open && seq===revision && currentPath()
    try{
      const data=await api(path+'/'+request.sequence+'/proof/'+index+'?requestId='+encodeURIComponent(request.id))
      if(!matches())return
      const m=data.info
      if(m.id!==request.id||m.sequence!==request.sequence||m.revision!==request.revision||m.key!==key)throw Error()
      const states={missing,expired:t('証跡は保存期限切れ','Evidence expired'),removed:t('証跡は削除済み','Evidence removed')}
      if(data.status!=='available'){
        if(!states[data.status])throw Error()
        status.textContent=stamp+'　'+states[data.status]
        return
      }
      status.textContent='#'+m.number+' ・ '+stamp+' ・ '+new Date(m.at).toLocaleString(document.documentElement.lang)
      pane.append(node('small',t('合成環境で検証した結果です。','Recorded in a synthetic test environment.')))
      if(data.image)drawCapturedScreen(pane,data.image,request.criteria[index].label,t)
      if(data.table)drawCapturedRows(pane,data.table,t)
      const until=data.expires?Math.max(Date.parse(data.expires),Date.parse(data.protectUntil)||0):Infinity
      if(Number.isFinite(until)){
        pane.append(node('small',t('保存期限 ','Available until ')+new Date(until).toLocaleString(document.documentElement.lang)))
      }
      // A restored tab should recheck permission and retention before revealing a capture.
      timer=setTimeout(clear,Math.max(0,Math.min(300000,until-Date.now())))
    }catch{
      if(matches()){
        status.textContent=t('証跡を取得できません。権限と接続を確認し、閉じてからもう一度開いてください。','Unable to load evidence. Check your access and connection, then close and reopen.')
        pane.replaceChildren(status)
      }
    }
  })
  details.append(node('small',stamp),toggle,pane)
}

function drawCapturedScreen(host,screen,label,t){
  const pixels=atob(screen.pixels)
  if(screen.width*screen.height!==pixels.length)throw Error()
  const canvas=node('canvas')
  canvas.width=screen.width
  canvas.height=screen.height
  canvas.setAttribute('role','img')
  canvas.setAttribute('aria-label',t('確認した画面　','Screen capture for ')+label)
  const context=canvas.getContext('2d')
  const data=context.createImageData(canvas.width,canvas.height)
  for(let i=0;i<pixels.length;i++){
    const c=pixels.charCodeAt(i)
    data.data[i*4]=(c>>5)*255/7
    data.data[i*4+1]=(c>>2&7)*255/7
    data.data[i*4+2]=(c&3)*85
    data.data[i*4+3]=255
  }
  context.putImageData(data,0,0)
  const title=t('画面のスクリーンショット','Screen capture')
  const figure=node('figure')
  const view=node('div','','captureScroll')
  view.tabIndex=0
  view.setAttribute('role','region')
  view.setAttribute('aria-label',title)
  view.append(canvas)
  const size=node('button',t('原寸で表示','Actual size'),'secondary')
  size.type='button'
  size.setAttribute('aria-pressed','false')
  size.onclick=()=>{
    const full=view.classList.toggle('original')
    size.setAttribute('aria-pressed',String(full))
    size.textContent=full?t('幅に合わせる','Fit width'):t('原寸で表示','Actual size')
  }
  figure.append(node('figcaption',title+'　'+screen.width+' × '+screen.height),view,size)
  host.append(figure)
}

function drawCapturedRows(host,table,t){
  const names={issues:'課題',attempts:'試行',records:'レコード',checks:'確認項目',count:'件数',number:'番号',type:'種別',state:'状態',active:'有効',revision:'版',attempt:'試行',position:'位置',stored:'保存済み',result:'結果'}
  const label=key=>t(names[key]||key,key)
  const condition=label(table.table)+' · '+label(table.where)+' = '+table.equalsValue
  const area=node('div','','captureScroll')
  const title=t('DB照合結果','Database check')
  area.setAttribute('role','region')
  area.setAttribute('aria-label',title)
  area.tabIndex=0
  const grid=node('table'),head=grid.createTHead().insertRow()
  grid.createCaption().textContent=condition
  for(const name of table.columns){
    const th=node('th',label(name))
    th.scope='col'
    head.append(th)
  }
  const body=grid.createTBody()
  for(const row of table.rows){
    const tr=body.insertRow()
    for(const v of row)tr.insertCell().textContent=v
  }
  const matches=table.actual===table.expected
  area.append(grid)
  host.append(node('strong',title),node('p',t('期待 '+table.expected+'件　実際 '+table.actual+'件','Expected '+table.expected+' · Actual '+table.actual)
    +'　'+(matches?t('一致','Match'):t('不一致','Mismatch')),matches?'proofPass':'proofMismatch'),area)
  if(!table.actual)host.append(node('small',t('該当データなし','No matching rows')))
  if(table.actual>table.rows.length)host.append(node('small',t('先頭10件だけを表示','Only the first 10 rows are shown')))
}
