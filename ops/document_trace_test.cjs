const assert=require('node:assert/strict')
const fs=require('node:fs')
const vm=require('node:vm')
const inspect=vm.runInNewContext(fs.readFileSync('src/wwwroot/document-trace.js','utf8')+'\ndocumentTrace.inspect',
  {dgText:value=>value,documentTitles:{requirements:'要件定義書',basic:'基本設計書',detailed:'詳細設計書'}})
const req='### 要求 R-001\n- 要求：過大な申請を防ぐ\n- 出所：合成報告\n- 目的：過負荷を防ぐ\n- 要件：上限を設ける\n- 受入れ基準：20件以下'
const basic='### 要求 R-001\n- 設計：保存前に検査\n- 制約・例外：超過なら差し戻す\n- 判断理由：一部保存を防ぐ'
const detail='### 要求 R-001\n- 検証方法：境界値試験\n- 期待結果：20件保存\n- 反例：21件なら保存しない\n- 運用・再評価：超過ログを週次確認'
const docs=(r=req,b=basic,d=detail)=>[{kind:'requirements',body:r},{kind:'basic',body:b},{kind:'detailed',body:d}]
assert.equal(inspect(docs('任意の文章','~~~\n'+basic+'\n~~~','    ### 要求 R-001')).length,0)
assert.equal(inspect(docs())[0].issues.length,0)
const update=inspect(docs(),[{kind:'requirements',body:req.replace('20','30')}])[0]
assert.equal(update.prior.requirements[0].values.get('受入れ基準'),'20件以下')
assert.equal(update.current.requirements[0].values.get('受入れ基準'),'30件以下')
assert.equal(update.changed.length,1)
assert.match(update.issues.join(),/変更していない/)
const removed=inspect(docs(),docs('','',''))
assert.equal(removed.length,1)
assert.match(removed[0].issues.join(),/全ての文書から削除/)
assert.match(inspect(docs(),docs('',basic,detail))[0].issues.join(),/要件定義書に記載なし/)
const conflict=inspect(docs(req+'\n'+req,basic+'\n- 設計：別案\n- 人が判断する範囲：全件',detail+'\n- 検証証拠：未記入'))[0]
for(const label of ['IDが重複','項目が重複','誤り・停止時の対応','検証証拠'])assert(conflict.issues.join().includes(label))
const pending=inspect(docs(req.replace('20件以下','要確認')+'\n## 補足\n- 受入れ基準：30件以下'))[0]
assert.match(pending.issues.join(),/受入れ基準/)
assert.equal(inspect(docs(),docs(req.replaceAll('\n','\r\n')))[0].changed.length,0)
console.log('PASS D9 free text, code examples, versioned scope, removals, duplicates, uncertain values and review gaps')
