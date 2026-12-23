#!/usr/bin/env python3
"""Run the release checks with durable results and a truthful process exit."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

SUITES = {
    'repairs': ['evals/test_oai_repairs.py'],
    'lean': ['evals/test_oai_lean.py'],
    'operating-loop': ['evals/test_operating_loop.py'],
    'context-acquisition': ['evals/test_context_acquisition.py'],
    'item-export': ['evals/test_item_export.py'],
    'source-context': ['evals/test_source_context.py'],
    'integrity': ['evals/test_v2_integrity.py'],
    'runtime': ['evals/test_v2_runtime.py'],
    'runner': ['evals/test_release_runner.py'],
    'company': ['evals/test_company.py'],
    'scoped-csv': ['evals/test_scope_csv.py'],
    'kit': ['setup/verify_kit.py'],
}


class Running:
    """The suite processes of one run, so that an interrupt can stop them."""

    def __init__(self):
        self.lock, self.processes, self.stopped = threading.Lock(), set(), False

    def add(self, process):
        with self.lock:
            self.processes.add(process)
            if self.stopped:
                process.kill()

    def stop(self):
        with self.lock:
            self.stopped = True
            for process in self.processes:
                process.kill()


def run_check(name, args, kit, temp, timeout, running):
    """Run one suite in its own process and temporary directory; return its row and output."""
    temp.mkdir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    row = {'name': name, 'command': [sys.executable, '-B', *args], 'cwd': str(kit), 'exit': None}
    try:
        with subprocess.Popen(row['command'], cwd=kit, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding='utf-8', errors='replace') as process:
            running.add(process)
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                if os.name == 'nt':  # as in subprocess.run: only a second call returns the output there
                    exc.stdout, exc.stderr = process.communicate()
                raise
        output = stdout + stderr
        row.update(exit=process.returncode, result='pass' if process.returncode == 0 else 'fail')
        skipped = re.search(r'^(?:OK|FAILED) \(.*?skipped=(\d+)', output, re.M)
        if skipped:
            row['skipped'] = int(skipped[1])  # these tests did not run; say so beside the result
    except subprocess.TimeoutExpired as exc:
        def decode(value):
            return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value or ''
        output = decode(exc.stdout) + decode(exc.stderr) + '\nTIMEOUT\n'
        row['result'] = 'timeout'
    except OSError as exc:
        output = str(exc)
        row['result'] = 'error'
    row.update(output=name+'.txt', python=sys.version)
    return row, output


def run_checks(checks, kit, out, timeout=180, jobs=1):
    if not checks:
        raise ValueError('No checks selected')
    if jobs < 1:
        raise ValueError('jobs must be positive')
    out = Path(out).absolute()
    kit = Path(kit).absolute()
    if out == kit or kit in out.parents:
        raise ValueError('Evidence directory must be outside the candidate')
    out.mkdir(parents=True, exist_ok=False)
    temp = out / 'temp'
    temp.mkdir()
    done, running = {}, Running()
    with ThreadPoolExecutor(max_workers=min(jobs, len(checks))) as pool:
        order = {pool.submit(run_check, name, args, kit, temp / str(index), timeout, running): index
                 for index, (name, args) in enumerate(checks)}
        try:
            for future in as_completed(order):
                row, output = future.result()
                done[order[future]] = row
                (out / row['output']).write_text(output, encoding='utf-8')
                # Rewrite the receipt after every suite, in registered order, so an
                # interrupted run stays visibly incomplete.
                rows = [done[index] for index in sorted(done)]
                result = {'result': 'pass' if all(r['result']=='pass' for r in rows) else 'fail',
                          'complete': len(rows)==len(checks), 'checks': rows}
                (out/'results.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
                print(row['name'], row['result'], 'exit', row['exit'],
                      *(['skipped', row['skipped']] if 'skipped' in row else []), flush=True)
                if row['result'] != 'pass':
                    print(output, flush=True)  # a hosted runner discards the output file
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            running.stop()
            raise
    return 0 if all(r['result']=='pass' for r in done.values()) else 1


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--suite', action='append', choices=sorted(SUITES))
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--jobs', type=int, default=min(4, os.cpu_count() or 1),
                        help='suites to run at the same time (default: %(default)s)')
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error('timeout must be positive')
    if args.jobs < 1:
        parser.error('jobs must be positive')
    names = list(dict.fromkeys(args.suite or SUITES))
    try:
        return run_checks([(n, SUITES[n]) for n in names], args.kit, args.out, args.timeout, args.jobs)
    except (OSError, ValueError) as exc:
        print('release checks failed: '+str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
