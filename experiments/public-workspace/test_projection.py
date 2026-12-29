"""What must be absent from the anonymous sample, even before JavaScript runs."""
from copy import deepcopy
import unittest

from build import build, examples, project_guest


class GuestProjection(unittest.TestCase):
    def setUp(self):
        self.all = list(examples())
        self.first = self.all[0]

    def test_private_activity_does_not_change_guest_bytes(self):
        before = build(self.all)
        clone = deepcopy(self.all)
        clone[0]['events'].append(dict(kind='comment', text='draft', audience='project', epoch=1))
        clone[0]['events'][0].update(author='name', reason='private', changes=[{'before':'original'}])
        clone[0].update(priority='urgent', reporter='member')
        clone[-1]['title'] = 'unpublished'
        self.assertEqual(before, build(clone))
        self.assertNotIn('_MARKER', before)

    def test_missing_scope_unknown_scope_and_other_projects_are_hidden(self):
        for change in [dict(audience=None),dict(audience='future'),dict(project='other'),dict(epoch=None)]:
            with self.subTest(change=change):
                self.assertEqual([], list(project_guest([self.first | change])))
        self.assertEqual([], list(project_guest([{}])))

    def test_stop_and_reopen_do_not_revive_prior_events(self):
        self.assertEqual([], list(project_guest(self.all, active_epoch=None)))
        self.assertEqual([], list(project_guest(self.all, active_epoch=2)))
        republished = self.first | dict(epoch=2, body='approved new edition')
        self.assertEqual([], next(project_guest([republished], active_epoch=2))['events'])

    def test_no_internal_history_in_state_change(self):
        issue = next(project_guest(self.all))
        self.assertEqual(['created','step','comment'], [e['kind'] for e in issue['events']])
        self.assertEqual({'kind','time','before','after'}, set(issue['events'][1]))
        self.assertEqual({'kind','time','text'}, set(issue['events'][2]))

    def test_titles_and_comments_cannot_break_out_of_data(self):
        marker = '</script><img src=x onerror=alert(1)>'
        self.first['events'].append(dict(kind='comment', time='12:00', text=marker, audience='public', epoch=1))
        self.assertNotIn(marker, build([self.first | dict(title=marker, body=marker)]))

    def test_counts_do_not_include_hidden_rows_at_page_boundary(self):
        for count in (0,1,39,40,41):
            with self.subTest(count=count):
                rows = [self.first | dict(number=n+1) for n in range(count)]
                rows[1:1] = [self.first | dict(audience='group')] * 40
                self.assertEqual(list(range(1,count+1)),[row['number'] for row in project_guest(rows)])


if __name__ == '__main__':
    unittest.main()
