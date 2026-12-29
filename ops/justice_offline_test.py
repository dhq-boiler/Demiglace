"""Run a staged DG-001 suite with the model response stubbed and no external services."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from justice_ai import CATALOG, PROJECT_REVIEWS, SUITES, evaluate, fingerprint, offline_results
from justice_stage import stage


class OfflineReview(unittest.TestCase):
    def test_new_tests_use_the_installed_number_and_reject_ambiguous_input(self):
        import json
        from development_review_test import check_implementations
        from justice_ai import read_catalog
        row=dict(number=20001,mode='development',scope='Example',
                 checks=[dict(key='#20001 check1',label='Synthetic')])
        def doc(*items):
            return json.dumps(dict(schema=1,items=items)).encode()
        for raw in (doc(row,row), doc(dict(row,command='example')),doc(dict(row,number=True)),
                    doc(dict(row,checks=row['checks']*2)),doc(dict(row,mode='offline')),
                    doc(row).replace(b'"schema": 1',b'"schema": 1, "schema": 1')):
            with self.assertRaises(ValueError):
                read_catalog(raw)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            catalog=read_catalog(doc(row))
            with self.assertRaises(ValueError):
                check_implementations(root,catalog)
            (root/'ops').mkdir()
            (root/'ops/review_20001_test.py').write_bytes(b'# synthetic')
            check_implementations(root,catalog)

    def test_web_receipts_match_each_release_and_reject_modified_files(self):
        from contextlib import chdir
        import development_review_test as review

        with TemporaryDirectory() as tmp:
            source=Path(__file__).resolve().parents[1]/'docs'/'web-137-138-receipts.json'
            copy=Path(tmp)/'docs'/source.name
            copy.parent.mkdir()
            with chdir(tmp):
                for number,args in [(137,('fb543d8','1.0.4',13)),(138,('b5458bd','1.0.5',15))]:
                    with self.subTest(number=number), patch.object(review,'number',number,create=True):
                        copy.write_bytes(source.read_bytes())
                        self.assertEqual(review.web_receipt(*args)['version'],args[1])
                        copy.write_bytes(source.read_bytes()+b' ')
                        with self.assertRaises(AssertionError):
                            review.web_receipt(*args)

    def test_p4_intake_review_rejects_missing_duplicate_and_out_of_order_end_records(self):
        keys=SUITES[99][1]
        self.assertGreaterEqual(len(keys),10)
        self.assertEqual(len(set(keys)),len(keys))
        self.check_unique(99,keys)

    def test_terminology_counts_match_the_evidence_shown_and_unknown_text_is_private(self):
        records=['PASS IPA labels: 期待と実表示','PASS IPA history: 合成入力保持',
                 'PASS charter screen: adoption, amendment, mobile read-only history and escaped text',
                 'PASS charter permissions: writer isolation, concurrent edits, protected tests and projects',
                 'PASS charter rules: quorum, votes, separation, pinned revision and restart',
                 'PASS IPA vocabulary: 期待と出力']
        end='PASS review scope 93'
        with TemporaryDirectory() as tmp, patch('justice_ai.preflight'), patch('justice_ai.sp.run'), \
                patch('justice_ai.codex',return_value=dict(outcome='pass',summary='stub')) as model:
            root=Path(tmp)/'suite'
            root.mkdir()
            for lines,expected in [(records+[end],'pass'),(records[:-1]+[end],'inconclusive'),
                                   (records+[end,end],'inconclusive'),(records+[records[0],end],'inconclusive'),
                                   (records+['PASS hidden-fixture-name',end],'pass')]:
                with self.subTest(lines=lines), patch('justice_ai.run',return_value=(0,'\n'.join(lines))):
                    verdict,_,report=evaluate(root,fingerprint(root),93,lambda:True)
                    facts=model.call_args.args[1]
                    self.assertEqual(verdict,expected)
                    self.assertIn(f'PASS {len(lines)}行',report)
                    self.assertIn('共通テスト3行',report)
                    self.assertEqual(len(lines),sum(s.startswith('PASS ') for s in facts.splitlines()))
                    for line in set(lines) & set(records):
                        self.assertIn(line,facts)
                    self.assertNotIn('hidden-fixture-name',facts)

    def test_pmo_requires_unique_evidence_even_when_model_passes(self):
        keys=['PMO preview','PMO reference','PMO opt-in','PMO rechecks','PMO audit']
        self.check_unique(94,keys)

    def test_pull_review_requires_every_check_once_even_when_model_passes(self):
        keys=SUITES[88][1]
        self.assertEqual(len(keys),26)
        self.assertEqual(len(set(keys)),26)
        self.check_unique(88,keys)

    def test_security_reviews_require_all_observations_and_one_final_marker(self):
        for number,count in ((95,10),(96,5),(97,8),(98,5)):
            keys=SUITES[number][1]
            self.assertEqual((len(keys),len(set(keys))),(count,count))
            self.check_unique(number,keys)

    def test_project_reviews_disclose_only_scoped_observations_and_final_marker(self):
        self.assertIn(143, PROJECT_REVIEWS)
        for number in PROJECT_REVIEWS:
            count=len(CATALOG[number]['checks'])
            keys=SUITES[number][1]
            self.assertTrue(all(k.startswith(f'#{number} ') for k in keys))
            self.assertEqual((len(keys),len(set(keys))),(count,count))
            self.check_unique(number,keys)
            end=f'PASS review scope {number}'
            evidence=['PASS '+key+': verified' for key in keys]
            with TemporaryDirectory() as tmp, patch('justice_ai.preflight'), patch('justice_ai.sp.run') as docker, \
                    patch('justice_ai.codex',return_value=dict(outcome='pass',summary='stub')) as model:
                docker.return_value.stdout=b''
                root=Path(tmp)/'suite'
                root.mkdir()
                for extra,expected in [(['PASS private fixture','PASS review scope 67'],'pass'),
                                       (['PASS #999 private: unrelated'],'inconclusive'),
                                       (['PASS '+keys[0]+' private: duplicate'],'inconclusive')]:
                    records=extra+evidence+[end]
                    with self.subTest(extra=extra), patch('justice_ai.run',return_value=(0,'\n'.join(records))):
                        verdict,_,_=evaluate(root,fingerprint(root),number,lambda:True)
                        self.assertEqual(verdict,expected)
                        self.assertEqual(model.call_args.args[1].splitlines()[1:],evidence+[end])

    def test_pull_assessment_accounts_for_each_pass_without_disclosing_fixture_ids(self):
        checks=['PASS '+key+' verified' for key in SUITES[88][1]]
        issue='11111111-1111-4111-8111-111111111111'
        common=[f'PASS A11 {issue} zero automatic posts, one approved, one ambiguous without retry',
                'PASS GitHub import, permissions, external ID, MCP, links, failures, posting controls and restart']
        end='PASS review scope 88'
        with TemporaryDirectory() as tmp, patch('justice_ai.preflight'), patch('justice_ai.sp.run'), \
                patch('justice_ai.codex',return_value=dict(outcome='pass',summary='stub')) as model:
            root=Path(tmp)/'suite'
            root.mkdir()
            for records,expected in [(checks+common+[end],'pass'),(checks[:-1]+common+[end],'inconclusive'),
                                     (checks+common+[end,end],'inconclusive')]:
                with self.subTest(size=len(records)), patch('justice_ai.run',return_value=(0,'\n'.join(records))):
                    rows=[]
                    verdict,_,report=evaluate(root,fingerprint(root),88,lambda:True,findings=rows)
                    facts=model.call_args.args[1]
                    self.assertEqual(len(records),sum(s.startswith('PASS ') for s in facts.splitlines()))
                    self.assertIn(f'PASS {len(records)}行',report)
                    self.assertIn('共通テスト2行',report)
                    self.assertIn(common[1],facts)
                    self.assertIn('zero automatic posts, one approved, one ambiguous without retry',facts)
                    self.assertNotIn(issue,facts)
                    self.assertEqual(len(rows),27)
                    self.assertEqual(verdict,expected)

    def test_interrupted_pull_review_releases_the_same_compose_project_and_fixture(self):
        observed=[]
        def interrupt(args,root,seconds,env,**kwargs):
            folder=Path(env['DG_PULL_FIXTURE'])
            (folder/'mock.yaml').write_text('services: {}')
            observed.append((folder,env['DG_TEST_UUID']))
            raise InterruptedError()
        with TemporaryDirectory() as tmp, patch('justice_ai.preflight'), patch('justice_ai.run',interrupt), \
                patch('justice_ai.sp.run') as cleanup, patch('justice_ai.codex') as model:
            root=Path(tmp)/'suite'
            root.mkdir()
            result=evaluate(root,fingerprint(root),88,lambda:True)
            self.assertEqual(result[0],'inconclusive')
            model.assert_not_called()
            folder,project=observed[0]
            cleanup.assert_called_once()
            self.assertEqual(cleanup.call_args.args[0],['docker','compose','-p','dgtest'+project,
                             '-f','compose.yaml','-f',str(folder/'mock.yaml'),'down','-v','--rmi','local'])
            self.assertFalse(folder.exists())

    def check_unique(self,number,keys):
        suffix=': verified' if number in PROJECT_REVIEWS else ' verified'
        lines=['PASS '+key+suffix for key in keys]+[f'PASS review scope {number}']
        cases=[(0,lines,'pass'),(1,lines,'inconclusive'),(0,lines[:-1],'inconclusive')]
        if number in PROJECT_REVIEWS:
            for suffix in (':  ',': '+'x'*196,' extra: verified',' verified'):
                cases.append((0,['PASS '+keys[0]+suffix]+lines[1:],'inconclusive'))
        if 95<=number<=99 or number in PROJECT_REVIEWS:
            cases.extend([(0,lines+[lines[-1]],'inconclusive'),(0,lines[-1:]+lines[:-1],'inconclusive')])
        for i in range(len(keys)):
            cases.extend([(0,lines[:i]+lines[i+1:],'inconclusive'),(0,lines[:i+1]+lines[i:],'inconclusive')])
        with TemporaryDirectory() as tmp, patch('justice_ai.preflight'), patch('justice_ai.sp.run') as docker, \
                patch('justice_ai.codex',return_value=dict(outcome='pass',summary='stub')):
            docker.return_value.stdout=b''
            root=Path(tmp)/'suite'
            root.mkdir()
            digest=fingerprint(root)
            for code,log,expected in cases:
                with self.subTest(number=number,code=code,log=log), patch('justice_ai.run',return_value=(code,'\n'.join(log))):
                    rows=[]
                    verdict,_,_=evaluate(root,digest,number,lambda:True,findings=rows)
                    self.assertEqual(verdict,expected)
                    self.assertEqual([row['key'] for row in rows],keys+['assessment'])
                    self.assertEqual(rows[-1]['status'],expected)
                    for row,line in zip(rows[:-1],lines):
                        self.assertEqual(row['status'],'pass' if log.count(line)==1 else 'inconclusive')

    def test_staged_suite_reports_both_groups(self):
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"review"
            digest=stage(target)
            root=target/"suite"
            with patch("justice_ai.codex",return_value=dict(outcome="pass",summary="stub")):
                for number in (1,2,3):
                    outcome,artifact,report=evaluate(root,digest,number,lambda:True)
                    self.assertEqual((outcome,artifact),("pass",digest),report)
                    self.assertIn("独立テスト26件成功",report)
                    self.assertIn("入力検証の回帰テスト4件成功",report)
            proof, *rest=(target/"evidence").glob("*.log")
            log=proof.read_text(encoding="utf-8")
            self.assertTrue(offline_results(root,0,log)[0])
            self.assertFalse(offline_results(root,1,log)[0])
            lines=[line for line in log.splitlines() if line.startswith("test_")]
            for altered in (log.replace(lines[0],""), log.replace(lines[1],lines[0]),
                            log.replace("... ok","... skipped",1),log.replace("Ran 30","Ran 26")):
                self.assertFalse(offline_results(root,0,altered)[0])


if __name__=="__main__":
    unittest.main()
