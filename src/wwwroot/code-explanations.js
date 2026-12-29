'use strict'

function attachExplanation(host,before,changes,title,number){
  const read=number&&dutyRoles.some(r=>['read','write','approve','run'].includes(r))
  const section=node('details','','codeExplain'),body=node('div')
  const summary=node('summary',dgText('説明担当AI　発議 ')+number+dgText(' のコード解説'))
  const endpoint=docPath()+'/explanations'
  let generation=0
  const trace=documentTrace.report(before,changes,title,read&&dutyRoles.includes('write')?row=>{
    section.open=true
    load(null,row)
  }:null)
  if(trace)host.append(trace)
  if(!read)return
  section.append(summary,body)
  host.append(section)
  section.ontoggle=()=>{if(section.open&&!body.childElementCount)load()}

  async function load(index,row){
    const ticket=++generation
    body.replaceChildren(node('p',dgText('説明を読み込み中…')))
    try{
      const data=await api(endpoint+'?number='+number+(index?'&index='+index:''))
      if(ticket!==generation||!section.isConnected)return
      const visible=section.open&&page===host.closest('.projectDocument')?.id
      show(data,visible?row:null)
      if(visible&&row&&!docDialog.open)moveFocus(summary)
    }catch{
      if(ticket===generation)body.replaceChildren(node('p',dgText('説明を取得できません。権限と接続を確認してください。')),
        documentButton(dgText('再読み込み'),()=>load()))
    }
  }
  function show(data,row){
    const buttons=node('div','','line')
    const refresh=documentButton(dgText('説明を更新'),()=>load())
    buttons.append(refresh)
    body.replaceChildren(buttons)
    const message=node('p','','docMuted')
    message.setAttribute('role','status')
    body.append(message)
    if(!data.active)message.textContent=dgText('過去の発議です。この版の説明履歴のみ表示します。')
    else if(data.stopped)message.textContent=dgText('AIの受付が停止中です。')
    else if(!data.agent)message.textContent=dgText('管理者が「メンバー」で「コードの説明専用」を設定すると利用できます。')
    else if(data.waiting)message.textContent=dgText('発議 ')+data.waiting+dgText(' の回答待ちです。プロジェクトごとに1件ずつ受け付けます。')
    else if(data.canRequest&&dutyRoles.includes('write')){
      message.textContent=dgText('担当　')+data.agent+dgText('　目的とコードの抜粋を指定して依頼できます。')
      buttons.prepend(documentButton(dgText('コードの説明を依頼'),()=>compose(data),'primary'))
      if(row&&!docDialog.open)compose(data,row)
    }else message.textContent=dgText('課題の編集権限を持つ人が説明を依頼できます。')
    const item=data.item
    if(!item)return
    const state={answered:dgText('回答あり'),waiting:dgText('回答待ち'),canceled:dgText('取消済み'),stale:dgText('受付終了（期限・権限・版の変更または緊急停止）')}[item.status]
    const heading=node('div','','line')
    heading.append(node('strong',dgText('説明 ')+data.index+' / '+data.latest+'　'+state))
    if(data.index>1)heading.append(documentButton(dgText('前の説明'),()=>load(data.index-1)))
    if(data.index<data.latest)heading.append(documentButton(dgText('次の説明'),()=>load(data.index+1)))
    body.append(heading,node('small',item.name+dgText(' が依頼　')+localDate(item.at)+' ／ '+item.agent+
      (item.input.importance==='high'?dgText(' ／ 重要な変更'):dgText(' ／ 通常の変更'))),
      node('p',item.input.purpose),node('strong',item.input.source))
    if(item.status==='waiting'){
      body.append(node('p',dgText('依頼ID　')+item.id+dgText('　専用の実行器で処理後、説明を更新してください。有効期間は24時間です。')))
      if(data.canCancel)body.append(documentButton(dgText('説明依頼を取り消す'),async()=>{
        if(!confirm(dgText('回答の受付を取り消しますか？ 既に送信した内容は回収できません。')))return
        const ticket=++generation
        try{
          const saved=await api(endpoint+'/'+item.id+'/cancel','POST',{})
          if(ticket===generation&&section.isConnected)show(saved)
        }catch{if(ticket===generation)message.textContent=dgText('取消結果を確認できません。説明を更新してください。')}
      }))
    }
    renderExplanation(body,item)
  }
  function compose(data,row){
    const spec=row?.current.requirements?.[0]?.values
    const ref=row?.current.detailed?.[0]?.values.get('実装箇所・版')
    const initial=row?[row.id,spec?.get('要求'),spec?.get('受入れ基準')].filter(Boolean).join('\n'):''
    const purpose=documentArea(dgText('要求・確認したい振る舞い（2,000文字以内）'),initial,2000,3)
    const source=documentArea(dgText('実装の版と場所（コミット、ファイル、関数など300文字以内）'),ref&&ref!=='未記入'?ref:'',300,2)
    const code=documentArea(dgText('コードの抜粋（12,000文字以内）'),'',12000,7)
    const test=documentArea(dgText('テストの抜粋（任意・6,000文字以内）'),'',6000,4)
    test.lastChild.required=false
    const level=node('select'),label=node('label',dgText('変更の重要度'))
    level.append(new Option(dgText('通常　処理の流れと境界条件'),'normal'),new Option(dgText('重要　権限・課金・削除などの失敗経路も確認'),'high'))
    label.append(level)
    const confirmLabel=node('label'),check=node('input')
    check.type='checkbox'
    check.required=true
    confirmLabel.append(check,dgText('入力を共有でき、秘密情報・個人情報が含まれていないことを確認しました。'))
    const form=documentForm(dgText('発議 ')+number+dgText(' のコードを説明'),
      dgText('入力は履歴に保存され、課題閲覧者と説明担当 ')+data.agent+dgText(' に共有されます。実行時にモデルへ渡す範囲を確認してください。文書全体やリポジトリは自動送信しません。'),
      dgText('説明を依頼'),()=>api(endpoint,'POST',{number,version:data.version,latest:data.latest,directory:data.directory,controlRevision:data.controlRevision,
        importance:level.value,purpose:purpose.lastChild.value,source:source.lastChild.value,
        code:code.lastChild.value,test:test.lastChild.value}),saved=>{
          generation++
          section.open=true
          show(saved)
          moveFocus(summary)
        })
    form.append(label,purpose,source,code,test,confirmLabel)
    purpose.lastChild.focus()
  }
}

function renderExplanation(body,item){
  function excerpt(label,text){
    if(!text)return null
    const box=node('details','','explainSource'),pre=node('pre')
    box.append(node('summary',label),pre)
    box.ontoggle=()=>{
      if(!box.open||pre.childElementCount)return
      for(const [i,line] of text.split('\n').entries())pre.append(node('span',(i+1)+'  '+line))
    }
    function jump(n){
      box.open=true
      box.ontoggle()
      pre.querySelector('.selectedLine')?.classList.remove('selectedLine')
      const line=pre.children[n-1]
      line.classList.add('selectedLine')
      moveFocus(line)
    }
    return {box,link:n=>documentButton(label+' '+n+dgText('行目'),()=>jump(n))}
  }
  const code=excerpt(dgText('コード'),item.input.code),test=excerpt(dgText('テスト'),item.input.test)
  const result=item.result
  if(result){
    body.append(node('h4',dgText('AIによる説明　')+localDate(item.answered)),node('p',result.summary),
      node('p',dgText('未確認事項　')+result.limits,'docAlert'))
    const flow=node('ol','','explainFlow')
    for(const step of result.steps){
      const li=node('li')
      li.append(node('span',step.text),code.link(step.line))
      flow.append(li)
    }
    const quiz=node('details','','explainQuiz')
    quiz.append(node('summary',dgText('答えと反例を見る')),node('p',result.answer),node('strong',dgText('反例')),node('p',result.counterexample))
    if(test)quiz.append(test.link(result.testLine))
    body.append(flow,node('h4',dgText('理解を確かめる')),node('p',result.question),quiz,
      node('small',dgText('行番号は抜粋の先頭が1です。AIの説明は実行結果や承認を保証しません。')))
  }
  body.append(code.box)
  if(test)body.append(test.box)
}
