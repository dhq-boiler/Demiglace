'use strict'
let states = {open:dgText('未対応'),working:dgText('対応中'),review:dgText('確認待ち'),done:dgText('完了')}
const priorities = {urgent:dgText('緊急'),high:dgText('高'),normal:dgText('通常'),low:dgText('低')}
const issueTypes = {bug:dgText('不具合'),feature:dgText('機能要求'),improvement:dgText('改善'),task:dgText('作業')}
const actions = {authorize:dgText('承認して次へ'),step:dgText('状態変更'),recheck:dgText('要件適合チェック依頼'),rechecked:dgText('要件適合チェックの回答'),improvement:dgText('改善依頼'),workStop:dgText('作業委託を停止'),recovery:dgText('AWS試験環境'),regression:dgText('再発候補'),start:dgText('対応開始'),investigated:dgText('調査終了'),review:dgText('確認依頼'),return:dgText('差し戻し'),
  complete:dgText('確認して完了'),reopen:dgText('再開'),duplicate:dgText('重複'),unneeded:dgText('修正不要'),unreproducible:dgText('再現困難'),assigned:dgText('担当変更')}
let boardRoles=[], kanban=false, moving, moveAssignment, receipt=0, cursor, inboxVersion=0
function options(id,values){
  el(id).replaceChildren(new Option(dgText('すべて'),''),...Object.entries(values).map(([key,label])=>new Option(label,key)))
}
function statusChoices(){
  const label=dgText('未完了')
  return {unfinished:Object.values(states).includes(label)?dgText('未完了（終了状態を除く）'):label,...states}
}
options('statusFilter',statusChoices())
options('priorityFilter',priorities)
options('typeFilter',issueTypes)
const filters = ['query','statusFilter','ownerFilter','priorityFilter','typeFilter','tagFilter']
function clearBoard(){
  inboxVersion++
  resetIssueFlow()
  boardRoles=[]
  moving = moveAssignment = null
  el('move').close()
  for(const id of ['notices','results','workflow','ownerFilter','matches']) el(id).replaceChildren()
  el('inbox').open=false
  receipt=0
  el('inbox').dataset.unread='0'
  el('bell').textContent=dgText('通知')
  filters.forEach(id=>el(id).value='')
}
function node(tag,text,cls=''){
  const n=document.createElement(tag)
  n.className=cls
  n.textContent=text
  return n
}
function allowed(state,transfer,stage){
  if(state==='review'&&issueFlow.reviewStages?.enabled){
    if(!stage?.reviewer||stage.reviewer!==flowViewer||!boardRoles.includes('approve'))return []
    return ['complete','return']
  }
  const gate=issueFlow.nodes.find(n=>n.id===state)?.approver
  if(gate&&gate!==flowViewer)return []
  const list=issueFlow.edges.filter(e=>e.from===state&&boardRoles.includes(flowRole(e)))
    .map(e=>flowAction(e)).sort((a,b)=>Number(a==='return')-Number(b==='return'))
  if(boardRoles.includes('run')&&state==='working')list.push('investigated')
  if(!gate&&!isEnd(issueFlow,state)&&boardRoles.includes('approve'))list.push('unneeded','duplicate','unreproducible')
  if(state==='review'&&transfer&&[transfer.implementer,transfer.coordinator].includes(flowViewer))
    return list.filter(action=>action==='return')
  return list
}
function moveButton(x,preferred){
  const options=allowed(x.state,x.reviewTransfer,x.reviewStage)
  const caption=options.includes('authorize')?dgText('承認・差し戻し'):options.length===1?flowCaption(x.state,options[0]):x.state==='review'?dgText('完了・差し戻し'):dgText('状態変更')
  const b=button(caption,()=>{
    if(current?.id===x.id && dirty){
      showError(dgText('先に編集中の課題を保存してください。'),b)
      return
    }
    moving=x
    moveAssignment=x.fields?{requirement:assignmentGuide?.requirement,handoffRevision:assignmentGuide?.current?.revision}:listAssignment
    el('moveHeading').textContent='#'+x.number+'　'+(x.title??x.fields.title)
    el('reason').value=''
    el('action').replaceChildren(...allowed(x.state,x.reviewTransfer,x.reviewStage).map(a=>new Option(flowCaption(x.state,a),a)))
    if(preferred)el("action").value=preferred
    explain()
    el('move').showModal()
  })
  b.type='button'
  b.setAttribute('aria-label','#'+x.number+dgText(' の状態変更　')+caption)
  return b
}
function explain(){
  const action=el('action').value
  const edge=flowRoute(moving.state,action)
  const required=edge?flowReason(edge):action!=='investigated'
  el('reasonBox').hidden=!required
  el('reason').required=required
  el('explanation').textContent=edge?
    (action==='authorize'?dgText('承認理由を記録し、'):'')+'「'+states[edge.to]+dgText('」に変更します。')+
    (edge.to==='done'?dgText('人による確認内容を残します。'):isEnd(issueFlow,edge.to)?dgText('修正確認としては扱いません。'):''):
    action==='investigated'?dgText('調査終了を通知します。状態は変わりません。'):dgText('理由を記録して終了します。修正確認としては扱いません。')
  const gate=edge&&edge.to===triageState
  const blocked=gate&&(moving.fields&&moving.id===current?.id?needsInitialTags:moving.classified===false)
  el('applyMove').disabled=!!blocked
  if(blocked)el('explanation').textContent=dgText('トリアージ担当者が初回のタグを保存してから、この状態に変更してください。')
  else if(gate&&!moving.fields&&moving.classified==null&&!moving.tags?.length)
    el('explanation').textContent+=' '+dgText('この状態に進むには初回のタグ付けが必要です。')
  if(!blocked&&moveAssignment?.requirement?.enabled&&edge&&edge.to!=='open'&&!moving.reviewTransfer&&
      (edge.to==='working'||!(moving.fields||moving).assignee))
    el('explanation').textContent+=' '+dgText('担当者が必須です。担当表で一意に決まる場合は、状態と担当を一緒に更新します。')
  if(moving.reviewTransfer&&['return','reopen'].includes(action)){
    el('explanation').textContent+=' '+dgText('担当は次の実装責任者に戻ります。')+' '+implementerLabel(moving.reviewTransfer)
  }
  if(edge&&moving.fields&&moving.id===current?.id&&!moving.reviewTransfer){
    const rule=assignmentGuide?.current.moves?.find(e=>e.type===moving.fields.type&&e.state===moving.state&&
      e.nextState===edge.to&&e.from===ownerValue(moving.fields.assignee,moving.fields.agentName))
    if(rule)el('explanation').textContent+=' '+(assignmentGuide.stale?dgText('構成の変更により経路は保留中です。管理者の再確認が必要です。'):
      dgText('状態変更時の担当　')+handoffName(assignmentGuide,rule.to))
  }
  if(action==='review'&&moving.state==='working'&&moving.fields&&moving.id===current?.id&&
    reviewHandoffTarget(assignmentGuide,moving.fields.type,ownerValue(moving.fields.assignee,moving.fields.agentName))){
    el('explanation').textContent+=' '+dgText('現在の担当はPMOへ移り、これまでの担当を実装責任者として記録します。')
    if(assignmentGuide.current.startReview)el('explanation').textContent+=' '+dgText('PMO審査が事前登録されていれば開始します。')
  }
}
el('action').onchange=explain
el('cancelMove').onclick=()=>el('move').close()
el('transition').onsubmit=event=>{
  event.preventDefault()
  if(el('applyMove').disabled)return
  const x=moving, plan=moveAssignment, action=el('action').value
  const reason=el('reason').required ? el('reason').value.trim() : null
  if(reason===''){el('reason').focus();return}
  el('move').close()
  run(async()=>{
    const next=await api(issueRoot()+'/'+x.id+'/transition','POST',{revision:x.revision,action,reason,flowRevision:issueFlow.revision,reviewId:x.reviewStage?.id,
      requirementRevision:plan?.requirement?.revision,handoffRevision:plan?.handoffRevision})
    await loadRefs()
    if(current?.id===x.id){
      await openReport(next.id,true,false)
    }
    await loadInbox()
    return '#'+next.number+'　'+flowCaption(x.state,action)+dgText('を記録しました。現在は「')+states[next.state]+dgText('」です。')
  })
}
function resolutionLabel(x){return x.resolution==='accepted'?dgText('PMO受入れ'):x.resolution==='verified'?dgText('証跡比較で承認'):x.resolution==='complete'?dgText('手動確認'):actions[x.resolution]}
function reviewReasonText(value){
  const match=/^要件適合チェック 第(\d+)回 ／ (.+)$/.exec(value)
  if(!match)return value
  return dgText('要件適合チェック 第{n}回').replace('{n}',match[1])+' ／ '+match[2].split(' ').map(dgText).join(' ')
}
function statusLabel(x){
  return (states[shownState(x)]||dgText(reviewStates[shownState(x)]||x.state))+(x.resolution&&x.resolution!=='closed'?' ・ '+resolutionLabel(x):'')
}
let reviewTimer
function reviewChecklist(request,legacy,path,captureKeys){
  if(!request.criteria&&legacy?.length){
    const section=node('section','','reviewChecks')
    const list=node('ul')
    for(const check of legacy){
      const item=node('li')
      item.append(node('span',dgText('✓ 記録あり'),'checkStatus'),node('span',check.label))
      list.append(item)
    }
    section.append(node('strong',dgText('旧報告の確認項目（参考）')),
      node('p',dgText('当時のテスト記録を表示しています。項目ごとの司法判定は記録されていません。')),list)
    return section
  }
  const plan=request.criteria
  if(!plan?.length)return node('p',dgText('旧形式の依頼のため、要件別の記録はありません。'))
  const findings=request.response?.findings||[]
  const section=node('section','','reviewChecks')
  const list=node('ul')
  const states={pass:dgText('✓ 充足'),fail:dgText('× 未達'),inconclusive:dgText('− 未確認')}
  let passed=0,failed=0
  for(const [i,criterion] of plan.entries()){
    const label=criterion.key==='assessment'?dgText(criterion.label):criterion.label
    const row=findings[i]?.key===criterion.key?findings[i]:null
    const status=row?.status||'inconclusive'
    if(status==='pass')passed++
    if(status==='fail')failed++
    const item=node('li')
    item.append(node('span',states[status],'checkStatus '+status))
    if(row){
      const evidence=document.createElement('details')
      evidence.append(node('summary',label),node('p',row.evidence))
      if(path && criterion.key!=='assessment')reviewCapture(evidence,request,path,i,captureKeys)
      item.append(evidence)
    }else item.append(node('span',label))
    list.append(item)
  }
  section.append(node('strong',dgText('要件チェックリスト　')+passed+' / '+plan.length+dgText(' 充足')),
    node('p',dgText('未達 {0} 件　未確認 {1} 件').replace('{0}',failed).replace('{1}',plan.length-passed-failed)+
      (findings.length?dgText('　各項目を開くと根拠を確認できます。'):dgText('　全項目の充足が合格条件です。'))),list)
  return section
}

function sampleDecision(step){
  const action=step==='ready'?'complete':'return'
  if(!['ready','missing'].includes(step)||!allowed(current.state,current.reviewTransfer,current.reviewStage).includes(action))return
  const move=moveButton(current,action)
  move.textContent=action==='return'?dgText('理由を添えて差し戻す'):dgText('受け入れを判断')
  move.setAttribute('aria-label',move.textContent)
  move.className='primary'
  return move
}
function showSampleGuide(step){
  const guide=el('sampleGuide')
  guide.hidden=true
  guide.replaceChildren()
  if(!step||!current)return
  const steps={
    opened:[dgText('1 / 4　起票'),dgText('3項目を読んで、端末で実装報告に進んでください。')],
    submitted:[dgText('2 / 4　実装報告'),dgText('タイムラインで実装報告を確認し、端末から別の担当に検証を依頼してください。')],
    missing:[dgText('3 / 4　再接続の証拠が不足'),dgText('2件は充足。3件目の根拠を開き、足りない試験を理由に書いて差し戻してください。')],
    retry:[dgText('3 / 4　差し戻し済み'),dgText('端末で次のコマンドを実行して、このページを再読み込みしてください。')],
    ready:[dgText('4 / 4　受け入れ判断'),dgText('全3件に根拠が揃いました。再接続の結果を読み、受け入れる場合は理由を添えて完了してください。')],
    finished:[dgText('4 / 4　演習完了'),dgText('タイムラインで最初の未確認から完了までを振り返れます。')],
    changed:[dgText('演習の手順を確認'),dgText('演習と異なる状態です。復旧手順を参照してください。')]
  }
  const [label,hint]=steps[step]||steps.changed
  const controls=node('div','','line')
  guide.append(node('small',dgText('ローカル演習 · メモの重複保存')),node('strong',label),node('p',hint),controls,
    node('small',dgText('合成データと別アカウントの検証スクリプトを使用。外部AIには接続しません。')))
  if(['opened','submitted','retry'].includes(step))controls.append(node('code','python ops/demo.py next'))
  if(step==='changed')controls.append(node('code','docs/local-demo.md'))
  if(step==='missing'||step==='ready'){
    const read=button(dgText('根拠を読む'),()=>{
      showPage('reportTop')
      moveFocus(el('rechecks'))
    })
    read.type='button'
    controls.append(read)
    const move=sampleDecision(step)
    if(move)controls.append(move)
  }
  const history=node('a',dgText('タイムライン'))
  history.href=projectPath('comments')
  history.onclick=e=>{e.preventDefault();showPage('comments');moveFocus(el('comments'))}
  controls.append(history)
  guide.dataset.step=step
  guide.hidden=false
}

async function refreshRechecks(sequence){
  clearTimeout(reviewTimer)
  const box=el('rechecks')
  box.classList.remove('reviewHintOnly')
  workspaceDisplay.govern(true)
  showSampleGuide(null)
  box.replaceChildren()
  box.hidden=true
  if(!current)return
  const path=issueRoot()+'/'+current.id+'/rechecks'
  const render=data=>{
    if(!current||path!==issueRoot()+'/'+current.id+'/rechecks')return
    const {request:r,state,total,eligible,entries,revision}=data
    workspaceDisplay.govern(data.governed!==false)
    box.classList.toggle('reviewHintOnly',state==='none'&&!r&&!total&&!eligible&&!data.sampleStep&&!data.reviewStage?.reviewer&&
      !data.canTake&&!data.canRelease&&!data.transferBlocked&&!data.waitingFor&&!data.governed&&
      !allowed(current.state).includes('review')&&current.state==='open')
    if(data.sampleStep&&revision===current.revision&&(!r||r.sequence===total))showSampleGuide(data.sampleStep)
    box.hidden=false
    clearTimeout(reviewTimer)
    const labels={returned:dgText('理由付きで差し戻しました'),none:dgText('未依頼'),pending:data.automatic?dgText('自動チェック待ち'):dgText('回答待ち'),running:dgText('独立したAIが検証中'),expired:dgText('時間切れ・再依頼可能'),answered:dgText('回答あり'),outdated:dgText('旧版・条件変更あり'),cancelled:dgText('取消済み'),accepted:dgText('PMO受入れ完了')}
    const controls=node('div','','line')
    const status=data.reviewStage?.reviewer?dgText('レビュー担当　')+data.reviewStage.name:data.waitingFor?dgText('先行課題 #')+data.waitingFor+dgText(' の解決待ち'):labels[state]
    box.replaceChildren(node('strong',dgText('要件適合チェック　')+status),controls)
    const add=(text,fn,style='')=>{
      const b=button(text,()=>run(fn),style)
      b.type='button'
      controls.append(b)
    }
    const change=async action=>{
      if(dirty||el('note').value||el('file').value)throw Error(dgText('先に編集中の課題やコメント、添付を保存してください。'))
      if(current.revision!==revision)throw Error(dgText('課題を開き直してください。'))
      if(action==='request'&&data.waitingFor&&!confirm(dgText('参考チェックを依頼すると、現在の回答によるPMOの自動完了は止まります。依頼しますか？')))return
      const id=current.id
      const result=await api(path,'POST',{action,revision,entries,sequence:total,reviewId:data.reviewStage?.id})
      if(current?.id!==id||path!==issueRoot()+'/'+id+'/rechecks')return
      if(action==='take'||action==='release'||result.revision!==revision){
        await loadRefs()
        if(current?.id===id)await openReport(id,true,false)
      }else render(result)
      moveFocus(box)
      if(action==='take')return dgText('レビューを引き受けました。内容を確認し、完了または差し戻しを選んでください。')
      if(action==='release')return dgText('レビューの引受けを解除しました。')
      return action==='request'?dgText('チェック依頼を登録しました。検証担当からの回答をお待ちください。'):dgText('依頼を取り消しました。')
    }
    if(data.canTake)add(dgText('レビューを引き受ける'),()=>change('take'),'primary takeReview')
    if(data.canRelease)add(dgText('引受けを解除する'),()=>change('release'),'releaseReview')
    if(data.reviewStage?.reviewer){
      if(data.canRelease)box.append(node('p',dgText('課題の状態変更から、完了または差し戻しを選べます。')))
      if(!total)return
    }else if((!eligible||!data.canRequest)&&state!=='accepted'){
      const hint=data.assigneeBlocked?dgText('有効な担当者を設定してからレビューを依頼してください。'):
        data.transferBlocked?postScope.reason('外部AIへの送信は未承認'):data.stopped?dgText('緊急停止中のため要件適合チェックの受付を停止しています。'):
        data.governed?dgText('この課題は割り当て済みの司法担当が検証します。'):
        !data.canRequest?dgText('チェックの依頼には課題の編集権限が必要です。'):
        isEnd(issueFlow,current.state)?dgText('終了した課題です。チェックには確認待ちへの遷移が必要です。'):
        current.state==='open'?dgText('対応開始後、確認待ちにすると要件適合チェックを依頼できます。'):
        dgText('確認待ちにすると「要件適合チェックを依頼」が表示されます。')
      const explanation=node('p',hint)
      box.append(explanation)
      if(data.transferBlocked)postScope.reviewPermission(explanation,false,data.transferRestriction)
      if(!data.sampleStep&&!data.governed&&writable&&data.canRequest&&allowed(current.state).includes('review')){
        const prepare=moveButton(current,'review')
        prepare.textContent=states.review+dgText('に進む')
        prepare.setAttribute('aria-label',prepare.textContent)
        controls.append(prepare)
      }
      if(!total)return
    }
    if(r){
      box.append(node('p',dgText('第')+r.sequence+dgText('回 ／ 課題版 ')+r.revision+' ／ '+r.name+dgText(' が依頼　')+new Date(r.requested).toLocaleString(dgPreferences.locale)))
      if(r.acceptance){
        const result={accepted:dgText('全項目の充足と検証ログを確認して完了'),fail:dgText('未達の項目があります'),inconclusive:dgText('証拠が不足しているか、検証対象が一致しません'),
          dependency:data.waitingFor?dgText('全項目の充足と検証ログを確認済み'):dgText('先行課題で保留した回答です。この回答では自動完了しません。'),
          improvement:dgText('未解決の改善依頼があります'),workflow_review:dgText('状態遷移の確認が必要です')}
        const note=r.result?result[r.result.state]||dgText('完了条件を確認できません'):state==='pending'||state==='running'?
          dgText('司法AIが検証し、PMOが証拠と完了条件を確認します。'):dgText('この依頼では自動完了しません。')
        box.append(node('strong',dgText('通常課題の受入れ ／ ')+note),node('p',dgText('憲法 第')+r.acceptance.charter+dgText('版 ／ 状態遷移図 第')+r.acceptance.flow+dgText('版')))
        if(data.waitingFor){
          const hint=node('p',dgText('再依頼は不要です。先行課題が解決すると、PMOが証拠と完了条件を再確認します。'),'acceptanceWait')
          hint.setAttribute('role','status')
          box.append(hint)
        }
      }
      const a=r.response
      if(a){
        const outcome={pass:dgText('テスト範囲で充足'),fail:dgText('未達'),inconclusive:dgText('証拠不足')}
        const proof=document.createElement('details')
        proof.append(node('summary',dgText('要件適合チェックの報告と証拠のハッシュ')),node('p',a.report),
          node('small',dgText('成果物 SHA-256　')+a.artifact+dgText(' ／ 報告 SHA-256　')+a.digest))
        box.append(node('strong',outcome[a.outcome]+'　'+a.account+' ／ '+a.model),reviewChecklist(r,data.legacyChecks,path,data.captureKeys),proof)
      }else if(state!=='cancelled')box.append(reviewChecklist(r))
      if(r.sequence>1)add(dgText('前の依頼'),()=>refreshRechecks(r.sequence-1))
      if(r.sequence<total)add(dgText('次の依頼'),()=>refreshRechecks(r.sequence+1))
    }
    if(eligible&&(!r||r.sequence===total)){
      if(state==='pending'||state==='running'||data.waitingFor){
        if(data.automatic){
          const poll=async()=>{
            if(!current||path!==issueRoot()+'/'+current.id+'/rechecks'||box.hidden||!controls.isConnected)return
            if(!busy&&!document.hidden){
              try{
                const next=await api(path)
                if(!controls.isConnected||busy)return
                if((['accepted','returned'].includes(next.state)&&current.revision!==next.revision||
                  next.reviewStage?.id!==current.reviewStage?.id)&&!dirty&&!recipeDirty&&!el('note').value&&!el('file').value){
                  const id=current.id
                  await loadRefs()
                  if(current?.id===id&&controls.isConnected&&!dirty&&!el('note').value&&!el('file').value)await openReport(id,true,false)
                  return
                }
                if(next.state!==state||next.total!==total||(!data.waitingFor&&next.online!==data.online)||next.waitingFor!==data.waitingFor){
                  const focused=box.contains(document.activeElement)
                  render(next)
                  if(focused)moveFocus(box)
                  return
                }
              }catch{if(!current)return}
            }
            reviewTimer=setTimeout(poll,10000)
          }
          reviewTimer=setTimeout(poll,10000)
        }
      }
      if(state==='pending'||state==='running'){
        box.append(node('small',dgText('依頼 ID　')+r.id+dgText(' ／ 課題 ID　')+current.id))
        add(dgText('回答を確認'),()=>refreshRechecks())
        add(dgText('依頼票を保存'),()=>{
          const link=document.createElement('a')
          const data={project:selected,issue:current.id,requestId:r.id,revision:r.revision,requested:r.requested}
          link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
          link.download='review-'+r.id+'.json'
          link.click()
          setTimeout(()=>URL.revokeObjectURL(link.href),30000)
          return dgText('担当者への引き渡し用に、本文と認証情報を含まない依頼票を保存しました。')
        })
        if(data.canCancel && (writable || boardRoles.includes('manage')))add(dgText('依頼を取り消す'),()=>change('cancel'))
      }else if(!data.sampleStep&&writable && data.canRequest)add(r?.acceptance?dgText('参考チェックを依頼'):total?dgText('要件適合チェックを再依頼'):dgText('要件適合チェックを依頼'),()=>change('request'),data.waitingFor?'':'primary')
    }
    if(data.sampleStep&&r?.sequence===total&&revision===current.revision){
      const decision=sampleDecision(data.sampleStep)
      if(decision)box.append(decision)
    }
    if(data.waitingFor)box.append(controls)
    else if(data.automatic&&!data.stopped)box.append(node('p',data.online?dgText('検証AI 接続中。依頼順にこのPCでテストとCodexの検証を実行し、結果を自動登録します。'):dgText('検証AIの接続待ち。実行PCのログオン後に自動で処理します。')))
    if(!r?.acceptance&&!data.reviewStage?.reviewer)box.append(node('p',dgText('要件ごとに証拠を照合する参考チェックです。正式な合格判定や課題の完了は行いません。')))
  }
  render(await api(path+(sequence?'?sequence='+sequence:'')))
}
function showWorkflow(x){
  const box=el('workflow')
  box.replaceChildren()
  if(!x) return
  box.append(node('strong',statusLabel(x)))
  if(x.reviewStage?.reviewer)box.append(node('small',dgText('レビュー担当　')+x.reviewStage.name))
  if(approvalLocked(x.state)&&!x.reviewStage)box.append(node('small',dgText('承認中は編集できません。変更する場合は差し戻してください。')))
  if(allowed(x.state,x.reviewTransfer,x.reviewStage).length) box.append(moveButton(x))
  if(x.reviewTransfer)box.append(reviewTransferRoles(x.reviewTransfer,{...x.fields,assigneeName:persistedAssignee}))
  showReviewHandoff(box,x,assignmentGuide)
  if(x.reason) box.append(node('p',(x.resolution?dgText('終了理由・確認内容　'):dgText('変更理由　'))+reviewReasonText(x.reason)))
}
function detailButton(x){
  return button('#'+x.number+'　'+x.title,()=>run(async()=>{
    if(!discardDraft()) return
    await loadRefs()
    await openReport(x.id)
  }),'issueLink')
}
function card(x){
  const item=node('article','','ticket')
  item.dataset.issue=x.id
  item.dataset.state=x.state
  const meta=node('div','','metadata')
  const typeLabel=node('span',issueTypes[x.type],'ticketType')
  typeLabel.dataset.type=x.type
  typeLabel.prepend(workspaceIcon(x.type))
  meta.append(typeLabel,node('span',priorities[x.priority],x.priority))
  postScope.issueLevel(meta,x.id)
  if(issueFlow.nodes.some(n=>n.id===x.state&&n.approver===flowViewer&&flowViewer))meta.append(node('strong',dgText('あなたの承認待ち'),'myApproval'))
  if(!kanban) meta.append(node('strong',statusLabel(x)))
  else if(x.resolution&&x.resolution!=='closed') meta.append(node('strong',resolutionLabel(x)))
  const who=assignmentLabel(x)
  const title=node('div','','ticketTitle')
  title.append(detailButton({...x,title:issueLanguage.title(x)}))
  title.append(tagBadges(x.tags||[]))
  item.append(meta,title)
  const summary=node('small',(x.reviewTransfer?'':who)+(x.due?(x.reviewTransfer?dgText('期限　'):dgText(' ／ 期限 '))+x.due:''))
  if(x.estimateHours!=null || x.remainingHours!=null){
    const hours=n=>n==null?dgText('未入力'):n+dgText('時間')
    summary.append(node('span',dgText('見積 ')+hours(x.estimateHours)+dgText(' ／ 残 ')+hours(x.remainingHours),'issueHours'))
  }
  if(x.reviewTransfer){
    const assignment=node('div','','ticketAssignment')
    assignment.append(reviewTransferRoles(x.reviewTransfer,x))
    if(summary.hasChildNodes())assignment.append(summary)
    item.append(assignment)
  }else item.append(summary)
  return item
}
function rememberBoard(){
  const results=el('results'),focus=document.activeElement,scrolled=scrollY>0
  const positions=new Map()
  for(const card of results.querySelectorAll('.ticket')){
    const {top,bottom}=card.getBoundingClientRect()
    if(top<innerHeight&&bottom>0)positions.set(card.dataset.issue,top)
  }
  const counts=new Map([...results.querySelectorAll('.lane'),results].map(box=>
    [box.dataset.lane||'',box.querySelectorAll(':scope > .ticket').length]))
  return {counts,restore(){
    if(!focus.isConnected){
      const id=focus.closest('.ticket')?.dataset.issue
      const state=focus.dataset.state
      const lane=focus.closest('.lane')?.dataset.lane
      const target=id?results.querySelector('[data-issue="'+id+'"] .issueLink'):
        state!==undefined?el('statePicks').querySelector('[data-state="'+state+'"]'):
        (lane?results.querySelector('[data-lane="'+lane+'"]'):results)?.querySelector(':scope > button')
      ;(target||el('query')).focus({preventScroll:true})
    }
    for(const [id,top] of positions){
      const card=results.querySelector('[data-issue="'+id+'"]')
      if(card){
        if(scrolled)window.scrollBy(0,card.getBoundingClientRect().top-top)
        break
      }
    }
  }}
}
function addCards(box,issues,label,prior){
  const more=button('',()=>append(true))
  let offset=0
  function append(focus){
    const size=focus?40:Math.max(40,prior?.counts.get(box.dataset.lane||'')||0)
    const cards=issues.slice(offset,offset+size).map(card)
    offset+=cards.length
    more.remove()
    box.append(...cards)
    if(offset<issues.length){
      more.textContent=label+dgText('の続きを表示（残り')+(issues.length-offset)+dgText('件）')
      box.append(more)
    }
    if(focus)cards[0].querySelector('.issueLink').focus()
  }
  append(false)
}
function assignmentLabel(x){
  const account=x.assigneeName||dgText('元メンバー')
  return x.agentName?'AI　'+x.agentName+dgText('（責任者 ')+account+'）'+(x.agentActive===false?dgText('・登録無効'):''):
    x.assignee?dgText('人間　')+account:dgText('未割り当て')
}
function implementerLabel(transfer){
  return assignmentLabel({assignee:transfer.implementer,agentName:transfer.implementerAgent,assigneeName:transfer.implementerName})
}
function reviewTransferRoles(transfer,assignee){
  const roles=node('dl','','reviewTransferRoles')
  for(const [label,name] of [[dgText('現在の担当'),assignmentLabel(assignee)],[dgText('実装責任者'),implementerLabel(transfer)]]){
    const row=node('div')
    row.append(node('dt',label),node('dd',name))
    roles.append(row)
  }
  return roles
}
function drawBoard(prior){
  const chosen=el('ownerFilter').value
  const owners={none:dgText('未割り当て')}
  for(const x of refs) if(x.assignee) owners[ownerValue(x.assignee,x.agentName)]=assignmentLabel(x)
  if(prior&&chosen&&!Object.hasOwn(owners,chosen))owners[chosen]=el('ownerFilter').selectedOptions[0].text
  options('ownerFilter',owners)
  if(chosen && Object.hasOwn(owners,chosen)) el('ownerFilter').value=chosen
  render(prior)
  prior?.restore?.()
}
const normalize=s=>s.normalize('NFKC').toLowerCase()
function render(prior){
  const [q,state,owner,priority,type,tag]=filters.map(id=>el(id).value)
  const words=normalize(q.trim()).split(/\s+/)
  const shown=refs.filter(x=>{
    if(state==='unfinished'?isEnd(issueFlow,x.state):state&&state!==shownState(x))return false
    if(owner && owner!==(ownerValue(x.assignee,x.agentName)||'none') ||
       priority && priority!==x.priority || type && type!==x.type) return false
    if(tag && (tag==='none'?x.tags?.length:!x.tags?.includes(tag)))return false
    const text=normalize([states[shownState(x)],x.reviewStage?.name,...(x.tags||[]).map(id=>tagMap.get(id)?.label),x.title,issueLanguage.alternate(x),x.reporter,assignmentLabel(x),
      x.reviewTransfer?implementerLabel(x.reviewTransfer):'',x.targetVersion,x.milestone].join(' '))
    return words.every(w=>/^#?\d+$/.test(w) && w.replace('#','')===String(x.number) || text.includes(w))
  })
  el('matches').textContent=shown.length+' / '+refs.length+dgText(' 件')
  updateStatePicks(state)
  const box=el('results')
  box.className=kanban?'kanban':'records'
  box.replaceChildren()
  if(!shown.length){
    box.append(node('p',refs.length?dgText('条件に一致する課題はありません。'):dgText('課題はまだありません。')))
    return
  }
  if(!kanban){addCards(box,shown,dgText('一覧'),prior);return}
  for(const [key,label] of Object.entries(states)){
    if(state==='unfinished'&&isEnd(issueFlow,key))continue
    const lane=node('section','','lane '+key)
    const issues=shown.filter(x=>shownState(x)===key)
    lane.append(node('h3',label+'　'+issues.length))
    lane.dataset.lane=key
    if(reviewStates[key])lane.classList.add('review')
    if(prior)lane.style.animation='none'
    addCards(lane,issues,label,prior)
    box.append(lane)
  }
}
filters.forEach(id=>el(id).oninput=()=>render())
el('resetFilters').onclick=()=>{filters.forEach(id=>el(id).value='');render()}
function switchView(next){
  kanban=next
  el('listView').setAttribute('aria-pressed',String(!next))
  el('boardView').setAttribute('aria-pressed',String(next))
  render()
}
el('listView').onclick=()=>switchView(false)
el('boardView').onclick=()=>switchView(true)
function noticeMessage(n){
  if(n.action!=='recovery')return [n.action.startsWith('go:')?dgText('状態変更'):actions[n.action],n.by]
  const parts=n.by.split(' ／ ')
  const provider=parts[1]
  if(provider!=='azure'&&provider!=='gcp')return [actions.recovery,n.by]
  parts[0]=dgText(parts[0])
  const by=parts.join(' ／ ').replace(' ／ 試行 ',dgText(' ／ 試行 '))
  return [dgText('クラウド試験環境'),by]
}
async function loadInbox(before){
  const version=++inboxVersion
  const data=await api('/'+selected+'/notifications'+(before?'?before='+before:''))
  if(version!==inboxVersion) return
  receipt=data.total
  cursor=data.items.at(-1)?.seq
  el('inbox').dataset.unread=data.total-data.seen
  updateUnread()
  el('older').hidden=!data.more
  const list=el('notices')
  list.replaceChildren()
  for(const {seq,notice:n} of oldestFirst(data.items)){
    const x=refs.find(x=>x.id===n.issue)||{number:n.number,id:n.issue,title:dgText('詳細を表示')}
    if(n.action==='prReview'){
      row('notices',(seq>data.seen?dgText('未読　'):'')+dgText('レビュー依頼　PR #')+n.version+' ／ '+n.by+' ／ '+new Date(n.at).toLocaleString(dgPreferences.locale),
        dutyAccess(dutyRoles).pulls?prDesk.link(n.version,dgText('PR を開く')):detailButton(x))
      continue
    }
    const [action,by]=noticeMessage(n)
    row('notices',(seq>data.seen?dgText('未読　'):'')+action+(n.version?dgText(' ／ 手順 v')+n.version:'')+' ／ '+by+' ／ '+new Date(n.at).toLocaleString(dgPreferences.locale),detailButton(x))
  }
  if(!data.total) list.textContent=documentAlerts.noIssues
}
el('readAll').onclick=()=>run(()=>documentAlerts.markRead(true))
el('older').onclick=()=>run(()=>loadInbox(cursor))
el('latest').onclick=()=>run(async()=>{await documentAlerts.refresh(); await loadInbox()})
setInterval(async()=>{
  if(busy || document.hidden || !selected || el('issues').hidden || el('inbox').open || el('move').open) return
  try{await loadInbox()}catch{el('bell').textContent=dgText('通知を取得できません。更新してください。')}
},30000)
