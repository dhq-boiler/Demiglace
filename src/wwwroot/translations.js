'use strict'
issueTool('translationPanel','translations',({data,root,status,refresh,button,add})=>{
  const languages={en:'English',ja:'日本語','zh-Hans':'简体中文','zh-Hant':'繁體中文',ko:'한국어',fr:'Français',de:'Deutsch',es:'Español',pt:'Português',vi:'Tiếng Việt'}
  const fields={title:'件名 / Title',body:'本文 / Description',expected:'期待結果 / Expected',actual:'実際の結果 / Actual',steps:'手順 / Steps'}
  const messages={pending:'翻訳待ち / Pending',answered:'翻訳済み / Translated',failed:'翻訳に失敗しました / Failed',
    cancelled:'依頼を取り消しました / Cancelled',expired:'期限切れ / Expired',stale:'版または権限が変わりました / Out of date'}
  const request=data.request
  status.textContent=[messages[data.status],data.block].filter(Boolean).join(' ・ ')
  if(request){
    add(root,'strong',fields[request.field]+' → '+languages[request.language]+' ／ v'+data.revision)
    const pair=add(root,'div','')
    pair.className='translationPair'
    for(const [name,text] of [['原文 / Original',data.sources[request.field]],['AI参考訳 / AI translation',request.translation]]){
      if(!text)continue
      const box=add(pair,'article','')
      add(box,'strong',name)
      const body=add(box,'pre',text)
      body.dir='auto'
      if(text===request.translation)body.lang=request.language
    }
    if(data.status==='pending'){
      add(root,'p','担当 '+data.agent+' ／ '+new Date(request.until).toLocaleString()+' まで有効。担当の起動後に更新してください。')
      add(root,'code','Issue '+current.id+' ／ Request '+request.id)
      button(root,'依頼を取り消す / Cancel',()=>refresh('/'+request.id,undefined,'DELETE'))
      return
    }
  }
  if(!data.write||data.block){
    if(!data.write)add(root,'p','依頼には課題の編集権限が必要です。 / Write access required.')
    return
  }
  const options=Object.fromEntries(Object.keys(data.sources).map(k=>[k,fields[k]]))
  const source=toolField(root,'翻訳する項目 / Source',options)
  const lang=navigator.language
  const pref=lang.startsWith('zh')?(/TW|HK|Hant/i.test(lang)?'zh-Hant':'zh-Hans'):lang.split('-')[0]
  const target=toolField(root,'翻訳先 / Translate to',languages,languages[pref]?pref:'en')
  add(root,'strong','送信する原文 / Text to send')
  const preview=add(root,'pre','')
  preview.dir='auto'
  add(root,'p','担当 '+data.agent+' にこの項目だけを渡します。機密情報は送らないでください。原文は変わりません。 / Only this field will be shared. Do not send secrets.')
  const label=add(root,'label','この原文と翻訳先を確認しました / I approve this text and language')
  const consent=document.createElement('input')
  consent.type='checkbox'
  label.prepend(consent)
  const send=button(root,'翻訳を依頼 / Request translation',()=>refresh('',{
    revision:data.revision,latest:data.latest,field:source.value,language:target.value,confirmed:consent.checked}))
  function update(){
    const value=data.sources[source.value]
    preview.textContent=value
    consent.checked=false
    consent.disabled=value.length>8000
    send.disabled=true
    if(consent.disabled)preview.textContent+='\n8,000文字を超える項目は送信できません。'
  }
  source.onchange=target.onchange=update
  consent.onchange=()=>{send.disabled=!consent.checked}
  update()
})
