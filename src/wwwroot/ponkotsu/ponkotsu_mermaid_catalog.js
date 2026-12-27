window.PonkotsuMermaidCatalog = [
  {
    id: "flowchart-basic", category: "flowchart",
    ja: "基本のフローチャート", en: "Basic flowchart",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["作業を開始"] --> B{"入力は揃った？"}
  B -->|はい| C["処理を実行"]
  B -->|いいえ| D["不足分を記入"]`
  },
  {
    id: "flowchart-intake", category: "flowchart",
    ja: "問い合わせの振り分け", en: "Support ticket triage",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["問い合わせを受領"] --> B{"至急の対応？"}
  B -->|はい| C["当番へ通知"]
  B -->|いいえ| D["通常キューに登録"]`
  },
  {
    id: "flowchart-proof", category: "flowchart",
    ja: "印刷前の色校正", en: "Print proof approval",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR 繰り返し loop",
    source: `flowchart LR
  A["試し刷り"] --> B{"色は基準内？"}
  B -->|はい| C["本印刷へ"]
  B -->|いいえ| D["インクを調整"]
  D --> A`
  },
  {
    id: "flowchart-restock", category: "flowchart",
    ja: "発注点に基づく補充", en: "Reorder point check",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["在庫を照合"] --> B{"発注点以下？"}
  B -->|はい| C["仕入先へ発注"]
  B -->|いいえ| D["次回点検へ"]`
  },
  {
    id: "flowchart-returns", category: "flowchart",
    ja: "返品時の在庫処理", en: "Return inspection",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["返品を検品"] --> B{"再販売できる？"}
  B -->|はい| C["在庫へ戻す"]
  B -->|いいえ| D["修理担当へ"]`
  },
  {
    id: "flowchart-survey", category: "flowchart",
    ja: "アンケートの回答分岐", en: "Survey branching",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["利用経験を確認"] --> B{"利用したことがある？"}
  B -->|はい| C["満足度を質問"]
  B -->|いいえ| D["認知経路を質問"]`
  },
  {
    id: "flowchart-backup", category: "flowchart",
    ja: "バックアップの復元確認", en: "Backup restore verification",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["検証環境に復元"] --> B{"照合結果は一致？"}
  B -->|はい| C["検証完了を記録"]
  B -->|いいえ| D["別世代を調査"]`
  },
  {
    id: "flowchart-outing", category: "flowchart",
    ja: "遠足の雨天判断", en: "Outdoor trip rain plan",
    keywords: "フローチャート ふろーちゃーと 手順 分岐 判断 process workflow decision flowchart TD LR",
    source: `flowchart TD
  A["天気予報を確認"] --> B{"雨の見込み？"}
  B -->|はい| C["屋内見学へ変更"]
  B -->|いいえ| D["予定のコースへ"]`
  },
  {
    id: "sequence-booking", category: "sequence",
    ja: "座席予約の確定", en: "Seat booking confirmation",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response alt else 条件分岐 alternatives",
    source: `sequenceDiagram
  Guest->>BoxOffice: Request a seat
  BoxOffice->>Seats: Hold seat
  alt Seat available
    Seats-->>BoxOffice: Hold confirmed
    BoxOffice-->>Guest: Issue ticket
  else Sold out
    BoxOffice-->>Guest: Offer waiting list
  end`
  },
  {
    id: "sequence-payment", category: "sequence",
    ja: "支払完了通知", en: "Payment receipt delivery",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response",
    source: `sequenceDiagram
  Customer->>Shop: Pay order
  Shop->>Gateway: Authorize payment
  Gateway-->>Shop: Approved
  Shop-->>Customer: Send receipt`
  },
  {
    id: "sequence-library", category: "sequence",
    ja: "貸出期限の延長", en: "Library loan renewal",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response",
    source: `sequenceDiagram
  Reader->>Library: Renew loan
  Library->>Catalog: Check reservations
  Catalog-->>Library: No waiting list
  Library-->>Reader: Confirm due date`
  },
  {
    id: "sequence-sensor", category: "sequence",
    ja: "センサー測定値の収集", en: "Sensor reading collection",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response loop 反復 polling",
    source: `sequenceDiagram
  loop Every minute
    Gateway->>Sensor: Read sample
    Sensor-->>Gateway: Temperature
    Gateway->>Monitor: Record sample
  end`
  },
  {
    id: "sequence-upload", category: "sequence",
    ja: "写真のサムネイル生成", en: "Photo thumbnail generation",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response par and 並行 非同期 parallel",
    source: `sequenceDiagram
  Editor->>Gallery: Upload photo
  Gallery-->>Editor: Show upload receipt
  par Create preview
    Gallery->>Worker: Resize image
    Worker-->>Gallery: Thumbnail
  and Index photo
    Gallery->>Index: Store search metadata
  end`
  },
  {
    id: "sequence-delivery", category: "sequence",
    ja: "荷物の追跡照会", en: "Parcel tracking lookup",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response",
    source: `sequenceDiagram
  Sender->>Portal: Track parcel
  Portal->>Carrier: Find scan
  Carrier-->>Portal: Last known depot
  Portal-->>Sender: Show status`
  },
  {
    id: "sequence-pickup", category: "sequence",
    ja: "店舗受け取りの本人確認", en: "Pickup code validation",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response",
    source: `sequenceDiagram
  Buyer->>Clerk: Present code
  Clerk->>Register: Validate code
  Register-->>Clerk: Order found
  Clerk-->>Buyer: Hand over order`
  },
  {
    id: "sequence-translation", category: "sequence",
    ja: "翻訳のレビュー依頼", en: "Translation review handoff",
    keywords: "シーケンス図 時系列 通信 要求 応答 sequenceDiagram participant request response",
    source: `sequenceDiagram
  Author->>Translator: Send draft
  Translator->>Reviewer: Submit translation
  Reviewer-->>Translator: Suggest edits
  Translator-->>Author: Deliver revision`
  },
  {
    id: "class-basket", category: "class",
    ja: "買い物かごの明細", en: "Shopping basket items",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property",
    source: `classDiagram
  Basket "1" *-- "0..*" LineItem
  Basket : String currency
  LineItem : int quantity`
  },
  {
    id: "class-playlist", category: "class",
    ja: "プレイリストの曲順", en: "Playlist track ordering",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property",
    source: `classDiagram
  Playlist "1" *-- "0..*" PlaylistEntry
  Playlist : String name
  PlaylistEntry : int position`
  },
  {
    id: "class-course", category: "class",
    ja: "講座のカリキュラム", en: "Course curriculum",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property 継承 inheritance subclass",
    source: `classDiagram
  Course "1" *-- "1..*" Lesson
  Lesson <|-- Seminar
  Lesson <|-- Workshop
  Workshop : int capacity
  Seminar : String speaker`
  },
  {
    id: "class-recipe", category: "class",
    ja: "レシピの材料表", en: "Recipe ingredients",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property",
    source: `classDiagram
  Recipe "1" *-- "0..*" IngredientPortion
  Recipe : String servings
  IngredientPortion : int grams`
  },
  {
    id: "class-invoice", category: "class",
    ja: "請求書の内訳", en: "Invoice line items",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property 金額 集計 method",
    source: `classDiagram
  Invoice "1" *-- "1..*" Charge
  Invoice : String reference
  Invoice : total()
  Charge : Decimal amount`
  },
  {
    id: "class-schedule", category: "class",
    ja: "勤務表のシフト枠", en: "Work roster slots",
    keywords: "クラス図 多重度 集約 関連 classDiagram composition model property 勤務時間 関連 association",
    source: `classDiagram
  Roster "1" *-- "*" Shift
  Employee "1" -- "*" Shift : works
  Shift : DateTime startsAt
  Shift : DateTime endsAt`
  },
  {
    id: "state-ticket", category: "state",
    ja: "チケットの再オープン", en: "Ticket reopening",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle",
    source: `stateDiagram-v2
  [*] --> Open
  Open --> Resolved: resolve
  Resolved --> Closed: accept
  Resolved --> Open: reopen
  Closed --> [*]`
  },
  {
    id: "state-draft", category: "state",
    ja: "記事の差し戻し", en: "Editorial revision cycle",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle",
    source: `stateDiagram-v2
  [*] --> Draft
  Draft --> InReview: submit
  InReview --> Published: approve
  InReview --> Draft: request changes
  Published --> [*]`
  },
  {
    id: "state-device", category: "state",
    ja: "省電力からの復帰", en: "Device sleep and resume",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle 再起動 wake idle",
    source: `stateDiagram-v2
  [*] --> PoweredOff
  PoweredOff --> Awake: switch on
  Awake --> Sleeping: idle timeout
  Sleeping --> Awake: wake
  Awake --> PoweredOff: shutdown`
  },
  {
    id: "state-loan", category: "state",
    ja: "貸出品の点検", en: "Rental equipment inspection",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle",
    source: `stateDiagram-v2
  [*] --> OnLoan
  OnLoan --> Inspecting: return
  Inspecting --> Retired: discard
  Inspecting --> OnLoan: lend again
  Retired --> [*]`
  },
  {
    id: "state-cart", category: "state",
    ja: "カートの決済状態", en: "Checkout lifecycle",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle",
    source: `stateDiagram-v2
  [*] --> Shopping
  Shopping --> CheckingOut: proceed
  CheckingOut --> Paid: confirm payment
  CheckingOut --> Shopping: edit cart
  Paid --> [*]`
  },
  {
    id: "state-laundry", category: "state",
    ja: "洗濯物の乾燥確認", en: "Laundry drying check",
    keywords: "状態遷移 ライフサイクル イベント stateDiagram-v2 transition lifecycle",
    source: `stateDiagram-v2
  [*] --> Drying
  Drying --> Checking: timer rings
  Checking --> Folded: dry enough
  Checking --> Drying: still damp
  Folded --> [*]`
  },
  {
    id: "er-catalog", category: "er",
    ja: "書誌と所蔵本", en: "Library copies by edition",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  EDITION ||--o{ COPY : has
  EDITION {
    int id PK
    string isbn
  }
  COPY {
    int id PK
    int parent_id FK
    string barcode
  }`
  },
  {
    id: "er-clinic", category: "er",
    ja: "診療予約台帳", en: "Appointment register",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  PATIENT ||--o{ APPOINTMENT : books
  PATIENT {
    int id PK
    string name
  }
  APPOINTMENT {
    int id PK
    int parent_id FK
    string slot
  }`
  },
  {
    id: "er-station", category: "er",
    ja: "駅とホームの管理", en: "Station platform inventory",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  STATION ||--o{ PLATFORM : contains
  STATION {
    int id PK
    string code
  }
  PLATFORM {
    int id PK
    int parent_id FK
    string number
  }`
  },
  {
    id: "er-album", category: "er",
    ja: "展示アルバムと写真", en: "Exhibition photo albums",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  ALBUM ||--o{ PHOTO : groups
  ALBUM {
    int id PK
    string title
  }
  PHOTO {
    int id PK
    int parent_id FK
    string caption
  }`
  },
  {
    id: "er-fleet", category: "er",
    ja: "車両の整備履歴", en: "Fleet maintenance records",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  VEHICLE ||--o{ SERVICE : receives
  VEHICLE {
    int id PK
    string registration
  }
  SERVICE {
    int id PK
    int parent_id FK
    string description
  }`
  },
  {
    id: "er-orchard", category: "er",
    ja: "果樹園の収穫記録", en: "Orchard harvest records",
    keywords: "ER図 データベース 一対多 エンティティ erDiagram entity relationship schema",
    source: `erDiagram
  PLOT ||--o{ HARVEST : yields
  PLOT {
    int id PK
    string variety
  }
  HARVEST {
    int id PK
    int parent_id FK
    string weight
  }`
  },
  {
    id: "gantt-release", category: "gantt",
    ja: "リリース準備の日程", en: "Release preparation schedule",
    keywords: "ガントチャート 工程表 日程 依存関係 gantt dateFormat after schedule milestone excludes マイルストーン",
    source: `gantt
  dateFormat YYYY-MM-DD
  excludes weekends
  section 開発
    仕様確定 :done, scope, 2026-04-01, 2d
    実装 :active, impl, after scope, 5d
  section 公開
    動作確認 :qa, after impl, 3d
    リリース :milestone, after qa, 0d`
  },
  {
    id: "gantt-festival", category: "gantt",
    ja: "学園祭の設営計画", en: "Festival setup schedule",
    keywords: "ガントチャート 工程表 日程 依存関係 gantt dateFormat after schedule",
    source: `gantt
  dateFormat YYYY-MM-DD
  会場採寸 :a, 2026-04-01, 2d
  ブース製作 :b, after a, 4d
  会場設営 :after b, 2d`
  },
  {
    id: "gantt-moving", category: "gantt",
    ja: "引っ越しの段取り", en: "Moving timetable",
    keywords: "ガントチャート 工程表 日程 依存関係 gantt dateFormat after schedule",
    source: `gantt
  dateFormat YYYY-MM-DD
  荷物を分類 :a, 2026-04-01, 2d
  箱詰め :b, after a, 3d
  運搬 :after b, 1d`
  },
  {
    id: "gantt-planting", category: "gantt",
    ja: "苗の育成計画", en: "Seedling calendar",
    keywords: "ガントチャート 工程表 日程 依存関係 gantt dateFormat after schedule",
    source: `gantt
  dateFormat YYYY-MM-DD
  播種 :a, 2026-04-01, 2d
  育苗 :b, after a, 14d
  定植 :after b, 2d`
  },
  {
    id: "gantt-podcast", category: "gantt",
    ja: "ポッドキャストの制作日程", en: "Podcast production schedule",
    keywords: "ガントチャート 工程表 日程 依存関係 gantt dateFormat after schedule",
    source: `gantt
  dateFormat YYYY-MM-DD
  台本作成 :a, 2026-04-01, 2d
  収録 :b, after a, 1d
  編集 :after b, 3d`
  },
  {
    id: "pie-commute", category: "pie",
    ja: "通勤手段の割合", en: "Commute mode share",
    keywords: "円グラフ 割合 内訳 構成比 pie showData share distribution",
    source: `pie showData
  "電車" : 56
  "自転車" : 29
  "徒歩" : 15`
  },
  {
    id: "pie-budget", category: "pie",
    ja: "イベント予算の配分", en: "Event budget allocation",
    keywords: "円グラフ 割合 内訳 構成比 pie showData share distribution",
    source: `pie showData
  "会場" : 45
  "機材" : 35
  "広報" : 20`
  },
  {
    id: "pie-waste", category: "pie",
    ja: "資源回収の重量比", en: "Recycling weight distribution",
    keywords: "円グラフ 割合 内訳 構成比 pie showData share distribution",
    source: `pie showData
  "紙" : 63
  "ガラス" : 27
  "金属" : 10`
  },
  {
    id: "pie-feedback", category: "pie",
    ja: "回答満足度の内訳", en: "Survey satisfaction mix",
    keywords: "円グラフ 割合 内訳 構成比 pie showData share distribution",
    source: `pie showData
  "満足" : 72
  "普通" : 21
  "不満" : 7`
  },
  {
    id: "pie-traffic", category: "pie",
    ja: "訪問経路の構成比", en: "Traffic source share",
    keywords: "円グラフ 割合 内訳 構成比 pie showData share distribution",
    source: `pie showData
  "検索" : 51
  "紹介" : 31
  "直接" : 18`
  },
  {
    id: "mindmap-trip", category: "mindmap",
    ja: "旅の持ち物チェック", en: "Travel packing checklist",
    keywords: "マインドマップ 発想 階層 枝 mindmap root brainstorming",
    source: `mindmap
  root((旅の持ち物))
    移動
      乗車券
      地図
    宿泊
      着替え
      洗面用具`
  },
  {
    id: "mindmap-workshop", category: "mindmap",
    ja: "研修準備の全体像", en: "Workshop preparation",
    keywords: "マインドマップ 発想 階層 枝 mindmap root brainstorming",
    source: `mindmap
  root((研修))
    内容
      演習
      配布資料
    会場
      机配置
      投影機`
  },
  {
    id: "mindmap-garden", category: "mindmap",
    ja: "家庭菜園の手入れ", en: "Garden care plan",
    keywords: "マインドマップ 発想 階層 枝 mindmap root brainstorming",
    source: `mindmap
  root((菜園))
    土作り
      堆肥
      耕作
    栽培
      水やり
      支柱`
  },
  {
    id: "mindmap-interview", category: "mindmap",
    ja: "インタビュー設計", en: "Interview planning",
    keywords: "マインドマップ 発想 階層 枝 mindmap root brainstorming",
    source: `mindmap
  root((取材))
    質問
      背景
      実例
    記録
      録音
      メモ`
  },
  {
    id: "mindmap-museum", category: "mindmap",
    ja: "博物館の展示企画", en: "Museum exhibit ideas",
    keywords: "マインドマップ 発想 階層 枝 mindmap root brainstorming",
    source: `mindmap
  root((展示))
    資料
      写真
      標本
    体験
      音声案内
      工作`
  },
  {
    id: "timeline-adoption", category: "timeline",
    ja: "サービス導入の節目", en: "Service adoption milestones",
    keywords: "タイムライン 年表 沿革 履歴 timeline milestones chronology",
    source: `timeline
  四月 : 試験導入
  六月 : 先行部門で運用
  九月 : 全部門に展開`
  },
  {
    id: "timeline-exhibit", category: "timeline",
    ja: "展覧会の開催履歴", en: "Exhibition chronology",
    keywords: "タイムライン 年表 沿革 履歴 timeline milestones chronology",
    source: `timeline
  春 : 作品を公募
  夏 : 展示を公開
  秋 : 巡回展を開催`
  },
  {
    id: "timeline-training", category: "timeline",
    ja: "新人研修の到達点", en: "New hire milestones",
    keywords: "タイムライン 年表 沿革 履歴 timeline milestones chronology",
    source: `timeline
  初日 : 環境を設定
  一週間 : 先輩と実習
  一か月 : 単独で担当`
  },
  {
    id: "timeline-incident", category: "timeline",
    ja: "障害対応の時系列", en: "Outage response timeline",
    keywords: "タイムライン 年表 沿革 履歴 timeline milestones chronology",
    source: `timeline
  09時 : 監視が検知
  10時 : 代替系に切替
  11時 : 復旧を確認`
  },
  {
    id: "timeline-harvest", category: "timeline",
    ja: "果実の成長記録", en: "Fruit growth timeline",
    keywords: "タイムライン 年表 沿革 履歴 timeline milestones chronology",
    source: `timeline
  四月 : 開花
  六月 : 摘果
  九月 : 収穫`
  },
  {
    id: "git-feature", category: "git",
    ja: "機能ブランチの統合", en: "Feature branch merge",
    keywords: "Git ブランチ 履歴 合流 コミット gitGraph branch checkout merge commit",
    source: `gitGraph
  commit id: "baseline"
  branch feature
  commit id: "prototype"
  commit id: "add-search"
  checkout main
  merge feature`
  },
  {
    id: "git-hotfix", category: "git",
    ja: "緊急修正の取り込み", en: "Hotfix integration",
    keywords: "Git ブランチ 履歴 合流 コミット gitGraph branch checkout merge commit tag タグ",
    source: `gitGraph
  commit id: "release"
  branch hotfix
  commit id: "fix-timeout"
  checkout main
  commit id: "update-guide"
  merge hotfix tag: "patch"`
  },
  {
    id: "git-translation", category: "git",
    ja: "翻訳作業の並行開発", en: "Translation branch workflow",
    keywords: "Git ブランチ 履歴 合流 コミット gitGraph branch checkout merge commit",
    source: `gitGraph
  commit id: "baseline"
  branch localize
  commit id: "extract-copy"
  commit id: "translate-copy"
  checkout main
  merge localize`
  },
  {
    id: "quadrant-effort", category: "quadrant",
    ja: "効果と工数で施策を選ぶ", en: "Impact versus effort",
    keywords: "四象限 優先順位 比較 マトリクス quadrantChart x-axis y-axis priority matrix",
    source: `quadrantChart
  x-axis Low Effort --> High Effort
  y-axis Low Impact --> High Impact
  Search tuning: [0.24, 0.8]
  Migration: [0.76, 0.68]
  Copy edit: [0.35, 0.28]`
  },
  {
    id: "quadrant-suppliers", category: "quadrant",
    ja: "供給安定性と価格の比較", en: "Supplier cost and reliability",
    keywords: "四象限 優先順位 比較 マトリクス quadrantChart x-axis y-axis priority matrix",
    source: `quadrantChart
  x-axis Low Cost --> High Cost
  y-axis Low Reliability --> High Reliability
  Local vendor: [0.24, 0.8]
  Importer: [0.76, 0.68]
  Wholesaler: [0.35, 0.28]`
  },
  {
    id: "quadrant-learning", category: "quadrant",
    ja: "学習テーマの優先づけ", en: "Learning topic priorities",
    keywords: "四象限 優先順位 比較 マトリクス quadrantChart x-axis y-axis priority matrix",
    source: `quadrantChart
  x-axis Low Difficulty --> High Difficulty
  y-axis Low Relevance --> High Relevance
  Spreadsheets: [0.24, 0.8]
  Statistics: [0.76, 0.68]
  Typing: [0.35, 0.28]`
  },
  {
    id: "sankey-water", category: "sankey",
    ja: "雨水の利用先", en: "Rainwater allocation",
    keywords: "サンキー図 流量 配分 sankey-beta flow distribution",
    source: `sankey-beta
Roof,Tank,100
Tank,Garden,55
Tank,Laundry,30
Tank,Overflow,15`
  },
  {
    id: "sankey-energy", category: "sankey",
    ja: "発電量の配分", en: "Solar energy flows",
    keywords: "サンキー図 流量 配分 sankey-beta flow distribution",
    source: `sankey-beta
Panels,Inverter,100
Inverter,House,40
Inverter,Battery,35
Inverter,Grid,25`
  },
  {
    id: "sankey-audience", category: "sankey",
    ja: "来場者の回遊", en: "Visitor circulation",
    keywords: "サンキー図 流量 配分 sankey-beta flow distribution",
    source: `sankey-beta
Entrance,Atrium,240
Atrium,Gallery,120
Atrium,Theater,75
Atrium,Cafe,45`
  },
  {
    id: "xy-footfall", category: "xy",
    ja: "曜日別の来客数", en: "Visitors by weekday",
    keywords: "折れ線グラフ 棒グラフ 推移 比較 xychart-beta bar line trend",
    source: `xychart-beta
  x-axis [Mon, Tue, Wed, Thu, Fri]
  y-axis "Visitors" 0 --> 100
  bar [40, 36, 58, 55, 78]`
  },
  {
    id: "xy-humidity", category: "xy",
    ja: "室内湿度の推移", en: "Indoor humidity trend",
    keywords: "折れ線グラフ 棒グラフ 推移 比較 xychart-beta bar line trend",
    source: `xychart-beta
  x-axis [Morning, Noon, Evening]
  y-axis "Humidity" 0 --> 100
  line [62, 48, 55]`
  },
  {
    id: "xy-sales", category: "xy",
    ja: "四半期ごとの販売数", en: "Quarterly unit sales",
    keywords: "折れ線グラフ 棒グラフ 推移 比較 xychart-beta bar line trend",
    source: `xychart-beta
  x-axis [Q1, Q2, Q3, Q4]
  y-axis "Units" 0 --> 100
  bar [56, 69, 75, 92]`
  },
  {
    id: "xy-charge", category: "xy",
    ja: "充電率の推移", en: "Battery charge curve",
    keywords: "折れ線グラフ 棒グラフ 推移 比較 xychart-beta bar line trend",
    source: `xychart-beta
  x-axis [Start, Ten, Twenty, Thirty]
  y-axis "Charge" 0 --> 100
  line [12, 37, 60, 81]`
  },
  {
    id: "kanban-editorial", category: "kanban",
    ja: "編集部の進行ボード", en: "Editorial workflow board",
    keywords: "カンバン 看板 タスク 進捗 kanban board column task",
    source: `kanban
  todo[企画]
    t1[取材候補を選ぶ]
  active[執筆]
    t2[記事を書く]
  done[校了]
    t3[表紙を確定]`
  },
  {
    id: "kanban-repairs", category: "kanban",
    ja: "修理受付の作業ボード", en: "Repair shop board",
    keywords: "カンバン 看板 タスク 進捗 kanban board column task",
    source: `kanban
  todo[受付]
    t1[症状を確認]
  active[作業中]
    t2[部品交換]
  done[引渡待ち]
    t3[点検票を準備]`
  },
  {
    id: "kanban-recruiting", category: "kanban",
    ja: "採用活動の進捗", en: "Recruitment pipeline",
    keywords: "カンバン 看板 タスク 進捗 kanban board column task",
    source: `kanban
  todo[募集]
    t1[求人票を掲載]
  active[面接]
    t2[日程を調整]
  done[入社準備]
    t3[端末を用意]`
  },
  {
    id: "journey-checkin", category: "journey",
    ja: "ホテル到着時の体験", en: "Hotel check-in experience",
    keywords: "ユーザージャーニー 顧客体験 満足度 journey section user experience touchpoint",
    source: `journey
  section 到着
    入口を探す: 4: 利用者
    受付に並ぶ: 2: 利用者
  section 滞在
    鍵を受け取る: 5: 利用者`
  },
  {
    id: "journey-checkout", category: "journey",
    ja: "購入手続きの体験", en: "Online checkout experience",
    keywords: "ユーザージャーニー 顧客体験 満足度 journey section user experience touchpoint",
    source: `journey
  section 選択
    商品を探す: 4: 利用者
    送料を確認: 2: 利用者
  section 購入
    注文を確定: 5: 利用者`
  },
  {
    id: "journey-transit", category: "journey",
    ja: "乗り換え時の体験", en: "Transit connection experience",
    keywords: "ユーザージャーニー 顧客体験 満足度 journey section user experience touchpoint",
    source: `journey
  section 移動
    案内板を見る: 4: 利用者
    乗り場を探す: 2: 利用者
  section 到着
    列車に乗る: 5: 利用者`
  },
  {
    id: "architecture-model-reservation", category: "c4",
    ja: "予約サービスの利用者と境界", en: "Reservation system context",
    keywords: "C4Context C4Container C4Component C4Dynamic C4Deployment システム境界 アーキテクチャ architecture context deployment",
    source: `C4Context
  Person(guest, "Guest")
  System(portal, "Booking portal")
  System_Ext(mail, "Mail service")
  Rel(guest, portal, "Reserves a room")
  Rel(portal, mail, "Sends confirmation")`
  },
  {
    id: "architecture-model-archive", category: "c4",
    ja: "デジタル資料館のコンテナ構成", en: "Digital archive containers",
    keywords: "C4Context C4Container C4Component C4Dynamic C4Deployment システム境界 アーキテクチャ architecture context deployment",
    source: `C4Container
  Container(ui, "Catalog", "Browser")
  Container(api, "Search API", "Ruby")
  ContainerDb(db, "Records", "SQL")
  Rel(ui, api, "Searches")
  Rel(api, db, "Reads")`
  },
  {
    id: "architecture-model-index", category: "c4",
    ja: "検索エンジンの内部構成", en: "Search engine components",
    keywords: "C4Context C4Container C4Component C4Dynamic C4Deployment システム境界 アーキテクチャ architecture context deployment",
    source: `C4Component
  Component(parser, "Query parser", "Module")
  Component(indexer, "Index reader", "Module")
  Rel(parser, indexer, "Looks up terms")`
  },
  {
    id: "architecture-model-dispatch", category: "c4",
    ja: "配送指示の呼出順", en: "Dispatch request order",
    keywords: "C4Context C4Container C4Component C4Dynamic C4Deployment システム境界 アーキテクチャ architecture context deployment",
    source: `C4Dynamic
  Container(shop, "Shop", "Web app")
  Container(queue, "Dispatch", "Queue")
  Container(driver, "Driver app", "Mobile")
  Rel(shop, queue, "Enqueues pickup")
  Rel(queue, driver, "Offers job")`
  },
  {
    id: "architecture-model-kiosk", category: "c4",
    ja: "受付端末の配置", en: "Reception kiosk deployment",
    keywords: "C4Context C4Container C4Component C4Dynamic C4Deployment システム境界 アーキテクチャ architecture context deployment",
    source: `C4Deployment
  Deployment_Node(desk, "Reception", "Kiosk") {
    Container(app, "Check in", "Browser")
  }`
  },
  {
    id: "requirement-export", category: "requirement",
    ja: "データ出力要件の検証", en: "Export requirement verification",
    keywords: "要求図 要件 検証 追跡 requirementDiagram verifies traceability 出力 CSV",
    source: `requirementDiagram
  requirement export_csv {
    id: 1
    text: Export all selected rows
    risk: medium
    verifymethod: test
  }
  element export_test {
    type: TestSuite
  }
  export_test - verifies -> export_csv`
  },
  {
    id: "requirement-capacity", category: "requirement",
    ja: "収納容量の受け入れ検査", en: "Storage capacity acceptance",
    keywords: "要求図 要件 検証 追跡 requirementDiagram verifies traceability",
    source: `requirementDiagram
  requirement shelf_capacity {
    id: 2
    text: Hold twenty boxes
    risk: low
    verifymethod: inspection
  }
  element shelf_check {
    type: checklist
  }
  shelf_check - verifies -> shelf_capacity`
  },
  {
    id: "block-dashboard", category: "block",
    ja: "監視画面の区画配置", en: "Monitoring dashboard regions",
    keywords: "ブロック図 配置 グリッド block-beta columns layout",
    source: `block-beta
  columns 2
  header["Overview"]:2
  cpu["CPU"] memory["Memory"]
  events["Recent events"]:2`
  },
  {
    id: "block-shelves", category: "block",
    ja: "倉庫の棚割り", en: "Warehouse shelf layout",
    keywords: "ブロック図 配置 グリッド block-beta columns layout",
    source: `block-beta
  columns 3
  dock["Receiving"]:3
  a["Dry goods"] b["Cold goods"] c["Packing"]
  exitDock["Dispatch"]:3`
  },
  {
    id: "packet-telemetry", category: "packet",
    ja: "計測データのビット配列", en: "Telemetry header fields",
    keywords: "パケット図 ビット フィールド packet-beta bit field header format",
    source: `packet-beta
  0-7: "Sensor ID"
  8-11: "Unit"
  12-15: "Status"
  16-31: "Reading"`
  },
  {
    id: "packet-light", category: "packet",
    ja: "照明制御メッセージの構造", en: "Lighting control message",
    keywords: "パケット図 ビット フィールド packet-beta bit field header format",
    source: `packet-beta
  0-3: "Command"
  4-7: "Zone"
  8-15: "Brightness"`
  },
  {
    id: "architecture-pipeline", category: "architecture",
    ja: "画像変換サービスの接続", en: "Image conversion architecture",
    keywords: "構成図 サービス 接続 architecture-beta service group topology",
    source: `architecture-beta
  service upload(server)[Upload]
  service worker(server)[Converter]
  service archive(disk)[Archive]
  upload:R --> L:worker
  worker:R --> L:archive`
  },
  {
    id: "architecture-replica", category: "architecture",
    ja: "読み取り用データベースの構成", en: "Read replica architecture",
    keywords: "構成図 サービス 接続 architecture-beta service group topology",
    source: `architecture-beta
  service primary(database)[Primary]
  service replica(database)[Replica]
  service report(server)[Reports]
  primary:R --> L:replica
  replica:R --> L:report`
  },
  {
    id: "radar-tents", category: "radar",
    ja: "テントの性能比較", en: "Tent performance comparison",
    keywords: "レーダーチャート 多軸比較 radar-beta axis curve spider chart",
    source: `radar-beta
  axis Shelter, Space, Portability
  curve Alpine{5,2,4}
  curve Family{3,5,1}
  max 5`
  },
  {
    id: "radar-skills", category: "radar",
    ja: "研修前後のスキル分布", en: "Skills before and after training",
    keywords: "レーダーチャート 多軸比較 radar-beta axis curve spider chart",
    source: `radar-beta
  axis Writing, Analysis, Presentation
  curve Before{2,3,1}
  curve After{4,4,3}
  max 5`
  },
  {
    id: "treemap-disk", category: "treemap",
    ja: "ディスク使用量の内訳", en: "Disk usage by folder",
    keywords: "面積図 階層 比率 treemap-beta nested rectangles area",
    source: `treemap-beta
  "Media"
    "Photos": 45
    "Video": 80
  "Documents"
    "Reports": 18
    "Notes": 4`
  },
  {
    id: "treemap-seats", category: "treemap",
    ja: "施設の座席配分", en: "Venue seating capacity",
    keywords: "面積図 階層 比率 treemap-beta nested rectangles area",
    source: `treemap-beta
  "Auditorium"
    "Floor": 180
    "Balcony": 60
  "Studio": 40`
  },
  {
    id: "treeview-assets", category: "treeview",
    ja: "デザイン素材のフォルダ構成", en: "Design asset folders",
    keywords: "ツリービュー ディレクトリ 階層 treeView-beta folder directory",
    source: `treeView-beta
    assets/
        logos/
            primary.svg
        photos/
            cover.jpg`
  },
  {
    id: "treeview-handbook", category: "treeview",
    ja: "業務マニュアルの章構成", en: "Handbook chapter tree",
    keywords: "ツリービュー ディレクトリ 階層 treeView-beta folder directory",
    source: `treeView-beta
    handbook/
        onboarding/
            accounts.md
        operations/
            shifts.md
            supplies.md`
  },
  {
    id: "ishikawa-delay", category: "ishikawa",
    ja: "配送遅延の要因分析", en: "Delivery delay causes",
    keywords: "特性要因図 魚骨図 原因分析 ishikawa-beta fishbone root cause",
    source: `ishikawa-beta
    Late delivery
    Packing
        Missing label
        Damaged carton
    Routing
        Road closure
        Missed pickup`
  },
  {
    id: "ishikawa-audio", category: "ishikawa",
    ja: "録音ノイズの要因分析", en: "Recording noise diagnosis",
    keywords: "特性要因図 魚骨図 原因分析 ishikawa-beta fishbone root cause",
    source: `ishikawa-beta
    Noisy recording
    Room
        Ventilation fan
        Street traffic
    Equipment
        Loose connector`
  },
  {
    id: "venn-access", category: "venn",
    ja: "チーム間で共有する資料", en: "Shared team documents",
    keywords: "集合 重なり 共通部分 ベン図 venn-beta set union intersection overlap",
    source: `venn-beta
  set Sales
  set Support
  union Sales,Support["Product FAQ"]`
  },
  {
    id: "venn-visitors", category: "venn",
    ja: "参加者層の重なり", en: "Workshop attendee overlap",
    keywords: "集合 重なり 共通部分 ベン図 venn-beta set union intersection overlap",
    source: `venn-beta
  set Students
  set Volunteers
  union Students,Volunteers["Peer mentors"]`
  },
  {
    id: "wardley-print", category: "wardley",
    ja: "印刷サービスの価値連鎖", en: "Print service value chain",
    keywords: "ワードリーマップ 価値連鎖 成熟度 wardley-beta component anchor evolution value chain",
    source: `wardley-beta
anchor Reader [0.95, 0.50]
component Book [0.8, 0.65]
component Print [0.5, 0.75]
component Paper [0.2, 0.9]
Reader -> Book
Book -> Print
Print -> Paper`
  },
  {
    id: "cynefin-response", category: "cynefin",
    ja: "運用課題に合わせた対応判断", en: "Operations response domains",
    keywords: "クネビン 状況判断 複雑性 cynefin-beta complexity decision framework",
    source: `cynefin-beta
clear
"Routine refill"
complicated
"Calibrate equipment"
complex
"Explore a new service"
chaotic
"Restore critical power"`
  },
  {
    id: "eventmodeling-reservation", category: "eventmodeling",
    ja: "部屋予約のイベント履歴", en: "Room reservation events",
    keywords: "イベントモデリング 操作 履歴 eventmodeling command event timeframe",
    source: `eventmodeling
tf 01 ui RoomCalendar
tf 02 cmd ReserveRoom
tf 03 evt RoomReserved`
  },
  {
    id: "railroad-mode", category: "railroad",
    ja: "表示モードの選択文法", en: "Display mode grammar",
    keywords: "構文図 文法 構文規則 railroad-beta EBNF ABNF PEG grammar syntax",
    source: `railroad-ebnf-beta
mode = "light" | "dark" | "auto" ;`
  },
  {
    id: "railroad-postal", category: "railroad",
    ja: "郵便番号の桁数", en: "Postal code digit pattern",
    keywords: "構文図 文法 構文規則 railroad-beta EBNF ABNF PEG grammar syntax",
    source: `railroad-abnf-beta
postal = 3DIGIT "-" 4DIGIT ;`
  },
  {
    id: "railroad-flag", category: "railroad",
    ja: "真偽値のパーサー規則", en: "Boolean token parser",
    keywords: "構文図 文法 構文規則 railroad-beta EBNF ABNF PEG grammar syntax",
    source: `railroad-peg-beta
Boolean <- "true" / "false" ;`
  },
  {
    id: "railroad-filter", category: "railroad",
    ja: "検索フィルターの構文", en: "Search filter syntax",
    keywords: "構文図 文法 構文規則 railroad-beta EBNF ABNF PEG grammar syntax",
    source: `railroad-beta
filter = sequence(terminal("tag"), terminal(":"), nonterminal("name"));`
  },
  {
    id: "swimlane-purchase", category: "swimlane",
    ja: "購買申請の部門間引き継ぎ", en: "Purchase request handoff",
    keywords: "スイムレーン 部門 横断 引継ぎ swimlane-beta subgraph handoff",
    source: `swimlane-beta LR
  subgraph Requester
    A[Submit request]
  end
  subgraph Purchasing
    B[Place order]
  end
  A --> B`
  },
  {
    id: "info-version", category: "info",
    ja: "描画環境のバージョン確認", en: "Renderer version check",
    keywords: "バージョン 同梱版 確認 info version diagnostics",
    source: `info`
  }
];
