'use strict'

const threadSources=[
  {prefix:'t3-v2.',load:()=>import('/thread-t3.js')}
]
function resetWorkThreads(minutes){
  const panel=el('workThreads'),list=el('threadList')
  panel.open=false
  panel.hidden=true
  list.replaceChildren()
  panel.ontoggle=null
  if(!minutes)return
  const sources=threadSources.map(source=>({
    source,ids:minutes.ids.filter(id=>id.startsWith(source.prefix))
  })).filter(entry=>entry.ids.length)
  if(!sources.length)return
  panel.hidden=false
  const base='/'+selected+'/trace/',issueId=current.id
  onThreadExpand(panel,list,async()=>{
    const rows=[],notes=[]
    for(const {source,ids} of sources){
      let adapter
      try{adapter=await source.load()}
      catch{
        notes.push(dgText('連携機能を読み込めません。ページを再読み込みしてください。'))
        continue
      }
      const threads=await Promise.all(ids.map(adapter.decode))
      for(const thread of threads)if(thread)rows.push(workThreadRow(thread,base,issueId))
      if(threads.includes(null))notes.push(dgText('照合できないリンクは表示していません。'))
    }
    if(minutes.partial)notes.push(dgText('一部の関連を確認できません。'))
    if(rows.length)notes.unshift(rows.length+dgText('件 ／ リンクは元の環境で使用できます。'))
    return {rows,message:notes.join(' ')}
  })
}

function threadLinks(graph,threadId){
  const visible=new Set(graph.nodes.filter(n=>n.availability==='available').map(n=>n.type+'/'+n.id))
  return graph.links.filter(({relation,from,to})=>relation==='documents'&&
    from.type==='minutes_snapshot'&&from.id===threadId&&to.type==='issue'&&
    visible.has('minutes_snapshot/'+from.id)&&visible.has('issue/'+to.id))
}

function onThreadExpand(panel,box,load){
  panel.ontoggle=async()=>{
    box.replaceChildren()
    if(!panel.open)return
    // A late response can belong to a different issue, login, or previous opening.
    const status=node('p',dgText('確認中…'))
    status.setAttribute('role','status')
    box.append(status)
    try{
      const {message,rows}=await load()
      if(!status.isConnected)return
      status.textContent=message
      box.append(...rows)
    }catch{
      if(status.isConnected)status.textContent=dgText('取得できません。権限と接続を確認し、閉じてから開き直してください。')
    }
  }
}

function workThreadRow(thread,base,issueId){
  const row=node('div','','threadRow')
  const heading=node('div','','line')
  const feedback=node('small')
  feedback.setAttribute('role','status')
  const copy=button(dgText('リンクをコピー'),async()=>{
    for(const message of el('threadList').querySelectorAll('.threadRow>small'))message.replaceChildren()
    try{
      await navigator.clipboard.writeText(thread.uri)
      feedback.textContent=dgText('コピーしました。')+thread.source+dgText(' に貼り付けてください。')
    }catch{
      if(!feedback.isConnected)return
      const field=node('textarea')
      field.readOnly=true
      field.value=thread.uri
      field.setAttribute('aria-label',dgText('作業スレッドのリンク'))
      feedback.replaceChildren(dgText('下のリンクを手動でコピーしてください。'),field)
      field.select()
    }
  })
  copy.type='button'
  copy.setAttribute('aria-label',thread.source+' '+thread.label+dgText(' のリンクをコピー'))
  heading.append(node('span',thread.source,'threadSource'),node('strong',thread.label),copy)
  if(!base){row.append(heading,feedback);return row}
  const related=node('details'),body=node('div')
  related.append(node('summary',dgText('同じスレッドで扱ったほかの課題')),body)
  row.append(heading,feedback,related)
  onThreadExpand(related,body,async()=>{
    const graph=await api(base+'minutes_snapshot/'+thread.id+'?direction=out&depth=1')
    const ids=new Set(threadLinks(graph,thread.id).map(edge=>edge.to.id))
    if(!ids.delete(issueId))return {message:dgText('現在の関連を確認できません。課題を開き直してください。'),rows:[]}
    const rows=refs.filter(item=>ids.has(item.id)).sort((a,b)=>a.number-b.number).map(detailButton)
    return {rows,message:graph.directTruncated||ids.size!==rows.length?dgText('一部の課題を確認できません。課題一覧を更新してください。'):
      rows.length?dgText('関連課題 ')+rows.length+dgText('件'):dgText('ほかの課題はありません。')}
  })
  return row
}
