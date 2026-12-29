record ReviewCriterion(string Key, string Label);
record ReviewFinding(string Key, string Status, string Evidence);

sealed partial class Store
{
    static ReviewCriterion[] ReviewPlan(Guid project,Issue issue)
    {
        var lines=(issue.Fields.Body??"").Split('\n').Select(x=>x.Trim())
            .Where(x=>x.StartsWith("- [ ] ") || x.StartsWith("- [x] ",StringComparison.OrdinalIgnoreCase))
            .Select(x=>x[6..].Trim()).Where(x=>x.Length>0).ToArray();
        if(lines.Length>64) throw new Denied(400);
        if(!ReviewBindings.TryGetValue(project,out var binding))
            return lines.Length==0 ? [new("issue",issue.Fields.Expected is {Length:>0} e ? e : issue.Fields.Title)]
                : lines.Select((x,i)=>new ReviewCriterion($"item-{i+1}",x)).ToArray();
        if(binding.SelfDevelopment)return AutomatedPlan(issue.Number,lines);
        // Project-local numbers can refer to completely different test suites.
        if(lines.Length==0 || lines.Distinct(StringComparer.Ordinal).Count()!=lines.Length)
            return [new("unmapped","重複のない検証項目を課題に登録してください")];
        return [..lines.Select((label,i)=>new ReviewCriterion($"item-{i+1}",label)),
                new("assessment","独立したAIによる証拠の評価")];
    }

    static ReviewCriterion[] AutomatedPlan(int number,string[] lines)
    {
        ReviewCriterion[] tests=number switch {
            142 => [
                new("#142 check1","G1 憲章で移管と審査開始を制御し、無効時や未移管の既存課題は維持。"),
                new("#142 check2","G2 レビュー・差戻しで実装者と現在の担当を分け、履歴と再開先を保持。"),
                new("#142 check3","G3 自己承認・権限失効・重複実行・他案件の混同を防止。"),
                new("#142 check4","G4 専用試験、審査未登録や証拠不足で完了させず全項目合格時だけ受入れ。"),
                new("#142 check5","G5 日英・明暗・狭幅・回帰、本番反映と既存課題の受入れ結果を確認。")],
            139 => [
                new("#139 check1","ルートに MIT ライセンスを明示し同梱物の権利表示を維持する。"),
                new("#139 check2","公開履歴の秘密情報、配布対象を確認する。"),
                new("#139 check3","Public の既定ブランチ main とローカルのコミット、GitHub のライセンス認識を照合する。")],
            140 => [
                new("#140 check1","既存のリポジトリと版、接続キー、クライアント証明書で認証できる。"),
                new("#140 check2","読み取り専用で差分取得を待機し、他案件やマージ、外部投稿を拒否する。"),
                new("#140 check3","保存先をリポジトリ外とし、再開方法と検証範囲を記録する。")],
            141 => [
                new("#141 check1","G1 匿名閲覧と変更拒否、別案件や本文・添付・個人情報の隔離、最新状態の反映。"),
                new("#141 check2","G2 英語READMEへの変更と公開URLへの誘導。"),
                new("#141 check3","G3 英語と日本語、太陽と月の明暗切替と設定保持。利用者の入力内容を保持する。"),
                new("#141 check4","G4 PC・狭幅、キーボード、回帰試験とGitHub・本番反映。")],
            137 => [
                new("#137 check1","G1 新規は独立型。方式と原本が明確で、同一変更の重複と他案件への混入を防ぐ。既存GitHub連携を保つ。"),
                new("#137 check2","G2 課題とPRの関連付け、一覧・詳細、コミットと差分、行コメント、レビューと更新後の再確認を提供する。"),
                new("#137 check3","G3 承認・検証と統合操作を分け、権限不足、自己承認、改版・競合時の誤統合を防ぐ。課題は自動完了させない。"),
                new("#137 check4","G4 GitHub PR・GitLab MR連携でホストの変更と通信障害を扱い、二重送信を防ぐ。合成環境で両方式を検証する。"),
                new("#137 check5","G5 PC・狭幅、キーボード、動きの低減、回帰試験を確認してmainに統合し本番Webへ配布する。実リポジトリ接続・マージ、外部送信、本番連携設定の変更は保留。")],
            138 => [
                new("#138 check1","G1 新旧履歴で、状態が変わった版に「状態を変更」と「対応中 → レビュー待ち」を1回表示する。"),
                new("#138 check2","G2 当時のフローの状態名、元の操作、理由、変更者、時刻を残す。通常の操作・独自遷移・差し戻しを確認する。"),
                new("#138 check3","G3 進捗や同じ状態の操作、失敗時に遷移を増やさず、古い順を維持する。画面・回帰試験後、mainへ統合し本番Webに反映する。")],
            124 => [
                new("#124 check1","同じブラウザーの2タブで異なるプロジェクトを開き、一覧に戻って再読み込みしてもタブごとに選択とタイトルを保つ。"),
                new("#124 check2","セッション失効後に同じ利用者がログインすると選択を復元し、直接URLがある場合は指定先を優先する。"),
                new("#124 check3","明示ログアウトで選択を破棄し、他方のタブは再読み込み後も利用できる。失効後に別利用者がログインしても選択を引き継がない。認証キー更新後は再認証を求める。")],
            126 => [
                new("#126 check1","本人確認後、希望する役割と目的を申請できる。申請中に内部情報や参加権限は与えない。申請者は状態を確認し取り下げられる。"),
                new("#126 check2","対象プロジェクトの現職POが内容を確認し、許可された範囲で権限・機密区分・期限を選んで承認、差し戻し、却下できる。自己承認や権限超過、監査人の兼任、不正な対象の差し替えを拒否する。"),
                new("#126 check3","付与内容と期限の確認を経て参加する。申請の重複・同時承認・PO交代・期限切れ・取消・再申請、他プロジェクトへの越境を検証する。"),
                new("#126 check4","照会・失効と監査履歴を備え、許可された範囲で変更理由・承認者・時刻を追える。一般公開の閲覧とは独立に管理する。")],
            127 => [
                new("#127 check1","初期状態は非公開。POが公開用の概要、課題・項目と版を明示選択し、匿名閲覧者と同じプレビューを確認してから公開・更新・停止できる。新規投稿や内部編集を自動公開しない。"),
                new("#127 check2","匿名閲覧は公開版だけに限定。内部の本文・コメント・履歴・メンバー・添付・AI証跡・議事資料や非公開件数は、直リンク、API、検索・出力、キャッシュでも漏らさない。"),
                new("#127 check3","匿名の変更や実行を拒否し、権限付き参加の申請と閲覧を区別する。公開中と非公開、最終更新を分かりやすく示す。"),
                new("#127 check4","別案件・過去のURL・同時更新・失効・非公開への切り戻し、公開操作の監査、PC・スマホの閲覧性を合成データで検証する。")],
            134 => [
                new("#134 check1","種別と最初の工程、担当表、実際の権限を基に推薦理由と候補を示す。担当可能と自動着手可能を区別する。"),
                new("#134 check2","候補0件・1件・複数件で迷わず未割り当てや手動選択ができる。種別を変えても選択を黙って差し替えない。"),
                new("#134 check3","権限失効・他案件・旧版で誤った割り当てを防ぎ、既存課題の担当を保つ。表示だけで実行や権限付与をしない。"),
                new("#134 check4","PCと狭幅、キーボード、動きを減らす設定と回帰を確認する。"),
                new("#134 check5","明示経路で担当AIから人とAIへ課題単位で渡せる。旧キー・停止・候補外・自己完了を拒否する。")],
            135 => [
                new("#135 check1","現在地、担当者、次工程の候補者、引き継ぎ条件、差し戻し・再開経路を実際の状態遷移と同じ内容で表示する。"),
                new("#135 check2","人の承認、AIの初動、担当不在を区別し、候補と確定済み担当を取り違えない。自動で承認・担当変更をしない。"),
                new("#135 check3","承認権限・自己承認の制約とプロジェクト境界を守る。未設定や構成変更時も誤認を防ぐ。"),
                new("#135 check4","PCと狭幅で矢印と説明を読め、キーボード・動き低減・図と同じ内容の一覧も確認できる。")],
            136 => [
                new("#136 check1","再読み込み直後の一覧・課題詳細・憲章で見出しに赤枠が出ず、同じ画面を復元する。"),
                new("#136 check2","直リンク、キーボード移動、入力欄、エラーのフォーカス表示を保つ。PCと狭幅、動き低減で確認する。")],
            125 => [
                new("#125 check1","PMOが課題種別と許可された担当表から適切なAIを選び、担当を渡した経緯を記録する。直接指定でも同じ処理を使う。"),
                new("#125 check2","課題登録・担当変更で、現在の版と担当に限定した実行を永続化する。担当AIだけが取得、着手、結果または保留理由の記録を行える。"),
                new("#125 check3","連打、再起動、変更、失効、停止、依存未解決、担当や権限不足で誤着手・二重実行・他案件への越境がない。未確認の外部操作を自動再試行しない。"),
                new("#125 check4","PMO自身の完了や権限追加、公開を行わず、隔離した合成案件で受付から担当AIの実行まで確認する。")],
            128 => [
                new("#128 check1","三権AIのREST・MCPへ憲法の自由文・理由・任意の規程名を渡さず、許可リストで検証した版・閾値・必須試験・制度設定だけを返す。人には原文と改正履歴を保つ。"),
                new("#128 check2","原則と改正理由に命令の上書き、秘密の要求・外部送信、承認回避、偽の役割や不可視の制御文字などがあれば警告する。対象・入力・版・本人に結び付け、再確認のない保存や別案への転用を拒否する。"),
                new("#128 check3","合成例で、文章を根拠とした承認・担当変更・操作先の変更を拒否する。誤検知しても正当な規程を確認後に保存可能。警告の限界と運用上の境界を明示する。")],
            129 => [
                new("#129 check1","Webを.NET 11で起動し、既存のDBとワーカーで認証・読書きできる"),
                new("#129 check2","旧Webへの切り戻しと再適用で課題の版と更新内容を保つ")],
            130 => [
                new("#130 check1","送信する項目と翻訳先を確認し、専用AIへ委任して原文と参考訳を表示する"),
                new("#130 check2","失敗・取消・改版・権限変更・二重回答で原文や課題の状態を誤って変更しない")],
            131 => [
                new("#131 check1","憲章と3文書で見出しと段落へのリンクをコピーし、重複箇所を区別する"),
                new("#131 check2","改版後の参照先とGitの章を復元し、PC・狭幅で確認する")],
            132 => [
                new("#132 check1","サイドバーの表示が配布したWebのメジャー・マイナー・ビルドと一致する"),
                new("#132 check2","PCと狭幅で版を確認でき、メニューやタブごとの選択を妨げない")],
            133 => [
                new("#133 check1","回帰済みの版と配布物を照合し、旧版と構成の切り戻しを確保する。"),
                new("#133 check2","Web のみ切り替え、DB・ワーカー、既存データとアクセス制限を維持する。"),
                new("#133 check3","認証後に新機能・既存2案件・審査結果を読み取り確認し、稼働版と確認結果を記録する。")],
            105 => [
                new("#105 check1","3文書を要求IDでつなぎ、出所・目的・期待結果と変更前後の不足・重複を確認する"),
                new("#105 check2","自由記述・版・権限と承認経路を保ち、発議・審議・履歴から対応を確認する")],
            106 => [
                new("#106 check1","許可した要求・コード抜粋・試験だけを版に固定し、説明専用権限で回答する"),
                new("#106 check2","根拠行・処理フロー・反例・設問と未確認事項を表示し、取消・改版・二重回答を拒否する")],
            107 => [
                new("#107 check1","ローカル・リモートGitの版と章を固定し、編集経路を一本化する"),
                new("#107 check2","分析・両承認と統合内容を照合し、障害時も3文書と履歴を保持する")],
            108 => [
                new("#108 check1","タイムラインを古い順に統一し、追加取得・同時刻・再取得で欠落や重複を防ぐ"),
                new("#108 check2","PCと狭幅で履歴の移動・最新表示と権限を確認し、一覧の並びを維持する")],
            117 => [
                new("#117 check1","単一設定と複数案件の受付、鍵・課題・版・検証一式・証拠の分離を検証する"),
                new("#117 check2","停止・期限・再起動時の誤送信、未達・改版・依存未解決での誤完了を防ぐ"),
                new("#117 check3","PostWPの固定版・合成画像の初回検証で全項目合格、PMO受入れと引継ぎを確認する")],
            118 => [
                new("#118 check1","9対象の一次資料を特定し、発言・製品の施策と目標・実績を区別する"),
                new("#118 check2","デミグラスで試す施策と、実施後に効果を確かめる指標を示す")],
            119 => [
                new("#119 check1","着手前に課題の受入条件と、閲覧権限のある要件定義書・基本設計書・詳細設計書を指定し、対象の版・章・原文をたどれる。"),
                new("#119 check2","矛盾、曖昧さ、記載漏れを分け、解釈によって変わるテスト例と、決める必要がある点を提示する。例えば画像の破棄時に画面から消えればよいか、登録前の送信も禁止かを区別する。"),
                new("#119 check3","既存の文書に答えがあれば出典を示す。人が採用・見送り・保留と理由を記録でき、採用した指摘は発議に引き継げる。AIが原文や合格条件を自動変更しない。"),
                new("#119 check4","文書未取得、権限不足、分析失敗は未確認とし、旧版の結果と区別する。合成仕様で正しい指摘と誤検出を確認する。")],
            120 => [
                new("#120 check1","操作と対象環境ごとに「自律実行可」「人の承認待ち」「禁止」を設定し、課題で実際に許可される操作と理由、責任者を表示する。"),
                new("#120 check2","課題単位の設定でプロジェクトの制限、本人の権限、既存の承認経路を越えられない。例として隔離試験は許可し、本番公開や追加課金は別判断にできる。"),
                new("#120 check3","範囲外の変更、証拠不足、期限・予算・再試行上限で停止し、未実施の操作、判断材料、再開条件を担当者に示す。緊急停止や権限失効は優先する。"),
                new("#120 check4","対象版や権限が変わった場合は以前の承認を再利用しない。許可・拒否・保留・再開の判断を履歴から追跡でき、二重実行を防げる。")],
            121 => [
                new("#121 check1","Git上で対象環境、依存物の版、合成データの準備、検証項目、期待結果、証拠の取得と後片付けを定義し、デミグラスから固定コミットを参照できる。本文の二重編集を避ける。"),
                new("#121 check2","課題ごとに製品・対象コミット・検証手順の版・受入条件の対応を事前照合する。未承認の手順、任意の課題本文、別製品の同じ課題番号から実行しない。"),
                new("#121 check3","隔離環境を新しく用意して実行し、終了・中断時に資源を回収する。環境不足や版の不一致時は判定を保留し、再開に必要な情報を表示する。"),
                new("#121 check4","同じ手順を2件の合成課題で使い、結果と証拠が混ざらず、過去の合格・権限・AI利用許可が引き継がれないことを確認する。証跡表示は #109 と連携する。")],
            122 => [
                new("#122 check1","課題ごとに調査、環境準備、レビュー、差し戻し対応、担当交代時の再調査に費やした時間と理由を簡単に記録・訂正できる。"),
                new("#122 check2","人の作業時間、AIの実行時間、待ち時間を区別し、並行作業を経過時間に二重加算しない。未記録と実績0を区別する。"),
                new("#122 check3","プロジェクト・期間・作業種別で絞り、工程別の中央値、母数、未記録件数、差し戻し・再発・誤合格を併せて確認できる。比較条件が不足する場合に削減効果を断定しない。"),
                new("#122 check4","改善したい工程と、空いた時間を充てる次の仕事を記録できる。個人の順位付けを避け、権限外の課題や他プロジェクトの内訳を開示しない。")],
            123 => [
                new("#123 check1","合成障害を使って、検知、影響確認、暫定復旧、原因調査、修正、独立検証、模擬リリース、利用者視点での復旧確認を一連のシナリオで実行できる。"),
                new("#123 check2","各工程の担当、人間の判断点、受け渡した情報、待ち時間、証拠を古い順に追跡できる。情報不足で止まった箇所と理由が分かる。"),
                new("#123 check3","正常復旧に加え、検証不合格、承認保留、再発、切り戻し、中断・再開を試せる。未確認のまま復旧済みにしない。"),
                new("#123 check4","演習用の環境・データ・通知先を分離し、本番操作や外部通知を行わない。実課題の状態・本番の合格記録を変更せず、演習後に資源を回収し改善候補を残す。")],
            100 => [
                new("#100 tag rights","閲覧者の更新、課題本文の混入、重複タグと古い課題版・台帳版を拒否する"),
                new("#100 tag isolation","別プロジェクトの課題とタグを拒否し、編集者はタグ台帳を変更せずに分類できる"),
                new("#100 tag editor","画面で付け外しを保存しても課題は第1版を維持し、タグの更新回数だけが増える"),
                new("#100 tag concurrency","同じタグ版に対する同時更新は一方だけを反映し、古い通常編集による上書きを防ぐ"),
                new("#100 tag coverage","未分類と分類済みが混在する合成課題にタグを追加し、既存タグ・担当者・工数・コメントを保持する"),
                new("#100 tag history","再起動後も課題の版とタグの変更履歴が区別され、分類と表示が一致する"),
                new("#100 tag review","司法AIの検証中に分類を変更しても、依頼内容・対象版とコメント件数は変わらない"),
                new("#100 tag receipt","受入れ後の変更でもPMOの合格と証拠を維持し、新たな依頼を作らない"),
                new("#100 tag audit","監査人が付与と解除を同じ課題の版・タグ更新番号・操作主体から追跡できる")],
            101 => [
                new("#101 charter navigation","左メニューの「意思決定」の直上とダッシュボードからプロジェクト憲章へ移動できる"),
                new("#101 charter routes","専用URLを再読み込みしたときも、意思決定からブラウザで戻ったときも同じ憲章を表示する"),
                new("#101 charter diagram","通常課題の状態遷移図と遷移条件を表示し、表示用の図で直接編集させない"),
                new("#101 charter mobile","375pxでページの横はみ出しを防ぎ、図はキーボードでも移動でき、動きの低減設定を尊重する"),
                new("#101 charter versions","憲法の改正直後に現行版と必須テストを反映し、過去版の閲覧で現行版を取り違えない"),
                new("#101 charter recovery","状態遷移図の取得に失敗しても憲法を表示し、以前の図を消して再取得できる"),
                new("#101 charter roles","8つの担当で画面とAPIの表示範囲が一致し、状態遷移図を編集できるのは管理者だけとする"),
                new("#101 charter approval","承認段階を保存した直後に憲章とカンバンで同じ状態を確認できる"),
                new("#101 charter ballot","意思決定から議案の投票と改正に進み、適用された憲法の版と議案履歴を参照できる")],
            102 => [
                new("#102 input","初回の参照不足、不正な形式、別のスレッド、未登録の課題では書き込まない"),
                new("#102 registration","参照を照合して重複登録と閲覧者による書き込みを防ぐ"),
                new("#102 privacy","会話本文や認証情報を記録せず、参照と関連付けに必要な項目だけを送る"),
                new("#102 directions","通常・子スレッドを区別し、複数課題とスレッドを双方向にたどれる"),
                new("#102 unlink","解除には理由を求め、他の関連と解除済みの記録を保つ"),
                new("#102 restart","再起動後も課題の版、コメント、チェック状態を変えず関連を保持する"),
                new("#102 integrity","環境が一意に決まらないときと照合値が不一致のときは誤った参照を使わない"),
                new("#102 optional","連携がない課題には欄を出さず、連携機能の読込失敗時も課題を読める"),
                new("#102 limit","追跡結果が上限で途切れた場合に登録を重複させない")],
            103 => [
                new("#103 roles","案件と役割を分け、監査人は閲覧専用とし、管理者を自動的にPMやPOにしない"),
                new("#103 proposal","参加者の発議と現行版を分離し、本文と理由の上限を守る"),
                new("#103 waiting","分析前の承認と別の役割での承認を拒否する"),
                new("#103 analyst","専用の1担当にだけ分析を委任し、RESTとMCPで同一案を扱う"),
                new("#103 report","3文書すべての根拠と対応案を要求し、古い依頼・重複・不正回答を拒否する"),
                new("#103 approval","兼任者でもPMとPOで別々に承認し、両役がそろった時点でまとめて改版する"),
                new("#103 revision","要確認は承認保留とし、却下・取り下げは現行版を維持し、差し替えには再分析と再承認を求める"),
                new("#103 revocation","同時承認と担当の失効を処理し、監査記録に本文やキーを含めない"),
                new("#103 persistence","再起動後に現行版、承認済みの案、却下の理由を確認できる"),
                new("#103 screens","各文書と意思決定を行き来し、PCとスマートフォン幅で影響分析後の承認を行える")],
            104 => [
                new("#104 full","憲章で現行憲法の全文を見出し、強調、箇条書きを含むHTMLとして表示する"),
                new("#104 source","管理者が原文を編集でき、閲覧者には改正操作を出さない"),
                new("#104 timeline","改正履歴のタイムラインに版、日時、記録者、理由、設定の変更点を古い順に表示する"),
                new("#104 navigation","旧版を開いても現行版を維持し、履歴の元の項目へ戻れる"),
                new("#104 permissions","未制定・未所属・不正な履歴取得位置を区別する"),
                new("#104 versions","再起動後も保存時の設定差を保持し、履歴を10件ずつ欠落なく取得できる"),
                new("#104 retry","追加読込中の通信断で表示済みの履歴を失わず、再取得で重複させない"),
                new("#104 ballot","要件改版後も議案からその時点で適用された憲法を参照できる")],
            99 => [
                new("missing, duplicate, swapped","必須項目の欠落・重複・順序変更・対象外項目を拒否する"),
                new("PMO excludes answered","過去の参考回答だけでは正式な自動完了の対象にならない"),
                new("scoped authentication","専用認証・取消・排他取得・自動回答で権限と対象を分離する"),
                new("partial checklist","不合格・保留を扱い、以前の回答を保持する"),
                new("opt-in, old answers","憲法の許可・管理権限・専用テストを確認し、版違いを含む一括登録を拒否する"),
                new("failure, inconclusive","未達・証拠不足・検証一式の不一致で完了しない"),
                new("comments, charter amendment","追記・憲法改正・緊急停止後に古い依頼を処理しない"),
                new("a pre-registered review","レビュー待ちで一度だけ依頼し、未完了の先行課題は保留、完了時は残工数を0にする"),
                new("PMO self-assignment","PMO自身が担当の課題を除外し、事前登録後に変更された課題を依頼しない"),
                new("replay from another request","別の依頼・課題や変更されたログを受け付けない"),
                new("independent offline tests","独立した検証結果を元にPMOの完了と監査履歴を照合する"),
                new("PMO mobile receipt","狭い画面の受入れ結果とPCの完了履歴を確認する"),
                new("PMO dependency chain","再起動と先行課題の再開後も待機先を更新し、新たなAI依頼なしで後続課題を一度ずつ完了する"),
                new("PMO stale waits","待機中の追記・憲法改正・緊急停止・新しい依頼・担当設定やメンバーの変更で自動完了を見送る"),
                new("PMO candidate pins","レビュー待ちの現行版または明示した対応中の次版だけを配布対象にする")],
            1 or 2 or 3 => [new("offline","DG-001 独立テスト26件と入力検証の回帰テスト4件")],
            95 => [
                new("REST and MCP scopes","RESTとMCPで委任範囲、別案件の分離、証拠の重複防止と失効を確認する"),
                new("G02 three-branch","実装・監督・司法の兼任と別名による操作を拒否し、監査に残す"),
                new("G02 expired peer","期限切れと再割当後の旧委任を拒否する"),
                new("A17 alternate clients","別クライアントからのテスト計画と証拠の操作を拒否する"),
                new("PMO reference pass","参考チェックの合格だけでは課題を完了しない"),
                new("PMO rechecks all dependencies","再起動後も依存先、再開、要件改版を完了前に再確認する"),
                new("emergency stop excludes PMO","緊急停止中の自動完了を防ぎ、停止と再開を独立監査できる"),
                new("identity child environment","親プロセスの模擬機密を子プロセスに引き継がない"),
                new("offline reconstruction of","監査記録から4区分の判定、権限喪失、停止履歴を復元する"),
                new("read-only offline CLI recovery","元環境の撤去後に読取専用の監査原本から判定を復元し、誤った照合値を拒否する")],
            96 => [
                new("identity child environment","実際の子プロセスに模擬機密や外部設定8種を渡さない"),
                new("identity Git and request","Gitと専用認証の通信処理に許可した環境変数だけを渡す"),
                new("identity preflight and cleanup","事前確認、検証、中断後の撤去で同じ環境変数の制限を使う"),
                new("identity partial setup","専用設定の一方しかない場合も本人用認証を選ばない"),
                new("identity account and certificate","模擬環境で別ユーザー、管理者、本人用ファイルの混在、不適切な証明書を拒否する")],
            97 => [
                new("emergency stop across restart","管理者だけが停止・再開でき、再起動後も旧キーは失効し、他案件は利用できる"),
                new("emergency stop invalidates the lease","実行中の依頼と遅延回答を無効にし、再開後は新規依頼を受け付ける"),
                new("queued review stays cancelled","待機中の依頼は再開しても自動で実行しない"),
                new("local review and child exited","試験用の親子プロセスを停止し、モデル呼出しと回答を行わない"),
                new("emergency stop removes the running work container","実装作業中のコンテナを停止して撤去する"),
                new("emergency stop interrupts an active order","作業中の委任を停止し、再開後も旧キーでの操作を拒否する"),
                new("emergency stop excludes PMO","自動完了を停止し、監査人が停止・再開の履歴を照合できる"),
                new("replay pending across resume","再開・再起動・期限切れ後も模擬端末から署名付き解放が届くまで未回収を表示する")],
            98 => [
                new("device before enrollment","合成証明書で主端末を維持し、追加前のノートPCと司法端末を拒否する"),
                new("device after enrollment","追加後は本人認証を経て同じ課題を参照でき、司法端末はセッションを流用できない"),
                new("device after removal","個別解除後は主端末だけが引き続き参照できる"),
                new("generation 2","発行元交換後は旧証明書と個人用キーなしのアクセスを拒否する"),
                new("isolated encrypted recovery","隔離復元で4課題と添付3件の一致を確認し、試験環境を撤去する")],
            88 => [
                new("#88 Chrome PR changes","狭い画面で変更内容と再取得失敗を表示し、閲覧者の操作を制限する"),
                new("#88 file pagination","変更ファイルのページ分割・欠落・上限超過・取得中の版変更を区別する"),
                new("#88 linked PR status","PRの状態と参照権限を確認し、自動投稿や課題変更を行わない"),
                new("#88 planned paths","作業予定のパスと担当を確認し、古い確認結果を拒否する"),
                new("#88 real Git three-PR candidate","3件のPRをローカルGitで統合し、元の参照を保ち、同じ内容でも順序別に検証する"),
                new("#88 timeline handover","担当交代を重複なく記録し、再起動後も権限に応じて表示する"),
                new("#88 exclusive branch","ブランチの同時担当を制限し、AIの委任元、引継ぎ、依存関係の循環を検査する"),
                new("#88 submitted paths","変更後のファイル名と予定パスの重複を再起動後も検出する"),
                new("#88 mobile planned overlap","モバイル画面で重複の確認を求め、変更後は確認を取り直す"),
                new("#88 narrow approval queue","狭い画面でも統合待ちの証拠と除外理由を表示する"),
                new("#88 timeline order rationale","統合順の理由とコミット情報をタイムラインに安全に表示する"),
                new("#88 issue detail shows","課題詳細でパッチ本文を出さず変更ファイル名を表示する"),
                new("#88 combined merge proof","組合せの証拠を統合待ちと課題詳細の両方に表示する"),
                new("#88 real three-merge chain","3件の統合履歴から順序と内容を照合し、途中・履歴圧縮・親違いを区別する"),
                new("#88 original review order","計画変更後も検証時の順序を保持する"),
                new("#88 narrow merge mismatch","統合内容が違う場合に警告と比較対象の両方を表示する"),
                new("#88 merged tree compared","単独検証と実統合内容を比較し、権限喪失やコミット違いを区別する"),
                new("#88 late merged response","同一PRを共有する別課題からの古い照合結果を拒否する"),
                new("#88 queue, verified trees","統合待ちで親と先端の更新を確認し、取得失敗時に古い合格を流用しない"),
                new("#88 simultaneous path updates","同時更新で重複した側に再確認を求め、停止済み計画を除く"),
                new("#88 owner-only stop","担当停止を制限し、権限変更後も元担当者の自己審査を拒否する"),
                new("#88 partial integration","一部統合・停止待ち・照合不能を区別し、課題の状態を勝手に変更しない"),
                new("#88 approved Git tree","承認済みのGitツリーと試験一式が一致したときだけ評価する"),
                new("#88 automatic result held","統合順変更や証拠の欠落時に自動判定を保留する"),
                new("#88 single PR automatic","単独PRを順位指定なしで検証し、同じURLを持つ他課題に影響させない"),
                new("#88 wrong single tree","対象違い・証拠欠落・検証中のPR追加を合格にしない")],
            89 => [
                new("comment markdown preview, reload and reader","詳細と同じエディタで見出し・強調・画像をプレビューし、投稿後に再読込して閲覧者も表示できる"),
                new("comment markdown rights and compatibility","閲覧者の投稿、不正画像、空欄と文字数超過を拒否し、従来のコメント形式を維持する"),
                new("markdown attachment persistence and access","Web再起動後もコメント、添付画像の参照と詳細を保持する")],
            87 => [
                new("shortcut modes","EnterとCtrl+Enterを選択でき、再読込後も設定を保持し、変換中と連打で誤送信しない"),
                new("shortcut markdown","Markdownから保存でき、設定に応じて改行と送信を区別できる")],
            86 => [
                new("notice dismissal","上部の保存通知を右端の閉じるボタンやキーボードで消せる"),
                new("notice timeout","時間経過でアニメーションして閉じ、動きの低減と新しい通知を尊重する")],
            94 => [
                new("PMO preview","照会で課題を変更せず、未解決の改善・異議を保留し、権限外の閲覧を拒否する"),
                new("PMO reference","参考チェックに合格しても正式な完了候補に含めない"),
                new("PMO opt-in","憲法で許可した場合に正式合格と改善解決を照合し、残工数を0にして二重完了を防ぐ"),
                new("PMO rechecks","再起動後も依存先の再開と要件改版を確認し、有効な合格だけを再利用する"),
                new("PMO audit","監査人が待機先の変化と自動完了の根拠になった判定・版を追跡できる")],
            93 => [
                new("IPA labels","憲法の9区分、回帰テストと受入れ基準を統一表記で表示する"),
                new("IPA history","狭い画面でも必須テストを表示し、入力した憲法本文は書き換えない"),
                new("IPA vocabulary","画面・監査記録・新規報告で用語の表記揺れを防ぐ")],
            92 => [
                new("display name UI","プロジェクト内の表示名を変更し、ログイン名を区別できる"),
                new("display identity","本人・権限・連携キー・別プロジェクトを維持し変更履歴が残る"),
                new("display persistence","再起動・権限編集後の保持と空欄での解除ができる")],
            91 => [
                new("member timeline UI","管理者・監査人がメンバー履歴を表示でき、閲覧者には表示されない"),
                new("member timeline audit","失効後も対象と変更前後を追跡でき、ページ間に欠落がない"),
                new("member timeline restart","再起動後も履歴を保持する")],
            90 => [
                new("project logo UI","管理者が設定画面で画像を選択・保存・解除でき、一覧と見出しに表示される"),
                new("project logo rights","閲覧者・招待中の更新、不正画像、古い版での更新を拒否する"),
                new("project logo persistence","改名・再起動後もロゴを維持し、解除を参加者に反映する")],
            85 => [
                new("project name UI","管理者が名前を変更でき、閲覧者はモバイルでも変更前後と変更者を確認できる"),
                new("project name rights","権限外の変更、不正な名前、競合する改名を拒否する"),
                new("project name persistence","再起動後も作成・変更履歴と課題の紐付けを維持する")],
            84 => [
                new("dashboard icons","ダッシュボードの文字とアイコンを併記し、動きの低減設定に従う"),
                new("issue icons","課題種別を絵柄と文字で表示し、一覧・カンバン・詳細を操作できる"),
                new("workspace 1440","幅1440pxで表示と画面移動を確認する"),
                new("workspace 390","幅390pxで表示と画面移動を確認する"),
                new("workspace 320","幅320pxで表示と画面移動を確認する"),
                new("workspace 960","幅960pxで表示と画面移動を確認する")],
            83 => [
                new("charter screen","憲法を制定・改正し、閲覧者が旧版を確認できる"),
                new("charter permissions","他案件・権限外・競合・必須テストの解除を拒否する"),
                new("charter rules","議決の下限と提案者分離を強制し、再起動後も版を保持する")],
            82 => [new("title navigation","一覧末尾の選択欄と詳細ボタンを除き、一覧・カンバンで続きを表示した後も件名から詳細を開ける")],
            81 => [
                new("terminal editor","完了と別に終了状態を追加し、遷移の操作名と理由を課題詳細に反映できる"),
                new("transition policy","権限・理由・版を検査し、再開は矢印がある場合だけ許可する")],
            80 => [
                new("issue listing","一覧・カンバンから状態変更ボタンを除き、件名から詳細を開ける"),
                new("detail transitions","詳細で着手・確認依頼・完了・差し戻し・再開を選べる")],
            79 => [
                new("choice privacy","本人だけが選択依頼を閲覧でき、以前の決定を保持する"),
                new("choice screen","名称案と説明を表示し、明示的な選択を一度だけ受け付ける"),
                new("check name","依頼ボタンとタイムラインに「要件適合チェック」と表示する"),
                new("choice history","選択結果を課題の本人用履歴から確認できる")],
            78 => [
                new("invite navigation","一覧と招待画面を分け、戻る・進む・再読み込みができる"),
                new("invite kind","招待画面で人間とAIを切り替え、責任者と許可を指定したAIを人間のメンバーと分けて登録できる"),
                new("invite submit","招待後は一覧に戻り、招待中のメンバーを表示する"),
                new("invite access","閲覧者が招待URLを開いてもフォームを表示しない"),
                new("invite pending","本人の承諾まで招待状態を保持し、管理権限のない変更を拒否する")],
            76 => [
                new("flow editor","役職を固定せず任意名の承認段階を順に追加し、一覧とカンバンに反映する"),
                new("flow validation","管理権限、案件分離、古い版、承認の飛ばしを検査する"),
                new("flow gates","指定承認者と理由を確認し、編集中の差替えを拒否して差し戻せる"),
                new("flow history","再起動後も定義を保持し、承認者の履歴から完了を追跡できる")],
            77 => [
                new("agent roster","メンバー画面でAIを登録・編集し、連携キー画面にも許可範囲を反映する"),
                new("agent permissions","管理者以外の変更・責任者を超える許可・兼任・旧版による変更を拒否する"),
                new("agent revocation","権限縮小と解除で専用キーを失効し、無関係なキーを維持する"),
                new("agent duty","実装・監督の入替を拒否し、独立した3者を割り当て、責任者の権限変更で許可を解除する")],
            75 => [
                new("timeline composer","末尾の＋からコメントを追加でき、キャンセル時には破棄する"),
                new("timeline request","確認待ちの課題で要件適合チェックを即時依頼し、履歴からキャンセルできる"),
                new("timeline edit","詳細で保存後にタイムラインへ戻り、変更前後の差分を安全に表示する"),
                new("timeline attachment","添付をキャンセルでき、画像を表示し、元ファイルをダウンロードできる")],
            74 => [
                new("empty playback navigation","手順のない課題でも再現と検証タブが選択状態になり、再読込と戻る操作ができる"),
                new("draft, first publication","手順の作成・確定後、別の閲覧者も確定版を再取得でき、実行権限は変わらない"),
                new("review handoff and permission","詳細から確認待ちへの進み方が分かり、適格な利用者だけが要件適合チェックを依頼できる")],
            73 => [
                new("markdown toolbar, paste and preview","PostWP と同じ Markdown エディタで画像を貼り付け、プレビューとツールバーを切り替えられる"),
                new("markdown attachment persistence and access","画像を通常添付として保存し、再起動後も参照でき、閲覧者による編集を拒否する")],
            72 => [
                new("project paths, issue number","プロジェクト・課題・意思決定の5種類のパス、再読込と履歴移動"),
                new("direct link isolation","権限外のプロジェクト・他人の意思決定の拒否と旧リンクの互換性")],
            71 => [
                new("timeline decision and comment order","意思決定の依頼・結果とリンク、末尾コメント、添付の閲覧制限"),
                new("timeline review chronology","要件適合チェックの依頼・取消・再依頼・結果の時系列と報告へのリンク")],
            69 => [
                new("Parisienne on login","選定書体をログイン・メニュー・稼働状況のロゴに限定"),
                new("mobile, desktop","4書体の表示と明示的な選択・二重確定拒否"),
                new("owner, project","本人・プロジェクト・課題版の分離"),
                new("restart and unchanged","再起動後の保持と課題の保全")],
            70 => [
                new("browser registration","AI担当の登録・保存・再表示と一覧の絞り込み"),
                new("write isolation","権限・他案件・登録解除・再起動・人間への再割当")],
            68 => [
                new("missing, duplicate, swapped","欠落・重複・不一致による誤合格の防止"),
                new("automatic review UI","進捗・充足件数・項目別の根拠を画面に表示"),
                new("scoped authentication","チェック権限・取消・判定と完了の分離"),
                new("partial checklist","未達と未確認の区別・過去の回答の保持")],
            67 => [
                new("permissions, duplicate, stale, in use", "管理権限・重複・競合・使用中タグの保護"),
                new("empty tags", "未設定の表示と初回作成時の下書き保持"),
                new("tag colors and labels", "色・ラベルの変更を一覧に反映"),
                new("multiple tags", "複数タグの付け外し"),
                new("tag search", "変更後のラベルで検索"),
                new("tag filter", "タグ・未設定の絞り込みとボード表示"),
                new("reader access", "閲覧者の表示と操作制限"),
                new("separate catalogs", "プロジェクト間のタグ分離"),
                new("Chrome desktop, 375px", "PC・幅375px・動きの低減"),
                new("writer assigns tags", "編集者のタグ付けと管理権限の分離"),
                new("project isolation, deletion and restart", "削除と再起動後の保持")],
            66 => [
                new("hours creation", "工数の登録"),
                new("hours UI 390", "幅390pxの工数欄"),
                new("hours UI 1440", "幅1440pxの工数欄"),
                new("hours progress", "残工数と進捗"),
                new("hours migration", "合成データの移行"),
                new("hours versions", "工数の版履歴"),
                new("hours restart", "再起動後の保持")],
            4 => [
                new("generation 1", "初回復元"),
                new("generation 2", "次世代の復元"),
                new("isolated encrypted recovery", "隔離環境での暗号化復元")],
            5 => [
                new("G02 three-branch", "三権の分離"),
                new("G02 expired peer", "期限切れの委任を拒否")],
            6 => [
                new("G01 A16 legislation roles", "議決権と議案の管理"),
                new("G01 concurrent", "同時投票の競合")],
            7 => [
                new("G03 sandbox isolation", "作業領域の隔離"),
                new("G03 work orders", "委託と利用枠"),
                new("G03 cancellation", "取消と停止"),
                new("A22 expired order", "期限超過時の制御")],
            8 => [
                new("G04/G05 judiciary", "独立した司法計画と判定"),
                new("G04/G05 mandatory", "必須項目の強制")],
            9 => [
                new("G06/G07 bidirectional", "証跡の双方向追跡"),
                new("G07 failed", "不合格からの改善"),
                new("A18 version-pinned", "対象版の固定")],
            10 => [
                new("G08 A23 dashboard", "充足率の表示と権限"),
                new("A23 distinct", "重複集計の防止"),
                new("G08 appeal resolved", "異議の解決")],
            11 => [
                new("G01 A16", "A16 人間による議決"),
                new("A17 alternate", "A17 兼任の防止"),
                new("A18 version", "A18 版別の追跡"),
                new("G04/G05 judiciary", "A19 独立検証"),
                new("A20 original", "A20 旧証拠の保全"),
                new("A21 auditor", "A21 監査"),
                new("A22 expired", "A22 期限超過"),
                new("A23 distinct", "A23 充足率")],
            _ => [new("unmapped","この課題に対応する専用テストの登録")]
        };
        var extra=lines.Where(line=>!tests.Any(t=>t.Label==line))
            .Select((line,i)=>new ReviewCriterion($"unmapped-{i+1}",line));
        return [..tests,..extra,new("assessment","独立したAIによる証拠の評価")];
    }

    static ReviewCriterion[]? LegacyObservations(Guid project,Issue item,ReviewRequest? request)
    {
        if(request is not {Criteria:null,Lease:not null,Response:{Account:"demiglace-justice"} response} ||
            !ReviewBindings.TryGetValue(project,out var binding) || !binding.SelfDevelopment) return null;
        var tests=AutomatedPlan(item.Number,[])[..^1];
        if(tests.Length==0 || tests[0].Key is "unmapped" or "offline") return null;
        var line=response.Report.Split('\n').ElementAtOrDefault(1);
        var expected="行。確認項目 "+string.Join(", ",tests.Select(c=>c.Key))+"。終了コード 0。必須検査充足=True";
        return line!=null && line.StartsWith("Docker統合試験 PASS ",StringComparison.Ordinal) &&
            line.EndsWith(expected,StringComparison.Ordinal) ? tests : null;
    }

    static void ValidateFindings(ReviewCriterion[]? plan,ReviewFinding[]? results,string outcome)
    {
        if(plan is not {Length:>0} || results==null)
        {
            if(outcome!="inconclusive" || results!=null) throw new Denied(400);
            return;
        }
        if(results.Length!=plan.Length) throw new Denied(400);
        for(int i=0;i<plan.Length;i++)
        {
            var r=results[i];
            if(r==null || plan[i].Key!=r.Key || r.Status is not ("pass" or "fail" or "inconclusive") ||
                string.IsNullOrWhiteSpace(r.Evidence) || r.Evidence.Length>500 ||
                r.Key.StartsWith("unmapped",StringComparison.Ordinal) && r.Status!="inconclusive") throw new Denied(400);
        }
        var expected=results.Any(r=>r.Status=="inconclusive") ? "inconclusive" :
            results.Any(r=>r.Status=="fail") ? "fail" : "pass";
        if(outcome!=expected) throw new Denied(400);
    }
}
