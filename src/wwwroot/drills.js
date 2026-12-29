'use strict'
issueTool('drillPanel','drills',({root,data,status,add,button,refresh})=>{
  const {latest,drill:d,role,write}=data
  const scenarios={normal:dgText('正常復旧'),rejected:dgText('検証不合格からの再修正'),recurrence:dgText('再発・切り戻し')}
  const steps={detect:dgText('検知'),impact:dgText('影響確認'),mitigate:dgText('暫定復旧'),cause:dgText('原因調査'),fix:dgText('修正'),verify:dgText('独立検証'),release:dgText('模擬リリース'),confirm:dgText('利用者の復旧確認'),rollback:dgText('切り戻し'),recovered:dgText('演習で復旧を確認'),ended:dgText('未確認で終了')}
  const actions={start:dgText('演習開始'),next:dgText('工程を進める'),pause:dgText('中断'),resume:dgText('再開'),hold:dgText('承認保留'),approve:dgText('模擬承認'),rollback:dgText('切り戻し'),end:dgText('演習終了')}
  status.textContent=dgText('演習専用。担当は模擬の役割です。実課題の更新、本番操作、外部通知はありません。')
  function send(action,note,scenario){
    return refresh('',{number:latest,revision:d?.events.length||0,action,note,scenario})
  }
  if(d){
    const nav=add(root,'div','')
    nav.className='line'
    if(d.number>1)button(nav,dgText('前の演習'),()=>refresh('?number='+(d.number-1)))
    add(nav,'strong',dgText('第')+d.number+dgText('回 ／ ')+scenarios[d.scenario]+' ／ '+(d.paused?dgText('中断中　'):'')+steps[d.step])
    if(d.number<latest)button(nav,dgText('次の演習'),()=>refresh('?number='+(d.number+1)))
    if(d.improvement)add(root,'p',dgText('改善候補　')+d.improvement)
    const list=add(root,'ol','')
    for(const entry of d.events){
      const li=add(list,'li','')
      add(li,'strong',steps[entry.step]+' ／ '+entry.role+'　'+actions[entry.action])
      add(li,'p',entry.evidence)
      if(entry.note)add(li,'p',dgText('引き継ぎ　')+entry.note)
      add(li,'small',new Date(entry.at).toLocaleString()+dgText(' ／ 前の操作から')+entry.waitSeconds+dgText('秒 ／ ')+entry.actor)
    }
    if(d.number!==latest)return
  }
  if(!write)return
  if(!d?.lab){
    const scenario=toolField(root,dgText('シナリオ'),scenarios)
    add(root,'p',dgText('公開一覧から投稿が消えた障害を、公開2件と下書き1件で再現します。'))
    button(root,dgText('演習を開始'),()=>send('start',null,scenario.value))
    return
  }
  if(d.reason)add(root,'strong',d.reason)
  const group=add(root,'fieldset','')
  add(group,'legend',dgText('次の担当　')+role+' ／ '+steps[d.step])
  const label=({impact:dgText('影響と暫定対応の判断（必須）'),release:dgText('承認または保留の理由（必須）'),confirm:dgText('確認後に残す改善候補（必須）')})[d.step]||dgText('引き継ぎメモ')
  const field=toolField(group,label)
  field.maxLength=200
  const line=add(group,'div','')
  line.className='line'
  function act(action,text=actions[action]){
    button(line,text,()=>send(action,field.value))
  }
  if(d.events.length>=80)add(group,'p',dgText('操作上限です。改善候補を記入して終了してください。'))
  else if(d.paused)act('resume')
  else{
    if(d.step==='release'){
      act('hold')
      act('approve',dgText('承認して模擬リリース'))
    }else if(d.step!=='rollback')act('next',steps[d.step]+dgText('を実行'))
    if(['confirm','rollback'].includes(d.step)&&d.lab.version!=='stable')act('rollback')
    act('pause')
  }
  add(group,'p',dgText('途中終了するときは、上の欄に改善候補を記入してください。'))
  button(group,dgText('未確認で終了して環境を破棄'),()=>{
    if(!field.value.trim())throw Error(dgText('改善候補を入力してください。'))
    return send('end',field.value)
  })
})
