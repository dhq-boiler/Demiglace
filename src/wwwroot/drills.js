'use strict'
issueTool('drillPanel','drills',({root,data,status,add,button,refresh})=>{
  const {latest,drill:d,role,write}=data
  const scenarios={normal:'正常復旧',rejected:'検証不合格からの再修正',recurrence:'再発・切り戻し'}
  const steps={detect:'検知',impact:'影響確認',mitigate:'暫定復旧',cause:'原因調査',fix:'修正',verify:'独立検証',release:'模擬リリース',confirm:'利用者の復旧確認',rollback:'切り戻し',recovered:'演習で復旧を確認',ended:'未確認で終了'}
  const actions={start:'演習開始',next:'工程を進める',pause:'中断',resume:'再開',hold:'承認保留',approve:'模擬承認',rollback:'切り戻し',end:'演習終了'}
  status.textContent='演習専用。担当は模擬の役割です。実課題の更新、本番操作、外部通知はありません。'
  function send(action,note,scenario){
    return refresh('',{number:latest,revision:d?.events.length||0,action,note,scenario})
  }
  if(d){
    const nav=add(root,'div','')
    nav.className='line'
    if(d.number>1)button(nav,'前の演習',()=>refresh('?number='+(d.number-1)))
    add(nav,'strong','第'+d.number+'回 ／ '+scenarios[d.scenario]+' ／ '+(d.paused?'中断中　':'')+steps[d.step])
    if(d.number<latest)button(nav,'次の演習',()=>refresh('?number='+(d.number+1)))
    if(d.improvement)add(root,'p','改善候補　'+d.improvement)
    const list=add(root,'ol','')
    for(const entry of d.events){
      const li=add(list,'li','')
      add(li,'strong',steps[entry.step]+' ／ '+entry.role+'　'+actions[entry.action])
      add(li,'p',entry.evidence)
      if(entry.note)add(li,'p','引き継ぎ　'+entry.note)
      add(li,'small',new Date(entry.at).toLocaleString()+' ／ 前の操作から'+entry.waitSeconds+'秒 ／ '+entry.actor)
    }
    if(d.number!==latest)return
  }
  if(!write)return
  if(!d?.lab){
    const scenario=toolField(root,'シナリオ',scenarios)
    add(root,'p','公開一覧から投稿が消えた障害を、公開2件と下書き1件で再現します。')
    button(root,'演習を開始',()=>send('start',null,scenario.value))
    return
  }
  if(d.reason)add(root,'strong',d.reason)
  const group=add(root,'fieldset','')
  add(group,'legend','次の担当　'+role+' ／ '+steps[d.step])
  const label=({impact:'影響と暫定対応の判断（必須）',release:'承認または保留の理由（必須）',confirm:'確認後に残す改善候補（必須）'})[d.step]||'引き継ぎメモ'
  const field=toolField(group,label)
  field.maxLength=200
  const line=add(group,'div','')
  line.className='line'
  function act(action,text=actions[action]){
    button(line,text,()=>send(action,field.value))
  }
  if(d.events.length>=80)add(group,'p','操作上限です。改善候補を記入して終了してください。')
  else if(d.paused)act('resume')
  else{
    if(d.step==='release'){
      act('hold')
      act('approve','承認して模擬リリース')
    }else if(d.step!=='rollback')act('next',steps[d.step]+'を実行')
    if(['confirm','rollback'].includes(d.step)&&d.lab.version!=='stable')act('rollback')
    act('pause')
  }
  add(group,'p','途中終了するときは、上の欄に改善候補を記入してください。')
  button(group,'未確認で終了して環境を破棄',()=>{
    if(!field.value.trim())throw Error('改善候補を入力してください。')
    return send('end',field.value)
  })
})
