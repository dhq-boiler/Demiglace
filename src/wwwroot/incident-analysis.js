'use strict'
;(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const title=t('障害分析と再発防止','Analysis and prevention')
  const theories={
    latency:[t('応答の遅延','Slow responses'),t('遅延のないリクエストでも同じ障害が起きる','Also fails with normal latency'),t('失敗時刻の応答時間とタイムアウト設定を比較','Compare latency at failure with the timeout setting')],
    contention:[t('並行処理の競合','Concurrent requests contend'),t('単独処理でも同じ失敗が起きる','Also fails with a single request'),t('待機時間と同時実行数を確認','Inspect wait time and concurrency')],
    capacity:[t('空き容量の不足','Capacity pressure'),t('発生時の使用率に余裕がある','Ample capacity at the time of failure'),t('容量やメモリの上限と実測値を確認','Compare resource use with memory and storage limits')],
    dependency:[t('依存先の応答異常','Dependency failure'),t('同時刻に依存先が正常応答','Dependency responded normally at the same time'),t('呼び出し元と依存先の失敗時刻を照合','Compare the caller and dependency timelines')],
    validation:[t('入力条件の不一致','Unexpected inputs'),t('検証済みの入力でも同じ結果','Same failure with validated input'),t('失敗時の入力形式と仕様を比較','Compare the failing input format with its specification')],
    change:[t('直前の適用・切り戻しの影響','Effect of the preceding rollout or rollback'),t('変更前から同じ症状がある、または対象版が異なる','Symptoms predate the change or the version differs'),t('変更前後を同じ入力で比較し、対象版を照合','Check versions and compare the same input before and after the change')]
  }
  const actions={adopt:t('採用','Adopt'),decline:t('見送り','Decline'),dismiss:t('類似例から除外','Exclude example'),restore:t('候補に戻す','Restore example')}
  const proposals={fix:t('恒久対策','Permanent fix'),test:t('回帰テスト','Regression test'),monitor:t('監視','Monitoring'),runbook:t('手順書','Runbook')}
  const unknown=t('不明','Unknown')
  function proposalsFor(x){
    const repeat=x.candidates.find(c=>!x.dismissed.includes(c.number)&&c.score>=.5&&c.procedure.length)
    if(!repeat)return {}
    return {
      fix:t('繰り返した事象を調査し、次の暫定手順に頼らずに済む修正を検討　','Investigate the repeated symptom and remove the need for this workaround · ')+repeat.procedure.at(-1),
      test:t('影響範囲で同じ条件を再現し、過去の復旧結果を合格条件に追加　','Replay the affected workflow and check this recovery outcome · ')+repeat.outcome,
      monitor:t('検知時の観測値に対し、正常時の基準と継続時間を決めて通知を検証　','Set a baseline and duration for this signal and verify alerting · ')+(x.monitor||x.signal),
      runbook:t('対象版の適用条件と中止条件を以下の手順に追記　','Document version applicability and stop conditions for these steps · ')+repeat.procedure.join(' → ')
    }
  }
  function reference(number,text){
    const a=node('a',text)
    a.href=projectPath('operations',number)
    a.onclick=navigateTo('operations',a.href)
    return a
  }
  function draw(body,h,result,onVote){
    const x=result.insights, facts=node('section','','opsCard opsObservation')
    const intro=node('h4',t('観測事実','Observations'))
    intro.tabIndex=-1
    facts.append(intro)
    const values=[[t('影響範囲','Scope'),x.scope],[t('影響','Impact'),x.impact],[t('検知時の根拠','Detection evidence'),x.signal]]
    if(x.monitor)values.push([t('監視情報','Monitoring'),x.monitor])
    if(x.excerpt)values.push([t('選択したログ行','Selected log lines'),x.excerpt])
    h.facts(facts,values)
    if(x.change){
      const c=x.change
      facts.append(node('strong',t('直近30日で同じ対象に適用された変更','Most recent change to this service in the previous 30 days')),
        reference('changes-'+c.number,'CHG-'+c.number+' · '+c.version+' · '+h.date(c.at)),
        node('p',c.impact),node('p',t('確認箇所　','Check · ')+(c.check||unknown)))
    }else facts.append(node('small',t('直前の適用記録は見つかりません。','No recent application record found.')))
    body.replaceChildren(facts)
    const hypotheses=node('section','','opsCard opsHypotheses')
    hypotheses.append(node('h4',t('障害分析AI · 原因候補','Incident analysis · possible causes')))
    if(!x.hypotheses.length)hypotheses.append(node('p',t('根拠不足です。発生時刻と監視情報を確認してください。','Insufficient evidence. Check timing and monitoring data.')))
    else{
      hypotheses.append(node('p',t('観測から推定した候補です。反証と追加確認を経て判断してください。','Use these leads to investigate. Check for counterevidence before deciding.'),'opsHint'))
      for(const id of x.hypotheses){
        const [name,counter,ask]=theories[id]
        hypotheses.append(node('strong',name))
        h.facts(hypotheses,[[t('反証となる例','Counterexample'),counter],[t('追加確認','Next check'),ask]])
      }
    }
    body.append(hypotheses)
    const decisions=(host,key,choices)=>{
      if(!result.canVote)return
      const details=node('details','','opsVote')
      const summary=node('summary',choices.map(act=>actions[act]).join(' / '))
      const form=node('form','','opsForm')
      details.append(summary,form)
      const options=Object.fromEntries(choices.map(act=>[act,actions[act]]))
      const select=h.field(form,t('判断','Decision'),'choice-'+key,'select',{values:options})
      const reason=h.field(form,t('判断理由','Reason'),'basis-'+key,'textarea',{limit:500,wide:true})
      h.submit(form,h.version,async(f,requestId)=>onVote({key,requestId,action:select.value,reason:reason.value,digest:result.digest}),
        t('判断を記録','Record decision'))
      host.append(details)
    }
    const related=node('section','','opsCard opsExamples')
    related.append(node('h4',t('類似障害検索AI · 過去の対応','Similar incidents · previous responses')))
    if(x.candidates.length===0)related.append(node('p',t('条件に合う類似例はありません。','No matching incidents.')))
    for(const row of x.candidates){
      const excluded=x.dismissed.includes(row.number)
      const panel=node('div','','opsCard')
      panel.append(reference(row.number,'INC-'+row.number+' · '+row.scope),node('p',row.impact))
      const agreement=x.service+' · '+x.environment+' · '+t('症状の一致度 ','Symptom similarity ')+Math.round(row.score*100)+'%'
      const differences=[!row.sameVersion?t('版 ','Version ')+(row.version||unknown):'',!row.sameSeverity?t('重大度 ','Severity ')+row.severity:''].filter(Boolean)
      h.facts(panel,[[t('共通点','Shared context'),agreement],[t('違い（過去の値）','Differences (past values)'),differences.join(' / ')||t('版・重大度は同じ','Same version and severity')],
        [t('対応手順','Response steps'),row.procedure.join(' → ')||unknown],[t('復旧確認','Recovery outcome'),row.outcome]])
      if(excluded)panel.append(node('strong',t('候補から除外済み','Excluded')))
      decisions(panel,'case-'+row.number,[excluded?'restore':'dismiss'])
      related.append(panel)
    }
    body.append(related)
    const prevention=node('section','','opsCard opsPrevention')
    prevention.append(node('h4',t('再発防止AI · 検討案','Recurrence prevention · suggestions')))
    const suggestions=proposalsFor(x)
    if(!x.prevention.length)prevention.append(node('p',t('繰り返しを裏付ける事例と手順が不足しています。','Not enough evidence of recurrence and previous steps.')))
    for(const k of x.prevention){
      const group=node('div','','opsBody')
      group.append(node('strong',proposals[k]),node('p',suggestions[k]))
      decisions(group,k,['adopt','decline'])
      prevention.append(group)
    }
    body.append(prevention)
    if(result.history.length){
      const list=node('ol','','opsEvents opsVotes')
      for(const event of result.history){
        const li=node('li')
        const key=proposals[event.key]||'INC-'+event.key.slice(5)
        li.append(node('strong',key+' · '+actions[event.action]),node('small',event.actor+' · '+h.date(event.at)+' · v'+event.revision),node('p',event.reason))
        const source=event.sources.map(n=>'INC-'+n)
        if(event.change)source.push('CHG-'+event.change)
        if(event.logStep)source.push(t('ログ · 履歴 ','Log · step ')+event.logStep)
        li.append(node('small',source.join(' / ')))
        list.append(li)
      }
      body.append(node('h4',t('担当者の判断履歴','Decision history')),list)
    }
    moveFocus(intro)
  }
  operationsDesk.extend((parent,record,h)=>{
    const path='/incidents/'+record.item.number+'/analysis'
    const panel=node('details','','opsCard opsAnalysis')
    const form=node('form','','opsForm')
    const content=node('div','','opsBody')
    panel.append(node('summary',title),form,content)
    parent.append(panel)
    form.append(node('p',t('このプロジェクト内で観測事実と過去の障害を照合します。入力した監視情報は保存しません。原因確定や復旧操作は行いません。','Checks project records locally. Monitoring input is temporary. No cause is confirmed and no recovery action runs.'),'opsWide opsHint'))
    form.autocomplete='off'
    const monitor=h.field(form,t('監視情報（個人情報・秘密を除く）','Monitoring (omit secrets and personal data)'),'signal','textarea',{optional:true,wide:true})
    const logs=record.steps.filter(x=>x.canAnalyze)
    const button=h.button(t('分析する','Analyze'),()=>{},true)
    const status=node('p','','opsWide')
    status.setAttribute('role','status')
    let step,first,count,serial=0
    if(logs.length){
      const choices={'':t('使わない','None')}
      for(const x of logs)choices[x.revision]=t('履歴 ','Step ')+x.revision+' · '+h.date(x.at)
      step=h.field(form,t('ログ抜粋（任意）','Log excerpt (optional)'),'logStep','select',{optional:true,values:choices,wide:true,value:''})
      first=h.field(form,t('開始行','Starting line'),'firstLine','number',{value:1})
      count=h.field(form,t('行数（最大10）','Lines (up to 10)'),'lineCount','number',{value:1})
      first.min=count.min=1
      first.max=65536
      count.max=10
      const change=()=>{first.disabled=count.disabled=!step.value}
      step.onchange=change
      change()
    }
    form.append(button,status)
    button.type='submit'
    form.oninput=()=>{
      serial++
      content.replaceChildren()
      status.textContent=''
      button.disabled=false
    }
    const run=async(query,action=null)=>{
      const id=++serial
      const live=()=>h.valid()&&serial===id&&panel.open
      status.textContent=t('照合中…','Checking…')
      button.disabled=true
      content.replaceChildren()
      let saved=false
      try{
        if(action){
          await h.api(path+'/decisions','POST',{...action,query})
          saved=true
        }
        if(!live())return
        const data=await h.api(path,'POST',query)
        if(!live())return
        status.textContent=saved?t('判断を記録しました。','Decision recorded.'):''
        draw(content,h,data,vote=>run(query,vote))
      }catch(e){
        if(live())status.textContent=(saved?t('記録済み。','Recorded. '):'')+h.failure(e)
      }finally{if(live())button.disabled=false}
    }
    form.onsubmit=e=>{
      e.preventDefault()
      if(button.disabled)return
      const query={revision:record.item.revision,monitor:monitor.value}
      if(step?.value)Object.assign(query,{step:+step.value,first:+first.value,lines:+count.value})
      run(query)
    }
    panel.ontoggle=()=>{
      if(!panel.open){
        serial++
        content.replaceChildren()
        form.reset()
        if(step){
          step.value=''
          first.value=count.value='1'
          step.onchange()
        }
        status.textContent=''
        button.disabled=false
      }
    }
  })
})()
