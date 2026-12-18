"""Terminal rendering for the macOS network path. Wrap before styling."""
from pathlib import Path
import sys
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from workbench.ui import Console, width, wrap


class Step(NamedTuple):
    title: str
    value: str = ''
    rows: tuple = ()
    tone: str = 'stage'
    symbol: str = '●'


class Flow:
    COLORS = {'target': '1;36', 'dns': '1;35', 'stage': '1;94', 'active': '1;36',
              'result': '1;32', 'warn': '1;33', 'error': '1;31', 'key': '36',
              'dim': '2', 'strong': '1'}

    def __init__(self, console=None):
        self.console = console or Console()
        self.lines = []
        self.rail = ''
        self.fork = ''

    def paint(self, text, tone):
        if not tone or not self.console.color or not text.strip():
            return text
        return f'\033[{self.COLORS[tone]}m{text}\033[0m'

    def row(self, prefix, continuation, key, value, key_tone, tone='', align=0):
        value = ''.join(c for c in value if c.isprintable())
        gap = ' ' * (max(0, align - width(key)) + 2) if key and value else ''
        head = self.paint(key, key_tone) + gap
        indent = width(head)
        limit = self.console.columns - width(prefix) - indent
        if value and key and (limit < 14 or any(
                limit < width(word) <= self.console.columns - width(continuation)
                for word in value.split() if ':' in word)):
            self.lines.append(prefix + self.paint(key, key_tone))
            prefix, head, indent = continuation, '', 0
            limit = self.console.columns - width(prefix)
        for index, part in enumerate(wrap(value, max(8, limit))):
            if index and not part.strip():
                continue
            start = continuation + ' ' * indent if index else prefix + head
            self.lines.append((start + self.paint(part.strip(), tone)).rstrip())

    def branch(self, index, total):
        if total > 1:
            self.fork = '└─' if index == total else '├─'
            self.rail = '  ' if index == total else '│ '

    def step(self, step):
        title, value, rows, tone, symbol = step
        side = symbol == '├'
        end = symbol in ('▼', '×')
        if self.lines and not side:
            self.lines.append(self.paint('  ' + ('│' if self.fork else self.rail + '│'), 'dim'))
        lead = '  ' + (self.fork or self.rail)
        self.fork = ''
        prefix = self.paint(lead, 'dim') + self.paint('├─ ' if side else symbol + '  ', tone)
        rail = self.paint('  ' + self.rail + ('   ' if end else '│  '), 'dim')
        self.row(prefix, rail, title, value, tone, tone if side or end or tone == 'warn' else 'strong')
        if side:
            rail += '  '
        for key, text, *style in rows:
            kind = style[0] if style else ''
            self.row(rail, rail, key, text, kind or 'key', kind, 9)

    def finish(self, note=''):
        if note:
            self.lines.append('')
            self.row('  ', '  ', '', note, '', 'dim')
        return '\n'.join(self.lines)
