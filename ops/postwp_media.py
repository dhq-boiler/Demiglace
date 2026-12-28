"""PostWP image regression for an explicitly enrolled revision. Only synthetic facts leave the lab."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess as sp
import tempfile
import uuid
import zipfile

import justice_ai as ai
from justice_env import child_env

COMMIT='62e9e4c18c47724e69b7247dd8b294c31fbb386f'
SILVER='sha256:e01e10636e47cd70838da32db64b1ca16f6baeda7eec523235c9582186e7e1f9'
CHECKS=[
    '管理者と編集者の JPEG・PNG・WebP 登録、管理側の取得権限と配信形式',
    '不正な形式・破損・アニメーション・寸法超過・5 MiB 超過を拒否し、成功分だけを新しい順で一覧表示',
    '公開記事の画像描画と幅320pxの表示、共有画像の公開範囲、未公開の編集とコード内画像やリンクの除外',
    'ファイル選択でアップロードと選択、カーソル位置への挿入、自動保存、Markdown確認、Undo',
    '本文と画像ライブラリへの貼り付け、破棄、複数枚の拒否、登録、挿入、Undo',
    '幅320pxで既存画像の選択、代替テキストの入力と本文への挿入',
    '幅320pxの読者プレビューに未保存の画像を表示し、編集に戻っても原稿を保持する',
]
SCOPE='PostWP '+COMMIT+' の画像回帰テスト。空のDB・合成画像・Edgeの貼り付けイベントに限定。実クリップボードと本番は対象外。'


def stage(folder,repo,modules):
    folder.mkdir(parents=True,exist_ok=False)
    root=folder/'suite'
    root.mkdir()
    for name in ('justice_runner.py','justice_request.ps1','justice_ai.py','justice_env.py','justice_identity.ps1','postwp_media.py'):
        shutil.copyfile(Path(__file__).with_name(name),folder/name)
    sp.run(['git','-C',str(repo),'archive','--format=zip','-o',str((root/'source.zip').resolve()),COMMIT,
            'src/PostWP.Api','Dockerfile','.dockerignore','compose.yaml','scripts/compose.test.yaml',
            'scripts/Test-PostWP.ps1','scripts/test-postwp-media.cjs','scripts/postwp-test-auth.cjs'],check=True)
    with zipfile.ZipFile(root/'source.zip') as archive:
        test=archive.read('scripts/test-postwp-media.cjs').decode('utf8')
    # During the mobile layout transition #new can still have a box in the already closed sidebar.
    probe="if (mobile && !(await page.locator('#new').isVisible())) await page.locator('#toggle').click();"
    if test.count(probe)!=1:
        raise ValueError('Unexpected media test')
    ready="""if (mobile) {
        const toggle = page.locator('#toggle[aria-expanded="false"]');
        await toggle.waitFor();
        await page.locator('#sidebar').waitFor({ state: 'hidden' });
        await toggle.click();
        await page.locator('#toggle[aria-expanded="true"]').waitFor({ state: 'attached' });
    }"""
    (root/'media.cjs').write_bytes(test.replace(probe,ready).encode('utf8'))
    for package in ('playwright','playwright-core'):
        shutil.copytree(modules/package,root/'node_modules'/package)
    (root/'checks.json').write_text(json.dumps(CHECKS,ensure_ascii=False),encoding='utf8')
    return ai.fingerprint(root)


def prepare(folder,repo,modules,project,issue,number,revision):
    project,issue=str(uuid.UUID(str(project))),str(uuid.UUID(str(issue)))
    if (min(number,revision)<1 or project==issue or not uuid.UUID(project).int or not uuid.UUID(issue).int
            or project=='54b779ea-27e8-411b-bd8a-d13e743e1b62'):
        raise ValueError('Expected a product and a single pinned issue revision')
    digest=stage(folder,repo,modules)
    config=dict(project=project,suite='postwp-media',sha256=digest,versions={issue:[number,revision]},sequence=1)
    (folder/'suite.json').write_text(json.dumps(config),encoding='utf8')
    return config


def exercise(root,partial,active):
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        env=dict(child_env(),TEMP=tmp,TMP=tmp,DOCKER_CONTEXT='desktop-linux',
                 NODE_PATH=str((root/'node_modules').resolve()))
        image=sp.check_output(['docker','image','inspect','silverhamu:0.2.1','--format','{{.Id}}'],
                              env=env,timeout=20,creationflags=sp.CREATE_NO_WINDOW)
        if image.decode().strip()!=SILVER:
            raise ValueError('Unexpected SilverHamu image')
        with zipfile.ZipFile(root/'source.zip') as archive:
            if archive.comment.decode()!=COMMIT:
                raise ValueError('Unexpected PostWP archive')
            archive.extractall(work)
        shutil.copyfile(root/'media.cjs',work/'scripts/test-postwp-media.cjs')
        (work/'.secrets').mkdir()
        token=work/'.secrets/silverhamu-token'
        token.write_text(secrets.token_hex(32),encoding='ascii')
        # Preassign the same random Compose name so cancellation can clean up even after killing pwsh.
        project='postwp-test-'+uuid.uuid4().hex
        script=work/'scripts/Test-PostWP.ps1'
        original=script.read_text(encoding='utf-8-sig')
        pattern='postwp-test-$([guid]::NewGuid().ToString(\'N\'))'
        if original.count(pattern)!=1:
            raise ValueError('Unknown isolation mechanism')
        script.write_bytes(original.replace(pattern,project).encode('utf8'))
        try:
            return ai.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(script),'-Media'],
                          work,600,env,active=active,capture=partial)
        finally:
            sp.run(['docker','compose','-p',project,'-f','compose.yaml','-f','scripts/compose.test.yaml',
                    'down','--volumes','--rmi','local'],env=dict(env,POSTWP_SETUP_FILE=str(token)),
                   cwd=work,timeout=90,check=True,capture_output=True,creationflags=sp.CREATE_NO_WINDOW)


def evaluate_product(root,config,job,binding,active,findings):
    digest=config['sha256']
    criteria=[dict(key=f'item-{i}',label=s) for i,s in enumerate(CHECKS,1)]
    criteria.append(dict(key='assessment',label='独立したAIによる証拠の評価'))
    if (job.get('criteria')!=criteria or job.get('acceptanceArtifact')!=digest or job.get('single')
            or job.get('multiple') or job.get('sequence')!=config['sequence'] or config['suite']!='postwp-media'
            or ai.fingerprint(root)!=digest or not active()):
        return 'inconclusive',digest,'固定した受入れ対象、検証内容または配布物と一致しません。'
    request=str(uuid.UUID(job['requestId']))
    evidence=root.parent/'evidence'
    partial=evidence/(request+'.partial')
    partial.write_text(f"review={job['number']} suite={digest} request={request}\n{binding}\ncommit={COMMIT}\n",encoding='ascii')
    try:
        code,log=exercise(root,partial,active)
        observed=[s[3:] for s in log.splitlines() if s.startswith('OK ')]
        if code!=0 or observed!=CHECKS or ai.fingerprint(root)!=digest or not active():
            raise ValueError('Incomplete regression')
        # A different receipt for the same authorized revision must not spend another model call.
        with (evidence/f"{job['issue']}-{job['revision']}-{job['sequence']}.used").open('x') as spent:
            spent.write(request)
        facts='Test-PostWP.ps1 -Media 終了コード 0。検証一式の前後一致。各行は該当する全アサーションの成功後に1回だけ出力。\n'
        facts+='\n'.join('OK '+line for line in observed)
        answer=ai.codex(SCOPE,facts,active)
        outcome=answer['outcome']
        for i,line in enumerate(observed,1):
            findings.append(dict(key=f'item-{i}',status='pass',evidence='OK '+line))
        summary=answer['summary'].strip()[:480]
        findings.append(dict(key='assessment',status=outcome,evidence=summary))
        report=f'{SCOPE}\n画像テスト全{len(observed)}項目成功。終了コード 0。\n{summary}'
    except Exception as e:
        outcome='inconclusive'
        report=f'検証または評価を完了できませんでした（{type(e).__name__}）。'
        with partial.open('ab') as log:
            log.write(('\n'+report+'\n').encode())
    proof=ai.save_proof(evidence,partial.read_bytes())
    return outcome,digest,report+'\n検証ログ SHA-256 '+proof


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Stage only the pinned PostWP media regression, without credentials.')
    for name in ('folder','repo','modules'):
        parser.add_argument(name,type=Path)
    for name in ('project','issue'):
        parser.add_argument(name,type=uuid.UUID)
    for name in ('number','revision'):
        parser.add_argument(name,type=int)
    print(json.dumps(prepare(**vars(parser.parse_args()))))
