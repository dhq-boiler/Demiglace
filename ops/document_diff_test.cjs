'use strict'
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInThisContext}=require('node:vm')
const source=readFileSync('src/wwwroot/document-diff.js','utf8')
const {compare,changes,highlights}=runInThisContext('(()=>{'+source+';return documentDiff})()')

const lines=Array.from({length:100},(_,i)=>'段落 '+(i+1))
const edited=lines.slice()
edited[1]='更新 A'
edited[98]='更新 B'
assert.deepEqual(compare(lines.join('\n'),edited.join('\n')).ranges,[
  {start:1,end:2,next:1,until:2},{start:98,end:99,next:98,until:99}])
assert.deepEqual(compare('','').ranges,[])
assert.deepEqual(compare('あ\r\nい','あ\nい').ranges,[])
assert.deepEqual(compare('あ','あ\n').ranges,[{start:1,end:1,next:1,until:2}])
assert.deepEqual(compare('','一\n二').ranges,[{start:0,end:0,next:0,until:2}])
assert.deepEqual(compare('一\n二','').ranges,[{start:0,end:2,next:0,until:0}])
assert.deepEqual(compare('x\n\nx\n','x\nx\n').ranges,[{start:1,end:2,next:1,until:1}])
assert.deepEqual(compare('A\n## 説明\n1\n## 説明\n2\nD','B\n## 説明\n1\n## 説明\n3\nD').ranges,
  [{start:0,end:1,next:0,until:1},{start:4,end:5,next:4,until:5}])
console.log('PASS G1 two edits among 100 lines, duplicates, blank lines, endings, new and deleted chapters')

function marked(a,b){
  return highlights(a,b).map((rows,i)=>rows.map((spans,j)=>spans.map(([from,to])=>[a,b][i][j].slice(from,to))))
}
assert.deepEqual(marked(['送料は100円、上限は30件。'],['送料は150円、上限は40件。']),[[['0','3']],[['5','4']]])
assert.deepEqual(marked(['説明 👩🏽‍💻 は\u3099'],['説明 👨🏽‍💻 は\u309A']),[[['👩🏽‍💻','は\u3099']],[['👨🏽‍💻','は\u309A']]])
assert.deepEqual(marked([],['章','','本文','']),[[],[['章'],[],['本文'],[]]])
assert.deepEqual(marked(['A B'],['A  B']),[[[]],[[' ']]])
assert.deepEqual(marked(['見出し','値: 10'],['段落','見出し','値: 20']),[[[],['1']],[['段落'],[],['2']]])
assert.deepEqual(marked(['前文。次の文。'],['前文。','次の文。']),[[[]],[[],[]]])
const prefix='要'.repeat(23999),middle='件'.repeat(23999)
assert.deepEqual(marked([prefix+'甲'+middle+'乙'],[prefix+'丙'+middle+'丁']),[[['甲','乙']],[['丙','丁']]])
console.log('PASS G2 distinct edits within a line, graphemes, significant spaces, reflow and 48,000 UTF-16 units')

function minimumEdits(a,b){
  const cost=Array.from({length:b.length+1},(_,j)=>j)
  for(let i=1;i<=a.length;i++){
    let previous=cost[0]
    cost[0]=i
    for(let j=1;j<=b.length;j++){
      const original=cost[j]
      cost[j]=a[i-1]===b[j-1]?previous:1+Math.min(cost[j-1],cost[j])
      previous=original
    }
  }
  return cost[b.length]
}
function check(a,b){
  const ranges=changes(a,b)
  let i=0,j=0,edits=0
  for(const {start,end,next,until} of ranges){
    assert(i<=start&&start<=end&&end<=a.length&&j<=next&&next<=until&&until<=b.length)
    assert(start<end||next<until)
    assert(!edits||i<start)
    assert.deepEqual(a.slice(i,start),b.slice(j,next))
    edits+=end-start+until-next
    i=end
    j=until
  }
  assert.deepEqual(a.slice(i),b.slice(j))
  assert.equal(edits,minimumEdits(a,b))
}
const words=[[]]
for(let i=0;i<6;i++)for(const w of words.filter(w=>w.length===i))words.push([...w,''],[...w,'x'])
for(const a of words)for(const b of words)check(a,b)
let seed=182
const random=n=>(seed=seed*16807%2147483647)%n
const sample=()=>Array.from({length:random(100)},()=>['同じ','', '## 内容','B','A'][random(5)])
for(let i=0;i<800;i++)check(sample(),sample())
console.log('PASS G3 minimal insertions and deletions, intact context and ordering against a reference algorithm in 16,929 cases')
