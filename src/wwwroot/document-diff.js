'use strict'

const documentDiff=(()=>{
  // A full edit matrix for two 48,000-character revisions can exhaust a tab.
  // Each bit records where the LCS length increases across a row.
  function prefixLengths(a,b){
    const positions=new Map()
    for(let j=0;j<b.length;j++)
      positions.set(b[j],(positions.get(b[j])??0n)|(1n<<BigInt(j)))
    let row=0n
    for(const value of a){
      const matches=positions.get(value)
      if(matches===undefined)continue
      const x=row|matches
      row=x&~(x-((row<<1n)|1n))
    }
    const bits=row.toString(2),lengths=new Uint32Array(b.length+1)
    for(let j=0;j<b.length;j++)lengths[j+1]=lengths[j]+(bits[bits.length-1-j]==='1'?1:0)
    return lengths
  }

  // Hirschberg's split keeps edits on both sides of an unchanged passage separate.
  function changes(a,b){
    const ranges=[]
    function add(start,end,next,until){
      if(start===end&&next===until)return
      const last=ranges.at(-1)
      if(last&&last.end===start&&last.until===next){
        last.end=end
        last.until=until
      }else ranges.push({start,end,next,until})
    }
    function visit(start,end,next,until){
      while(start<end&&next<until&&a[start]===b[next]){start++;next++}
      while(start<end&&next<until&&a[end-1]===b[until-1]){end--;until--}
      if(start===end||next===until)return add(start,end,next,until)
      if(end-start===1){
        const at=b.indexOf(a[start],next)
        if(at<0||at>=until)return add(start,end,next,until)
        add(start,start,next,at)
        add(end,end,at+1,until)
        return
      }
      const mid=start+Math.floor((end-start)/2),right=b.slice(next,until)
      const leftScore=prefixLengths(a.slice(start,mid),right)
      const rightScore=prefixLengths(a.slice(mid,end).reverse(),right.reverse())
      // Prefer nearer line numbers when a repeated heading admits several optimal matches.
      let best=0,split=0
      for(let j=0;j<=right.length;j++){
        const score=leftScore[j]+rightScore[right.length-j]
        if(score>best||score===best&&Math.abs(mid-start-j)<Math.abs(mid-start-split)){
          best=score
          split=j
        }
      }
      if(!best)return add(start,end,next,until)
      visit(start,mid,next,next+split)
      visit(mid,end,next+split,until)
    }
    visit(0,a.length,0,b.length)
    return ranges
  }

  const segmenter=typeof Intl.Segmenter==='function'?new Intl.Segmenter('ja',{granularity:'grapheme'}):null
  function characters(line){
    return segmenter?Array.from(segmenter.segment(line),s=>s.segment):Array.from(line)
  }
  function compare(before,after){
    const lines=text=>text?text.split(/\r\n?|\n/):[]
    const a=lines(before),b=lines(after)
    return {a,b,ranges:changes(a,b)}
  }

  // Comparing the whole block also aligns words when a paragraph is split across lines.
  function highlights(a,b){
    if(!a.length||!b.length)return [a,b].map(lines=>lines.map(line=>line.length?[[0,line.length]]:[]))
    const left=characters(a.join('\n')),right=characters(b.join('\n'))
    const edits=changes(left,right)
    function split(lines,chars,from,to){
      const spans=lines.map(()=>[])
      let row=0,column=0,edit=0
      for(let i=0;i<chars.length;i++){
        if(chars[i]==='\n'){row++;column=0;continue}
        while(edit<edits.length&&edits[edit][to]<=i)edit++
        const end=column+chars[i].length
        if(edit<edits.length&&i>=edits[edit][from]){
          const last=spans[row].at(-1)
          if(last&&last[1]===column)last[1]=end
          else spans[row].push([column,end])
        }
        column=end
      }
      return spans
    }
    return [split(a,left,'start','end'),split(b,right,'next','until')]
  }
  return {compare,changes,highlights}
})()

function compareDocumentText(grid,old,next){
  const {a,b,ranges}=documentDiff.compare(old,next)
  if(!ranges.length){
    grid.append(node('div',dgText('変更なし'),'diffEmpty'))
    return
  }
  const bar=node('div','','diffBar'),titles=node('div','','diffTitles')
  const body=node('div','','diffBody'),groups=[]
  body.tabIndex=0
  body.setAttribute('role','region')
  body.setAttribute('aria-label',dgText('変更前と変更案を比較'))
  const count=node('span','','diffPosition')
  count.setAttribute('role','status')
  count.setAttribute('aria-atomic','true')
  const back=documentButton('↑ '+dgText('前へ'),()=>move(current-1))
  const forward=documentButton(dgText('次へ')+' ↓',()=>move(current+1))
  back.setAttribute('aria-label',dgText('前の変更'))
  forward.setAttribute('aria-label',dgText('次の変更'))
  const controls=node('div','','diffControls')
  controls.append(back,count,forward)
  const removed=ranges.reduce((sum,r)=>sum+r.end-r.start,0)
  const added=ranges.reduce((sum,r)=>sum+r.until-r.next,0)
  for(const [label,n,sign,cls] of [[dgText('変更前'),removed,'−','minus'],[dgText('変更案'),added,'+','plus']]){
    const title=node('strong',label)
    title.append(node('span',sign+n,cls))
    titles.append(title)
  }
  const full=documentButton(dgText('全文を表示'),toggleContext)
  full.setAttribute('aria-expanded','false')
  bar.append(controls,full)
  let current=-1,scrollTarget=0

  function select(index){
    if(index===current)return
    groups[current]?.removeAttribute('aria-current')
    current=index
    groups[current].setAttribute('aria-current','true')
    count.textContent=dgText('変更')+' '+(current+1)+' / '+ranges.length
    // Native disabled would lose keyboard focus on reaching either end.
    back.setAttribute('aria-disabled',String(current===0))
    forward.setAttribute('aria-disabled',String(current===ranges.length-1))
  }
  function move(index){
    if(index<0||index>=groups.length)return
    select(index)
    body.scrollTop=groups[index].offsetTop-36
    scrollTarget=body.scrollTop
  }
  body.onscroll=()=>{
    if(body.scrollTop===scrollTarget)return
    const top=body.scrollTop+36
    let lo=0,hi=groups.length
    while(lo<hi){
      const mid=(lo+hi)>>1
      if(groups[mid].offsetTop+groups[mid].offsetHeight<=top)lo=mid+1
      else hi=mid
    }
    if(lo<groups.length&&groups[lo].offsetTop<body.scrollTop+body.clientHeight)select(lo)
    scrollTarget=body.scrollTop
  }
  function toggleContext(){
    const show=full.getAttribute('aria-expanded')!=='true'
    full.setAttribute('aria-expanded',String(show))
    full.textContent=dgText(show?'変更周辺を表示':'全文を表示')
    draw(show)
  }
  function cell(side,n,line,spans){
    const el=node('div','','diffLine '+side)
    const sign=side==='minus'?'−':side==='plus'?'+':''
    const number=node('span',String(n+1),'diffNumber')
    const text=node('span','','diffText')
    text.dir='auto'
    if(!spans)text.textContent=line
    else{
      let position=0
      for(const [from,to] of spans){
        if(position<from)text.append(line.slice(position,from))
        text.append(node('mark',line.slice(from,to)))
        position=to
      }
      if(position<line.length)text.append(line.slice(position))
    }
    el.append(number,node('span',sign,'diffSign'),text)
    return el
  }
  function context(parent,start,end,next,all){
    function lines(from,to){
      for(let i=from;i<to;i++){
        const row=node('div','','diffRow diffSame')
        row.append(cell('',i,a[i]),cell('',next+i-start,a[i]))
        parent.append(row)
      }
    }
    const left=start===0&&next===0?0:3,right=end===a.length&&next+end-start===b.length?0:3
    if(all||end-start<=left+right+1)return lines(start,end)
    lines(start,start+left)
    const gap=node('div',dgText('未変更の{n}行を省略').replace('{n}',end-start-left-right),'diffGap')
    parent.append(gap)
    lines(end-right,end)
  }
  function draw(all){
    const content=document.createDocumentFragment()
    groups.length=0
    let start=0,next=0
    for(const r of ranges){
      context(content,start,r.start,next,all)
      const group=node('div','','diffHunk'),index=groups.length
      groups.push(group)
      group.onclick=()=>select(index)
      const removed=a.slice(r.start,r.end),added=b.slice(r.next,r.until)
      const [minus,plus]=documentDiff.highlights(removed,added)
      for(let i=0;i<Math.max(removed.length,added.length);i++){
        const row=node('div','','diffRow')
        if(i<removed.length)row.append(cell('minus',r.start+i,removed[i],minus[i]))
        if(i<added.length)row.append(cell('plus',r.next+i,added[i],plus[i]))
        group.append(row)
      }
      content.append(group)
      start=r.end
      next=r.until
    }
    context(content,start,a.length,next,all)
    body.replaceChildren(content)
    full.hidden=!all&&!body.querySelector('.diffGap')
    const resume=Math.max(current,0)
    current=-1
    move(resume)
  }
  grid.replaceChildren(bar,titles,body)
  draw(false)
}
