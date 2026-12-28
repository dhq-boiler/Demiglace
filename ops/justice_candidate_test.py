import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from uuid import uuid4

from justice_candidate import extend, prepare
from justice_ai import fingerprint


class Candidate(TestCase):
    def setUp(self):
        self.a, self.b = str(uuid4()), str(uuid4())
        self.old = {self.a:[2,5]}
        self.add = {self.b:[1,5]}
        self.row = dict(id=self.b, number=1, revision=5, state='review')

    def test_preserve_historical_version(self):
        self.assertEqual(extend(self.old,self.add,[self.row]), {self.a:[2,5], self.b:[1,5]})

    def test_p1_reserve_only_the_immediately_following_review_version(self):
        working=dict(self.row,state='working',revision=4)
        with self.assertRaises(ValueError):
            extend(self.old,self.add,[working])
        self.assertEqual(extend(self.old,self.add,[working],reserve_working=True),
                         {self.a:[2,5], self.b:[1,5]})
        for version in (4,6):
            with self.subTest(version=version), self.assertRaises(ValueError):
                extend(self.old,{self.b:[1,version]},[working],reserve_working=True)

    def test_p2_reserving_cannot_rebind_or_anticipate_an_unrelated_transition(self):
        working=dict(self.row,state='working',revision=4)
        for field,value in [('state','open'), ('state','done'), ('state','review'), ('id',self.a),
                            ('number',2), ('revision',True), ('revision',0), ('revision',2147483647)]:
            with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                candidate={self.b:[1,value+1]} if field=='revision' else self.add
                extend(self.old,candidate,[{**working,field:value}],reserve_working=True)
        for old,snapshot in [({self.b:[1,3]},[working]),(self.old,[working]*2)]:
            with self.assertRaises(ValueError):
                extend(old,self.add,snapshot,reserve_working=True)
        self.assertEqual(extend(self.old,self.add,[self.row],reserve_working=True),
                         {self.a:[2,5], self.b:[1,5]})

    def test_refresh_same_version_only(self):
        self.assertEqual(extend(dict(self.add),self.add,[self.row]),self.add)
        with self.assertRaises(ValueError):
            extend({self.b:[1,4]},self.add,[self.row])

    def test_reject_drift_and_ambiguity(self):
        for rows in ([], [self.row]*2, *([dict(self.row, **change)] for change in
                     (dict(number=66),dict(id=self.a),dict(revision=6),dict(state='done'),dict(number=True)))):
            with self.assertRaises(ValueError):
                extend(self.old,self.add,rows)

    def test_no_rebinding_or_unknown_suite(self):
        for addition in ({self.a:[1,5]}, {self.b:[2,5]}, {self.b:[2147483647,5]}, {self.b:[True,5]}):
            with self.assertRaises(ValueError):
                extend(self.old,addition,[self.row])

    def test_refuse_live_target_and_modified_baseline(self):
        with TemporaryDirectory() as tmp:
            live=Path(tmp)/'live'
            (live/'suite').mkdir(parents=True)
            (live/'suite.json').write_text(json.dumps(dict(versions=self.old,sha256=fingerprint(live/'suite'))))
            with self.assertRaises(ValueError):
                prepare(live,live/'nested',self.add,[self.row])
            (live/'suite'/'changed').touch()
            with self.assertRaises(ValueError):
                prepare(live,Path(tmp)/'other',self.add,[self.row])


if __name__ == '__main__':
    main()
