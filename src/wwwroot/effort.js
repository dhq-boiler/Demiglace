'use strict'
issueTool('effortPanel','effort',({data,root,status,add,button,refresh})=>{
  const phases={research:dgText('調査'),setup:dgText('環境準備'),review:dgText('レビュー'),rework:dgText('差し戻し対応'),handover:dgText('担当交代時の再調査'),ai:dgText('AI実行'),waiting:dgText('待ち')}
  const events={returned:dgText('差し戻し'),recurrence:dgText('再発'),falsePass:dgText('誤合格')}
  const minutes=n=>n==null?dgText('未記録'):Number(n.toFixed(1))+dgText('分')
  const totals=t=>dgText('人 ')+minutes(t.human)+'　AI '+minutes(t.ai)+dgText('　待ち ')+minutes(t.waiting)+dgText('　経過 ')+minutes(t.elapsed)
  const localTime=v=>{
    const d=new Date(v)
    return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,16)
  }
  function field(parent,title,type,value){
    const input=add(add(parent,'label',title),'input','')
    input.type=type
    input.value=value
    return input
  }
  status.textContent=dgText('この課題　')+totals(data.totals)
  add(root,'small',dgText('経過は記録した時間帯の重なりを除いた合計です。人の時間は担当者ごとに重複を除いて足します。見積・残工数は変更しません。'))
  const history=add(root,'div','')
  add(history,'h4',dgText('自分の記録（全期間）'))
  const editor=add(root,'div','')
  function edit(old){
    editor.replaceChildren()
    const group=add(editor,'fieldset','')
    add(group,'legend',old?dgText('記録を訂正'):dgText('実績を記録'))
    const phase=toolField(group,dgText('工程'),phases,old?.phase)
    const start=field(group,dgText('開始（現地時刻）'),'datetime-local',localTime(old?.start||Date.now()-1800000))
    const duration=field(group,dgText('時間（分）'),'number',old?.minutes??30)
    duration.min=0
    duration.max=1440
    const reason=toolField(group,dgText('作業の理由'),null,old?.reason)
    const marks=Object.entries(events).map(([key,name])=>{
      const input=field(group,name,'checkbox',key)
      input.checked=!!old?.events.includes(key)
      return input
    })
    const improve=toolField(group,dgText('改善したい工程（任意）'),null,old?.improve)
    const next=toolField(group,dgText('空いた時間を充てる仕事（任意）'),null,old?.next)
    next.maxLength=improve.maxLength=300
    button(group,old?dgText('訂正を保存'):dgText('実績を保存'),()=>{
      const end=+new Date(start.value)+duration.valueAsNumber*60000
      if(!Number.isFinite(end)||end>Date.now()||!duration.validity.valid||!reason.value.trim())
        throw Error(dgText('終了済みの時間帯を0～1440分で指定し、理由を入力してください。'))
      return refresh('',{number:old?.number||0,revision:old?.revision||0,phase:phase.value,
        start:new Date(start.value).toISOString(),minutes:duration.valueAsNumber,reason:reason.value,
        events:marks.filter(i=>i.checked).map(i=>i.value),improve:improve.value,next:next.value})
    })
    if(old)button(group,dgText('訂正を取り消す'),()=>edit())
  }
  for(const row of data.mine){
    const box=add(history,'article','')
    add(box,'strong',new Date(row.start).toLocaleString()+'　'+phases[row.phase]+' '+minutes(row.minutes))
    add(box,'p',[row.reason,...row.events.map(e=>events[e])].join(' ／ '))
    if(row.improve)add(box,'p',dgText('改善　')+row.improve)
    if(row.next)add(box,'p',dgText('次の仕事　')+row.next)
    if(data.write)button(box,dgText('訂正'),()=>{edit(row);editor.querySelector('select').focus()})
  }
  if(data.write)edit()
  const r=data.report
  if(!r)return
  const group=add(root,'fieldset','')
  add(group,'legend',dgText('プロジェクト集計'))
  const from=field(group,dgText('開始（含む）'),'datetime-local',r.from?localTime(r.from):'')
  const until=field(group,dgText('終了（含まない）'),'datetime-local',r.until?localTime(r.until):'')
  const type=toolField(group,dgText('課題種別'),{'':dgText('すべて'),bug:dgText('バグ'),feature:dgText('新機能'),improvement:dgText('改善'),task:dgText('タスク')},r.type)
  button(group,dgText('期間と種別で集計'),()=>{
    const q=new URLSearchParams()
    if(from.value&&until.value&&from.value>=until.value)throw Error(dgText('終了は開始より後にしてください。'))
    if(from.value)q.set('from',new Date(from.value).toISOString())
    if(until.value)q.set('until',new Date(until.value).toISOString())
    if(type.value)q.set('type',type.value)
    return refresh('?'+q)
  })
  add(group,'p',dgText('現在の対象 ')+r.issues+dgText('件 ／ 期間内の未記録 ')+r.missing+dgText('件'))
  add(group,'p',totals(r.totals))
  const table=add(group,'table','')
  add(table,'caption',dgText('工程別の課題あたり中央値'))
  const head=add(table,'tr','')
  for(const label of [dgText('工程'),dgText('中央値'),dgText('母数'),dgText('未記録')])add(head,'th',label).scope='col'
  for(const p of r.phases){
    const row=add(table,'tr','')
    add(row,'th',phases[p.phase]).scope='row'
    for(const v of [minutes(p.median),p.samples,p.missing])add(row,'td',v)
  }
  add(group,'p',Object.entries(events).map(([key,name])=>name+' '+r[key]+dgText('件')).join(' ／ '))
  add(group,'small',dgText('同じ課題の同じ事象は1件として数えます。未記録は中央値に含めません。比較条件がそろうまで削減効果は判断できません。'))
})
