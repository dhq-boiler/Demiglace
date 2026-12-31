'use strict'
async function drawArtifacts({base,nav,content,status,valid,back}){
  const t=(j,e)=>document.documentElement.lang==='en'?e:j
  const names={
    issue:t('課題','Issue'),decision:t('判断・ADR','Decision'),handoff:t('引き継ぎ','Handoff'),thread:t('作業スレッド','Work thread'),
    artifact:t('成果物','Artifact'),commit:t('コミット','Commit'),test:t('試験','Test'),section:t('章','Section'),
    document:t('文書','Document'),release:t('公開版','Release'),incident:t('障害','Incident'),
    evidence:t('証跡','Evidence'),video:t('録画','Recording'),submission:t('提出','Submission'),
    verdict:t('判定','Verdict'),trial:t('試行','Trial'),git_pr:'PR',ci_run:'CI',test_plan:t('試験計画','Test plan'),
    design_snapshot:t('設計','Design'),minutes_snapshot:t('記録','Minutes'),wbs_snapshot:'WBS',
    requirement_version:t('要求版','Requirement version'),requirement:t('要求','Requirement'),
    regression:t('回帰','Regression'),regression_result:t('回帰結果','Regression result'),order:t('委託','Order')
  }
  const relations={
    motivates:t('判断の起点','Raises'),produces:t('成果を残す','Produces'),implements:t('実現する','Implemented by'),
    corrected:t('訂正される','Corrected by'),verified:t('試験で確認','Checked by'),documents:t('記録する','Documents'),
    informs:t('判断の根拠','Informs'),records:t('記録する','Records'),continues:t('引き継ぐ','Continues to'),
    handsOff:t('引き継ぎ元','Hands off'),contains:t('含む','Contains'),defines:t('定義する','Defines'),
    references:t('参照する','References'),tests:t('検証','Tests'),related:t('関連','Related'),tracked:t('追跡する','Tracks'),
    released:t('公開する','Released as'),incident:t('発生した障害','Incident'),investigate:t('原因調査','Investigation'),correct:t('恒久対策','Permanent fix'),affects:t('影響する','Affects'),
    snapshot:t('版を記録','Snapshot'),built:t('ビルド結果','Build result'),tested_by:t('検証済み','Tested by'),
    version:t('版を記録','Version'),amended:t('改訂','Amended'),specifies:t('仕様を定義','Specifies'),
    builds:t('ビルド','Builds'),includes:t('含む','Includes'),approval:t('承認','Approval')
  }
  const versions={pass:t('合格','Passed'),fail:t('不合格','Failed'),untested:t('未検証','Not tested'),
    confirmed:t('確認済み','Confirmed'),unconfirmed:t('本人未確認','Unconfirmed'),superseded:t('訂正済み','Superseded')}
  const panel=content.closest('dialog')
  const host=node('div','','artifactMap')
  const choose=node('select'),filter=node('select'),start=node('input'),end=node('input')
  const input=(name,c)=>{
    const label=node('label',name)
    label.append(c)
    return label
  }
  const state={list:false,depth:1},scrolls=[]
  let cursor,graph,points,revision=0
  const step=node('div','','line')
  const stage=node('div','','artifactStage')
  const notes=node('p','','artifactNotice')
  notes.setAttribute('role','status')
  start.type=end.type='date'
  const shelf=node('div','','artifactTools')
  const criteria=node('details','','artifactFilter'),filters=node('div')
  const criteriaTitle=node('summary')
  criteria.append(criteriaTitle,filters)
  criteria.open=matchMedia('(min-width: 961px)').matches
  filters.append(input(t('種類','Kind'),filter),input(t('関連日・開始','Linked from'),start),input(t('終了','Through'),end))
  shelf.append(input(t('中心の成果物・記録','Focus'),choose),criteria)
  const fold=button(t('続きを表示','Show more'),()=>{state.depth++;draw()})
  const layout=button('',()=>{state.list=!state.list;draw()})
  const history=button(t('一つ戻る','Back one step'),()=>{
    const prev=scrolls.pop()
    cursor=prev.cursor
    filter.value=prev.type
    state.list=prev.list
    state.depth=prev.depth
    start.value=prev.start
    end.value=prev.end
    draw()
    requestAnimationFrame(()=>{
      if(valid()){
        panel.scrollTop=prev.y
        stage.scrollLeft=prev.x
        const target=Array.from(stage.querySelectorAll('button[data-target]')).find(b=>b.dataset.target===prev.focus)
        const source=target||choose
        source.focus({preventScroll:true})
      }
    })
  })
  const expand=button('',()=>{state.depth=state.depth===1?2:1;draw()})
  step.append(history,layout,expand)
  host.append(shelf,step,notes,stage,fold)
  const name=n=>n.kind==='document'?(documentTitles[n.name]||dgText('プロジェクト憲章')):n.name
  const label=n=>[names[n.kind]||n.kind,name(n),versions[n.version]||n.version].filter(Boolean).join(' · ')
  const nodeButton=(key,cls)=>{
    const n=points.get(key)
    const btn=button('',()=>focus(key),cls)
    btn.dataset.target=key
    btn.append(node('small',names[n.kind]||n.kind),node('strong',name(n)))
    if(n.version)btn.append(node('code',versions[n.version]||n.version))
    if(n.description)btn.append(node('span',n.description,'artifactSummary'))
    btn.setAttribute('aria-label',label(n))
    return btn
  }
  function focus(key){
    if(key!==cursor){
      scrolls.push({cursor,focus:key,x:stage.scrollLeft,y:panel.scrollTop,type:filter.value,start:start.value,end:end.value,...state})
      if(scrolls.length>30)scrolls.shift()
      cursor=key
    }
    state.depth=1
    filter.value=''
    draw()
    const h=stage.querySelector('h4')||criteriaTitle
    h.tabIndex=-1
    moveFocus(h)
  }
  choose.onchange=()=>focus(choose.value)
  for(const control of [filter,start,end])control.onchange=()=>{state.depth=1;draw()}
  const source=(text,url)=>{const a=node('a',text);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a}
  function card(n){
    const box=node('section','','artifactCenter')
    const heading=node('h4',name(n))
    heading.setAttribute('aria-label',label(n))
    box.append(node('small',t('選択中 · ','Selected · ')+(names[n.kind]||n.kind)),heading)
    if(n.version)box.append(node('code',versions[n.version]||n.version))
    if(n.description)box.append(node('p',n.description))
    const links=node('div','','line')
    if(n.issue)links.append(source(t('課題を開く','Open issue')+' ↗','/projects/'+selected+'/issues/'+n.issue))
    if(n.record)links.append(source(t('判断を開く','Open decision')+' ↗',projectPath('records',n.record)))
    if(n.remaining)box.append(node('p',t('未解決 · ','Unresolved · ')+n.remaining))
    if(n.next)box.append(node('p',t('次の候補 · ','Proposed step · ')+n.next))
    const d=n.document
    if(d?.current||n.kind==='document'){
      const kind=d?.kind||n.name
      const page=kind==='charter'?'charter':Object.keys(documentPages).find(k=>documentPages[k]===kind)
      const hash=d?.headingNumber?'#ref-'+d.source+'-'+d.targetChapter+'-h'+d.headingNumber:''
      if(page)links.append(source((hash?t('参照箇所','Section'):t('現行版','Current document'))+' ↗',projectPath(page)+hash))
    }else if(d)box.append(node('small',t('旧版の参照','References an earlier version')))
    if(n.thread)import('/thread-t3.js').then(adapter=>adapter.decode(n.thread)).then(thread=>{
      if(!thread||!valid()||!box.isConnected)return
      const row=workThreadRow(thread)
      row.querySelector('details')?.remove()
      box.append(row)
    }).catch(()=>{})
    if(links.childElementCount)box.append(links)
    return box
  }
  let disconnect=()=>{}
  function connect(container,columns){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
    svg.classList.add('artifactWires')
    svg.setAttribute('aria-hidden','true')
    const line=document.createElementNS(svg.namespaceURI,'path')
    svg.append(line)
    stage.append(svg)
    let frame=0
    const update=()=>{
      frame=0
      if(!valid()||!container.isConnected){disconnect();return}
      const rect=svg.getBoundingClientRect()
      if(!rect.width||!rect.height)return
      const box=container.getBoundingClientRect()
      const paths=[]
      for(const [side,column] of columns.entries()){
        const list=Array.from(column.querySelectorAll('button'))
        for(const [index,button] of list.entries()){
          const row=button.getBoundingClientRect()
          if(row.bottom<rect.top||row.top>rect.bottom)continue
          const x=(side?box.right:row.right)-rect.left
          const end=(side?row.left:box.left)-rect.left
          const edge=row.top+row.height/2-rect.top
          const height=Math.min(box.height-24,Math.max(0,(list.length-1)*18))
          const at=box.top+box.height/2-rect.top+(list.length>1?height*(index/(list.length-1)-.5):0)
          const y=side?at:edge,tip=side?edge:at,mid=(x+end)/2
          paths.push('M'+x+' '+y+' C'+mid+' '+y+' '+mid+' '+tip+' '+(end-6)+' '+tip+' H'+(end-1)+
            ' m-5 -4 5 4 -5 4')
        }
      }
      line.setAttribute('d',paths.join(' '))
    }
    const schedule=()=>{if(!frame)frame=requestAnimationFrame(update)}
    const size=new ResizeObserver(schedule)
    for(const el of [stage,container,...columns])size.observe(el)
    const closed=new MutationObserver(()=>{if(!host.isConnected||!svg.isConnected)disconnect()})
    closed.observe(content,{childList:true})
    panel.addEventListener('scroll',schedule,{passive:true})
    panel.addEventListener('close',dispose)
    function dispose(){
      size.disconnect()
      closed.disconnect()
      panel.removeEventListener('scroll',schedule)
      panel.removeEventListener('close',dispose)
      cancelAnimationFrame(frame)
    }
    disconnect=dispose
    schedule()
  }
  function draw(){
    disconnect()
    const filterCount=[start,end,filter].filter(x=>x.value).length
    criteriaTitle.textContent=t('種類・日付で絞り込む','Filter by kind and date')+(filterCount?' ('+filterCount+')':'')
    stage.replaceChildren()
    choose.value=cursor
    history.disabled=!scrolls.length
    layout.textContent=state.list?t('図で表示','Diagram'):t('一覧で表示','List')
    expand.textContent=state.depth===1?t('もう1段たどる','Expand one level'):t('直接の関連だけ','Direct links only')
    fold.hidden=true
    if(start.value&&end.value&&start.value>end.value){
      notes.textContent=t('終了日を開始日以降にしてください。','End date must be on or after the start.')
      return
    }
    const date=x=>new Date(x.at).toLocaleDateString('sv-SE')
    const allowed=x=>(!start.value||date(x)>=start.value)&&(!end.value||date(x)<=end.value)
    const links=[],used=new Set()
    for(const edge of graph.links){
      if(!allowed(edge))continue
      const id=JSON.stringify([edge.from,edge.to,edge.relation])
      if(!used.has(id)){used.add(id);links.push(edge)}
    }
    const first=new Set([cursor]),hops=[],done=new Set()
    let frontier=first
    for(let depth=1;depth<=state.depth;depth++){
      const next=new Set()
      for(const x of links){
        if(done.has(x)||!frontier.has(x.from)&&!frontier.has(x.to))continue
        done.add(x)
        const key=frontier.has(x.from)?x.to:x.from
        if(!first.has(key))next.add(key)
        if(!filter.value||points.get(key).kind===filter.value)hops.push({x,key,depth})
      }
      if(!next.size)break
      for(const key of next)first.add(key)
      frontier=next
    }
    hops.sort((a,b)=>new Date(a.x.at)-new Date(b.x.at))
    const total=hops.length
    notes.textContent=total?t('関連 '+total+' 件 · 古い順','Connections · '+total+' · earliest first'):
      t('該当する関連はありません。','No matching connections.')
    if(graph.limited)notes.textContent+=t(' 一部だけ表示中。',' Partial map.')
    const central=card(points.get(cursor))
    stage.append(central)
    const direct=node('div','','artifactDirections')
    const columns=[t('起点・根拠 → 選択中','Sources → selection'),t('選択中 → 影響先','Selection → impacts')].map(title=>{
      const box=node('section')
      box.append(node('h5',title))
      direct.append(box)
      return box
    })
    const detail=node('ol','','artifactEdges')
    for(const {x,key,depth} of hops){
      const relation=relations[x.relation]||x.relation
      if(depth===1&&!state.list){
        const after=x.from===cursor
        const item=node('div','','artifactEdge')
        item.append(node('span',(after?'→ ':'')+relation+(after?'':' →')+' · '+date(x)),nodeButton(key,'artifactNeighbor'))
        columns[+after].append(item)
      }else{
        const item=node('li')
        item.append(nodeButton(x.from,'artifactNeighbor'),node('span',relation+' → '+date(x)),nodeButton(x.to,'artifactNeighbor'))
        detail.append(item)
      }
    }
    if(!state.list&&total){
      stage.append(direct)
      connect(central,columns)
    }
    if(detail.children.length)stage.append(detail)
    fold.hidden=state.depth>=4||!links.some(x=>!done.has(x)&&(first.has(x.from)||first.has(x.to)))
  }
  async function read(){
    disconnect()
    const seq=++revision
    scrolls.splice(0)
    nav.replaceChildren(back(),button(t('再取得','Refresh'),read))
    content.replaceChildren()
    choose.replaceChildren()
    filter.replaceChildren()
    stage.replaceChildren()
    graph=points=null
    choose.disabled=filter.disabled=start.disabled=end.disabled=true
    status.textContent=t('成果物の関連を確認中…','Loading connections…')
    try{
      const result=await api(base)
      if(!valid()||seq!==revision)return
      graph=result
      if(graph.nodes.some(n=>n.thread)){
        try{
          const adapter=await import('/thread-t3.js')
          await Promise.all(graph.nodes.filter(n=>n.thread).map(async n=>{
            const thread=await adapter.decode(n.thread)
            if(thread)n.name=thread.label
          }))
        }catch{}
      }
      if(!valid()||seq!==revision)return
      points=new Map(graph.nodes.map(n=>[n.key,n]))
      cursor=graph.root
      for(const n of graph.nodes)choose.append(new Option(label(n),n.key))
      filter.append(new Option(t('すべて','All'),''))
      for(const kind of [...new Set(graph.nodes.map(n=>n.kind))].sort())filter.append(new Option(names[kind]||kind,kind))
      status.textContent=t('成果物をたどる · 中心を選ぶと、判断根拠と影響先を確認できます。','Artifact map · Select an item to follow sources and impacts.')
      choose.disabled=filter.disabled=start.disabled=end.disabled=false
      content.append(host)
      draw()
      choose.focus()
    }catch{
      if(valid()&&seq===revision)status.textContent=t('接続と閲覧権限を確認してください。','Check your access and connection.')
    }
  }
  await read()
}
