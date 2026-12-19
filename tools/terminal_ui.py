"""Terminal presentation for the setup walkthrough. No installation required."""
import os
import shutil
import sys

try:
    import curses
except ImportError:
    curses = None


LOGO = (
    r" ______   ___       ___   ____ ",
    r"|___  /  / _ \     / _ \ / ___|",
    r"   / /  | | | |   | | | |\___ \ ",
    r"  / /__ | |_| |   | |_| | ___) |",
    r" /_____| \___/     \___/ |____/ ",
)


class Terminal:
    def __init__(self, plain=False):
        self.fancy = (not plain and sys.stdout.isatty() and os.getenv('TERM') != 'dumb'
                      and sys.stdout.encoding.lower().replace('-', '') == 'utf8')
        self.color = self.fancy and 'NO_COLOR' not in os.environ

    def style(self, text, code='1;36'):
        if not self.color:
            return text
        return f'\033[{code}m{text}\033[0m'

    @property
    def width(self):
        return min(76, shutil.get_terminal_size().columns - 1)

    def banner(self, desktop, live, preview):
        session = 'Live session' if live else 'Installed system'
        context = f'{desktop.upper()}  ·  {session}'
        if preview:
            context += '  ·  Preview'
        if not self.fancy or self.width < 36:
            print(f'Z0 OS  ·  {context}')
            return
        print()
        for line in LOGO:
            print('  ' + self.style(line[:16]) + self.style(line[16:], '1'))
        print('\n  ' + self.style('WORKSTATION SETUP', '1') + '\n  ' + context)

    def section(self, title, index, total):
        label = f'{index}/{total}'
        if not self.fancy:
            print(f'\n[{label}] {title}', flush=True)
            return
        space = self.width - len(title) - len(label) - 8
        bar = ''
        if space >= 6:
            filled = round(space * index / total)
            bar = self.style('━' * filled) + self.style('─' * (space - filled), '2')
        print(f'\n  {self.style(label)}  {self.style(title, "1")}  {bar}', flush=True)

    def message(self, text, kind='work'):
        icon, code = {'work': ('›', '1;36'), 'ok': ('✓', '1;32'),
                      'warn': ('!', '1;33'), 'skip': ('–', '2')}[kind]
        prefix = self.style(icon, code) + ' ' if self.fancy else ''
        print(f'  {prefix}{text}', flush=True)

    def queue_item(self, number, total, name):
        if not self.fancy:
            print(f'  [{number}/{total}] {name}', flush=True)
            return
        size = min(20, max(0, self.width - len(name) - 16))
        count = size * number // total
        bar = self.style('━' * count) + self.style('─' * (size - count), '2')
        print(f'\n  {bar}  {number:02}/{total:02}  {self.style(name, "1")}', flush=True)

    def summary(self, text, pending):
        if self.fancy:
            print('\n  ' + self.style('─' * max(0, self.width - 3), '2'))
        else:
            print()
        self.message(text, 'warn' if pending else 'ok')

    def checklist(self, choices, selected, headings):
        """Return final selections, or the selection to resume in line mode."""
        if not self.fancy or not sys.stdin.isatty() or curses is None:
            return False, selected
        try:
            sys.stdout.flush()
            return curses.wrapper(self._choose, choices, selected.copy(), headings)
        except curses.error:
            return False, selected

    def _choose(self, screen, choices, selected, headings):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        accent = curses.A_BOLD
        if self.color and curses.has_colors():
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            accent |= curses.color_pair(1)
        rows = []
        group = 'Applications'
        for number, (name, _) in enumerate(choices, 1):
            group = headings.get(number, group)
            rows.append((number, name, group))
        cursor = top = 0
        query = ''
        searching = False
        while True:
            height, width = screen.getmaxyx()
            if width < 38 or height < 10:
                # Keep any selections already made when switching to line mode.
                return False, selected
            visible = [row for row in rows if query.casefold() in row[1].casefold()]
            cursor = max(0, min(cursor, len(visible) - 1))
            # Each group gets one heading. Keep it visible when scrolling inside it.
            capacity = height - 7
            top = min(top, cursor)

            def page(start):
                output = []
                previous = None
                for index in range(start, len(visible)):
                    _, name, group = visible[index]
                    if group != previous:
                        if len(output) + 2 > capacity:
                            break
                        output.append((None, group))
                        previous = group
                    if len(output) == capacity:
                        break
                    output.append((index, name))
                return output

            lines = page(top)
            while visible and lines[-1][0] < cursor:
                top += 1
                lines = page(top)
            while top and page(top - 1)[-1][0] >= lines[-1][0]:
                top -= 1
                lines = page(top)
            screen.erase()

            def line(y, text, attr=0):
                screen.addnstr(y, 2, text, width - 4, attr)

            line(0, 'Z0 OS   /   SOFTWARE', accent)
            line(1, f'{len(selected)} of {len(rows)} selected    ' +
                 (f'{cursor + 1}/{len(visible)}' if visible else 'No matches'))
            line(2, f'/ {query}_' if searching else (f'Filter: {query}' if query else '─' * (width - 4)), accent)
            for offset, (index, name) in enumerate(lines):
                if index is None:
                    line(3 + offset, name, accent)
                    continue
                focus = index == cursor
                mark = '[x]' if visible[index][0] in selected else '[ ]'
                text = f'{"›" if focus else " "} {mark}  {name}'
                line(3 + offset, text.ljust(width - 4), curses.A_REVERSE | curses.A_BOLD if focus else 0)
            line(height - 4, '─' * (width - 4), accent)
            if searching:
                line(height - 3, 'Type to filter by name')
                line(height - 2, 'Enter  Return to choices')
                line(height - 1, 'Esc    Clear filter')
            else:
                line(height - 3, '↑ ↓ Move   Space Toggle   / Find')
                line(height - 2, 'A All   N None   Esc Clear filter')
                line(height - 1, f'Enter  Install {len(selected)} selected' if selected else 'Enter  Continue without installs', accent)
            screen.refresh()
            key = screen.get_wch()
            if key == curses.KEY_RESIZE:
                continue
            if key == '\x1b':
                searching = False
                query = ''
                cursor = top = 0
            elif searching:
                if key in ('\r', '\n', curses.KEY_ENTER):
                    searching = False
                elif key in ('\b', '\x7f', curses.KEY_BACKSPACE):
                    query = query[:-1]
                elif isinstance(key, str) and key.isprintable():
                    query += key
                cursor = top = 0
            elif key in ('\r', '\n', curses.KEY_ENTER):
                return True, selected
            elif key == '/':
                searching = True
            elif key in ('a', 'A'):
                selected = set(range(1, len(rows) + 1))
            elif key in ('n', 'N'):
                selected.clear()
            elif key == ' ' and visible:
                selected ^= {visible[cursor][0]}
            elif key in (curses.KEY_UP, 'k'):
                cursor -= 1
            elif key in (curses.KEY_DOWN, 'j'):
                cursor += 1
            elif key == curses.KEY_PPAGE:
                cursor -= capacity - 1
            elif key == curses.KEY_NPAGE:
                cursor += capacity - 1
            elif key == curses.KEY_HOME:
                cursor = 0
            elif key == curses.KEY_END:
                cursor = len(visible) - 1
