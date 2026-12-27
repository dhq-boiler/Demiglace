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
  panel.hidden=!data||(!data.links.length&&!edit)
  if(panel.hidden)return
  el('gitCount').textContent='GitHub ／ 関連リンク '+data.links.length+' 件'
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
    if(link.kind!=='issues')continue
    const allowed=edit && gitSettings.repositories.some(x=>x.toLowerCase()===link.repository)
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
