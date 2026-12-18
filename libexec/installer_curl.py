#!/usr/bin/env python3
"""Bounded, resumable GET downloads for official installer subprocesses."""
import argparse
from contextlib import nullcontext
import fcntl
import hashlib
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from urllib.parse import urlsplit

RETRYABLE = {5, 6, 7, 18, 22, 28, 33, 35, 52, 55, 56, 92, 95, 97}


def output_argument(args):
    remaining, output = [], None
    iterator = iter(args)
    for arg in iterator:
        if arg in ('-o', '--output'):
            output = next(iterator)
        elif arg.startswith('--output='):
            output = arg.split('=', 1)[1]
        else:
            remaining.append(arg)
    return remaining, output


def download_total(headers, offset):
    """Read the final response only. A resumed Content-Length is just the remainder."""
    try:
        responses = re.split(r'^HTTP/\S+ ', headers.read_text(errors='replace'), flags=re.M)
    except FileNotFoundError:
        return None
    if len(responses) < 2 or '\n\n' not in responses[-1]:
        return None
    response = responses[-1].split('\n\n', 1)[0]
    if re.search(r'^Transfer-Encoding:|^Content-Encoding:', response, re.I | re.M):
        return None
    if response.startswith('206'):
        match = re.search(r'^Content-Range:\s*bytes (\d+)-\d+/(\d+)$', response, re.I | re.M)
        if match and int(match[1]) == offset:
            return int(match[2])
    elif response.startswith('200') and not offset:
        match = re.search(r'^Content-Length:\s*(\d+)$', response, re.I | re.M)
        if match:
            return int(match[1])
    return None


def report_progress(event, stage, headers, offset, start):
    size = stage.stat().st_size if stage.exists() else 0
    seconds = max(time.monotonic() - start, .001)
    total = size if event == 'complete' else download_total(headers, offset)
    speed = max(0, size - offset) / seconds
    print(f'[DOWNLOAD] {event} {size}/{total or "?"} bytes, {speed:.0f} B/s, {seconds:.1f}s',
          file=sys.stderr, flush=True)


def transfer(curl, cache, args, *, attempts=None, pause=1, partial_path=None):
    # Do not retry mutating requests or reinterpret unusual curl invocations.
    urls = [a for a in args if a.startswith(('https://', 'http://'))]
    unsupported = ('--next', '--data', '--data-binary', '--data-raw', '-d', '-F', '--form',
                   '-T', '--upload-file', '-X', '--request', '-O', '--remote-name', '--output-dir',
                   '-C', '--continue-at', '-r', '--range', '-D', '--dump-header')
    if len(urls) != 1 or any(a.split('=', 1)[0] in unsupported for a in args):
        return sp.call([curl, *args])
    remaining, output = output_argument(args)
    to_file = output is not None and output != '-' and not output.startswith('/dev/')
    defaults = ['--connect-timeout', '15', '--max-time', '600', '--speed-limit', '1024', '--speed-time', '30']
    url_path = urlsplit(urls[0]).path
    resumable = to_file and url_path.endswith(('.gz', '.xz', '.zst', '.zip', '.tgz', '.bz2',
                                              '.AppImage', '.deb', '.rpm', '.pkg', '/claude', '/codex'))
    # A timeout after several MiB is useful progress. Keep a hard cap as well
    # as a consecutive stall limit so broken endpoints still fail promptly.
    if attempts is None:
        attempts = 16 if resumable else 4
    stalls = 0
    progress = to_file and os.environ.get('WORKBENCH_DOWNLOAD_PROGRESS') == '1'
    cache = Path(cache)
    if resumable:
        cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix='wb-curl-') as temp:
        key = hashlib.sha256(repr(remaining).encode()).hexdigest()
        stage = (cache / (key + '.part')) if resumable else Path(temp) / 'response'
        if resumable and partial_path is not None:
            stage = Path(partial_path)
            if stage.resolve() == Path(output).resolve():
                raise ValueError('Partial download must not overwrite the published file')
        lock_path = cache / (key + '.lock')
        lock = open(lock_path, 'a') if resumable else nullcontext()
        with lock as handle:
            if resumable:
                fcntl.flock(handle, fcntl.LOCK_EX)
            for attempt in range(attempts):
                offset = stage.stat().st_size if resumable and stage.exists() else 0
                headers = Path(temp) / 'headers'
                headers.unlink(missing_ok=True)
                command = [curl, *defaults, *remaining, '--retry', '0', '--dump-header', str(headers)]
                if progress:
                    command += ['--silent', '--show-error']
                if to_file:
                    command += ['--output', str(stage)]
                    if offset:
                        command += ['--continue-at', str(offset)]
                    print(f'[DOWNLOAD] {Path(output).name}: attempt {attempt + 1}/{attempts}, '
                          f'resume {offset / 1048576:.1f} MiB', file=sys.stderr, flush=True)
                elif output is not None:
                    command += ['--output', output]
                # Retrying stdout directly corrupts JSON/version metadata after
                # a partial response. Publish it only after a complete transfer.
                with tempfile.TemporaryFile() as stdout:
                    start = time.monotonic()
                    process = sp.Popen(command, stdout=stdout)
                    try:
                        while True:
                            try:
                                code = process.wait(timeout=.4 if progress else 5)
                                break
                            except sp.TimeoutExpired:
                                if progress:
                                    report_progress('progress', stage, headers, offset, start)
                                elif to_file:
                                    size = stage.stat().st_size if stage.exists() else 0
                                    elapsed = time.monotonic() - start
                                    print(f'[DOWNLOAD] {size / 1048576:.1f} MiB, '
                                          f'{max(0, size - offset) / elapsed / 1024:.0f} KiB/s, '
                                          f'{elapsed:.0f}s', file=sys.stderr, flush=True)
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except sp.TimeoutExpired:
                                process.kill()
                                process.wait()
                    statuses = re.findall(r'^HTTP/\S+ (\d{3})', headers.read_text(errors='replace'), re.M) if headers.exists() else []
                    status = int(statuses[-1]) if statuses else None
                    # curl may treat a range beyond EOF as success; the partial
                    # file still needs a fresh GET before it can be published.
                    if code == 0 and offset and status == 416:
                        code = 22
                    if code == 0:
                        if to_file:
                            destination = Path(output)
                            if stage.parent.resolve() == destination.parent.resolve():
                                stage.replace(destination)
                            else:
                                # Publish atomically even when cache and output
                                # are on different filesystems.
                                fd, candidate = tempfile.mkstemp(prefix='.wb-download-', dir=destination.parent)
                                os.close(fd)
                                try:
                                    shutil.copyfile(stage, candidate)
                                    os.replace(candidate, destination)
                                    stage.unlink()
                                finally:
                                    Path(candidate).unlink(missing_ok=True)
                            if progress:
                                report_progress('complete', destination, headers, offset, start)
                        stdout.seek(0)
                        shutil.copyfileobj(stdout, sys.stdout.buffer)
                        sys.stdout.buffer.flush()
                        return 0
                if code == 22:
                    print(f'[DOWNLOAD] HTTP {status or "error"}', file=sys.stderr, flush=True)
                    if status not in (408, 429) and not (status and 500 <= status < 600) and not (offset and status == 416):
                        return code
                if code not in RETRYABLE:
                    return code
                # HTTP 416 / servers without Range support need a fresh GET.
                if offset and (code == 33 or code == 22 and status == 416):
                    stage.unlink(missing_ok=True)
                size = stage.stat().st_size if resumable and stage.exists() else 0
                stalls = 0 if size - offset >= 256 * 1024 else stalls + 1
                if stalls >= 4 or attempt + 1 == attempts:
                    if size:
                        print(f'[DOWNLOAD] 已保留 {size / 1048576:.1f} MiB，重试时将续传。', file=sys.stderr)
                    return code
                print(f'[DOWNLOAD] curl exit {code}; retrying', file=sys.stderr, flush=True)
                time.sleep(pause * max(1, stalls))
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--curl', required=True)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--partial-path', type=Path)
    parser.add_argument('args', nargs=argparse.REMAINDER)
    options = parser.parse_args()
    os.umask(0o077)
    args = options.args[1:] if options.args[:1] == ['--'] else options.args
    return transfer(options.curl, options.cache, args, partial_path=options.partial_path)


if __name__ == '__main__':
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
