"""Offline H/Z, 10/W and upload regressions using the existing stub ASR pipeline."""
from unittest.mock import patch
import unittest
import archive as a
import video_admin as h
import review234 as z
import release233 as release
import pipeline229 as prod
import exchange231 as x
import test_229


class Review(unittest.TestCase):
    worker = test_229.Pipeline.worker

    def setUp(self):
        test_229.Pipeline.setUp(self)
        p = patch.object(h, 'META', prod.scene.META)
        p.start()
        self.addCleanup(p.stop)
        self.file = prod.result_path(self.bv)

    def state(self):
        return h.review_catalog()[0]['audit']

    def test_before_and_after(self):
        self.assertFalse(self.state()['generated'])
        h.update(self.bv, self.meta)
        self.assertFalse((self.home / 'private' / 'review_234').exists())
        self.assertTrue(prod.batch(self.items))
        doc = a.read(self.file)
        doc['issues'] = [x.issue('possible_missing_participant', '疑似漏填', page=2,
                                 member_id='moli', start_sec=1, end_sec=4),
                         x.issue('batch_reduced', '降批量', 'info'), x.issue('custom', '保留')]
        a.save(self.file, doc)
        s = self.state()
        self.assertEqual(s['count'], 3)
        self.assertEqual(s['flags'], ['possible_missing_participant'])
        self.assertNotIn('rows', str(s))
        before = self.file.read_bytes()
        h.update(self.bv, dict(self.meta, participants=list(reversed(self.meta['participants']))))
        self.assertFalse((self.home / 'private' / 'review_234').exists())
        z.confirm(self.bv, a.read(h.META)[self.bv], s['token'])
        self.assertTrue(self.state()['confirmed'])
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(prod.batch(self.items, True))
        self.assertFalse(self.state()['confirmed'])
        self.assertEqual(z.history(self.bv)[0]['issues'], doc['issues'])
        with self.assertRaises(ValueError):
            h.update(self.bv, dict(self.meta, token=s['token'], participants=['moli']))

    def test_edit_fail_retry(self):
        self.assertTrue(prod.batch(self.items))
        old = self.file.read_bytes()
        result = h.update(self.bv, dict(self.meta, participants=['ahua','moli'], token=self.state()['token']), True)
        self.assertEqual((self.home.parent / result['backup']).read_bytes(), old)
        self.assertTrue(result['audit']['pending'])
        self.assertEqual(self.file.read_bytes(), old)
        with self.assertRaises(ValueError):
            x.pack([self.bv])
        self.fail = 2
        with patch('builtins.input', return_value='!w'), self.assertRaises(SystemExit):
            release.main('10')
        self.assertTrue(self.state()['failed'])
        self.assertTrue(self.state()['pending'])
        self.assertEqual(self.file.read_bytes(), old)
        self.fail = 0
        with patch('builtins.input', return_value='W'):
            release.main('10')
        self.assertFalse(self.state()['pending'])
        self.assertFalse(self.state()['failed'])
        self.assertEqual(a.read(self.file)['metadata']['participants'], ['ahua','moli'])
        self.assertEqual(len(a.read(x.pack(history=True))['subtitle_sets']), 2)
        count = len(self.calls)
        with patch('builtins.input', return_value='w'):
            release.main('10')
        self.assertEqual(count, len(self.calls))

    def test_no_write_on_bad_backup(self):
        self.assertTrue(prod.batch(self.items))
        raw = h.META.read_bytes()
        folder = self.home/'private'/'review_234'
        folder.write_text('conflict')
        with self.assertRaises(OSError):
            h.update(self.bv, dict(self.meta, has_other=True))
        self.assertEqual(h.META.read_bytes(), raw)

    def test_time_and_flags(self):
        self.assertTrue(prod.batch(self.items))
        h.update(self.bv, dict(self.meta, start_time='20:15'))
        self.assertTrue(self.state()['pending'])
        h.update(self.bv, dict(self.meta, start_time=''))
        self.assertFalse(self.state()['pending'])
        h.update(self.bv, dict(self.meta, has_other=True))
        self.assertTrue(self.state()['pending'])
        self.assertEqual(len(list(self.home.glob('private/review_234/*/*/subtitle.json'))), 1)

    def test_reports(self):
        self.assertTrue(prod.batch(self.items))
        doc = a.read(self.file)
        record = self.home/'exchange'/'job'/'records'/self.file.name
        a.save(record, dict(x.package(doc), issues=[x.issue('test', 'R 提示')]))
        doc.pop('issues')
        doc['parts'][0]['asr_detail']['oom'] = True
        a.save(self.file,doc)
        state = self.state()
        self.assertEqual(state['reports'][0]['issues'][0]['code'], 'batch_reduced')
        self.assertEqual(state['reports'][1]['issues'][0]['message'], 'R 提示')
        self.assertFalse(state['pending'])
        self.assertNotIn('audit', str(x.video_list()))
        self.file.write_text('{')
        self.assertTrue(self.state()['failed'])
        self.assertEqual(self.state()['reports'][0]['issues'][0]['code'], 'read_error')

if __name__ == '__main__':
    unittest.main()
