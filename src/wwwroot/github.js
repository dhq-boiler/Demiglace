'use strict'
let gitSettings
let queueGeneration=0
function openPullIssue(r){
  return button('#'+r.number+' '+r.title,()=>run(async()=>{
    if(!discardDraft())return
    await openReport(r.issue)
    el('gitPanel').open=true
    el('gitCount').focus()
  }))
}
function pullProgressPanel(group,inQueue){
  const panel=node('details','','pullProgress')
  panel.dataset.issue=group.number
  panel.dataset.state=group.state
  const state={partial:dgText('一部統合'),pending:dgText('未統合'),merged:dgText('全PR統合済み'),unconfirmed:dgText('要照合'),empty:dgText('関連PRなし')}
  const label={open:dgText('未統合'),draft:dgText('下書き'),withdrawn:dgText('取り下げ（未統合）'),merged:dgText('統合済み'),unknown:dgText('未確認'),restricted:dgText('許可対象外')}
  const stops=group.items.filter(x=>x.stopPending).length
  const differences=group.items.filter(x=>x.comparison==='different').length
  const comparison={same:dgText('単独の参考チェック合格時と同じ内容'),different:dgText('検証時と内容が異なります。再検証が必要です。'),
    notPassed:dgText('検証時と同じ内容・参考チェック未合格'),stale:dgText('検証条件が変わったため比較対象外'),
    noProof:dgText('比較できる単独の検証記録なし'),unknown:dgText('統合後のツリーを取得できず比較不能')}
  const summary=node('summary','')
  summary.append(node('strong',(inQueue?'#'+group.number+'　':'')+state[group.state]),
    node('span',dgText('統合済み ')+group.merged+'/'+group.items.length+dgText(' ／ 未統合 ')+group.remaining+
      dgText(' ／ 未確認 ')+group.unconfirmed+(stops?dgText(' ／ 担当停止待ち ')+stops:'')))
  panel.append(summary)
  if(differences)summary.append(node('strong',dgText('要再検証 ／ 検証時と内容が異なるPR ')+differences+dgText(' 件')))
  if(inQueue)panel.append(openPullIssue(group))
  const list=node('ul','')
  const rank=x=>x.stopPending?0:({withdrawn:1,unknown:2,restricted:3,draft:4,open:5,merged:6})[x.state]
  for(const x of [...group.items].sort((a,b)=>rank(a)-rank(b)||a.repository.localeCompare(b.repository)||Number(a.reference)-Number(b.reference))){
    const item=node('li','')
    item.append(node('strong',x.repository+' PR #'+x.reference),node('span',label[x.state]+(x.stopPending?dgText('・担当停止待ち'):'')))
    if(x.checkedAt)item.append(node('small',localDate(x.checkedAt)+dgText(' 時点')))
    if(x.comparison)item.append(node('strong',comparison[x.comparison]))
    for(const [title,sha] of [[dgText('統合コミット'),x.mergedCommit],[dgText('統合後のツリー'),x.mergedTree],[dgText('検証したツリー'),x.testedTree]]){
      if(sha)item.append(node('small',title),node('code',sha))
    }
    list.append(item)
  }
  panel.append(list,node('small',dgText('最終照合時点の記録です。PRの統合と課題の完了・公開は別に管理します。')))
  return panel
}
function combinedReport(g){
  const result=({pass:dgText('参考チェック合格'),fail:dgText('不合格'),inconclusive:dgText('判定保留')})[g.outcome]||dgText('判定保留')
  const label={stale:dgText('課題変更・再検証が必要'),unknown:dgText('現在の候補を確認できません'),changed:dgText('組合せ変更・再検証が必要'),
    matched:dgText('候補一致 ／ ')+result,partial:dgText('一部統合・最終比較待ち'),unverifiedOrder:dgText('順序未確認・統合履歴が不足しています'),
    diverged:dgText('検証時と統合経路が異なります・要再検証'),different:dgText('統合後の内容が異なります・要再検証'),
    integrated:dgText('統合順と最終ツリーが一致 ／ ')+result}
  const section=node('div','','pullResult combinedReport')
  section.append(node('strong',dgText('課題 #')+g.number+dgText(' の組合せ検証 ／ ')+label[g.state]),
    node('div',dgText('検証時の順序　')+g.order.map(n=>'PR #'+n).join(' → ')))
  const detail=node('details')
  detail.append(node('summary',dgText('組合せの検証記録')),node('div',dgText('検証担当が報告した統合ツリー')),node('code',g.tree))
  if(g.actualTree)detail.append(node('div',dgText('最終統合コミット')),node('code',g.finalCommit),node('div',dgText('統合後のツリー')),node('code',g.actualTree))
  detail.append(node('div',dgText('報告の SHA-256')),node('code',g.digest))
  section.append(detail)
  return section
}
let progressGeneration=0
async function loadIssuePullProgress(){
  const generation=++progressGeneration
  const host=el('gitProgress'),opened=host.querySelector('details')?.open
  host.textContent=dgText('統合状況を確認中…')
  try{
    const group=await api(gitPath()+'/'+current.id+'/progress')
    if(generation!==progressGeneration)return
    const panel=pullProgressPanel(group,false)
    panel.open=!!opened
    host.replaceChildren(panel)
    if(group.combination)host.append(combinedReport(group.combination))
  }catch{
    if(generation===progressGeneration)host.textContent=dgText('統合状況を取得できません。課題を開き直してください。')
  }
}
function resetPullQueue(){
  queueGeneration++
  el('pullQueue').open=false
  el('pullRows').replaceChildren()
  el('prQueue').replaceChildren()
  el('pullTotal').textContent=''
}
async function loadPullQueue(){
  prDesk.queue()
  const generation=++queueGeneration,path=gitPath(),rows=[],progress=[]
  let settings
  const total=el('pullTotal'),box=el('pullRows')
  total.textContent=dgText('照合記録を取得中…')
  box.replaceChildren()
  try{
    for(let page=0;;page++){
      const batch=await api(path+'/queue?page='+page)
      if(generation!==queueGeneration)return
      settings??=batch
      rows.push(...batch.rows)
      progress.push(...batch.progress)
      if(!batch.more)break
    }
    const labels={merged:dgText('統合済み・担当の停止待ち'),unknown:dgText('未確認'),restricted:dgText('許可対象外'),draft:dgText('下書き'),withdrawn:dgText('未統合で終了'),
      noTree:dgText('候補ツリー未確認'),noProof:dgText('このPRの検証記録なし'),stale:dgText('課題更新・再検証が必要'),
      changed:dgText('候補変更・再検証が必要'),notPassed:dgText('候補一致・未合格'),matched:dgText('候補一致・参考チェック合格')}
    const pending=rows.filter(r=>r.reason!=='merged'||r.plan?.assigned&&!r.plan.assigned.stopped)
    total.textContent=dgText('作業一覧 ')+pending.length+dgText(' 件 ／ 統合済み ')+(rows.length-pending.length)+dgText(' 件を除外（担当停止待ちは表示）')
    const multiple=progress.filter(g=>g.items.length>1||g.items.some(x=>x.comparison==='different'))
    if(multiple.length){
      box.append(node('h3',dgText('課題別の統合状況')))
      const priority={partial:0,unconfirmed:1,pending:2,merged:3}
      multiple.sort((a,b)=>priority[a.state]-priority[b.state]||a.number-b.number)
      for(const group of multiple)box.append(pullProgressPanel(group,true))
    }
    const group=r=>r.link.repository+' → '+(r.observation?.target.branch||dgText('統合先未確認'))
    const rank=r=>r.plan?.retargeted?Infinity:r.plan?.rank??Infinity
    pending.sort((a,b)=>group(a).localeCompare(group(b))||rank(a)-rank(b)||Number(a.link.reference)-Number(b.link.reference)||a.number-b.number)
    for(const g of progress)if(g.combination)box.append(combinedReport(g.combination))
    const overlaps=pullOverlapIndex(rows,r=>r.plan?.assigned?.stopped?[]:r.plan?.assigned?.paths||[])
    const submitted=pullOverlapIndex(rows,r=>['open','draft'].includes(r.observation?.state)?changedPaths(r.observation):[])
    let last
    for(const r of pending){
      const p=r.observation
      if(last!==group(r)){
        last=group(r)
        box.append(node('h3',last))
      }
      const card=node('div','','pullResult')
      const open=openPullIssue(r)
      card.append(node('strong','PR #'+r.link.reference+'　'+(labels[r.reason]||dgText('未確認'))),node('div',
        p?p.head.branch+' ／ '+localDate(p.checkedAt)+dgText(' 時点'):dgText('照合記録は利用できません。')),open)
      if(p)addSubmittedFiles(card,p,r,submitted)
      addPullPlan(card,r,rows,settings,overlaps,submitted)
      if(r.evidence){
        const proof=node('details')
        proof.append(node('summary',dgText('検証記録 第')+r.evidence.sequence+dgText('回')),
          node('div',dgText('検証したツリー')),node('code',r.evidence.pull.tree),
          node('div',dgText('照合したツリー')),node('code',p?.tree||dgText('未確認')),
          node('div',dgText('報告の SHA-256')),node('code',r.evidence.digest))
        card.append(proof)
      }
      box.append(card)
    }
  }catch{
    if(generation===queueGeneration)total.textContent=dgText('取得できません。権限と接続を確認してください。')
  }
}
function changedPaths(p){
  return [...new Set((p.files||[]).flatMap(f=>f.previous?[f.previous,f.path]:[f.path]))]
}
function addSubmittedFiles(card,p,r,submitted){
  if(!p.files){
    const count=p.fileCount==null?'':p.fileCount+dgText('件 ／ ')
    card.append(node('div',dgText('PRの変更　')+count+(p.fileCount>3000?dgText('取得上限を超えています'):dgText('ファイル一覧未確認')),'pullFileStatus'))
    return
  }
  const planned=new Set(r?.plan?.assigned?.paths||[])
  const changes=new Set(changedPaths(p))
  const missing=[...planned].filter(path=>!changes.has(path))
  const outside=f=>!planned.has(f.path)&&!planned.has(f.previous)
  const other=planned.size?p.files.filter(outside).length:0
  const shared=r&&['open','draft'].includes(p.state)?submitted(r,changes):[]
  const panel=node('details','','pullFiles')
  const title=[dgText('PRの変更 ')+p.files.length+dgText('件')]
  if(other)title.push(dgText('予定外 ')+other+dgText('件'))
  if(missing.length)title.push(dgText('予定のみ ')+missing.length+dgText('件'))
  if(shared.length)title.push(dgText('他のPRと重複 ')+shared.length+dgText('件'))
  panel.append(node('summary',title.join(' ／ ')))
  panel.ontoggle=()=>{
    if(!panel.open||panel.children.length>1)return
    const list=node('div','','pullFileList')
    if(r&&!planned.size)list.append(node('div',dgText('変更予定が未登録のため予定との比較はできません。')))
    for(const {other,shared:paths} of shared)
      list.append(node('div',dgText('提出済みの PR #')+other.link.reference+dgText(' と重複　')+paths.join('、'),'pullOverlap'))
    const labels={added:dgText('追加'),modified:dgText('変更'),changed:dgText('変更'),removed:dgText('削除'),renamed:dgText('改名'),copied:dgText('コピー'),unchanged:dgText('変更なし')}
    function file(label,path){
      const row=node('div','')
      row.append(node('span',label),node('bdi',path))
      list.append(row)
    }
    for(const f of p.files)
      file((planned.size&&outside(f)?dgText('予定外・'):'')+labels[f.status],f.previous?f.previous+' → '+f.path:f.path)
    for(const path of missing)file(dgText('予定のみ'),path)
    panel.append(list)
  }
  card.append(panel)
}
function pullOverlapIndex(rows,pathsFor){
  const byFile=new Map()
  const key=(r,path)=>r.link.repository+'/'+path
  for(const r of rows){
    for(const path of pathsFor(r)){
      const k=key(r,path)
      if(!byFile.has(k))byFile.set(k,new Map())
      byFile.get(k).set(r.link.url,r)
    }
  }
  return (r,paths)=>{
    const matches=new Map()
    for(const path of paths){
      for(const [url,other] of byFile.get(key(r,path))||[]){
        if(url===r.link.url)continue
        if(!matches.has(url))matches.set(url,{other,shared:[]})
        matches.get(url).shared.push(path)
      }
    }
    return [...matches.values()]
  }
}
function plannedChanges(controls,r,overlaps,submitted,worker,update){
  const input=node('textarea',''),label=node('label',dgText('変更予定ファイル（任意・1行1件、32件まで）'))
  input.rows=3
  input.placeholder='src/Example.cs'
  input.value=worker?'':(r.plan.assigned.paths||[]).join('\n')
  label.append(input)
  const warning=node('div','','pullOverlap'),message=node('div','')
  message.setAttribute('role','status')
  const agree=node('input',''),check=node('label',dgText('重複を確認して並行作業する'))
  agree.type='checkbox'
  check.prepend(agree)
  warning.append(message,check)
  const existing=node('div','','pullOverlap')
  existing.setAttribute('role','status')
  let paths=[],confirmed=[]
  const save=button(worker?dgText('担当を引き受ける'):dgText('変更予定を保存'),()=>{
    if(!input.reportValidity()||confirmed.length&&!agree.checked)return
    update({action:worker?'claim':'paths',agent:worker?.value||null,paths,confirmed})
  })
  function refresh(){
    paths=input.value.split('\n').map(x=>x.trim()).filter(Boolean)
    const invalid=paths.length>32||paths.some(s=>s.length>256||/[\\:*?\x00-\x1f\x7f]/.test(s)||
      s.split('/').some(part=>['','.','..','.git'].includes(part.toLowerCase())))
    input.setCustomValidity(invalid?dgText('リポジトリからの相対パスを1行256文字以内、32件以内で入力してください。'):
      new Set(paths).size!==paths.length?dgText('同じファイルを複数行に指定しています。'):'')
    confirmed=[]
    agree.checked=false
    message.replaceChildren()
    existing.replaceChildren()
    for(const {other,shared} of invalid?[]:submitted(r,paths))
      existing.append(node('div',dgText('提出済みの PR #')+other.link.reference+dgText(' と重複　')+shared.join('、')))
    existing.hidden=!existing.childElementCount
    for(const {other:x,shared} of invalid?[]:overlaps(r,paths)){
      const a=x.plan.assigned
      confirmed.push(x.link.url+'@'+x.plan.revision)
      const who=a.agent?'AI '+a.agent+dgText('（委任元 ')+a.name+'）':a.name
      message.append(node('strong','PR #'+x.link.reference+'（'+who+dgText('）と変更予定が重複')))
      for(const path of shared)message.append(node('div',path))
    }
    warning.hidden=!confirmed.length
    save.disabled=!!confirmed.length
  }
  input.oninput=refresh
  if(worker)worker.onchange=refresh
  agree.onchange=()=>{save.disabled=!agree.checked}
  controls.append(label,existing,warning,save)
  refresh()
}
function addPullPlan(card,r,rows,settings,overlaps,submitted){
  const p=r.observation,plan=r.plan,a=plan?.assigned
  const who=!a?dgText('未担当'):(a.agent?'AI '+a.agent+dgText('（委任元 ')+a.name+'）':dgText('人間 ')+a.name)
  const order=plan?.rank?dgText('順序 ')+plan.rank:dgText('順序未定')
  card.append(node('div',order+' ／ '+who+(a?.stopped?dgText(' ・ 停止済み'):'')+(a&&!a.active?dgText(' ・ 権限失効'):'')))
  if(a&&!a.stopped){
    if(a.paths?.length){
      const files=node('details','','pullPaths')
      const shared=overlaps(r,a.paths)
      files.append(node('summary',dgText('変更予定 ')+a.paths.length+dgText('件（担当者の申告）')+
        (shared.length?' ／ '+shared.length+dgText('件のPRと重複'):'')))
      for(const {other,shared:paths} of shared)
        files.append(node('div','PR #'+other.link.reference+dgText(' と重複　')+paths.join('、'),'pullOverlap'))
      for(const path of a.paths)files.append(node('div',path))
      card.append(files)
    }else card.append(node('div',dgText('変更予定ファイルは未登録')))
  }
  if(plan?.after)card.append(node('div',dgText('先行 PR #')+plan.after.split('/').pop()+(plan.waiting?dgText(' の統合待ち'):dgText(' 統合済み'))))
  if(plan?.retargeted&&p)card.append(node('div',dgText('統合先が変更されました。順序を見直してください。')))
  if(a?.changed)card.append(node('div',dgText('引継ぎ先の確認が必要です。担当者が最新の状態で停止を確認してください。')))
  if(!writable||!p)return
  const active=['open','draft'].includes(p.state)
  const reason=node('input','')
  reason.type='text'
  reason.maxLength=300
  reason.placeholder=dgText('例　DB移行を先に適用するため')
  const update=change=>run(async()=>{
    await api(gitPath()+'/'+r.issue+'/plan','PUT',{url:r.link.url,poll:r.poll,revision:plan?.revision??0,reason:reason.value.trim(),...change})
    await loadPullQueue()
    return 'PR #'+r.link.reference+dgText(' の計画を更新しました。')
  })
  const controls=node('details','','pullEdit')
  controls.append(node('summary',dgText('担当・統合順')))
  const field=(label,input)=>{
    const wrap=node('label',label)
    wrap.append(input)
    controls.append(wrap)
  }
  if(a?.mine&&(!a.stopped||a.changed)){
    const clean=node('input','')
    clean.type='checkbox'
    const stop=button(dgText('停止を記録'),()=>update({action:'stop',clean:clean.checked}))
    stop.disabled=true
    clean.onchange=()=>{stop.disabled=!clean.checked}
    field(dgText('書き込みを停止し、未保存・未送信の変更がないことを確認した'),clean)
    controls.append(stop)
    if(active&&!a.changed&&!a.stopped)plannedChanges(controls,r,overlaps,submitted,null,update)
  }
  if(active&&(!a||a.stopped&&!a.changed)&&p.headRepository){
    const worker=node('select','')
    worker.add(new Option(dgText('自分（人間）'),''))
    for(const name of settings.builders)worker.add(new Option('AI '+name,name))
    field(dgText('担当する主体'),worker)
    plannedChanges(controls,r,overlaps,submitted,worker,update)
  }
  if(active&&settings.canOrder){
    const priority=node('input',''),after=node('select','')
    priority.type='number'
    priority.min=1
    priority.max=9999
    priority.value=plan?.rank??''
    field(dgText('統合順（1〜9999、小さい順）'),priority)
    after.add(new Option(dgText('指定なし'),''))
    for(const other of new Map(rows.map(x=>[x.link.url,x])).values()){
      if(other.link.url===r.link.url||other.link.repository!==r.link.repository||
        other.observation?.target.branch!==p.target.branch||!other.plan?.rank||other.reason==='withdrawn')continue
      after.add(new Option(dgText('順序 ')+other.plan.rank+' ／ PR #'+other.link.reference,other.link.url))
    }
    if(plan?.after&&!Array.from(after.options).some(x=>x.value===plan.after))
      after.add(new Option(dgText('要確認 ／ PR #')+plan.after.split('/').pop(),plan.after))
    after.value=plan?.after||''
    field(dgText('先行PR（順序が小さいPRのみ）'),after)
    controls.append(button(dgText('統合順を保存'),()=>{
      if(priority.reportValidity())update({action:'order',rank:priority.value?Number(priority.value):null,after:after.value||null})
    }))
  }
  if(controls.children.length>1){
    const label=node('label',dgText('次の操作の理由（任意・関連課題のタイムラインに記録）'))
    label.append(reason)
    controls.children[0].after(label)
    card.append(controls)
  }
}
el('pullQueue').ontoggle=()=>{if(el('pullQueue').open)loadPullQueue()}
el('reloadPulls').onclick=loadPullQueue
const gitPath=()=>'/'+selected+'/github'
function resetGit(){
  resetPullQueue()
  gitSettings=null
  el('gitUrl').value=''
  el('gitImport').hidden=true
  el('gitImport').open=false
  el('gitSetup').textContent=''
  drawGit()
}
async function initGit(){
  el('gitImport').hidden=false
  el('gitImportForm').hidden=true
  try{
    gitSettings=await api(gitPath())
    const list=gitSettings.repositories
    el('gitSetup').textContent=list.length?dgText('許可済み ／ ')+list.join('、'):
      dgText('未設定です。管理者がリポジトリを許可すると取り込めます。プロジェクト ID ／ ')+selected
    el('gitImportForm').hidden=!list.length
  }catch(error){el('gitSetup').textContent=error.message}
}
function drawGit(data){
  const panel=el('gitPanel'),box=el('gitLinks'),delivery=el('gitDelivery')
  progressGeneration++
  el('gitProgress').replaceChildren()
  box.replaceChildren()
  delivery.replaceChildren()
  el('gitRef').value=''
  el('gitText').textContent=''
  el('gitSource').open=false
  panel.open=false
  const edit=writable && gitSettings?.repositories.length
  panel.hidden=!data
  if(panel.hidden)return
  const pulls=data.links.filter(link=>link.kind==='pull').length
  if(pulls&&(writable||boardRoles.includes('approve')))loadIssuePullProgress()
  el('gitCount').textContent=dgText('コード変更 ／ PR ')+pulls+dgText(' 件 ・ 関連リンク計 ')+data.links.length+dgText(' 件')
  if(!data.links.length)box.append(node('p',edit?dgText('下の欄から PR やコミットを関連付けられます。'):
    writable?dgText('関連リンクはありません。GitHub の接続設定と許可リポジトリを確認してください。'):dgText('関連リンクはありません。')))
  el('gitAttach').hidden=!edit
  el('gitSource').hidden=!data.source
  if(data.source)el('gitText').textContent=data.source.title+'\n\n'+(data.source.body||'')
  for(const link of data.links){
    const line=node('div','','line')
    const a=node('a',link.repository+' ／ '+({pull:'PR #',issues:'Issue #',commit:dgText('コミット ')})[link.kind]+link.reference+' ↗')
    a.href=link.url
    a.target='_blank'
    a.rel='noopener noreferrer'
    line.append(a)
    box.append(line)

    const allowed=edit && gitSettings.repositories.some(x=>x.toLowerCase()===link.repository)
    if(link.kind==='pull'){
      const diff=node('a',dgText('差分を見る ↗'))
      diff.href=link.url+'/files'
      diff.target='_blank'
      diff.rel='noopener noreferrer'
      line.append(diff)
      if(allowed)pullControls(box,line,link)
      else line.append(node('span',dgText('状態未確認')))
    }
    if(link.kind!=='issues')continue
    if(allowed)line.append(button(dgText('原文を再取得'),()=>run(()=>importGit(link.url,current.id))))
    if(data.delivery){
      const names={pending:dgText('送信結果の確認待ち'),failed:dgText('送信前に中止'),unknown:dgText('送信結果不明。GitHub で確認してください'),sent:dgText('投稿済み')}
      delivery.append(node('p',dgText('追跡コメント ／ ')+names[data.delivery.state]+' ／ '+localDate(data.delivery.at)))
      if(data.delivery.state!=='failed')continue
    }
    if(allowed && gitSettings.canPost){
      const message=gitSettings.message
      delivery.append(node('p',dgText('外部投稿先 ／ ')+link.url),node('blockquote',message),
        button(dgText('定型コメントの投稿を確認'),()=>run(async()=>{
          if(!confirm(link.url+dgText(' に次のコメントを投稿しますか？\n\n')+message+dgText('\n\nこの課題からの投稿は一度だけです。')))return
          try{
            await api(gitPath()+'/'+current.id+'/comment','POST',{url:link.url,revision:current.revision,message,approved:true})
          }finally{await refreshGit()}
          return dgText('GitHub に追跡コメントを投稿しました。')
        })))
    }
  }
}
function pullControls(box,line,link){
  const path=gitPath()+'/'+current.id+'/pull'
  const result=node('div',dgText('「PRを照合」で GitHub から最新の状態を取得します。'),'pullResult')
  result.setAttribute('role','status')
  let previous
  const check=button(dgText('PRを照合'),async()=>{
    resetPullQueue()
    check.disabled=true
    result.textContent=dgText('GitHub に照合中…')
    try{
      const p=await api(path,'POST',{url:link.url})
      const label={open:dgText('未統合'),draft:dgText('下書き'),withdrawn:dgText('未統合で終了'),merged:dgText('統合済み')}
      const changed=previous && ['target','head'].some(k=>previous[k].sha!==p[k].sha||previous[k].branch!==p[k].branch)
      const note=previous&&previous.id!==p.id?dgText('PR の識別子が変わりました。関連付けを確認してください。'):
        changed?dgText('前回からコミットまたはブランチが変更されました。再検証が必要です。'):
        dgText('要件適合チェック・統合許可は含みません。')
      result.replaceChildren(node('strong',label[p.state]+' ／ '+localDate(p.checkedAt)+dgText(' 時点')))
      for(const [key,title] of [['target',dgText('統合先')],['head',dgText('提案側')]]){
        const row=node('div',title+'　')
        row.append(node('bdi',p[key].branch),node('code',p[key].sha))
        result.append(row)
      }
      if(p.tree)result.append(node('div',dgText('統合候補のツリー')),node('code',p.tree))
      else if(p.state==='open')result.append(node('div',dgText('統合候補のツリーは未確認です。')))
      if(p.mergedCommit)result.append(node('div',dgText('統合コミット')),node('code',p.mergedCommit))
      if(p.mergedTree)result.append(node('div',dgText('統合後のツリー')),node('code',p.mergedTree))
      addSubmittedFiles(result,p)
      result.append(node('div',note))
      previous=p
    }catch{
      result.textContent=dgText('未確認。GitHub の接続・権限と PR の URL を確認して再照合してください。')
    }finally{
      check.disabled=false
      check.textContent=dgText('再照合')
      if(check.isConnected)loadIssuePullProgress()
    }
  })
  check.type='button'
  line.append(check)
  box.append(result)
}
async function refreshGit(){
  resetPullQueue()
  const detail=await api(issueRoot()+'/'+current.id)
  drawGit(detail.gitHub)
  el('gitPanel').open=true
}
async function importGit(url,issue){
  if(!issue&&!discardDraft())return
  const result=await api(gitPath(),'POST',{url,issue})
  if(issue)await refreshGit()
  else{
    await loadRefs()
    await openReport(result.issue)
    el('gitPanel').open=true
    el('gitUrl').value=''
  }
  return result.created?dgText('課題を取り込みました。'):result.exists?dgText('既存の課題を維持しました。'):dgText('リンクを追加しました。')
}
el('gitFetch').onclick=()=>run(()=>importGit(el('gitUrl').value.trim()))
el('gitAdd').onclick=()=>run(()=>importGit(el('gitRef').value.trim(),current.id))
