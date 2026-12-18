"""Compact upgrade output. Only the terminal copy passes through this renderer."""
from pathlib import Path
from math import ceil
import os
import re
import shutil
import sys
import time

from .ui import width

START = re.compile(r'\[DOWNLOAD\] (.+): attempt (\d+)/(\d+), resume ([\d.]+) MiB')
SAMPLE = re.compile(r'\[DOWNLOAD\] (progress|complete) (\d+)/(\d+|\?) bytes, (\d+) B/s, ([\d.]+)s')
RETRY = re.compile(r'\[DOWNLOAD\] curl exit (\d+); retrying')
METADATA = ('.json', '.sha256', '.sha512', '.sig')
# Installer chatter is log-only by default. Surface diagnostics and things that
# may require input even if the child later exits successfully.
NOTICE = re.compile(
    r'\b(?:error|fatal|failed|failure|warning|warn|pending|denied|missing|invalid|'
    r'cannot|unable|password|passphrase|confirm|permission required|action required)\b|'
    r'\[(?:SKIP|FAIL|RESTORE|FALLBACK)\]|错误|失败|警告|异常|拒绝|无法|需要手动|'
    r'请(?:输入|选择|确认|登录|执行|运行|先)|需重启|\[y/n\]|\(y/n\)|[?？]\s*$|'
    r'\bwb \S+ (?:restart|apply)\b', re.I)


def size(value):
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.0f} B' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024


def rich_progress(stream):
    """Optional, lazy import. Never install dependencies at CLI startup."""
    directory = str(Path.home() / 'Software/data/workbench/terminal')
    sys.path.append(directory)
    try:
        from rich.console import Console
        from rich.progress import Progress, BarColumn, TextColumn
    except ImportError:
        return None
    finally:
        sys.path.remove(directory)
    return Progress(
        TextColumn('  {task.description}', style='bold cyan', markup=False),
        BarColumn(bar_width=None, complete_style='cyan', finished_style='green'),
        TextColumn('{task.fields[stats]}', markup=False),
        console=Console(file=stream, highlight=False), expand=True, transient=True,
        auto_refresh=False, redirect_stdout=False, redirect_stderr=False)


class UpgradeOutput:
    def __init__(self, console, activity=""):
        self.console = console
        self.live = console.stream.isatty() and os.environ.get('TERM') != 'dumb'
        self.pending = ''
        self.file = ''
        self.bar = None
        self.task = None
        self.drawn = 0
        self.activity = activity
        self.started = time.monotonic()
        self.last_tick = -1
        self.pending_since = 0
        self.waiting_input = False
        self.retry = ''
        self.install_percent = None
        self.last_detail = ''
        self.diagnostic = False

    def clear(self):
        if self.task is not None:
            self.bar.stop()
            self.bar.remove_task(self.task)
            self.task = None
        if self.drawn:
            self.write('\r' + ' ' * self.drawn + '\r')
            self.drawn = 0

    def write(self, text):
        print(text, end='', file=self.console.stream, flush=True)

    def draw(self, done, total, speed, seconds):
        if not self.live:
            return
        columns = shutil.get_terminal_size((80, 24)).columns
        if columns < 20:
            return
        if done > (total or 0):
            total = None
        stats = f'{size(done)}'
        if total:
            stats = f'{done * 100 // total:3d}%  ' + stats
            if columns >= 78:
                stats += f' / {size(total)}'
        if columns >= 52:
            stats += f'  {size(speed)}/s'
        if speed and total and columns >= 100:
            eta = ceil((total - done) / speed)
            stats += f'  剩余 {eta // 60:02d}:{eta % 60:02d}'
        elif not total and columns >= 72:
            stats += f'  {seconds}s'
        title = '下载'
        if columns >= 72:
            available = max(18, columns - width(stats) - 26)
            name = self.file if width(self.file) <= available else self.file[:available - 9] + '…' + self.file[-8:]
            title += ' ' + name
        space = columns - width(title) - width(stats) - 6
        if space < 14:
            title = '下载'
            space = columns - width(title) - width(stats) - 6
        if self.bar is None and self.console.color and columns >= 52:
            self.bar = rich_progress(self.console.stream) or False
        if self.bar and columns >= 52:
            if self.task is None:
                self.task = self.bar.add_task(title, total=total, completed=done, stats=stats)
                self.bar.start()
            else:
                self.bar.update(self.task, description=title, total=total, completed=done, stats=stats, refresh=True)
            return
        self.clear()
        track = ''
        if space > 4:
            length = min(36, space)
            filled = done * length // total if total else 0
            track = ('━' * filled + '─' * (length - filled) if total else '…') + ' '
        line = f'  {title} {track}{stats}'
        if width(line) < columns:
            self.write('\r' + line)
            self.drawn = width(line)

    def tick(self, now):
        # A prompt may not end with a newline. Give split pipe writes a short
        # window to coalesce, then let the user see it before the child waits.
        if self.pending and now - self.pending_since >= .1:
            self.clear()
            self.write(self.pending)
            self.pending = ''
            self.waiting_input = True
        seconds = int(now - self.started)
        if (not self.live or self.waiting_input or self.task is not None or self.file
                or seconds == self.last_tick or now - self.started < .25):
            return
        self.last_tick = seconds
        columns = shutil.get_terminal_size((80, 24)).columns
        if self.install_percent is not None:
            status = f'安装 {self.install_percent}%'
        else:
            status = self.retry
        line = '  ' + '  '.join(x for x in (self.activity, status, f'{seconds//60:02}:{seconds%60:02}') if x)
        if width(line) >= columns:
            line = f'  {self.activity[:max(1,columns-14)]}…  {seconds}s'
        if width(line) < columns:
            self.clear()
            self.write('\r' + self.console.style(line, 'warn' if self.retry else 'key'))
            self.drawn = width(line)

    def line(self, text):
        line = text.strip()
        if not line or line.startswith(('+ ', '[DOWNLOAD] 使用已配置的代理', '[WAIT]')):
            return
        if match := START.fullmatch(line):
            self.clear()
            self.file = match[1]
            self.retry = ''
            return
        if match := SAMPLE.fullmatch(line):
            event, done, total, speed, seconds = match.groups()
            if event == 'progress':
                if not self.file.endswith(METADATA) or float(seconds) >= 5:
                    self.draw(int(done), None if total == '?' else int(total), int(speed), seconds)
            else:
                self.clear()
                self.file = ''
                self.last_tick = -1
            return
        if match := re.fullmatch(r'installer:%(\d{1,3})(?:\.\d+)?', line):
            self.install_percent = min(100, int(match[1]))
            self.last_tick = -1
            return
        if line.startswith('[RETRY]') or RETRY.fullmatch(line):
            self.clear()
            self.file = ''
            attempt = re.search(r'\d+/\d+', line)
            self.retry = '正在重试' + (' ' + attempt[0] if attempt else '')
            self.last_tick = -1
            return
        if line.startswith('[') and not line.startswith('[DOWNLOAD]'):
            self.install_percent = None
        self.last_detail = line
        if NOTICE.search(line) or line.startswith(('[DOWNLOAD] HTTP', '[DOWNLOAD] 已保留', 'curl:')):
            self.clear()
            self.diagnostic = True
            self.write(text)
            self.waiting_input = True

    def feed(self, text, final=False):
        lines = (self.pending + text).splitlines(keepends=True)
        self.pending = ''
        for line in lines:
            if not line.endswith(('\n', '\r')) and not final and len(line) < 65536:
                self.pending = line
                self.pending_since = time.monotonic()
            else:
                self.waiting_input = False
                self.line(line)
        if final:
            self.clear()

    def finish(self, code):
        self.clear()
        if code and not self.diagnostic and self.last_detail:
            self.console.print(self.last_detail[:300])
