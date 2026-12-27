# 複数AI統治フローと双方向追跡の設計（G03・G04・G06・F11）

[要件定義書 v0.3](../requirements.md) ｜ [G02 担当・委任・失効](governance.md) ｜ [初版設計](README.md) ｜ WBS `multi`・`trace`

G03〜G07 のローカル実装と操作、未対応範囲は [作業委託と中断](work-orders.md)、[独立試験と判定](judiciary.md)、[原本の追跡と改善依頼](improvement.md) を参照。以下は設計時点の計画を含む。

> 承認済み要件版を起点に、監督・実装・司法の複数AIを委任・隔離・利用枠で制御し、要件からWBS・実装・CI・試験・判定・リリース・障害までを版固定リンクで双方向に追跡する。

[1. 適用範囲と現行・将来の区別](#1-適用範囲と現行将来の区別) ｜ [2. G01 との接続契約](#2-g01-との接続契約) ｜ [3. ID・版・正本とデータ配置](#3-id版正本とデータ配置) ｜ [4. G03・G04 複数AI分担と隔離・事前固定](#4-g03g04-複数ai分担と隔離事前固定) ｜ [5. G06・F11 双方向追跡とリンク仕様](#5-g06f11-双方向追跡とリンク仕様) ｜ [6. 権限制御・失効・障害復旧](#6-権限制御失効障害復旧) ｜ [7. 受入条件と検証観点](#7-受入条件と検証観点)

---

## 1. 適用範囲と現行・将来の区別

本設計は、実装済みの G02（`gov-identity`）および初版ローカル基盤（SilverHamu KV + SQL Host、単一 ASP.NET Core アプリケーション）を前提に、後続実装 `gov-do`（G03）・`gov-check`（G04/G05）・`gov-loop`（G06/G07/F11）の仕様境界を定める。

| 領域 | 現行（実装済み） | 本設計の対象（次期実装: `gov-do` / `gov-check` / `gov-loop`） | 将来（後続候補・保留） |
|---|---|---|---|
| 主体分離・委任（G02） | `src/Governance.cs`・`src/Delegation.cs` で3役（`builder`/`supervisor`/`judge`）と `govern` 委任キー（1〜1440分、課題UUID・モデル申告値固定）を全経路強制 | G03/G04用の役割別操作権限、作業委託・利用枠・隔離境界のサーバー照合を追加 | モデル提供元の暗号学的実行証明（attestation）、別アカウント同一人物の自動検出 |
| 要件・議決（G01） | [要件審議](legislation.md)で要件版、議決、失効、課題の着手と確認依頼を照合 | 委託発行と独立試験の固定時にも照合 | 複数組織を跨ぐ階層議決 |
| 計画・実行・中断（G03） | 再現実行キュー（`src/Queue.cs`）に取消・期限・リース失効・`blocked` 停止あり | 承認済み要件版と Demiglace 課題IDの結合、監督AIの計画/上限管理、実装AIの隔離領域・限定差分提出、利用枠超過・中断制御 | 監督AIの常駐自動スケジューリング、クラウドVM常駐AI |
| 独立試験の事前固定（G04） | 比較承認・回帰固定（`src/Comparison.cs`・`src/Regressions.cs`）のみ。統治課題の完了はブロック済み | 司法AIによる実装閲覧前の試験計画版固定、必須9区分分類と除外根拠強制、試験緩和禁止、G05判定への入力固定 | 録画からの手順自動生成（F13）、AIによる自動反証生成の高度化 |
| 双方向追跡（G06・F11） | 課題親子/依存（`src/Issues.cs`）、GitHub Issue/PR/Commit リンク（`src/GitHub.cs`）、証跡保持/削除メタデータ（`src/Retention.cs`）、ハッシュ連鎖監査（`src/Journal.cs`） | 要件版⇄設計⇄課題⇄差分/PR/Commit⇄CI⇄試験・MP4⇄判定⇄監査⇄リリース⇄障害の双方向索引、権限制御、欠損/失効表示 | 顧客別配布追跡（F12）、外部課題管理ツール（Jira等）の汎用アダプター |

---

## 2. G01 との接続契約

以下は G03・G04・G06 用の論理項目。G01 API の `id`、`revision`、`issues`、`status`、`contentDigest` を順に要件ID・版・関連課題・議決状態・照合値に対応させる。プロジェクトはパスで指定する。現行の `pending` は審議中・失効による再審議を含み、`basis` と `invalid` で理由と失効者を区別する。未提出の下書きは端末内に限る。

| 項目 | 型・制約 | 役割 |
|---|---|---|
| `project_id` | UUID | プロジェクト境界（他プロジェクト参照不可） |
| `requirement_id` | UUID | 要件の固有ID（改正しても不変） |
| `version` | int（1始まり単調増加） | 要件版番号。改正は新版を発行し旧版を不変保持 |
| `issue_ids` | `Guid[]`（同一プロジェクト内・重複不可） | 当該要件版に関連付けられた課題UUID配列 |
| `decision_state` | `draft` / `deliberating` / `approved` / `rejected` / `superseded` / `revoked` | 議決状態（定足数・賛否・拒否条件・有効有権者からサーバー再計算） |
| `content_digest` | SHA-256（64桁hex） | 要件本文・受入条件スナップショットの版固定ハッシュ |

### G01 状態に応じた統治ゲート

1. **着手条件（G03）**: 対象課題が `issue_ids` に含まれる要件版の `decision_state == "approved"` であること。未承認・審議中・却下・旧版・失効の場合は、作業委託の発行・`start`・提出受理を **409（再審議要）** で拒否する。
2. **試験固定条件（G04）**: 司法AIの独立試験計画は `(requirement_id, version, content_digest)` を必須参照し、`approved` な版に対してのみ版固定できる。
3. **改版・失効時の連鎖**: G01 で要件が改版（旧版が `superseded`）または `revoked` になった場合、`issue_ids` に属する進行中の作業委託・実行キューの新規着手を即時遮断し、旧版の合格判定を現行の要件充足率集計（G08）から除外する。元の判定・証跡は削除せず保存する。

---

## 3. ID・版・正本とデータ配置

現行 `src/Store.cs`・`src/Access.cs` と同じく、SilverHamu KV の `demiglace/v1/` 配下に全キーへ `project` UUID を含めて格納する。すべての更新は楽観的ロック（`revision` 照合、不一致は `409`）と単一トランザクション内での監査ログ（`journal/{project}/{seq}`）追記を必須とする。

### 正本の分担（G06）

- **自己開発の作業計画**　Demiglace の課題・マイルストーン・先行課題・進捗コメントで管理する。旧Kudaki WBSは移行時の参照資料として保管する。
- **Demiglace**: 課題、G01議決、G02委任、G03作業委託、G04試験計画、実行証跡（ログ・MP4・診断）、G05判定、G06双方向追跡索引、F16監査ログの正本。
- **外部基盤（GitHub / CI / リリース保管先）**: コミット・PR・CI実行ログ・配布バイナリの原本。Demiglace は正規化URL・外部ID・SHA・ダイジェスト・取得時刻を版固定リンクとして保持し、外部接続不能時もローカル記録を維持する（F04）。

### エンティティ別 ID・版・KVキー一覧

| エンティティ | 固有ID | 版・固定値 | KVキー例（`demiglace/v1/` 配下） | 不変・追記規則 |
|---|---|---|---|---|
| 役割割当（現行G02） | `issue` (UUID) | 課題 `revision` | `governance/{project}/{issue}` | 同一委任元の鍵更新のみ可。交代・解除不可 |
| 作業委託（G03） | `order_id` (UUID) | `revision` + `req_version` + `wbs_task_id` | `gov/order/{project}/{order_id}` | 状態遷移のみ更新。上限・停止理由を追記保存 |
| 成果物提出（G03） | `submission_id` (UUID) | `attempt` (1..N) + `artifact_digest` (SHA-256) | `gov/submission/{project}/{issue}/{attempt}` | 提出後は不変。修正時は `attempt + 1` を新規発行 |
| 独立試験計画（G04） | `plan_id` (UUID) | `version` (1..N) + `plan_digest` (SHA-256) | `gov/testplan/{project}/{issue}/{version}` | `locked_at` 設定後は不変。緩和・削除改版を禁止 |
| 独立判定（G05接続） | `verdict_id` (UUID) | `submission_id` + `plan_version` + `req_version` | `gov/verdict/{project}/{issue}/{seq}` | 追記専用。元の不合格・判定不能を上書きしない |
| CI結果記録（F11） | `ci_id` (UUID) | `commit_sha` (40桁) + `external_run_id` | `trace/ci/{project}/{ci_id}` | 実行単位で不変。再実行は別 `ci_id` |
| リリース記録（G06/F11） | `release_id` (UUID) | `tag` + `artifact_digest` (SHA-256) | `trace/release/{project}/{release_id}` | 公開承認記録と分離。取消は状態追記で保持 |
| 追跡リンク（G06） | `link_id` (UUID) | 両端の `(type, id, version/sha, digest)` | `trace/link/{project}/{link_id}` + `trace/out/...` + `trace/in/...` | 物理削除禁止。無効化は `unlinked_at`・`reason` を追記 |

---

## 4. G03・G04 複数AI分担と隔離・事前固定

### 4.1 役割分担と状態遷移

現行 G02 の3役（`builder`/`supervisor`/`judge`）と人間（立法・管理者）・監査人（`audit`）の責務を以下のように接続する。

| 主体 | 必要なプロジェクト権限 | 委任スコープ・対象固定 | 許可される操作 | 禁止される操作 |
|---|---|---|---|---|
| 立法・人間 | `approve` / `manage` | 本人認証（代理不可） | G01要件承認・改版、例外承認（期限・理由・残存リスク付き）、公開承認、3役割当登録 | 議決後本文・判定履歴の無記録変更、試験未実施の合格扱い |
| 監督AI（`supervisor`） | `write` | `govern` + 課題UUID + モデル申告値 | 作業委託作成（WBS ID・許可パス・上限設定）、進捗・消費確認、提出物整合確認、`review` 遷移、中断要求 | ソース直接編集、独立試験計画の変更、最終品質判定 |
| 実装AI（`builder`） | `write`（＋必要時 `run`） | `govern` + 課題UUID + モデル申告値 | `start` 遷移、隔離領域での設計・実装・自己試験、限定差分・`artifact_digest` の提出 | 許可外パス変更、自己試験の独立試験扱い、司法試験の閲覧/改変、上限拡大 |
| 司法AI（`judge`） | `approve` | `govern` + 課題UUID + モデル申告値 | 独立試験計画の作成・版固定（G04）、固定後の対象成果物取得・独立試験実行・反証・証拠登録、G05判定、`return`（理由必須） | 対象製品の直接修正、要件緩和、必須区分の無断除外、提出前以外の試験緩和 |
| 監査人（`audit`） | `audit` のみ（兼任不可） | 本人認証 | 監査ログ・権限変遷・拒否履歴・追跡メタデータの閲覧と出力 | 課題本文・機密証跡の取得、あらゆる変更・承認 |

**現行 G02 遷移との対応**:
- 現行（`src/Governance.cs`）: `open` →（実装 `start`）→ `working` →（監督 `review`）→ `review` →（司法 `return`）→ `working`。`complete` は拒否。
- 本設計の拡張:
  1. `working` 中に **作業委託（`WorkOrder`）** と **成果物提出（`Submission`）** を発行する。自己試験の証跡には `origin: "self_test"` を強制付与し、独立試験（`origin: "independent_test"`）とデータ型・集計軸で分離する。
  2. 監督AIの `review` 遷移は、有効な `Submission`（許可範囲内差分＋`artifact_digest` 確定）が存在する場合のみ許可する。
  3. 司法AIによる最終判定（G05）は、固定済み `TestPlan` と対象 `Submission`・証拠ダイジェストの照合後にのみ発行し、`pass` は「リリース候補」に留める。公開処理は別の公開方針と人間権限を要する。

### 4.2 委任・隔離の境界

1. **委任の強制（全経路共通）**:
   - Web・REST（`/api/integration/...`）・MCP（`/mcp`）・Runner直接実行のすべてで、現行 `VerifyClient` + `ResolveRoles` と同一の検証を通す。
   - 委任キーの有効期限は現行通り `1〜1440分` かつ所属期限以内。作業委託の期限は委任キー期限を超えられない。
   - 同一課題で3役の委任元（`Owner`）は必ず別アカウントとし、セッション変更や別名登録による兼任を禁止する（現行 `Governance.cs` 継承）。

2. **実行隔離（実装AI）**:
   - 実装AIの作業は、課題・委託ごとの隔離領域（専用 Git worktree または使い捨て作業コンテナ、専用ブランチ `gov/{issue_number}/{attempt}`）に限定する。
   - 作業委託に **許可パス（`allowed_paths`）** と **禁止パス（`denied_paths`、例: 司法試験定義・秘密鍵・ワークフロー設定）** を明示する。提出受理時に変更ファイル一覧をサーバー側で検査し、範囲外変更が含まれる場合は `403`（隔離違反）で受理を拒否し監査記録を残す。
   - 実装AI・監督AI・司法AIのいずれにも管理者権限、Docker ソケット、恒久クラウド鍵、他プロジェクトの認証情報を渡さない（N02）。

3. **情報隔離（司法AIのクリーンルーム原則）**:
   - 司法AIが独立試験計画を版固定（`locked_at` 確定）する前、サーバーは司法AIセッションからの **実装差分・PR・コミット詳細・実装AIのコメント/自己試験ログの取得API/MCPを `403` で遮断**し、`governance.isolation_denied` を監査ログへ記録する。
   - 司法AIが版固定前に参照できるのは、承認済み G01 要件版、受入条件、公開設計文書、既存仕様・回帰ケースに限定する。
   - 試験計画が版固定された後、かつ監督AIが `review` へ遷移した後に、対象 `Submission`（ダイジェスト固定済み）への読み取り専用アクセスを解放する。

### 4.3 独立試験の事前固定（G04 プリコミット）

司法AIは承認済み要件版 `(requirement_id, version)` に対し、独立試験計画（`TestPlan`）を作成して版固定する。

```json
{
  "planId": "uuid",
  "issueId": "uuid",
  "requirementId": "uuid",
  "requirementVersion": 2,
  "requirementDigest": "sha256...",
  "version": 1,
  "lockedAt": "2026-12-27T01:00:00Z",
  "planDigest": "sha256...",
  "categories": {
    "unit":          { "status": "required", "cases": ["TC-01"] },
    "integration":   { "status": "required", "cases": ["TC-02"] },
    "system":        { "status": "required", "cases": ["TC-03"] },
    "regression":    { "status": "required", "cases": ["TC-04"] },
    "ux":            { "status": "not_applicable", "rationale": "API専用変更のため画面変更なし" },
    "accessibility": { "status": "not_applicable", "rationale": "UI要素の追加・変更なし" },
    "performance":   { "status": "required", "cases": ["TC-05"] },
    "security":      { "status": "required", "cases": ["TC-06"] },
    "hardware":      { "status": "not_applicable", "rationale": "音声/GPU実機依存なし" }
  }
}
```

**強制規則**:
- **9区分網羅**: `unit`, `integration`, `system`, `regression`, `ux`, `accessibility`, `performance`, `security`, `hardware` の全9区分を明示必須とする。欠落は `400` で拒否。
- **対象外根拠の強制**: `not_applicable` には空でない `rationale`（1〜500文字）が必須。
- **必須項目の除外禁止**: 要件版またはプロジェクト方針で必須（`mandatory_categories`）に指定された区分を司法AIが `not_applicable` にした場合、`403` で拒否する。除外には人間（`approve` + `manage` 相当の立法権限）による期限・理由・残存リスク付きの例外記録が別途必要。
- **空集合の禁止**: 全9区分が `not_applicable`、または `required` 区分に紐づく試験項目集合が空の場合、版固定を `422` で拒否する（G05/A19・A23で空集合合格を防ぐ）。
- **事前固定の証明**: 判定時（G05）に、試験計画の `locked_at` が「司法AIへの実装成果物初開示時刻（`judge_disclosed_at`）」より前であることをサーバー記録で照合する。不成立なら「判定不能」とする。
- **固定後の改版制限**: 版固定後の試験計画は不変。反証ケースの追加など厳格化のみ新版発行を許可し、必須項目の削除・条件緩和は司法AIからは `403` で拒否する。要件変更による見直しは G01 改版を経て新版を発行する。

### 4.4 利用枠・上限・中断制御（G03）

| 階層 | 上限項目 | 超過時の挙動 |
|---|---|---|
| プロジェクト（環境管理者設定） | 月次推定費用上限、同時実行上限（現行キュー最大32件等）、証跡容量上限（現行 `Policy.QuotaBytes`） | 新規作業委託・新規実行を `429` / `413` で拒否 |
| 作業委託（監督AI設定・プロジェクト上限内） | 実行期限（`deadline`）、最大時間（秒）、最大再試行回数（`max_attempts`、既定3）、推定費用上限、AI利用枠（最大呼出回数 / トークン上限 / 外部プロバイダ残量区分） | 新規着手・次試行を即時停止し、`stop_reason` を記録 |

- **AI利用枠の扱い**: 外部AIプロバイダの利用枠は、サーバーが把握できる呼出回数・消費トークンに加え、運用状態区分（`normal` / `low` / `exhausted` / `unknown`）を委託メタデータに記録する。残量不明（`unknown`）を無制限扱いせず、作業委託ごとの回数・時間上限を必ず設定する。費用上限は請求遅延を考慮し、厳密な請求上限ではなく「推定上限」と明示する（N04）。
- **中断トリガー**:
  1. 人間または監督AIによる明示取消（`cancel`）
  2. 委任キーの期限切れ・手動失効・メンバー権限変更/削除
  3. G01 要件の改版・承認失効
  4. 時間・費用・再試行回数・AI利用枠の上限到達
  5. 隔離違反（許可外パス変更・未承認送信先・秘密値検出）
- **中断時の状態遷移（現行 `src/Queue.cs` 踏襲）**:
  - `waiting` → `cancelled` / `expired` / `revoked` / `quota_exceeded`（新規着手を即時遮断）
  - `active` → `stopping`（安全な停止点で中断、次試行を開始しない）
  - リース切れ・通信断・復元 → `blocked`（要照合、副作用不明の操作を自動再送しない）
- **人間へのエスカレーション（A22）**: 上限到達・期限切れ・要件矛盾・担当者失効で続行不能になった場合、理由・消費実績・選択肢（延長/増額/再審議/新規課題での再起票）を `inbox/{project}/{user}` 通知として人間意思決定者へ提示する。

---

## 5. G06・F11 双方向追跡とリンク仕様

### 5.1 追跡グラフの全体像

```text
[G01 議事録・決定] ⇄ [G01 要件版 (UUID, vN)] ⇄ [設計文書 (パス+SHA)]
                            │
                            ├⇄ [Kudaki WBS 作業ID (wbs_task_id, 版/SHA)]
                            ├⇄ [Demiglace 課題 (UUID, rev)]
                            │      ├⇄ [G03 作業委託・提出 (submission_id, artifact_digest)]
                            │      ├⇄ [GitHub コミット(40桁SHA) / PR / Issue]
                            │      ├⇄ [CI 実行・テスト結果 (ci_id, commit_sha, run_id)]
                            │      ├⇄ [G04 独立試験計画 (plan_id, vN, plan_digest)]
                            │      ├⇄ [再現実行・MP4・証跡 (batch/run/file UUID, SHA-256)]
                            │      └⇄ [G05 独立判定 (verdict_id, 4区分)]
                            ├⇄ [F16 監査記録 (journal seq, hash chain)]
                            └⇄ [リリース候補・公開版 (release_id, tag, artifact_digest)]
                                   └⇄ [運用障害課題 / 回帰ケース] ──(G07 改善)──→ [次版 G01 要件改正]
```

### 5.2 リンク先ごとの識別・版固定・検証規則

| ノード種別 | 識別子 | 版固定情報 | 検証・連携規則 |
|---|---|---|---|
| `requirement` | `(project_id, requirement_id)` | `version`, `content_digest` | G01 正本と同一プロジェクト内照合 |
| `design` | リポジトリ内パスまたは添付UUID | Git `commit_sha` または `file_sha256` | 許可リポジトリ allowlist または同一プロジェクト添付 |
| `wbs_task` | `wbs_source` + `task_id`（例: `gov-do`） | `wbs_version` + `wbs_digest`（任意で `commit_sha`） | 自己開発では課題番号から作業IDを作成し、旧WBS参照は移行時の版を維持 |
| `issue` | `(project_id, issue_id)` | `revision` | 同一プロジェクトの既存課題UUID。親子・依存は現行 `CheckLinks` の循環禁止を継承 |
| `submission` | `(project_id, submission_id)` | `attempt`, `artifact_digest` | G03 提出物。差分ハッシュと許可パス検査結果を固定 |
| `git_commit` / `git_pr` / `git_issue` | 許可リポジトリ + 種別 + 番号/40桁SHA | 40桁SHA / 外部ID（現行 `GitHub.cs` 準拠） | `GitHubSettings.Repositories` の allowlist 外は `403`。外部投稿は明示操作のみ |
| `ci_run` | `(project_id, ci_id)` + 外部 `run_id` | `commit_sha`, 結果(`pass`/`fail`/`cancelled`), テスト集計, ログダイジェスト | CI Webhook または明示取り込みで登録。外部IDで重複排除（冪等）。失敗時もローカル記録保持 |
| `test_plan` | `(project_id, plan_id)` | `version`, `plan_digest`, `locked_at` | G04 版固定済みのみ G05 判定へリンク可 |
| `replay_run` / `evidence` | `(project_id, run_id / file_id)` | `recipe_version`, `file_sha256`, `kind` | 現行 `Queue.cs`・`Retention.cs` と連動。MP4・ログの機密区分を継承 |
| `verdict` | `(project_id, verdict_id)` | `status`, `req_version`, `plan_version`, `artifact_digest` | G05 判定記録。不変 |
| `audit_ref` | `(project_id, journal_seq)` | `entry_digest` | `Journal.cs` のハッシュ連鎖と照合 |
| `release` | `(project_id, release_id)` | `tag`, `artifact_digest`, `approved_by` | G05 合格（リリース候補）と公開承認を別リンクで紐付け |
| `incident` / `regression` | `(project_id, issue_id / review_seq)` | `found_version` / `release_id`, `build_hash` | 現行 `Regressions.cs` と連動し、再発・運用障害から要件改正・回帰試験へ逆追跡 |

### 5.3 双方向索引の保存と整合性

- **KV構造**:
  - 実体: `trace/link/{project}/{link_id}`（`from`, `to`, `relation`, `created_by`, `created_at`, `unlinked_at`, `unlink_reason`）
  - 正方向索引: `trace/out/{project}/{from_type}/{from_id}` → `link_id[]`
  - 逆方向索引: `trace/in/{project}/{to_type}/{to_id}` → `link_id[]`
- **原子性**: リンク作成・無効化は単一 DB トランザクション内で実体・正方向・逆方向・監査ログ（`trace.link` / `trace.unlink`）を同時更新する。
- **冪等性・重複防止**: 同一 `(project, from, to, relation)` の有効リンク重複登録は既存リンク返却または `409` とし、二重索引を作らない。
- **物理削除禁止**: 誤リンクの修正は `unlinked_at` と `unlink_reason` を追記して履歴を残す。
- **クエリ契約**:
  - `GET /api/projects/{project}/trace/{type}/{id}?direction=both&depth=1..4`（Web/REST）および MCP ツール `get_trace`（`read` スコープ、監査人は別経路の監査メタデータ専用エンドポイント）を提供。
  - 探索深さは上限（例: 最大4ホップ、最大200ノード）を設け、循環グラフでも終了を保証する。

### 5.4 閲覧権限・秘匿・欠損/失効の表現（A18）

追跡応答の各ノードは、閲覧者の権限と原本状態をサーバーで毎回再評価し、以下の5状態のいずれかを返す。**「権限による非表示」と「原本の欠損・期限切れ」を必ず区別する。**

| 表示状態（`availability`） | 発生条件 | 返却する情報 | 隠蔽・禁止事項 |
|---|---|---|---|
| `available` | 閲覧権限あり・原本有効 | 種別、ID、版/ダイジェスト、タイトル/要約、リンク先 | 機密区分未許可のファイル本文は別途検査 |
| `restricted` | 同一プロジェクトだが機密区分（`log`/`video`/`file`）未許可、または `audit` 権限での本文/証跡参照 | 種別、ID、版、状態ラベル（「閲覧権限なし」）のみ | 課題本文、件名（機密時）、ファイル名、診断文、URL内機密パラメータは返さない |
| `expired` | 保存期限満了かつ保護期限外（`Retention.cs` `Attachment.Expired`） | 種別、ID、版、判定履歴、理由（「保存期限満了」） | 本体配信は `410` で拒否 |
| `deleted` | 理由付き削除済み（`Attachment.DeleteReason != null`） | 種別、ID、版、判定履歴、削除理由・削除日時 | 本体配信は `410` で拒否 |
| `missing` | 外部リンク消失、同期未完、または原本ハッシュ不一致 | 種別、ID、期待版/ダイジェスト、異常理由（例: `hash_mismatch` / `source_unreachable`） | 欠損を正常・省略として扱わない。G05判定では「判定不能」根拠にする |

- **プロジェクト越境の遮断**: 異なる `project_id` の内部エンティティへのリンク作成は `403`/`404` で拒否する。非メンバーによる追跡照会は一律 `404` とし、他案件の存在有無や件名を漏らさない。

---

## 6. 権限制御・失効・障害復旧

### 6.1 権限制御とHTTPステータス規約

現行 `src/Access.cs`・`src/Governance.cs`・`src/IntegrationApi.cs` と完全に統一する。

| 操作 | 必要権限・主体 | 拒否時のステータスと監査 |
|---|---|---|
| 作業委託の作成・中断・上限設定 | 監督AI（`govern` 委任キー + `write` + `ChangeRoles.Supervisor`）または管理者（緊急停止） | 未認証 `401`、役割/対象/隔離違反 `403`、プロジェクト外 `404`、版/状態/G01不一致 `409`、上限超過 `429`/`413` |
| 成果物提出・限定差分登録 | 実装AI（`govern` 委任キー + `write` + `ChangeRoles.Builder`） | 同上。許可外パス変更は `403` + `governance.scope_denied` |
| 独立試験計画の作成・版固定 | 司法AI（`govern` 委任キー + `approve` + `ChangeRoles.Judge`） | 同上。必須区分除外は `403`、空集合は `422` |
| 実装差分・提出物の閲覧（司法） | 司法AI（**試験計画 `locked_at` 確定後かつ `review` 遷移後のみ**） | 固定前の閲覧試行は `403` + `governance.isolation_denied` |
| 追跡リンクの登録・無効化 | 役割に応じた `write` / `approve` / `environment`（CI・リリース登録は専用権限） | プロジェクト越境 `403`/`404`、許可外リポジトリ `403` |
| 追跡グラフの照会 | `read`（通常閲覧）または `audit`（監査用メタデータ専用、本文・機密除外） | 非メンバー `404`、機密未許可ノードは `restricted` でマスク |
| 監査ログ・権限変遷の出力 | `audit` のみ（他役割との兼任不可） | 兼任付与は `400`、監査人による変更操作は `403` + `access.denied` |

### 6.2 失効シナリオと対処

| 失効事象 | 検知・強制タイミング | 影響範囲と復旧手順 |
|---|---|---|
| 委任キー期限切れ・手動取消 | API/MCP 呼出時の `VerifyClient` + `ResolveRoles`、および定期監視（`RetentionService`） | 該当課題の統治操作・新規実行を即時遮断。権限回復後、**同一委任元**が新キーを発行し管理者が最新課題版で3枠再登録（交代不可、交代は新規課題で開始）。 |
| メンバー権限変更・削除・アカウント無効化 | `Access.cs` `InvalidateClients` により当該プロジェクトの全委任キーを即時失効 | 進行中の委託・キューを `stopping`/`revoked` へ遷移。 |
| G01 要件改版・承認失効 | G01 状態更新と同一トランザクションで `issue_ids` を走査 | 進行中委託の新規着手を停止、旧版合格を G08 現行集計から除外。新版承認後に再計画・再試験計画を作成。 |
| 証跡の保存期限満了・理由付き削除 | `Retention.cs` `Sweep` および参照時の `Meta` 検査 | 本体は `410`、追跡ノードは `expired`/`deleted` と理由を表示。判定履歴と削除理由は永続保持。 |
| GitHub/CI トークン失効・許可リポジトリ変更 | `GitHubSettings.Read` 照合時 | 外部取得・投稿のみ停止し、既存の版固定リンクとローカル記録の閲覧は継続。 |

### 6.3 障害復旧・再起動・バックアップ復元

1. **サービス再起動・異常終了**:
   - 起動時に進行中だった作業委託・実行リースは、現行 `Queue.cs` の `SweepQueue` 同様に `blocked`（要照合）へ遷移させる。
   - 副作用の成否が不明なAIツール実行・Gitプッシュ・外部投稿は**自動再送しない**（R06）。監督AIまたは人間が状態と残存資源を照合した上で、新しい試行/委託として明示再開する。
2. **バックアップ復元（`src/Snapshot.cs`・`docs/self-development.md` 準拠）**:
   - 復元起動時に `ResetClients()` で全委任キーを失効し、`FreezeQueue()` で実行途中行を `restored` / `blocked` に固定する。
   - `VerifySnapshot()` を拡張し、DB内の `trace/link`・`trace/out`・`trace/in` の双方向対称性と、参照先証跡の SHA-256 ダイジェスト一致を検査する。不整合があれば起動を停止する。
3. **外部連携障害（GitHub/CI 障害）**:
   - 外部障害時も Demiglace 単体での課題閲覧、既存追跡グラフの参照、監査ログ出力は継続する。
   - 外部取り込み・同期失敗は `sync_failed` 状態・時刻・エラー種別を監査ログとリンクメタデータに記録し、復旧後に冪等キー（外部ID＋SHA）で再同期する。

---

## 7. 受入条件と検証観点

本設計に基づく実装（`gov-do`・`gov-check`・`gov-loop`）は、以下の受入試験（合成データ・隔離環境、現行 `python -X utf8 ops/verify.py` に統合）をすべて満たすことを完了条件とする。

| 受入ID | 対象要件 | 具体的な検証シナリオと合格条件 |
|---|---|---|
| **A16** | G01連動 | 定足数不足・重複票・失効・要件改版を発生させる。未承認/旧版要件での作業委託・着手が `409` で拒否され、改版時に旧版の合格が現行集計から外れること。 |
| **A17** | G02・G03・G04 | 実装・監督が別名/別セッションで独立試験計画固定や判定を試行し、Web/REST/MCP 全経路で `403` 拒否されること。試験計画固定前の司法AIによる実装差分閲覧も `403` 拒否され、委任元・拒否理由が監査ログに残ること。 |
| **A18** | G06・F11 | 要件版（UUID・版）→ WBS作業ID → 課題 → 提出物 → コミット/PR → CI結果 → 試験計画・MP4 → 判定 → リリース → 障害の双方向往復が成立すること。欠損（`missing`）・期限切れ/削除（`expired`/`deleted`）・閲覧制限（`restricted`）が明確に区別され、非メンバー・監査人へ他案件や権限外本文が漏れないこと。 |
| **A19** | G04・G05 | 必須9区分欠落、根拠なしの `not_applicable`、プロジェクト必須区分のAIによる除外、空集合、固定後の緩和改版、証拠破損/重複/旧成果物混在を投入する。いずれも合格せず規定の4区分を一意に返し、公開処理が起動しないこと。 |
| **A20** | G07・G01連動 | 不合格 → 修正（新 `submission_id`・新 `attempt`）→ 再検証、および障害からの要件改正を実施する。元の不合格と証拠、新試行の双方が保持され、再審議時は旧合格が集計から外れること。 |
| **A21** | F16 | 監査人が権限変遷・委任・作業委託・試験固定・判定・追跡操作・拒否履歴をハッシュ連鎖検証付きで復元・出力でき、課題本文・機密証跡・秘密値が含まれず、監査人による変更・承認が拒否されること。 |
| **A22** | G03 | 実装・監督を割当後に、委任期限切れ・明示取消・利用枠超過・再試行上限・許可外パス変更を発生させる。無許可の続行や自動再送が止まり、停止理由が監査に残り、人間へ判断事項が通知されること。 |
| **A23** | G08連動 | 必須0件（未測定）、2件中1件合格（50%）、同一項目の複数回再試験を集計する。未測定と0%を区別し、再試験回数で分子が増えないこと。 |
| **復旧回帰** | N01・R06 | 作業委託・追跡リンク登録後にコンテナ再起動およびバックアップ別ホスト復元を実施する。全委任キー失効、途中実行の `blocked` 化（副作用非再送）、双方向索引と証跡ハッシュの一致を確認すること。 |
