'use strict'
const auditNames={
  'document.propose':'文書の改訂を発議','document.replace':'文書案の差し替え','document.analyze':'文書の影響分析',
  'document.approve':'文書案を承認','document.reject':'文書案を却下','document.withdraw':'文書案を取り下げ',
  'github.fetch':'GitHub 取得開始','github.post':'コメント送信開始','github.delivery':'コメント送信結果','github.refresh':'GitHub 再取得','github.import':'GitHub 取込','github.failed':'GitHub 取得失敗','github.link':'GitHub 関連付け','regression.pin':'回帰テスト用に固定','regression.prepare':'回帰テスト版の作成','regression.result':'回帰テスト結果の判定','regression.notify':'再発候補の通知','compare.approve':'証跡比較で承認','compare.return':'証跡比較で差し戻し','client.issue':'連携キー発行','client.revoke':'連携キー失効','access.denied':'権限不足で拒否','audit.export':'監査記録を出力','issue.create':'課題作成','issue.edit':'課題更新',
  'agent.permissions':'AIの権限設定','agent.retire':'AI登録解除','agent.reset':'AIの権限リセット',
  'automation.stop':'AIと外部連携を緊急停止','automation.resume':'AIと外部連携の受付を再開',
  'pmo.wait':'PMOが依存先の解決を待機','pmo.complete':'PMOによる自動完了','constitution.amend':'プロジェクト憲法の制定・改正',
  'pmo.outdated':'待機中に受入れ条件が変わりPMOの完了を見送り',
  'pmo.enroll':'通常課題の受入れ対象を登録','pmo.request':'PMOが要件適合チェックを依頼','pmo.assess':'PMOが結果と証拠を照合','pmo.accept':'PMOが通常課題を完了',
  'issue.authorize':'段階承認','workflow.save':'状態遷移図を保存','member.invite':'招待','member.accept':'参加','member.change':'権限変更','member.revoke':'所属解除',
  'recipe.draft':'手順案保存','recipe.publish':'手順確定','recipe.manual':'手動判定','queue.submit':'再生予約','queue.cancel':'取消要求',
  'ai.register':'AI登録','ai.unregister':'AI解除','ai.observe':'AIに観測を提供','ai.result':'AI応答',
  'run.investigating':'AI調査開始','run.investigated':'AI調査終了','run.claim':'端末が取得','run.restored':'初期化完了','run.played':'操作完了','run.diagnosed':'診断完了','run.collected':'回収完了',
  'run.released':'解放確認','run.failed':'実行失敗','device.code':'登録コード発行','device.kit.request':'Windows Kit 配布受付','device.enroll':'端末登録','device.revoke':'端末解除',
  'video.seal':'録画保存','run.recording':'録画結果受領','file.create':'添付保存','file.read':'添付読取','file.delete':'添付削除','policy.change':'保護設定変更'}
let journalPage
const journalPath=()=>'/'+selected+'/journal'
function initJournal(roles=[]){
  el('journal').hidden=!roles.includes('audit')
  el('journalRows').replaceChildren()
  el('auditGrants').replaceChildren()
  el('auditSummary').textContent=''
  el('olderAudit').disabled=true
  journalPage=null
  el('auditQuery').value=''
}
function drawJournal(){
  const q=el('auditQuery').value.trim().toLowerCase()
  const box=el('journalRows')
  box.replaceChildren()
  for(const {entry:e} of oldestFirst(journalPage.rows)){
    const title='#'+e.sequence+'　'+(auditNames[e.action]||'')+'　'+e.action+'　'+e.name
    const detail=localDate(e.at)+' ／ '+e.target+'　'+e.outcome
    if(!(title+detail).toLowerCase().includes(q))continue
    const item=node('article','')
    item.append(node('strong',title),node('div',localDate(e.at)))
    const isRun=e.action.startsWith('run.')
    const [group,...result]=e.outcome.split(' ')
    item.append(node('div',(isRun?'実行 ':e.action.startsWith('queue.')?'試行群 ':'対象 ')+e.target))
    if(isRun)item.append(node('div','試行群 '+group))
    const outcome=isRun?result.join(' '):e.outcome
    if(outcome)item.append(node('div',outcome))
    box.append(item)
  }
  if(!box.children.length)box.textContent='このページに該当する操作はありません。'
}
async function loadJournal(before){
  const page=await api(journalPath()+(before?'?before='+before:''))
  journalPage=page
  el('auditSummary').textContent='全 '+page.head.sequence+' 件 ／ 表示範囲のハッシュ照合済み'
  el('olderAudit').disabled=!page.next
  el('auditGrants').replaceChildren()
  const names=new Map(page.grants.filter(x=>x.record.grant).map(x=>[x.record.target,x.record.grant.name]))
  for(const {revision,record:r} of oldestFirst(page.grants)){
    const target=names.get(r.target)||r.target
    el('auditGrants').append(node('p','v'+revision+' ／ '+localDate(r.at)+' ／ '+(names.get(r.actor)||r.actor)+' → '+target+
      ' ／ '+r.action+(r.grant?' ／ '+roles(r.grant)+(r.grant.pending?' ／ 招待中':''):'')))
  }
  drawJournal()
}
el('auditQuery').oninput=()=>{if(journalPage)drawJournal()}
el('refreshAudit').onclick=()=>run(()=>loadJournal())
el('olderAudit').onclick=()=>run(()=>loadJournal(journalPage.next))
el('exportAudit').onclick=()=>run(async()=>{
  const file=await api(journalPath()+'/export','POST',undefined,true)
  const link=node('a','')
  link.href=URL.createObjectURL(file)
  link.download='audit-'+selected+'.json'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
  await loadJournal()
  return '監査記録を出力しました。ファイルは暗号化されていません。'
})
