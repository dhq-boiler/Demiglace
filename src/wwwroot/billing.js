'use strict'

async function statementDigest(source){
  if(!source?.size || source.size>16*1024*1024)throw Error('空でない 16 MiB 以下の明細を選んでください。')
  const bytes=await crypto.subtle.digest('SHA-256',await source.arrayBuffer())
  return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('')
}

function billingPanel(q,best,latest){
  const count=q.input.demand.count
  const box=node('details','','billing')
  const summary=node('summary','')
  const record=node('div','')
  const route=quotePath()+'/'+q.id+'/billing'
  const target=quoteProviders[best.scope.provider]+' ／ '+best.scope.region+' ／ '+best.scope.sku+' ・ '+count+' 回分'
  const delta=value=>(value>0?'+':'')+quoteMoney(value)
  box.append(summary,node('p',target),node('p','手入力による照合です。事業者による検証や試験予算への加算は行いません。'),record)

  function display(bill){
    summary.textContent=latest?'請求明細との照合（手入力） ・ 見積との差 '+delta(latest.differenceYen):'請求明細との照合 ・ 未登録'
    if(!bill)return
    const prior=bill.revision!==latest.revision
    const title=node('h4',(prior?'旧版':'最新版')+' ・ 第'+bill.revision+'版')
    title.tabIndex=-1
    const amount=node('p','総額 '+quoteMoney(bill.totalYen)+' ／ 見積 '+quoteMoney(bill.estimateYen)+
      ' ／ 差額 '+delta(bill.differenceYen),bill.differenceYen>0?'overEstimate':'quoteNotice')
    record.replaceChildren(title,amount,node('p','請求額 '+quoteMoney(bill.input.billedYen)+' ・ その他 '+quoteMoney(bill.input.otherYen)))
    if(bill.totalYen>bill.upperYen)record.append(node('strong','上限見積 '+quoteMoney(bill.upperYen)+' を超過'))
    const proof=node('details','')
    proof.append(node('summary','照合記録'),node('p',quoteDate(bill.recorded)+'（日本時間） ・ 登録者 ID '+bill.actor),
      node('p','明細 SHA-256　'+bill.input.digest))
    const verify=node('label','手元のファイルと比較（16 MiB まで・送信なし）')
    const local=Object.assign(node('input',''),{type:'file'})
    const status=node('p','')
    status.setAttribute('role','status')
    verify.append(local)
    proof.append(verify,status)
    let sequence=0
    local.onchange=async()=>{
      const current=++sequence
      const source=local.files[0]
      status.className=''
      status.textContent=source?'比較中…':''
      if(!source)return
      try{
        const same=await statementDigest(source)===bill.input.digest
        if(sequence!==current)return
        status.className=same?'quoteNotice':'overEstimate'
        status.textContent=same?'登録時の明細と一致しました。金額の正しさは別途確認してください。':'登録時の明細と一致しません。'
      }catch(error){
        if(sequence===current)status.textContent=error.message
      }
    }
    record.append(proof)
    const nav=node('div','','quoteChecks')
    function show(version){
      return ()=>run(async()=>{
        const item=version===latest.revision?latest:await api(route+'/'+version)
        display(item)
        nextFocus=record.firstChild
      })
    }
    if(bill.revision>1)nav.append(button('前の版を見る',show(bill.revision-1)))
    if(prior)nav.append(button('最新版に戻る',show(latest.revision)))
    record.append(nav)
    if(form)form.hidden=prior
  }

  let form
  if(!el('referenceForm').hidden){
    form=node('form','')
    const amounts=node('div','','quoteGrid')
    function amount(label){
      const wrap=node('label',label)
      const field=Object.assign(node('input',''),{type:'number',required:true,min:'0',max:'1000000000',step:'0.00000001'})
      wrap.append(field)
      amounts.append(wrap)
      return field
    }
    const billed=amount('対象分の請求額（税込・円）')
    const extra=amount('請求外の費用（税込・円）')
    const fileLabel=node('label','照合した明細ファイル（16 MiB まで）')
    const file=Object.assign(node('input',''),{type:'file',required:true})
    fileLabel.append(file)
    const save=node('button',latest?'訂正版を保存':'照合結果を保存')
    form.append(node('p',count+' 回分の合計を入力してください。費用がない場合は 0 を入力します。'),
      amounts,fileLabel,node('p','ファイル名と原本は送信しません。金額とブラウザで計算した SHA-256 を記録します。'),save)
    form.onsubmit=e=>{
      e.preventDefault()
      run(async()=>{
        const digest=await statementDigest(file.files[0])
        latest=await api(route,'POST',{revision:latest?.revision??0,candidate:q.selected,count,
          billedYen:billed.valueAsNumber,otherYen:extra.valueAsNumber,digest})
        renderQuote(q,{billing:latest})
        const updated=el('quoteOutput').querySelector('.billing')
        updated.open=true
        nextFocus=updated.querySelector('h4')
        return '照合結果を保存しました。'
      })
    }
    box.append(form)
  }
  display(latest)
  return box
}
