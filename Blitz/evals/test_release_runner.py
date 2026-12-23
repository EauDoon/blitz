"""Regression: failing, missing and timed-out suites must never look green."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('release_runner', Path(__file__).with_name('run_all.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerChecks(unittest.TestCase):
    def test_failure_continues_and_returns_failure(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir(); out=root/'results'
            code=runner.run_checks([('bad',['-c','raise SystemExit(7)']),('good',['-c','print("done")'])],kit,out)
            receipt=json.loads((out/'results.json').read_text())
            self.assertEqual(code,1)
            self.assertTrue(receipt['complete'])
            self.assertEqual([r['exit'] for r in receipt['checks']],[7,0])
            self.assertEqual(receipt['result'],'fail')

    def test_timeout_has_receipt(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir(); out=root/'results'
            code=runner.run_checks([('slow',['-c','import time; time.sleep(2)'])],kit,out,timeout=.05)
            self.assertEqual(code,1)
            self.assertEqual(json.loads((out/'results.json').read_text())['checks'][0]['result'],'timeout')

    def test_parallel_run_keeps_registered_order_and_separate_temporary_directories(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir(); out=root/'results'
            show='import tempfile,time; time.sleep(%s); print(tempfile.gettempdir())'
            checks=[('slow',['-c',show%.4]),('bad',['-c','print("cause"); raise SystemExit(3)']),('fast',['-c',show%0])]
            printed=io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(runner.run_checks(checks,kit,out,jobs=3),1)
            receipt=json.loads((out/'results.json').read_text())
            self.assertTrue(receipt['complete'])
            self.assertEqual([r['name'] for r in receipt['checks']],['slow','bad','fast'])
            self.assertEqual([r['exit'] for r in receipt['checks']],[0,3,0])
            folders={(out/(name+'.txt')).read_text().strip() for name in ('slow','fast')}
            self.assertEqual(len(folders),2)
            self.assertIn('cause',printed.getvalue())
            with self.assertRaises(ValueError): runner.run_checks(checks,kit,root/'none',jobs=0)

    def test_interrupt_stops_running_and_queued_suites(self):
        """Guard for the parallel runner: it must stop at once, also when a suite started a child of its own."""
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir()
            checks=[('quick',['-c','pass']),('long',['-c','import subprocess,sys; subprocess.run([sys.executable,"-c","import time; time.sleep(40)"],cwd=sys.prefix)']),
                    ('queued',['-c','import time; time.sleep(60)'])]
            started=time.monotonic()
            with patch.object(runner.json,'dumps',side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                runner.run_checks(checks,kit,root/'results',jobs=2)
            self.assertLess(time.monotonic()-started,30)

    def test_skipped_tests_are_named_beside_the_result(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir()
            (kit/'suite.py').write_text('import unittest\nclass T(unittest.TestCase):\n @unittest.skip("x")\n def test_a(self): pass\n def test_b(self): pass\nunittest.main()\n')
            printed=io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(runner.run_checks([('suite',['suite.py'])],kit,root/'results'),0)
            self.assertEqual(json.loads((root/'results/results.json').read_text())['checks'][0]['skipped'],1)
            self.assertIn('skipped 1',printed.getvalue())

    def test_missing_suite_file_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir()
            self.assertEqual(runner.run_checks([('absent',['absent.py'])],kit,root/'results'),1)

    def test_unknown_selection_and_existing_output(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); sentinel=root/'keep'; sentinel.write_text('unchanged')
            process=subprocess.run([sys.executable,'-B',str(Path(runner.__file__)),'--out',str(root),'--suite','typo'],capture_output=True)
            self.assertNotEqual(process.returncode,0)
            with self.assertRaises((FileExistsError, ValueError)):
                runner.run_checks([('good',['-c','pass'])],root.parent,root)
            self.assertEqual(sentinel.read_text(),'unchanged')

    def test_pass_and_empty_selection(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); kit=root/'kit'; kit.mkdir()
            self.assertEqual(runner.run_checks([('good',['-c','pass'])],kit,root/'results'),0)
            with self.assertRaises(ValueError): runner.run_checks([],kit,root/'empty')


if __name__=='__main__': unittest.main()
