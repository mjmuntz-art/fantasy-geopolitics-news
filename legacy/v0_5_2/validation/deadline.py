"""Isolate each retrieval, including DNS, robots, crawl delay, reads and parsing.
Internal pickle is created only by our own child in a private temporary directory.
Never accept external pickle input.
"""
import multiprocessing as mp
import pickle
import tempfile
from pathlib import Path


def _worker(target, args, filename):
    try:
        result = ('ok', target(*args))
    except Exception as exc:
        result = ('error', f'{type(exc).__name__}: {exc}')
    with open(filename, 'wb') as f:
        pickle.dump(result, f)


def bounded(target, args=(), timeout=45):
    if timeout <= 0:
        raise ValueError('deadline must be positive')
    with tempfile.TemporaryDirectory(prefix='fg_retrieval_') as tmp:
        filename = str(Path(tmp)/'result')
        proc = mp.get_context('spawn').Process(target=_worker, args=(target,args,filename))
        proc.start()
        try:
            proc.join(timeout)
            if proc.is_alive():
                raise TimeoutError(f'hard retrieval deadline ({timeout:g}s) exceeded')
            if proc.exitcode != 0 or not Path(filename).exists():
                raise RuntimeError(f'retrieval worker exited with code {proc.exitcode}')
            with open(filename,'rb') as f:
                status, result = pickle.load(f)
            if status != 'ok':
                raise RuntimeError(result)
            return result
        finally:
            if proc.is_alive():
                proc.terminate()
                proc.join(1)
            if proc.is_alive():
                proc.kill()
                proc.join(1)
            if not proc.is_alive():
                proc.close()
