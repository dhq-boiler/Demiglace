'use strict'
function tagChip(tag,choice=false){
  const chip=document.createElement(choice?'label':'span')
  chip.className='tagChip'
  const dot=document.createElement('span')
  dot.className='tagDot'
  dot.style.backgroundColor=/^#[0-9a-f]{6}$/i.test(tag.color)?tag.color:'#82958e'
  const name=document.createElement('bdi')
  name.textContent=tag.label
  chip.append(dot,name)
  return chip
}
function timelineTagDelta(item,delta){
  const text=(ja,en)=>document.documentElement.lang==='ja'?ja:en
  const list=document.createElement('ul')
  list.className='timelineTags'
  for(const [key,action] of [['added',text('追加したタグ','Tag added')],['removed',text('解除したタグ','Tag removed')]]){
    if(!delta[key].length)continue
    const row=document.createElement('li')
    row.className='tagGroup'
    const verb=document.createElement('strong')
    verb.textContent=action
    row.append(verb)
    for(const [i,label] of delta[key].entries()){
      row.append(tagChip({color:delta.palette?.[key]?.[i],
        label:label??text('当時のラベルの記録なし','Historical label unavailable')}))
    }
    list.append(row)
  }
  item.append(list)
  if(delta.palette?.recovered){
    const source=document.createElement('small')
    source.textContent=text('旧履歴のタグIDとタグ台帳を照合','Matched by tag ID in the legacy history')
    item.append(source)
  }
}
