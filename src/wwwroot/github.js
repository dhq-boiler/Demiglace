'use strict'
let gitSettings
const gitPath=()=>'/'+selected+'/github'
function resetGit(){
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
    el('gitSetup').textContent=list.length?'許可済み ／ '+list.join('、'):
      '未設定です。管理者がリポジトリを許可すると取り込めます。プロジェクト ID ／ '+selected
    el('gitImportForm').hidden=!list.length
  }catch(error){el('gitSetup').textContent=error.message}
}
function drawGit(data){
  const panel=el('gitPanel'),box=el('gitLinks'),delivery=el('gitDelivery')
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
  el('gitCount').textContent='コード変更 ／ PR '+pulls+' 件 ・ 関連リンク計 '+data.links.length+' 件'
  if(!data.links.length)box.append(node('p',edit?'下の欄から PR やコミットを関連付けられます。':
    writable?'関連リンクはありません。GitHub の接続設定と許可リポジトリを確認してください。':'関連リンクはありません。'))
  el('gitAttach').hidden=!edit
  el('gitSource').hidden=!data.source
  if(data.source)el('gitText').textContent=data.source.title+'\n\n'+(data.source.body||'')
  for(const link of data.links){
    const line=node('div','','line')
    const a=node('a',link.repository+' ／ '+({pull:'PR #',issues:'Issue #',commit:'コミット '})[link.kind]+link.reference+' ↗')
    a.href=link.url
    a.target='_blank'
    a.rel='noopener noreferrer'
    line.append(a)
    box.append(line)

    const allowed=edit && gitSettings.repositories.some(x=>x.toLowerCase()===link.repository)
    if(link.kind==='pull'){
      const diff=node('a','差分を見る ↗')
      diff.href=link.url+'/files'
      diff.target='_blank'
      diff.rel='noopener noreferrer'
      line.append(diff)
      if(allowed)pullControls(box,line,link)
      else line.append(node('span','状態未確認'))
    }
    if(link.kind!=='issues')continue
    if(allowed)line.append(button('原文を再取得',()=>run(()=>importGit(link.url,current.id))))
    if(data.delivery){
      const names={pending:'送信結果の確認待ち',failed:'送信前に中止',unknown:'送信結果不明。GitHub で確認してください',sent:'投稿済み'}
      delivery.append(node('p','追跡コメント ／ '+names[data.delivery.state]+' ／ '+localDate(data.delivery.at)))
      if(data.delivery.state!=='failed')continue
    }
    if(allowed && gitSettings.canPost){
      const message=gitSettings.message
      delivery.append(node('p','外部投稿先 ／ '+link.url),node('blockquote',message),
        button('定型コメントの投稿を確認',()=>run(async()=>{
          if(!confirm(link.url+' に次のコメントを投稿しますか？\n\n'+message+'\n\nこの課題からの投稿は一度だけです。'))return
          try{
            await api(gitPath()+'/'+current.id+'/comment','POST',{url:link.url,revision:current.revision,message,approved:true})
          }finally{await refreshGit()}
          return 'GitHub に追跡コメントを投稿しました。'
        })))
    }
  }
}
function pullControls(box,line,link){
  const path=gitPath()+'/'+current.id+'/pull'
  const result=node('div','未確認。照合時に GitHub から取得します。','pullResult')
  result.setAttribute('role','status')
  let previous
  const check=button('PRを照合',async()=>{
    check.disabled=true
    result.textContent='GitHub に照合中…'
    try{
      const p=await api(path,'POST',{url:link.url})
      const label={open:'未統合',draft:'下書き',withdrawn:'未統合で終了',merged:'統合済み'}
      const changed=previous && ['target','head'].some(k=>previous[k].sha!==p[k].sha||previous[k].branch!==p[k].branch)
      const note=previous&&previous.id!==p.id?'PR の識別子が変わりました。関連付けを確認してください。':
        changed?'前回からコミットまたはブランチが変更されました。再検証が必要です。':
        '要件適合チェック・統合許可は含みません。'
      result.replaceChildren(node('strong',label[p.state]+' ／ '+localDate(p.checkedAt)+' 時点'))
      for(const [key,title] of [['target','統合先'],['head','提案側']]){
        const row=node('div',title+'　')
        row.append(node('bdi',p[key].branch),node('code',p[key].sha))
        result.append(row)
      }
      if(p.mergedCommit)result.append(node('div','統合コミット'),node('code',p.mergedCommit))
      result.append(node('div',note))
      previous=p
    }catch{
      result.textContent='未確認。GitHub の接続・権限と PR の URL を確認して再照合してください。'
    }finally{
      check.disabled=false
      check.textContent='再照合'
    }
  })
  check.type='button'
  line.append(check)
  box.append(result)
}
async function refreshGit(){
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
  return result.created?'課題を取り込みました。':result.exists?'既存の課題を維持しました。':'リンクを追加しました。'
}
el('gitFetch').onclick=()=>run(()=>importGit(el('gitUrl').value.trim()))
el('gitAdd').onclick=()=>run(()=>importGit(el('gitRef').value.trim(),current.id))
