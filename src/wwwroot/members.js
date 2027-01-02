'use strict'
const el = id => document.getElementById(id)
// API cursors and audit exports depend on newest-first order. Reverse only a copy for presentation.
const oldestFirst = newestFirst => [...newestFirst].reverse()
const labels = {pm:dgText('プロジェクトマネージャー（PM）'),po:dgText('プロダクトオーナー（PO）'),read:dgText('閲覧'),write:dgText('登録'),run:dgText('実行'),approve:dgText('検証'),environment:dgText('環境管理'),manage:dgText('メンバー管理'),legislate:dgText('要件審議'),audit:dgText('システム監査人（単独）')}
const kinds = {log:dgText('ログ'),video:dgText('録画'),file:dgText('ファイル')}
for (const [id, options] of [['roles',labels],['sensitive',kinds]]) {
  for (const [value,text] of Object.entries(options)) {
    const box = document.createElement('input')
    box.type = 'checkbox'
    box.value = value
    const label = document.createElement('label')
    label.append(box,text)
    el(id).append(label)
  }
}
let systemAdmin=false
let token = '', selected, revision, busy = false, members = []
const sessionKey='demiglace.session',tabProjectKey='demiglace.tabProject'
function tabProject(user){
  try{
    const saved=JSON.parse(sessionStorage.getItem(tabProjectKey))
    if(saved?.user===user&&typeof saved.project==='string')return saved.project
  }catch{}
}
function rememberProject(user,project){
  try{
    if(project)sessionStorage.setItem(tabProjectKey,JSON.stringify({user,project}))
    else sessionStorage.removeItem(tabProjectKey)
  }catch{}
}
function rememberSession(){
  try {
    if(token) sessionStorage.setItem(sessionKey,JSON.stringify({id:token,project:selected,duty:chosenDuty}))
    else sessionStorage.removeItem(sessionKey)
  } catch { /* Storage may be disabled for this tab. */ }
}
function resumeSession(){
  sessionScreen.start()
  let saved
  try {saved=JSON.parse(sessionStorage.getItem(sessionKey))} catch {}
  if(typeof saved?.id!=='string'||!/^[A-F0-9]{64}$/.test(saved.id)){
    el('login').hidden=false
    sessionScreen.ready()
    updateNavigation()
    return
  }
  token=saved.id
  run(async()=>{
    try {
      const restored=await refresh(saved.project,saved.duty)
      // Hiding focus with CSS would also hide the next keyboard navigation cue.
      if(restored&&performance.getEntriesByType('navigation')[0]?.type==='reload'&&
        nextFocus?.matches('h1,h2,h3,summary,[role="heading"]'))nextFocus=null
    }catch(error){
      // A 401 already logged out. A rejected destination can still leave a usable project list.
      if(!token||page){
        sessionScreen.ready()
        throw error
      }
      selected=null
      el('home').hidden=true
      sessionScreen.failed(true)
      return
    }
    sessionScreen.ready()
  })
}
function logout(expired=false){
  operationsDesk.reset()
  desktopAlerts.reset()
  settingsDesk.reset()
  resetParticipation()
  if(!expired)rememberProject()
  document.title='Demiglace'
  systemAdmin=false
  el('systemRole').hidden=true
  el('otherProjects').replaceChildren()
  el('shortcutDialog').close()
  resetProjectHistory()
  el('constitution').close()
  clearDuty()
  resetDashboard()
  resetChamber()
  initClients()
  initJournal()
  initDevices()
  initCloud()
  clearIssues()
  token = ''
  rememberSession()
  members = []
  selected = null
  el('user').textContent = ''
  el('webVersion').textContent=''
  el('webVersion').hidden=true
  el('projects').replaceChildren()
  el('members').replaceChildren()
  el('home').hidden = el('logout').hidden = el('panel').hidden = true
  el('login').hidden = false
  sessionScreen.ready()
  el('projectHub').open=true
  el('myRoles').open=false
  clearLogos()
  el('heading').textContent=el('mine').textContent=''
  el('statePicks').replaceChildren()
  closeMenu()
  updateNavigation()
  document.querySelectorAll('form').forEach(f=>f.reset())
  setNotice('')
  moveFocus(el('key'))
}
async function api(path='',method='GET',body,download=false,authorization='Session '+token){
  const response = await fetch('/api/projects'+path,{
    method,headers:{Authorization:authorization,'Content-Type':'application/json'},
    body:JSON.stringify(body),signal:AbortSignal.timeout(10000)
  })
  if (!response.ok) {
    if(response.status!==401&&(path.includes('/notifications/read')||path.endsWith('/notifications/desktop')))throw Object.assign(new Error(),{status:response.status})
    if(response.status!==401&&path.endsWith('/workspace-display'))throw Object.assign(new Error(),{status:response.status})
    if(response.status!==401&&path.includes('/operations/'))throw Object.assign(new Error(),{status:response.status})
    if(response.status!==401&&(path.includes('/decision-records')||path.includes('/handoffs')||path.includes('/work-context')))throw Object.assign(new Error(),{status:response.status})
    // Publication paths also match the proposal and requirements handlers below.
    if(response.status!==401 && /^\/[^/]+\/guest\/(?:documents|locales)(?:[/?]|$)/.test(path))
      throw Object.assign(new Error(),{status:response.status})
    if(response.status===422&&/\/issues(?:\/[^/]+(?:\/comments)?)?$/.test(path))
      throw Error(document.documentElement.lang==='ja'?'親課題・依存先・担当・タグ、秘密情報の形式、公開できないURL・画像・連絡先を確認してください。':'Check the parent, dependencies, assignee, tags, secrets, links, images and contact information.')
    if(path.includes('/pulls')&&[400,403,404,409,413].includes(response.status))
      throw Error(({400:dgText('リポジトリ名、ブランチ名、関連課題、入力内容を確認してください。'),403:dgText('この操作の権限がないか、変更に関わった本人は判定できません。'),404:dgText('このプロジェクト内で対象が見つかりません。'),409:dgText('同じ変更が登録済みか、版、接続、操作条件が変わりました。入力を控えてから記録を更新してください。'),413:dgText('変更が大きすぎます。PR を分割してください。')})[response.status])
    if(response.status===422 && (path.endsWith('/constitution')||path.includes('/documents')))
      throw Error(dgText('AIへの操作指示に見える記述があるため、処理を中止しました。文書・理由・抜粋を確認してください。'))
    if(path.endsWith('/plan')&&[400,403,409].includes(response.status))
      throw Error(({400:dgText('変更予定の相対パス、統合順、先行PRを確認してください。'),403:dgText('担当、変更予定または統合順を変更する権限がありません。'),409:dgText('担当・変更予定・照合記録の更新、または統合順の矛盾があります。入力を控えて統合待ちを開き直してください。')})[response.status])
    if(path.endsWith('/logo')&&response.status===409)throw Error(dgText('別の人がロゴを変更しました。設定を開き直してください。'))
    if(path.endsWith('/name')&&response.status===409)throw Error(dgText('別の人が名前を変更しました。入力を控えてから開き直してください。'))
    if(path.endsWith('/name')&&response.status===400)throw Error(dgText('現在と異なる名前を1〜80文字で入力してください。'))
    if(path.includes('/documents/git')&&[400,409].includes(response.status))
      throw Error(response.status===409?dgText('Git の内容または発議が更新されました。最新の状態を取得して確認してください。'):dgText('全ての文書に章があり、現行版と異なる変更があるか確認してください。'))
    if(path.includes('/documents/explanations')&&[400,409].includes(response.status))
      throw Error(response.status===409?dgText('版、担当、受付状態が変わりました。入力を控え、説明の状況を更新してください。'):dgText('対象の版と入力内容・文字数を確認してください。'))
    if(path.includes('/documents')&&[400,409].includes(response.status))
      throw Error(response.status===409?dgText('発議・分析・承認の状況が変わりました。入力を控えてから、最新の内容を確認してください。'):dgText('理由と変更する本文を確認してください。現行版と同じ本文は発議できません。'))
    if(path.endsWith('/constitution')&&response.status===409)throw Error(dgText('憲法かテスト条件が更新されました。入力を控えて開き直してください。'))
    if(path.includes('/requirements')&&response.status===422)throw Error(dgText('プロジェクト憲法の定足数、必要賛成数と提案者の投票条件を確認してください。'))
    if(path.endsWith('/assignee-flow'))throw Error(({400:dgText('種別・状態・引き継ぎ先の重複や不足を確認してください。'),
      409:dgText('担当ルールまたは構成が更新されました。憲章を再読み込みしてください。'),
      422:dgText('担当者の所属と状態に必要な権限を確認してください。')})[response.status]||dgText('担当ルールを取得できません。権限と接続を確認してください。'))
    if(path.endsWith('/review-handoff')&&[400,403,404,409,422].includes(response.status))
      throw Error(response.status===403?dgText('レビューを移管する権限がありません。'):
        dgText('レビューを移管できません。課題を開き直して、状態・担当・担当ルールの最新版を確認してください。'))
    if(path.endsWith('/issue-flow'))throw Error(({400:dgText('開始から全状態に到達し、確認待ちへ進めるようにつないでください。承認段階は別々の承認者で、確認待ち直前の一本道にします。'),
      409:dgText('設定が更新されたか、使用中の状態を削除・種別変更しようとしました。保存済みの図と課題を確認してください。'),
      422:dgText('承認者には検証権限のある有効なメンバーを選んでください。')})[response.status]||dgText('権限と接続を確認してください。'))
    if(path.endsWith('/issue-agents') && method==='PUT' && response.status===409)
      throw Error(dgText('登録内容が変更されたか、上限に達しました。人間の一覧に戻ってAIエージェントを開き直してください。'))
    if(path.endsWith('/issue-agents') && [400,404,409].includes(response.status))
      throw Error(({400:dgText('AI名を確認してください。'),404:dgText('登録が見つかりません。課題を開き直してください。'),
        409:dgText('同じ名前が登録済みか、プロジェクトの上限（128件）に達しました。')})[response.status])
    if(path.includes('/issues/')&&path.endsWith('/tags')&&response.status===403)
      throw Error(dgText('初回タグの担当者または編集権限が変わりました。課題を開き直してください。'))
    if(path.endsWith('/tags') && [400,409,422].includes(response.status))
      throw Error(({400:dgText('ラベルは1〜40文字で入力し、色を指定してください。'),409:dgText('タグが変更されました。「最新の状態に更新」で最新の一覧を確認してください。'),
        422:body.remove?dgText('使用中のタグです。課題から外してから削除してください。'):dgText('同じラベルのタグがあります。')})[response.status])
    if(path.endsWith('/billing') && response.status===409)
      throw Error(dgText('見積または照合記録が一致しません。見積履歴から最新版を開き、再発時は監査人に確認してください。'))
    if(path.split('?')[0].endsWith('/cloud/quotes') && method==='GET' && response.status===409){
      el('quoteArchive').replaceChildren()
      el('quoteArchive').hidden=true
      throw Error(dgText('見積履歴と監査記録が一致しないため、一覧を閉じました。監査人に確認してください。'))
    }
    if(path.includes('/cloud/quotes/') && method==='GET' && response.status===409)
      throw Error(dgText('見積と照合記録の整合性を確認できません。監査人に確認してください。'))
    if(path.includes('/requirements') && [400,403,404,409].includes(response.status))
      throw Error(({400:dgText('議員を2人以上選び、議決条件と入力内容を確認してください。'),403:dgText('議決権または議員の有効期限を確認してください。'),
        404:dgText('このプロジェクトの要件・課題IDを確認してください。'),409:dgText('既に投票済みか、版が変わりました。最新の要件を開いてください。')})[response.status])
    if(path.endsWith('/cloud/rehearsals/confirmation') && response.status===409)
      throw Error(dgText('確認条件が変わったか期限を過ぎました。見積履歴から対象の再見積を開き直してください。'))
    if(path.includes('/cloud/rehearsals') && [409,429].includes(response.status))
      throw Error(response.status===429?dgText('共通予算が不足しています。試験予算を確認してください。'):
        dgText('予約済み、期限切れ、または状態が変わっています。試験予算を更新して見積と実行枠を確認してください。'))
    if(path.includes('/cloud/reference-quotes/')&&response.status===409)
      throw Error(dgText('元の試算または料金表を確認できないため、再比較できません。'))
    if(path.endsWith('/cloud/reference-quotes')&&response.status===409)
      throw Error(dgText('公開料金表を読み込めません。保存済みの料金表を確認してください。'))
    if(path.includes('/journal')&&response.status===409)throw Error(dgText('監査記録の整合性を確認できません。出力を中止しました。'))
    if(response.status===401){
      const expired=authorization.startsWith('Session ')
      if(!expired||authorization==='Session '+token) logout(expired)
      if(expired)throw Error(dgText('ログインの有効期限が切れました。個人用キーを再入力してください。'))
    }
    if(path.endsWith('/guest/preview')||path.includes('/limited/')||path.includes('/ai-transfer'))throw Object.assign(new Error(),{status:response.status})
    if(/\/(join-requests|join-gate|publication)(\/|\?|$)/.test(path))throw Error(({
      400:dgText('選択と期限を確認してください。承認や公開には有効な期限が必要です。'),
      403:dgText('操作に必要な役割、付与できる権限の範囲、期限を確認してください。'),
      404:dgText('受付コードや対象が無効です。現在の受付状況を確認してください。'),
      409:dgText('申請、権限または版が変わったか、すでに登録されています。最新の状況に更新してください。')
    })[response.status]||dgText('情報を取得できません。再読み込みしてください。'))
    if(path.endsWith('/automation') && response.status===409)
      throw Error(dgText('受付状態が変わりました。最新の状態を確認してください。'))
    if(path.endsWith('/clients') && response.status===409 && (await api('/'+selected+'/automation')).stopped){
      await refreshControl()
      throw Error(dgText('緊急停止中のため連携キーを発行できません。'))
    }
    if(path.endsWith('/clients')&&body?.scopes?.includes('triage')&&[400,403,404,409].includes(response.status))
      throw Error(dgText('課題ID、初回タグの有無、担当者とAI送信の許可、キーの発行上限を確認してください。'))
    if(path.endsWith('/clients/mcp-projects')&&[403,404,409].includes(response.status))
      throw Error(response.status===409?dgText('対象のいずれかで連携が停止中か、キーが16件に達しています。各プロジェクトの連携キーを確認してください。'):
        dgText('対象の権限と連携名を確認してください。専用AIと同じ連携名は使えません。'))
    if(path.endsWith('/mcp-group')&&response.status===404)
      throw Error(dgText('キーが見つかりません。有効なキーを再取得してください。'))
    if(path.includes('/clients')&&[400,404,409].includes(response.status))
      throw Error(({400:dgText('連携名・有効時間・対象 ID を確認してください。'),404:dgText('対象が見つかりません。試行群と実行の組み合わせを確認してください。'),409:dgText('有効なキーは最大16件です。不要なキーを失効してください。')})[response.status])
    if(path.endsWith('/video') && response.status===403)
      throw Error(dgText('録画の閲覧許可がありません。最新の記録を取得してください。'))
    if(path.includes('/queue') && [400,403,404,409,429].includes(response.status))
      throw Object.assign(Error(({400:dgText('手順版と試行回数を確認してください。'),403:dgText('実行権限を確認してください。'),
        404:dgText('試行群が見つかりません。'),409:dgText('すでに予約中か、要求内容が異なります。最新を取得してください。'),
        429:dgText('キューが満杯です。時間をおいてください。')})[response.status]),{status:response.status})
    if(response.status===410) throw Error(dgText('期限切れまたは削除済みです。最新の情報を取得してください。'))
    if(response.status===413) throw Error(dgText('容量上限を超えます。添付サイズと使用量を確認してください。'))
    if(path.includes('/protection') && [400,409].includes(response.status))
      throw Error(response.status===400?dgText('容量、保存期間、HTTPS の宛先、保護期限を確認してください。'):dgText('保護中または設定が競合しています。最新の情報を取得してください。'))
    if(path.includes('/comparisons') && [400,403,404,409,503].includes(response.status))
      throw Error(({400:dgText('修正前には修正後より古い版を指定し、判定理由を確認してください。'),403:dgText('比較または判定の権限を確認してください。'),
        404:dgText('対象の試行が見つかりません。試行を更新してください。'),409:dgText('課題・試行・証跡の状態を再確認してください。再比較が必要です。'),
        503:dgText('証跡またはサーバの状態を確認できません。判定履歴を確認してください。')})[response.status])
    if(path.includes('/github'))throw Error(({400:dgText('GitHub の正規 URL を入力してください。'),403:dgText('許可済みのリポジトリと操作権限を確認してください。'),
      409:dgText('リンクまたは投稿の競合です。最新の課題と GitHub を確認してください。'),422:dgText('Issue の URL を確認してください。PR は /pull/ の URL で関連付けます。'),
      502:dgText('GitHub との通信に失敗しました。手元の課題は維持されます。投稿結果は GitHub で確認してください。')})[response.status]||dgText('GitHub の設定と通信状態を確認してください。'))
    if(path.includes('/regressions') && response.status===409)
      throw Error(dgText('共有の手順案を確認し、確定してから再試行してください。承認済みの記録だけを固定できます。'))
    if(path.includes('/recipes') && [400,409].includes(response.status))
      throw Error(response.status===409?dgText('手順案が更新されました。内容を控えてから手順を再取得してください。'):dgText('ハッシュ、対象、期限、期待値と不具合の特徴、試行数を確認してください。'))
    if(response.status===422&&response.headers.get('X-Demiglace-Reason')==='assignee-required')
      throw Error(dgText('担当者を確定できません。課題の担当を選ぶか、管理者に担当者ワークフローと権限の確認を依頼してください。'))
    if(path.endsWith('/transition')&&response.status===422)
      throw Error(dgText('トリアージ担当者が初回のタグを保存してから、この状態に変更してください。'))
    if(path.endsWith('/tags/triage')&&[409,422].includes(response.status))
      throw Error(dgText('担当者、状態、設定のいずれかが更新されました。設定を読み直してください。'))
    if(path.endsWith('/issues')&&method==='POST'&&response.status===403&&body?.fields?.tags?.length)
      throw Error(dgText('起票権限とトリアージ設定を確認してください。初回の制限が有効な場合、タグなしで起票します。'))
    if(path.includes('/issues') && [400,409,422].includes(response.status))
      throw new Error(({400:dgText('入力内容、日付、添付サイズを確認してください。'),409:dgText('他の人が更新しました。入力を控えてから詳細を開き直してください。'),422:dgText('親・依存先の循環、自己参照、担当者の所属、タグが削除されていないかを確認してください。')})[response.status])
    throw new Error(({400:dgText('役割と期限を確認してください。'),401:dgText('キーが無効です。再入力してください。'),
      403:dgText('操作権限がありません。最新の情報に更新してください。'),404:dgText('対象が見つかりません。ログイン名と所属を確認してください。'),
      409:dgText('更新が競合したか、無期限の管理者がいなくなります。最新の情報に更新してください。')})[response.status] || dgText('応答を確認できません。再送する前に最新の情報に更新してください。'))
  }
  if(download) return response.blob()
  if(response.status!==204) return response.json()
}
let nextFocus
function moveFocus(target){
  if(busy){nextFocus=target;return}
  if(!target?.isConnected || !target.getClientRects().length || target.disabled)return false
  if(target.tabIndex<0)target.tabIndex=-1
  target.focus({preventScroll:true})
  target.scrollIntoView({block:target.getBoundingClientRect().height>innerHeight*.75?'start':'nearest'})
  return document.activeElement===target
}
const noticeBar=el('notice')
let noticeTimer,noticeExit,noticeOrigin,autoDismiss=false
function pauseNotice(){
  clearTimeout(noticeTimer)
  noticeExit?.cancel()
  noticeExit=null
}
function scheduleNotice(){
  pauseNotice()
  if(!autoDismiss||document.hidden||noticeBar.matches(':focus-within'))return
  noticeTimer=setTimeout(()=>{
    if(matchMedia('(prefers-reduced-motion: reduce)').matches)return setNotice('')
    const exit=noticeBar.animate([
      {height:noticeBar.offsetHeight+'px',opacity:1,overflow:'hidden'},
      {height:'0px',opacity:0,paddingBlock:'0px',marginBottom:'0px',overflow:'hidden'}
    ],{duration:220,easing:'ease-out',fill:'forwards'})
    noticeExit=exit
    exit.onfinish=()=>{if(noticeExit===exit)setNotice('')}
  },6000)
}
function setNotice(text,origin=null,kind='result'){
  pauseNotice()
  const value=typeof text==='string'?text:''
  noticeOrigin=value?origin:null
  autoDismiss=!!value&&kind==='result'
  el('message').classList.toggle('error',kind==='error')
  el('message').textContent=value
  el('backToAction').hidden=kind!=='error'||!origin||origin===document.body
  el('dismissNotice').hidden=!value||kind==='pending'
  if(autoDismiss)scheduleNotice()
}
noticeBar.addEventListener('focusin',pauseNotice)
noticeBar.addEventListener('focusout',()=>queueMicrotask(scheduleNotice))
document.addEventListener('visibilitychange',scheduleNotice)
function showError(text,origin){
  setNotice(text,origin,'error')
  moveFocus(el('message'))
}
el('dismissNotice').onclick=el('backToAction').onclick=()=>{
  const origin=noticeOrigin
  setNotice('')
  if(!moveFocus(origin)&&!moveFocus(el('login').hidden?el('heading'):el('key')))moveFocus(el('refresh'))
}
async function run(task){
  if(busy) return
  const origin=document.activeElement
  const fallback=origin.closest('details')?.querySelector('summary')||origin.closest('section')?.querySelector('h2,h3')
  nextFocus=null
  busy = true
  el('home').inert = el('login').inert = el('logout').disabled = true
  setNotice(dgText('確認中…'),null,'pending')
  try { setNotice(await task(),origin) }
  catch(error){
    showError(error.constructor===Error ? error.message : dgText('接続を確認して、最新の情報に更新してください。'),origin)
  } finally {
    busy = false
    updateNavigation()
    el('home').inert = el('login').inert = el('logout').disabled = false
    if(nextFocus)moveFocus(nextFocus)
    if(document.activeElement===document.body && origin!==document.body){
      if(!moveFocus(origin)&&!moveFocus(fallback))moveFocus(el('login').hidden?el('refresh'):el('key'))
    }
    nextFocus=null
  }
}
function button(text,action,style=''){
  const b = document.createElement('button')
  b.textContent = text
  b.className = style
  b.onclick = action
  return b
}
function row(id,text,...buttons){
  const item = document.createElement('div')
  item.className = 'item'
  const span = document.createElement('span')
  span.textContent = text
  item.append(span,...buttons)
  el(id).append(item)
  return item
}
function roles(g){
  return g.roles.map(v=>labels[v]).join('・') +
    (g.sensitive.length ? dgText(' ／ 機密許可 ')+g.sensitive.map(v=>kinds[v]).join('・') : '') +
    (g.until ? ' ／ '+new Date(g.until).toLocaleString(dgPreferences.locale)+dgText('まで') : '')
}
let memberBeingEdited
function edit(g,invite=false){
  memberBeingEdited=g
  el('inviteLogin').hidden=!!g
  el('memberIdentity').hidden=!g
  el('memberLogin').textContent=g?.name||''
  el('memberDirectory').hidden=!!g||invite
  el('memberForm').hidden=!g&&!invite
  el('agentPanel').append(el('agentPolicy'))
  el('inviteKind').hidden=!invite
  selectInviteType(false)
  el('inviteHelp').hidden=!invite
  el('backToMembers').hidden=!invite
  el('edit').reset()
  el('name').readOnly = !!g
  el('name').value = g?.name || ''
  el('memberDisplay').value=g?.displayName||''
  el('memberDisplay').placeholder=g?.name||''
  el('mode').textContent = g ? dgText('表示名・役割・期限を変更') : dgText('メンバーを招待')
  el('save').textContent = g ? dgText('変更を保存') : dgText('招待する')
  el('cancel').hidden = !g
  if(!g){previewRoles();return}
  for(const id of ['roles','sensitive'])
    el(id).querySelectorAll('input').forEach(box=>box.checked=g[id].includes(box.value))
  previewRoles()
  if(g.until){
    const d = new Date(g.until)
    el('until').value = new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,19)
  }
  el('until').dataset.initial=el('until').value
  el('memberDisplay').focus()
}
async function refresh(id=selected,duty=id===selected?chosenDuty:''){
  if(!discardDraft()||!leaveBill()||!leaveDecision()) return false
  const initial=el('home').hidden,changed=selected!==id||chosenDuty!==duty
  el('home').classList.add('loadingProject')
  try{
    const project=initial?route().project:null
    await refreshProject(project||id,project&&project!==id?'':duty,!!project)
    if(project&&project!==selected){
      showPage('projectHub','replace')
      throw new Error(dgText('このプロジェクトを開く権限がないか、招待が未承諾です。'))
    }
    if(initial||(!changed&&route().number&&page==='decisions'))await restorePage()
    else showPage(changed?'':page,'replace',true)
    return true
  }finally{
    el('home').classList.remove('loadingProject')
  }
}
async function refreshProject(id,duty,strict=false){
  operationsDesk.reset()
  desktopAlerts.reset()
  settingsDesk.reset()
  resetParticipation()
  resetProjectHistory()
  el('constitution').close()
  clearDuty()
  resetDashboard()
  resetChamber()
  clearIssues()
  initClients()
  initJournal()
  initDevices()
  initCloud()
  el('panel').hidden = true
  el('members').replaceChildren()
  el('projects').replaceChildren()
  const data = await api()
  systemAdmin=data.systemAdmin===true
  el('user').textContent = data.user
  el('webVersion').hidden=!/^\d+\.\d+\.\d+$/.test(data.version)
  el('webVersion').textContent=el('webVersion').hidden?'':'Web v'+data.version
  el('systemRole').hidden=!systemAdmin
  el('create').hidden=!systemAdmin
  el('catalogTitle').textContent=systemAdmin?dgText('プロジェクト一覧'):dgText('参加先')
  el('catalogGuide').textContent=systemAdmin?dgText('デミグラスシステム管理者 ／ プロジェクトの作成と一覧の確認ができます。'):dgText('参加中のプロジェクトを開くか、招待の承諾・参加申請に進んでください。')
  el('otherProjects').replaceChildren()
  el('unassigned').hidden=true
  el('home').hidden = el('logout').hidden = false
  el('login').hidden = true
  clearLogos()
  const active = data.projects.filter(p=>!p.grant.pending)
  if(!id&&!strict&&route().id!=='projectHub'){
    const saved=tabProject(data.user)
    if(saved){
      id=saved
      strict=true
    }
  }
  const landing=systemAdmin&&!id&&(!location.hash||location.hash==='#projectHub')
  selected = active.find(p=>p.id===id)?.id || (strict||landing?undefined:active[0]?.id)
  const p=active.find(x=>x.id===selected)
  workspaceDisplay.bind(p?.workspaceDisplay,data.displayLevels)
  rememberProject(data.user,selected)
  if(p)setDuty(p.grant,selected===id?duty:'')
  desktopAlerts.bind(data.desktopScope)
  rememberSession()
  if(!data.projects.length) el('projects').textContent = dgText('参加中のプロジェクトはありません。')
  for(const p of data.projects){
    if(p.grant.pending){
      row('projects',p.name+dgText(' ／ 招待中 ／ ')+roles(p.grant),button(dgText('参加する'),()=>run(async()=>{
        await api('/'+p.id+'/accept?revision='+p.revision,'POST')
        await refresh(p.id)
  moveFocus(el('heading'))
        return dgText('参加しました。')
      }),'primary'))
    } else {
      const entry = row('projects',p.name+' ／ '+profileName(p.grant.roles),button(dgText('開く'),()=>run(async()=>{
        const again=selected===p.id
        if(await refresh(p.id)&&again)showPage('','replace',true)
      })))
      entry.firstElementChild.append(' ',postScope.badgeFor(p.visibility))
      entry.dataset.project=p.id
      entry.firstElementChild.dataset.profile=profileName(p.grant.roles)
      if(p.hasLogo)loadLogo(p.id,entry)
      if(p.id===selected) entry.classList.add('selected')
    }
  }
  if(systemAdmin){
    const mine=new Set(data.projects.map(x=>x.id))
    for(const other of await api('/catalog')){
      if(mine.has(other.id))continue
      el('unassigned').hidden=false
      row('otherProjects',other.name)
    }
  }
  el('projectHub').open=!selected || data.projects.some(p=>p.grant.pending)
  if(!selected) return
  el('renameProject').hidden=!dutyRoles.includes('manage')
  el('heading').textContent = p.name
  postScope.project(p.visibility)
  el('admin').hidden = true
  el('panel').hidden = false
  initClients(dutyRoles)
  if(!el("clients").hidden&&!dutyRoles.includes('audit')){
    await loadMyAgents()
    if(dutyRoles.includes('read'))await refreshControl()
  }
  initJournal(dutyRoles)
  if(dutyRoles.includes("audit"))await loadJournal()
  initDevices(dutyRoles)
  initCloud(dutyRoles)
  initProtection(dutyRoles)
  await initIssues(dutyRoles)
  if(dutyRoles.includes('legislate')) await loadChamber()
  await documentAlerts.refresh()
  await initDashboard(dutyRoles)
  if(!dutyRoles.includes('manage')) return
  const project = await api('/'+selected+'/members')
  revision = project.revision
  members = Object.values(project.members)
  for (const g of members){
    row('members',(g.displayName?g.displayName+'（@'+g.name+'）':g.name)+' ／ '+profileName(g.roles)+' ／ '+(!g.current?dgText('期限切れ ／ '):g.pending?dgText('招待中 ／ '):'')+roles(g),
      button(dgText('編集'),()=>edit(g)),button(dgText('失効'),()=> {
        if(confirm(g.name+dgText(' の参加または招待を失効させますか？'))) run(async()=>{
          await api('/'+selected+'/members/'+g.name+'?revision='+revision,'DELETE')
          await refresh()
          return dgText('失効しました。')
        })
      },'danger'))
  }
  showMemberGroup(false)
  edit()
  el('admin').hidden = false
}
function form(id,action){ el(id).onsubmit = event=>{event.preventDefault();run(action)} }
form('login',async()=>{
  const key=el('key').value.trim()
  el('key').value=''
  token=(await api('/session','POST',undefined,false,'Bearer '+key)).id
  rememberSession()
  await refresh()
  moveFocus(selected?el('heading'):el('catalogTitle'))
})
form('create',async()=>{
  const p = await api('','POST',{name:el('title').value})
  el('title').value=''
  await refresh(p.id)
  return dgText('作成者に6つの役割を付与しました。機密添付の閲覧には追加の許可が必要です。')
})
form('edit',async()=>{
  if (!memberBeingEdited && members.some(g=>g.name===el('name').value))
    throw new Error(dgText('登録済みのメンバーです。一覧の「編集」から変更してください。'))
  const checked = id=>Array.from(el(id).querySelectorAll(':checked'),box=>box.value)
  const until = el('until').value
  const grant = {revision, roles:checked('roles'),sensitive:checked('sensitive'),until:until?new Date(until).toISOString():null}
  if(grant.roles.includes("audit")&&(grant.roles.length!==1||grant.sensitive.length))throw Error(dgText("監査人は他の役割・機密閲覧許可と併用できません。"))
  if(!grant.roles.length) throw new Error(dgText('役割を1つ以上選択してください。'))
  if(memberBeingEdited){
    grant.displayName=el('memberDisplay').value.trim()
    if(memberBeingEdited.until&&el('until').value===el('until').dataset.initial)grant.until=memberBeingEdited.until
  }
  await api('/'+selected+'/members/'+encodeURIComponent(memberBeingEdited?.name??el('name').value),'PUT',grant)
  await refresh()
  return dgText('保存しました。招待中の利用者は本人の参加操作が必要です。')
})
el('refresh').onclick = ()=>run(()=>refresh())
el('sessionSignOut').onclick=el('logout').onclick=()=>{
  if(discardDraft()&&leaveBill()&&leaveDecision())run(async()=>{
    desktopAlerts.reset()
    try {await api('/session','DELETE')}
    finally {logout()}
  })
}
el('inviteMember').onclick=()=>showPage('admin','push',true,true)
el('backToMembers').onclick=()=>showPage('admin','push',true)
el('cancel').onclick=()=>showPage('admin','replace',true)
