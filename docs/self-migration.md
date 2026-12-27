# 自己開発の旧作業ID対応表

[本番の課題一覧](https://demiglace.dhq-boiler.dev/members.html#issues) ｜ [運用手順](self-development.md) ｜ [移行時の旧計画](tasks.wbs.yaml)

2026-12-27 に旧版 9319c4cfcc96 の68作業を65課題に対応付けた。既存11件には旧作業14件をコメントで紐付け、完了35件と未完了19件を新規作成した。#1 は立ち上げと改善確認を含む元の親課題で、移行時も作業中。#6 は議決と設計2件の記録を含む。既存11件の状態・版・タイトルは変更していない。

旧計画の14工程は分類に利用した。新規課題のマイルストーンに工程名と旧ID、本文に見積・残工数と出典を記録した。工程全体のメモは各工程の先頭作業に保存した。既存課題の履歴と移行時の状態変更は正式な議決・司法審査を代替しない。表は移行時の対応のみを示し、最新状態はリンク先で確認する。

| 旧作業ID | 本番課題 | 題名 |
|---|---|---|
| gov-cycle | [#1](https://demiglace.dhq-boiler.dev/members.html#reportTop/81c9f398-7c88-43dd-a875-061ff7ff3d23) | DG-001｜自分で実装した変更を自分で合格にできないようにする |
| gov-boot | [#1](https://demiglace.dhq-boiler.dev/members.html#reportTop/81c9f398-7c88-43dd-a875-061ff7ff3d23) | DG-001｜自分で実装した変更を自分で合格にできないようにする |
| gov-gate | [#2](https://demiglace.dhq-boiler.dev/members.html#reportTop/c7dbbf4a-a110-49ed-91ed-0ff7576bff33) | 行政｜要件版・担当・証拠を照合する判定器を試作 |
| gov-challenge | [#3](https://demiglace.dhq-boiler.dev/members.html#reportTop/fa0ae448-9712-4307-a8b6-ca972e468c4c) | 司法｜実装前に定めた8条件を独立検証 |
| gov-ops | [#4](https://demiglace.dhq-boiler.dev/members.html#reportTop/df48af46-41a9-47f8-b641-80e4870b5895) | 運用｜専用環境の復元と本人証明書の更新を検証 |
| gov-identity | [#5](https://demiglace.dhq-boiler.dev/members.html#reportTop/a2fba451-8c70-4465-b531-8773eea09d60) | DG-002｜同じ変更の実装・監督・独立検証の兼任を防ぐ |
| gov-vote | [#6](https://demiglace.dhq-boiler.dev/members.html#reportTop/7a821cf5-ecbb-4470-982c-63070be9f271) | DG-003｜人間が要件を議決し、改版で旧承認を失効させる |
| multi | [#6](https://demiglace.dhq-boiler.dev/members.html#reportTop/7a821cf5-ecbb-4470-982c-63070be9f271) | DG-003｜人間が要件を議決し、改版で旧承認を失効させる |
| trace | [#6](https://demiglace.dhq-boiler.dev/members.html#reportTop/7a821cf5-ecbb-4470-982c-63070be9f271) | DG-003｜人間が要件を議決し、改版で旧承認を失効させる |
| gov-do | [#7](https://demiglace.dhq-boiler.dev/members.html#reportTop/1a37d5c7-5751-460f-8f8f-80277513bf94) | DG-004｜承認済み要件に沿って行政AIに作業を委託し、上限で止める |
| gov-check | [#8](https://demiglace.dhq-boiler.dev/members.html#reportTop/d04d2aaa-f639-4a9c-ad20-e3d4ef3a7341) | DG-005｜司法AIの試験計画を固定し証拠から独立判定する |
| gov-loop | [#9](https://demiglace.dhq-boiler.dev/members.html#reportTop/1daaabe3-f26a-4670-97cc-33e10b2517a7) | DG-006｜要件と成果物を双方向に追跡し、判定から改善へつなぐ |
| gov-view | [#10](https://demiglace.dhq-boiler.dev/members.html#reportTop/8b17b79a-fe9b-4a73-a90f-6f9b77dba7b5) | DG-007｜人間の判断待ちと要件充足率を根拠付きで表示する |
| gov-acceptance | [#11](https://demiglace.dhq-boiler.dev/members.html#reportTop/a8218197-8963-4f89-8c2a-525df014233c) | DG-008 A16〜A23 自己開発の独立受入と監査 |
| agent-poc | [#12](https://demiglace.dhq-boiler.dev/members.html#reportTop/36e3f58d-8087-4e76-81dd-7615c93444c1) | 手元のAI起動とVS接続の可否を判定する |
| replay-poc | [#13](https://demiglace.dhq-boiler.dev/members.html#reportTop/7a8ee68b-02af-4198-988a-5e9dfd8122ac) | 同じ手順で修正と再発を見分けられるか判定する |
| design | [#14](https://demiglace.dhq-boiler.dev/members.html#reportTop/c3882c23-80c8-4560-8959-c85472b2faa4) | データ構造と権限・実行境界を決める |
| silver-load | [#15](https://demiglace.dhq-boiler.dev/members.html#reportTop/f6f30ad4-7c05-4c34-af7c-9c3841ed9102) | 課題1万件・操作10万件の保存と5クライアントの応答性を測る |
| silver-safety | [#16](https://demiglace.dhq-boiler.dev/members.html#reportTop/fa973e73-5dff-4d8a-9ac3-151d34ced667) | データ制約・排他・復旧・Docker永続化を検証して採否を決める |
| compose | [#17](https://demiglace.dhq-boiler.dev/members.html#reportTop/e031be0c-bb9e-417d-a555-214b2c5aabdb) | Docker ComposeでWeb・API・ジョブ・永続ストレージを起動する |
| auth | [#18](https://demiglace.dhq-boiler.dev/members.html#reportTop/4d25a86f-0ace-4977-bf47-e6d97941390e) | プロジェクト別のメンバーと操作権限を管理する |
| issue | [#19](https://demiglace.dhq-boiler.dev/members.html#reportTop/651aa1cf-6f4a-4250-b8d4-2920c582a156) | 課題・依存関係・不具合報告を登録できるようにする |
| protect | [#20](https://demiglace.dhq-boiler.dev/members.html#reportTop/324d6442-0682-4759-a0bb-164176cc7d6e) | 証跡の送信制御・暗号化・保存期限を実装する |
| board | [#21](https://demiglace.dhq-boiler.dev/members.html#reportTop/2e30aa7e-931b-4bd2-8b18-fd61023c23dc) | 一覧・検索・カンバンと通知を連動させる |
| backup | [#22](https://demiglace.dhq-boiler.dev/members.html#reportTop/7c2c3d08-f0b8-4ac4-bbed-0ffabf8a006e) | バックアップ・復元・エクスポートを実装する |
| recipe | [#23](https://demiglace.dhq-boiler.dev/members.html#reportTop/84d26ff2-ce24-4d18-b9cf-632ad7eb887d) | 手順の版管理・環境固定・期待値判定を実装する |
| queue | [#24](https://demiglace.dhq-boiler.dev/members.html#reportTop/6d5ab8f5-6de3-4242-bc4b-09c50b2a350b) | 実行キューと取消・再試行・後処理を実装する |
| audit | [#25](https://demiglace.dhq-boiler.dev/members.html#reportTop/e3c2e274-a0e8-459e-8f2c-d92ec551eaeb) | システム監査人が権限・操作・実行の記録を検査できるようにする |
| pair | [#26](https://demiglace.dhq-boiler.dev/members.html#reportTop/2fdc0fe2-6eb2-4fa0-b7fe-27db0018e71c) | 端末を登録し、能力・隔離・競合を事前検査する |
| api | [#27](https://demiglace.dhq-boiler.dev/members.html#reportTop/18ec1252-5a60-4bc5-b079-c22799f9094e) | REST・MCPで課題・実行・証跡を扱えるようにする |
| vs | [#28](https://demiglace.dhq-boiler.dev/members.html#reportTop/d343a913-09cf-4696-8b14-a773e35e1825) | VS 2026とvs-mcpで起動・UI操作・診断を行う |
| github | [#29](https://demiglace.dhq-boiler.dev/members.html#reportTop/d9a9e65e-6199-4bbe-b0e3-64f070aced24) | GitHub Issueの取込とPR・コミットの関連付けを実装する |
| capture | [#30](https://demiglace.dhq-boiler.dev/members.html#reportTop/ebaf4df7-dc9e-45de-b05c-e32c9046534e) | 試行ごとに対象アプリをMP4録画し、証跡を保管する |
| ai | [#31](https://demiglace.dhq-boiler.dev/members.html#reportTop/a4900afc-4f8c-4a99-96da-fafc09b165c9) | 登録AIの調査開始から根拠付き報告までを自動化する |
| play | [#32](https://demiglace.dhq-boiler.dev/members.html#reportTop/e6ce5e91-2e85-465d-9662-ad204c25e8d5) | 再生先・送信範囲・進行状況・中止を課題画面にまとめる |
| diff | [#33](https://demiglace.dhq-boiler.dev/members.html#reportTop/9a7b7b3e-a092-4c05-b1ad-54c5b97b0f60) | 修正前後の証跡を比較して承認・差し戻しを記録する |
| safety | [#34](https://demiglace.dhq-boiler.dev/members.html#reportTop/f7cbd6ba-2a34-44a8-933b-55dfb5cda99e) | A10・A11　情報保護・停止条件・外部連携を確認する |
| history | [#35](https://demiglace.dhq-boiler.dev/members.html#reportTop/21abf03d-de04-4fda-8d57-6f9bfa0d7675) | 録画の見返しと同条件での再実行・再現率表示を実装する |
| regress | [#36](https://demiglace.dhq-boiler.dev/members.html#reportTop/c05913c7-29fd-43e1-a184-08b079fa30f4) | 承認した手順を回帰ケースに固定し再発候補を通知する |
| ux | [#37](https://demiglace.dhq-boiler.dev/members.html#reportTop/220f8e73-2fb9-4ec6-9ad2-0ad4677b6473) | キーボード・読み上げ・拡大・動きの低減に対応する |
| restore-test | [#38](https://demiglace.dhq-boiler.dev/members.html#reportTop/9edb637d-8750-427e-8366-4ba6289165db) | A01　別ホスト復元と権限外アクセス拒否を確認する |
| flow-test | [#39](https://demiglace.dhq-boiler.dev/members.html#reportTop/a7007de4-1633-4235-b115-ec160ce93ad6) | A02・A06・A13・A14　再調査・録画・再現率と再発通知を確認する |
| quality | [#40](https://demiglace.dhq-boiler.dev/members.html#reportTop/36b9c25f-ac20-46b4-aa06-f00672b00a96) | A12・N06　操作性と応答性を測定する |
| kudaki | [#41](https://demiglace.dhq-boiler.dev/members.html#reportTop/ae658e69-6cbb-41e5-b034-68f23a9ed905) | A03　Kudakiの保存・フォーカス・提案却下を確認する |
| kata | [#42](https://demiglace.dhq-boiler.dev/members.html#reportTop/31b1d490-a935-4cf3-b532-2b3fa76f6633) | A04　Kataの検出結果と変更案を確認する |
| stream | [#43](https://demiglace.dhq-boiler.dev/members.html#reportTop/799266ab-bdc1-4cae-852d-29beb0231499) | A05　STREAM DIRECTORの結線と音声レベルを確認する |
| value | [#44](https://demiglace.dhq-boiler.dev/members.html#reportTop/b2c8fed0-64d6-4fc4-8aec-97ba8919d1db) | 過去の不具合10〜20件で調査時間と誤合格を評価する |
| local-release | [#45](https://demiglace.dhq-boiler.dev/members.html#reportTop/85669365-004e-4ad5-a0af-a4373ccfaccd) | ローカル初版の公開可否を判定して配布する |
| boundary | [#46](https://demiglace.dhq-boiler.dev/members.html#reportTop/69440ee9-c0da-402d-b8f3-e5b5194df114) | 既存のWindows実行基盤から再利用する範囲を決める |
| customer | [#47](https://demiglace.dhq-boiler.dev/members.html#reportTop/5db7012b-ac93-4e1c-9f1e-064131acd54c) | F12　顧客別の適用・確認管理の採否を決める |
| policy | [#48](https://demiglace.dhq-boiler.dev/members.html#reportTop/754946e6-0b9f-4f7f-bb98-32bb73dc8c22) | 実課金試験の許可条件と費用上限を確定する |
| mock | [#49](https://demiglace.dhq-boiler.dev/members.html#reportTop/656cbd4d-c5a4-44f1-9afc-3aade26fdfbc) | A08　模擬料金で最安候補と除外理由を検証する |
| aws-poc | [#50](https://demiglace.dhq-boiler.dev/members.html#reportTop/ad8744bc-b64f-489c-8380-02a7650785f0) | AWSで既存資産の転用と障害時の回収可否を判定する |
| price | [#51](https://demiglace.dhq-boiler.dev/members.html#reportTop/fc362720-aa25-46f3-9981-efb0893dad68) | 条件を満たすVMを推定総額で選定する |
| azure-poc | [#52](https://demiglace.dhq-boiler.dev/members.html#reportTop/c35d8d8c-d3d8-46c1-8101-51b2e8fe485e) | Azureで共通手順と回収方式の適合性を判定する |
| gcp-poc | [#53](https://demiglace.dhq-boiler.dev/members.html#reportTop/0aa0cb5e-52ef-4583-93ea-fd87aa4e620c) | Google Cloudで共通手順と回収方式の適合性を判定する |
| guest | [#54](https://demiglace.dhq-boiler.dev/members.html#reportTop/6047ee26-c635-4280-a34e-09bf4da7c0e5) | 共通のWindowsイメージ作成・起動・証跡回収を実装する |
| dap | [#55](https://demiglace.dhq-boiler.dev/members.html#reportTop/4e5cba6b-9ef3-4e28-8be6-1591925e4808) | クラウドでの対話デバッガ導入を判断する |
| cleanup | [#56](https://demiglace.dhq-boiler.dev/members.html#reportTop/2f9e0115-faa6-4ac9-ae29-41a2f96e82c1) | 実行期限と独立した残存資源監視を実装する |
| cloud-ui | [#57](https://demiglace.dhq-boiler.dev/members.html#reportTop/c3481187-7731-4296-a065-b09cb9837e8b) | 手動指定・最安選択・見積根拠と回収状態を画面に表示する |
| aws | [#58](https://demiglace.dhq-boiler.dev/members.html#reportTop/e7c90a95-e0e8-40f6-96c0-688b3c144a55) | AWS EC2のVM操作と価格取得を実装する |
| azure | [#59](https://demiglace.dhq-boiler.dev/members.html#reportTop/6b4e4d93-3bf7-4fa2-9e86-7cdd7c2ecf82) | Azure Virtual MachinesのVM操作と価格取得を実装する |
| gcp | [#60](https://demiglace.dhq-boiler.dev/members.html#reportTop/2b1a7a64-51d5-4677-874e-52f63075152e) | Google Compute EngineのVM操作と価格取得を実装する |
| price-test | [#61](https://demiglace.dhq-boiler.dev/members.html#reportTop/e63d81d6-b84f-4945-b5c9-d6b9a623a8e2) | A08　製品の価格比較と予算制限を回帰試験する |
| aws-test | [#62](https://demiglace.dhq-boiler.dev/members.html#reportTop/57bd786d-4bfc-4a57-9d48-ad153c4988ec) | A07・A09　AWSで受入試験後に個別公開する |
| azure-test | [#63](https://demiglace.dhq-boiler.dev/members.html#reportTop/380fce42-11aa-4aff-8513-e738a69be0cf) | A07・A09　Azureで受入試験後に個別公開する |
| gcp-test | [#64](https://demiglace.dhq-boiler.dev/members.html#reportTop/f56eb088-9b2e-4c28-866e-9b324546bb7a) | A07・A09　Google Cloudで受入試験後に個別公開する |
| cloud-release | [#65](https://demiglace.dhq-boiler.dev/members.html#reportTop/4bee80cd-16c2-4f48-a02c-ac7f7f831469) | 3社横断の最安選択と運用手順を公開する |
