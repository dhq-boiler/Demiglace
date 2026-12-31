'use strict'
const auditNames={
  'project.display':document.documentElement.lang==='en'?'Changed feature visibility':'機能の表示レベルを変更',
  'tags.advance.enable':document.documentElement.lang==='en'?'Enabled status change after triage':'初回分類後の自動遷移を有効化',
  'tags.advance.disable':document.documentElement.lang==='en'?'Disabled status change after triage':'初回分類後の自動遷移を解除',
  'tags.advance.applied':document.documentElement.lang==='en'?'Changed status after AI triage':'初回分類後に状態を自動変更',
  'ai-transfer.current':document.documentElement.lang==='en'?'Restored individual AI permissions':'外部AIの送信を従来の許可に変更',
  'ai-transfer.public':document.documentElement.lang==='en'?'Allowed eligible public issues for AI':'公開課題の外部AI送信を一括許可',
  'ai-transfer.blocked':document.documentElement.lang==='en'?'Blocked external AI transfers':'外部AIへの送信を停止',
  'workflow.ai-completion':dgText('AI担当の自動遷移を設定'),'issue.auto-transition':dgText('AI担当の作業完了で自動遷移'),
  'document.propose':dgText('文書の改訂を発議'),'document.replace':dgText('文書案の差し替え'),'document.analyze':dgText('文書の影響分析'),
  'document.approve':dgText('文書案を承認'),'document.reject':dgText('文書案を却下'),'document.withdraw':dgText('文書案を取り下げ'),
  'github.fetch':dgText('GitHub 取得開始'),'github.post':dgText('コメント送信開始'),'github.delivery':dgText('コメント送信結果'),'github.refresh':dgText('GitHub 再取得'),'github.import':dgText('GitHub 取込'),'github.failed':dgText('GitHub 取得失敗'),'github.link':dgText('GitHub 関連付け'),'regression.pin':dgText('回帰テスト用に固定'),'regression.prepare':dgText('回帰テスト版の作成'),'regression.result':dgText('回帰テスト結果の判定'),'regression.notify':dgText('再発候補の通知'),'compare.approve':dgText('証跡比較で承認'),'compare.return':dgText('証跡比較で差し戻し'),'client.issue':dgText('連携キー発行'),'client.revoke':dgText('連携キー失効'),'access.denied':dgText('権限不足で拒否'),'audit.export':dgText('監査記録を出力'),'issue.create':dgText('課題作成'),'issue.edit':dgText('課題更新'),
  'agent.permissions':dgText('AIの権限設定'),'agent.retire':dgText('AI登録解除'),'agent.reset':dgText('AIの権限リセット'),
  'automation.stop':dgText('AIと外部連携を緊急停止'),'automation.resume':dgText('AIと外部連携の受付を再開'),
  'pmo.wait':dgText('PMOが依存先の解決を待機'),'pmo.complete':dgText('PMOによる自動完了'),'constitution.amend':dgText('プロジェクト憲法の制定・改正'),
  'pmo.outdated':dgText('待機中に受入れ条件が変わりPMOの完了を見送り'),
  'pmo.catalog':dgText('審査対応表を更新'),'pmo.restoreCatalog':dgText('審査対応表を復元'),
  'pmo.enroll':dgText('通常課題の受入れ対象を登録'),'pmo.request':dgText('PMOが要件適合チェックを依頼'),'pmo.assess':dgText('PMOが結果と証拠を照合'),'pmo.accept':dgText('PMOが通常課題を完了'),
  'issue.authorize':dgText('段階承認'),'workflow.save':dgText('状態遷移図を保存'),'member.invite':dgText('招待'),'member.accept':dgText('参加'),'member.change':dgText('権限変更'),'member.revoke':dgText('所属解除'),
  'recipe.draft':dgText('手順案保存'),'recipe.publish':dgText('手順確定'),'recipe.manual':dgText('手動判定'),'queue.submit':dgText('再生予約'),'queue.cancel':dgText('取消要求'),
  'ai.register':dgText('AI登録'),'ai.unregister':dgText('AI解除'),'ai.observe':dgText('AIに観測を提供'),'ai.result':dgText('AI応答'),
  'run.investigating':dgText('AI調査開始'),'run.investigated':dgText('AI調査終了'),'run.claim':dgText('端末が取得'),'run.restored':dgText('初期化完了'),'run.played':dgText('操作完了'),'run.diagnosed':dgText('診断完了'),'run.collected':dgText('回収完了'),
  'run.released':dgText('解放確認'),'run.failed':dgText('実行失敗'),'device.code':dgText('登録コード発行'),'device.kit.request':dgText('Windows Kit 配布受付'),'device.layout':dgText('画面外描画の実行環境を登録'),'device.enroll':dgText('端末登録'),'device.revoke':dgText('端末解除'),
  'video.seal':dgText('録画保存'),'run.recording':dgText('録画結果受領'),'file.create':dgText('添付保存'),'file.read':dgText('添付読取'),'file.delete':dgText('添付削除'),'policy.change':dgText('保護設定変更')}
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
    item.append(node('div',(isRun?dgText('実行 '):e.action.startsWith('queue.')?dgText('試行群 '):dgText('対象 '))+e.target))
    if(isRun)item.append(node('div',dgText('試行群 ')+group))
    const outcome=isRun?result.join(' '):e.outcome
    if(outcome)item.append(node('div',outcome))
    box.append(item)
  }
  if(!box.children.length)box.textContent=dgText('このページに該当する操作はありません。')
}
async function loadJournal(before){
  const page=await api(journalPath()+(before?'?before='+before:''))
  journalPage=page
  el('auditSummary').textContent=dgText('全 ')+page.head.sequence+dgText(' 件 ／ 表示範囲のハッシュ照合済み')
  el('olderAudit').disabled=!page.next
  el('auditGrants').replaceChildren()
  const names=new Map(page.grants.filter(x=>x.record.grant).map(x=>[x.record.target,x.record.grant.name]))
  for(const {revision,record:r} of oldestFirst(page.grants)){
    const target=names.get(r.target)||r.target
    el('auditGrants').append(node('p','v'+revision+' ／ '+localDate(r.at)+' ／ '+(names.get(r.actor)||r.actor)+' → '+target+
      ' ／ '+r.action+(r.grant?' ／ '+roles(r.grant)+(r.grant.pending?dgText(' ／ 招待中'):''):'')))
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
  return dgText('監査記録を出力しました。ファイルは暗号化されていません。')
})
