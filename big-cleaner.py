#!/usr/bin/env python3
import os
import shutil
import subprocess
import sys
import tty
import termios
import re
import select
from datetime import datetime
from collections import defaultdict

# Paths
CONFIG_FILE = os.path.expanduser('~/.big_clean_threshold')
HIDDEN_FILE = os.path.expanduser('~/.big_clean_hidden')
MOLE_PATH = shutil.which('mo') or shutil.which('mole') or '/usr/local/bin/mo'

# ANSI Color Codes (matching Mole's style)
GREEN = '\033[0;32m'
BLUE = '\033[1;34m'
CYAN = '\033[0;36m'
YELLOW = '\033[0;33m'
PURPLE = '\033[0;35m'
RED = '\033[0;31m'
GRAY = '\033[0;90m'
NC = '\033[0m'
BOLD = '\033[1m'

# Legacy aliases
TEAL = CYAN
PINK = CYAN
GREY = GRAY
ENDC = NC

THRESHOLD_MB = 300
REPEAT_MIN_MB = 50

def load_config():
    global THRESHOLD_MB
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r') as f:
                THRESHOLD_MB = int(f.read().strip())
        except: pass

def save_config():
    try:
        with open(CONFIG_FILE, 'w') as f:
            f.write(str(THRESHOLD_MB))
    except: pass

def load_hidden():
    if os.path.exists(HIDDEN_FILE):
        try:
            with open(HIDDEN_FILE, 'r') as f:
                return set(line.strip() for line in f if line.strip())
        except: pass
    return set()

def add_hidden(paths):
    try:
        with open(HIDDEN_FILE, 'a') as f:
            for p in paths:
                f.write(p + '\n')
    except: pass

def remove_hidden(path):
    hidden = load_hidden()
    hidden.discard(path)
    try:
        with open(HIDDEN_FILE, 'w') as f:
            for p in sorted(hidden):
                f.write(p + '\n')
    except: pass

def getch():
    """One keypress. An escape sequence (arrows, PageUp, Shift+arrow...) comes back whole,
    however long it is, and a lone Esc returns straight away - neither may eat the keys after it."""
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd, termios.TCSADRAIN)   # not the default TCSAFLUSH, which discards keys already typed
        ch = os.read(fd, 1)
        if ch == b'\x1b':
            # The rest of a sequence arrives with the Esc; stop at its final byte (a letter or ~).
            while len(ch) < 12 and select.select([fd], [], [], 0.03)[0]:
                ch += os.read(fd, 1)
                if len(ch) >= 3 and (ch[-1:].isalpha() or ch[-1:] == b'~'): break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    return ch.decode(errors='replace')

def print_main_header():
    os.system('clear')
    print(fr"""{GREEN}
  ______    ______ _____ _____ __  __    ____ _     _____     _     _   _
 / ___ \ \ / / ___|_   _| ____|  \/  |  / ___| |   | ____|   / \   | \ | |
 \___ \ \ V /\___ \ | | |  _| | |\/| | | |   | |   |  _|    / _ \  |  \| |
  ___) | | |  ___) || | | |___| |  | | | |___| |___| |___  / ___ \ | |\  |
 |____/  |_| |____/ |_| |_____|_|  |_|  \____|_____|_____/_/    \_\|_| \_|
{NC}""")

def print_big_clean_header():
    os.system('clear')
    print(fr"""{GREEN}
  ____  ___ ____     ____ _     _____     _      _   _
 | __ )|_ _/ ___|   / ___| |   | ____|   / \    | \ | |
 |  _ \ | | |  _   | |   | |   |  _|    / _ \   |  \| |
 | |_) || | |_| |  | |___| |___| |___  / ___ \  | |\  |
 |____/|___\____|   \____|_____|_____/_/    \_\|_| \_|
{NC}         {GREEN}Find and remove oversized files.{NC}
""")

def format_size(size_bytes):
    if size_bytes == 0: return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:3.2f} {unit}"
        size_bytes /= 1024.0

import stat
import time

HOME = os.path.expanduser('~')
MB = 1024 * 1024
REGEN_MIN_MB = 100      # regenerable folders (node_modules, venvs, caches) are listed from this size
INSTALLER_MIN_MB = 20   # installers and partial downloads are listed from this size
PLUGIN_STALE_DAYS = 365 # plugins not loaded for this long are listed from INSTALLER_MIN_MB

INSTALLER_EXTS = {'.pkg', '.mpkg', '.dmg', '.iso', '.exe', '.msi', '.deb', '.rpm', '.appimage'}
PARTIAL_EXTS = {'.part', '.crdownload', '.download', '.tmp'}
ARCHIVE_EXTS = {'.zip', '.rar', '.7z', '.tar', '.gz', '.tgz', '.bz2', '.xz'}
PLUGIN_EXTS = {'.vst', '.vst3', '.component', '.aaxplugin', '.clap'}
FORMAT_NAMES = {'.vst': 'VST2', '.vst3': 'VST3', '.component': 'AU', '.aaxplugin': 'AAX', '.clap': 'CLAP'}
# Folders that are really one thing — sized and listed as a single item, never walked into.
BUNDLE_EXTS = PLUGIN_EXTS | INSTALLER_EXTS | {
    '.app', '.bundle', '.framework', '.plugin', '.kext', '.download', '.xcarchive', '.sparsebundle',
    '.photoslibrary', '.lrlibrary', '.musiclibrary', '.tvlibrary', '.imovielibrary', '.fcpbundle',
    '.logicx', '.band',
}
# Folders a tool rebuilds on demand.
REGEN_NAMES = {
    'node_modules', '.next', '.nuxt', '.turbo', '.parcel-cache', 'venv', '.venv', '.tox',
    '__pycache__', '.pytest_cache', '.mypy_cache', 'DerivedData',
}
# Everything under these is cache / temp data.
REGEN_ROOTS = [os.path.expanduser(p) for p in [
    '~/Library/Caches', '~/Library/Logs', '~/.cache', '~/.npm', '~/.buildkit-artifact-cache',
    '~/Library/Developer/Xcode/DerivedData', '~/Library/Developer/Xcode/iOS DeviceSupport',
    '~/Library/Developer/Xcode/macOS DeviceSupport', '~/Library/Developer/CoreSimulator/Caches',
    '~/Library/Application Support/Adobe/Common/Media Cache Files',
]] + ['/Library/Caches', '/Library/Logs', '/Library/Updates', '/private/var/folders']
TRASH = os.path.join(HOME, '.Trash')
INBOX_ROOTS = [os.path.join(HOME, 'Downloads'), os.path.join(HOME, 'Desktop')]
# Under ~/Library but still the user's own documents.
USER_DOC_ROOTS = [os.path.join(HOME, 'Library', d) for d in ('CloudStorage', 'Mobile Documents')]
APP_ZONE_ROOTS = ['/Library', '/Applications', '/Users/Shared', '/System', '/opt', '/usr', '/private']
PLUGIN_ROOTS = ['/Library/Audio/Plug-Ins', os.path.join(HOME, 'Library/Audio/Plug-Ins'),
                '/Library/Application Support/Avid/Audio/Plug-Ins']
# How far below each root a folder may be split into separate rows: a folder N levels down
# is listed whole. Keeps a row one sensible unit (a product, a cache, a download) rather than
# arbitrary sub-pieces. The longest matching root wins.
SPLIT_DEPTH = [(r, 1) for r in REGEN_ROOTS + INBOX_ROOTS + [TRASH] if r != '/private/var/folders'] + [(r, 3) for r in PLUGIN_ROOTS] + [
    ('/private/var/folders', 2), ('/opt', 3), ('/usr/local', 3),
    ('/Library', 2), ('/Library/Application Support', 2), ('/Applications', 2), ('/Users/Shared', 2),
] + [(os.path.join(HOME, p), 2) for p in (
    'Library', 'Library/Application Support', 'Library/Containers', 'Library/Group Containers', 'Applications')]
DEEP_SCAN_ROOTS = [HOME, '/Applications', '/Library', '/Users/Shared', '/opt', '/usr/local', '/private/var/folders']

def _under(path, root):
    return path == root or path.startswith(root + os.sep)

def _under_any(path, roots):
    return any(_under(path, r) for r in roots)

def _ext(name):
    return os.path.splitext(name)[1].lower()

def is_user_zone(path):
    """True where loose files are the user's own documents; False where they belong to an app."""
    if _under_any(path, USER_DOC_ROOTS): return True
    if _under(path, HOME):
        if path == HOME: return True
        first = path[len(HOME) + 1:].split(os.sep, 1)[0]
        return not (first.startswith('.') or first in ('Library', 'Applications'))
    return not _under_any(path, APP_ZONE_ROOTS)

def split_depth(path):
    """(levels below the governing root, levels allowed) or None where there is no limit."""
    if _under_any(path, USER_DOC_ROOTS): return None
    best = None
    for root, limit in SPLIT_DEPTH:
        if _under(path, root) and (best is None or len(root) > len(best[0])): best = (root, limit)
    if best is None:
        if not _under(path, HOME) or path == HOME or not path[len(HOME) + 1:].startswith('.'): return None
        best = (HOME, 2)                        # dot-folders in home: ~/.tool/<thing>
    root, limit = best
    return (0 if path == root else path[len(root) + 1:].count(os.sep) + 1), limit

def score_tier(score):
    """2 = obvious delete, 1 = worth a look, 0 = probably keep."""
    return 2 if score >= 75 else 1 if score >= 45 else 0

def score_item(f):
    """How safe this is to delete (0-100). Size is deliberately not part of it — Smart sort
    ranks by tier first, then by size, so the biggest safe deletes come first."""
    path, kind = f['path'], f['kind']
    if kind == 'git': return 0
    if _under(path, TRASH): return 100
    ext = _ext(path)
    days = max(0, (time.time() - f['mtime']) / 86400)
    inbox = _under_any(path, INBOX_ROOTS)
    if ext in PARTIAL_EXTS:
        base = 90 if days >= 1 else 30          # under a day old may still be downloading
    elif kind == 'regen' or _under_any(path, REGEN_ROOTS):
        base = 85 if days >= 14 else 65         # regenerable, but in active use
    elif ext in INSTALLER_EXTS:
        base = 90 if inbox else 70 if is_user_zone(path) else 55
    elif ext in ARCHIVE_EXTS and kind == 'file':
        base = 50 if inbox else 35
        stem = re.sub(r'(\.tar)?\.[^.]+$', '', path)
        if os.path.isdir(stem): base += 25      # already extracted next to it
    elif not is_user_zone(path):
        base = 10                               # app-owned content: only staleness argues for deleting
    elif inbox:
        base = 35
    else:
        base = 20
    if f.get('repeat') and not f.get('group_newest'): base += 25
    if f.get('twin'): base += 25
    # Staleness (0-40): nothing for the first month, full after two years untouched.
    stale = 0 if f.get('unknown') else min(40, max(0, (days - 30) / 700 * 40))
    return min(100, base + stale)

def item_label(f):
    if f.get('repeat'): return '[NEWEST]' if f.get('group_newest') else '[REPEAT]'
    kind = f['kind']
    if kind == 'bundle':
        ext = _ext(f['path'])
        return '[APP]' if ext == '.app' else '[PLUGIN]' if ext in PLUGIN_EXTS else '[BUNDLE]'
    # Rebuildable folders (node_modules, venvs) and real cache folders read the same to the user.
    if kind == 'regen' or (kind == 'dir' and _under_any(f['path'], REGEN_ROOTS)): return '[CACHE]'
    return {'file': '[FILE]', 'dir': '[DIR]', 'git': '[GIT]', 'loose': '[LOOSE]'}[kind]

def format_idle(f):
    if f.get('unknown'): return '?'
    ts = f['mtime']
    days = max(0, (time.time() - ts) / 86400)
    if days < 1: return 'today'
    if days < 60: return f"{days:.0f}d"
    if days < 365: return f"{days / 30.4:.0f}mo"
    return f"{days / 365:.1f}y"

CLOUD_ROOT = os.path.join(HOME, 'Library', 'CloudStorage')
SF_DATALESS = 0x40000000   # online-only cloud folder: listing it would download it

def _entries(path):
    """scandir that gives up quietly on unreadable or stalled (cloud) folders."""
    try:
        with os.scandir(path) as it:
            yield from it
    except OSError:
        return

class Scanner:
    """Sizes whole directory trees, then reports the deepest thing worth acting on:
    big files, bundles (apps, plugins), regenerable folders, and folders that are big
    only in aggregate. What is left over in a folder is reported as one [LOOSE] row."""

    def __init__(self, threshold_mb, hidden):
        self.T = threshold_mb * MB
        self.regen_min = min(self.T, REGEN_MIN_MB * MB)
        self.repeat_min = min(self.T, REPEAT_MIN_MB * MB)
        self.inst_min = min(self.T, INSTALLER_MIN_MB * MB)
        self.hidden = hidden or set()
        self.items, self.repeats = [], defaultdict(list)
        self.count = self.shown = 0
        self.dev = None

    def _tick(self, n):
        self.count += n
        if self.count - self.shown >= 20000:
            self.shown = self.count
            sys.stdout.write(f"\r{BLUE}Scanning...{ENDC} {self.count:,} files"); sys.stdout.flush()

    def _dir_kind(self, name, parent):
        if name == '.git': return 'git'
        if _ext(name) in BUNDLE_EXTS: return 'bundle'
        if name in REGEN_NAMES: return 'regen'
        if name == 'target' and os.path.exists(os.path.join(parent, 'Cargo.toml')): return 'regen'
        return 'dir'

    def _sum(self, path):
        """Total size and last-used time of a tree we will not look inside. If it has executables
        (an app or plugin), last used is when one was last loaded: loading maps the binary, which
        macOS records as an access. Other files' access times are bumped by indexing sweeps, so
        everything else falls back to last modified / arrived."""
        size, used, loaded, n, stack = 0, 0.0, 0.0, 0, [path]
        while stack:
            folder = stack.pop()
            binaries = os.path.basename(folder) == 'MacOS'
            for e in _entries(folder):
                try: st = e.stat(follow_symlinks=False)
                except OSError: continue
                if stat.S_ISDIR(st.st_mode):
                    if st.st_dev == self.dev and not st.st_flags & SF_DATALESS: stack.append(e.path)
                elif stat.S_ISREG(st.st_mode):
                    size += st.st_blocks * 512; n += 1
                    used = max(used, st.st_mtime, st.st_ctime)
                    if binaries: loaded = max(loaded, st.st_atime, st.st_mtime, st.st_birthtime)
        self._tick(n)
        return size, loaded or used

    def _walk(self, path):
        node = {'path': path, 'kind': 'dir', 'size': 0, 'used': 0.0, 'dirs': [], 'files': []}
        n, inbox = 0, path in INBOX_ROOTS
        for e in _entries(path):
            if e.path in self.hidden: continue
            try: st = e.stat(follow_symlinks=False)
            except OSError: continue
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev != self.dev or st.st_flags & SF_DATALESS: continue   # other volume / online-only
                if path == CLOUD_ROOT and e.name.startswith('GoogleDrive'): continue    # streamed over the network; its local cache lives in Application Support
                kind = self._dir_kind(e.name, path)
                if kind == 'dir':
                    child = self._walk(e.path)
                else:
                    size, used = self._sum(e.path)
                    child = {'path': e.path, 'kind': kind, 'size': size, 'used': used}
                node['size'] += child['size']; node['used'] = max(node['used'], child['used'])
                if child['size'] >= self.inst_min: node['dirs'].append(child)
            elif stat.S_ISREG(st.st_mode):
                size = st.st_blocks * 512               # space actually on disk
                used = max(st.st_mtime, st.st_ctime)        # modified, or landed on this disk
                node['size'] += size; node['used'] = max(node['used'], used); n += 1
                if size >= self.repeat_min or (size >= self.inst_min and (inbox or _ext(e.name) in INSTALLER_EXTS | PARTIAL_EXTS)):
                    node['files'].append((e.name, size, used))
        self._tick(n)
        return node

    def _file_listed(self, name, size):
        return size >= self.T or _ext(name) in INSTALLER_EXTS | PARTIAL_EXTS

    def _special_listed(self, c):
        ext = _ext(c['path'])
        if ext in INSTALLER_EXTS | PARTIAL_EXTS: return True
        if ext in PLUGIN_EXTS and c['size'] >= self.inst_min and time.time() - c['used'] >= PLUGIN_STALE_DAYS * 86400:
            return True                         # small, but nothing has loaded it in a year
        return c['size'] >= (self.regen_min if c['kind'] == 'regen' else self.T)

    def _has_parts(self, node):
        """True if something inside this folder gets its own row, so the folder is opened up
        rather than listed whole. Big loose files only count where files are the user's own."""
        if 'parts' not in node:
            user = is_user_zone(node['path'])
            node['parts'] = (
                any(_ext(n) in INSTALLER_EXTS | PARTIAL_EXTS or (user and s >= self.T) for n, s, _ in node['files'])
                or any(self._special_listed(c) if c['kind'] != 'dir' else (c['size'] >= self.T or self._has_parts(c))
                       for c in node['dirs']))
        return node['parts']

    def _add(self, path, size, used, kind):
        self.items.append({'path': path, 'size': size, 'mtime': used, 'kind': kind})

    def _emit_specials(self, node):
        """Inside a folder listed whole, still surface the obvious deletes: installers and regenerable folders."""
        for name, size, used in node['files']:
            if _ext(name) in INSTALLER_EXTS | PARTIAL_EXTS: self._add(os.path.join(node['path'], name), size, used, 'file')
        for c in node['dirs']:
            if c['kind'] == 'dir':
                if self._has_parts(c): self._emit_specials(c)
            elif c['kind'] == 'regen' and c['size'] >= self.regen_min or _ext(c['path']) in INSTALLER_EXTS | PARTIAL_EXTS:
                self._add(c['path'], c['size'], c['used'], c['kind'])

    def _emit(self, node, slack=0):
        path, reported = node['path'], 0
        user, inbox = is_user_zone(path), path in INBOX_ROOTS
        for name, size, used in node['files']:
            item = {'path': os.path.join(path, name), 'size': size, 'mtime': used, 'kind': 'file'}
            # Loose files sitting directly in Downloads/Desktop are listed from 20 MB: that is the clutter.
            if self._file_listed(name, size) or inbox:
                self.items.append(item); reported += size; item['listed'] = True
            if user and self.repeat_min <= size < self.T:
                key = re.sub(r'[_.-]v?\d+|\d{4}[-._]\d{2}[-._]\d{2}|copy|final|\(\d+\)', '', name.lower()).strip()
                self.repeats[(path, key)].append(item)
        for c in node['dirs']:
            if c['kind'] != 'dir':
                if self._special_listed(c):
                    self._add(c['path'], c['size'], c['used'], c['kind']); reported += c['size']
                continue
            # A folder that is ~all of its parent is just a wrapper: stepping into it is free.
            child_slack = slack + (1 if c['size'] >= 0.9 * node['size'] else 0)
            depth = split_depth(c['path'])
            whole = depth is not None and depth[0] - (child_slack if depth[1] > 1 else 0) >= depth[1]
            if not whole and self._has_parts(c):
                self._emit(c, child_slack); reported += c['size']
                continue
            if c['size'] >= self.T:
                self._add(c['path'], c['size'], c['used'], 'dir'); reported += c['size']
            if whole and self._has_parts(c) and not _under_any(c['path'], REGEN_ROOTS + [TRASH]):
                self._emit_specials(c)
        if node['size'] - reported >= self.T:
            self._add(path, node['size'] - reported, node['used'], 'loose')

    def scan(self, root):
        try: self.dev = os.lstat(root).st_dev
        except OSError: return
        self._emit(self._walk(root))

def plugin_last_loaded():
    """Plugin name -> {format: last time a host loaded (or scanned) it}.
    Loading a plugin maps its binary, which is the one read macOS records an access time for."""
    loaded = {}
    for root in PLUGIN_ROOTS:
        for dirpath, dirs, _ in os.walk(root):
            for d in [d for d in dirs if _ext(d) in PLUGIN_EXTS]:
                dirs.remove(d)
                try: t = max((max(st.st_atime, st.st_mtime, st.st_birthtime) for st in (e.stat() for e in os.scandir(os.path.join(dirpath, d, 'Contents', 'MacOS')))), default=0)
                except OSError: continue
                key = re.sub(r'[^a-z0-9]', '', os.path.splitext(d)[0].lower())
                formats = loaded.setdefault(key, {})
                formats[_ext(d)] = max(formats.get(_ext(d), 0), t)
    return loaded

def find_files(directories, threshold_mb, hidden=None):
    print(f"\n{BLUE}Scanning...{ENDC}", end='', flush=True)
    sys.setrecursionlimit(10000)
    scanner = Scanner(threshold_mb, hidden)
    for directory in directories:
        scanner.scan(os.path.abspath(directory))
    items = scanner.items
    for group in scanner.repeats.values():
        if len(group) < 2: continue
        group.sort(key=lambda x: x['mtime'], reverse=True)
        for i, f in enumerate(group):
            f['repeat'] = True; f['group_newest'] = (i == 0)
            if not f.get('listed'): items.append(f)
    # App-owned content (sample libraries, support folders) has no usage signal of its own:
    # hosts read samples without leaving a trace. Borrow the last-loaded time of the plugin the
    # folder is named after (it or a parent folder); otherwise usage is unknown, not "stale".
    content = [f for f in items if f['kind'] in ('file', 'dir', 'loose') and not is_user_zone(f['path'])
               and not _under_any(f['path'], REGEN_ROOTS + [TRASH]) and _ext(f['path']) not in INSTALLER_EXTS | PARTIAL_EXTS]
    plugins = [f for f in items if f['kind'] == 'bundle' and _ext(f['path']) in PLUGIN_EXTS]
    loaded = plugin_last_loaded() if content or plugins else {}
    # A plugin format that sits idle while another format of the same plugin gets loaded is
    # the redundant copy (e.g. the AU of something you only ever open as VST3).
    for f in plugins:
        ext = _ext(f['path'])
        key = re.sub(r'[^a-z0-9]', '', os.path.basename(f['path'])[:-len(ext)].lower())
        others = {e: t for e, t in loaded.get(key, {}).items() if e != ext}
        if not others: continue
        twin = max(others, key=others.get)
        if others[twin] - f['mtime'] >= PLUGIN_STALE_DAYS * 86400:
            f['twin'] = True
            f['note'] = f"{FORMAT_NAMES[twin]} loaded {format_idle({'mtime': others[twin]})}" + ('' if time.time() - others[twin] < 86400 else ' ago')
    for f in content:
        parts = f['path'].split(os.sep)[-3:] if f['kind'] != 'file' else f['path'].split(os.sep)[-4:-1]
        keys = [re.sub(r'[^a-z0-9]', '', p.lower()) for p in reversed(parts)]
        match = next((max(loaded[k].values()) for k in keys if len(k) >= 4 and k in loaded), None)
        if match is None: f['unknown'] = True
        else: f['mtime'] = max(f['mtime'], match)
    for f in items:
        f['mtime'] = min(time.time(), f['mtime'])
        f['score'] = score_item(f)
        f['label'] = item_label(f)
    return items

def show_menu_option(number, name, description, selected):
    pointer = f"{CYAN}➤ " if selected else "  "
    color = CYAN if selected else NC
    print(f"{pointer}{color}{number}. {name:<14}{NC} {description}")

SORT_MODES = [
    ('Smart',  lambda f: (score_tier(f['score']), f['size'])),
    ('Size',   lambda f: f['size']),
    ('Score',  lambda f: f['score']),
    ('Idle',   lambda f: -f['mtime']),
]

def delete_item(f):
    if f['kind'] in ('loose', 'git'): raise OSError('not deletable as a unit')
    if not os.access(os.path.dirname(f['path']), os.W_OK):
        raise PermissionError(f['path'])       # refuse up front rather than empty a folder we can't remove
    if os.path.isdir(f['path']) and not os.path.islink(f['path']): shutil.rmtree(f['path'])
    else: os.remove(f['path'])

def results_view(files):
    if not files: print(f"\n✔ No issues found."); getch(); return
    idx, total_saved = 0, 0
    selected = set()
    sort_idx = 0
    files.sort(key=SORT_MODES[sort_idx][1], reverse=True)
    while True:
        print_big_clean_header()
        visible = os.get_terminal_size().lines - 13  # header ~8 lines + summary 2 lines + footer 3 lines
        visible = max(visible, 5)
        half = visible // 2
        start = max(0, min(idx - half, len(files) - visible))
        end = min(len(files), start + visible)
        term_width = os.get_terminal_size().columns
        obvious = sum(f['size'] for f in files if score_tier(f['score']) == 2 and not f.get('group_newest'))
        likely = sum(f['size'] for f in files if score_tier(f['score']) == 1 and not f.get('group_newest'))
        print(f"{RED}Obvious: {format_size(obvious)}{ENDC}   {YELLOW}Worth a look: {format_size(likely)}{ENDC}")
        print(f"{GRAY}            safe       size   idle{ENDC}")
        for i in range(start, end):
            f = files[i]; path = f['path'].replace(os.path.expanduser('~'), '~')
            if f['kind'] == 'loose': path += '  (everything else in here)'
            if f.get('note'): path += f"  ({f['note']})"
            label = f"{f['label']:<8}"
            score = f['score']
            score_color = (RED, YELLOW, GRAY)[2 - score_tier(score)]
            is_selected = i in selected
            if i == idx:
                marker = f"{PINK}➤ " if not is_selected else f"{YELLOW}◉ "
                color = PINK if not is_selected else YELLOW
            else:
                marker = f"  " if not is_selected else f"{YELLOW}● {ENDC}"
                color = ENDC if not is_selected else YELLOW
            # Visible prefix: "➤ [REPEAT]  999pt    999.99 MB  12mo  │  "
            prefix_len = 2 + len(label) + 7 + 11 + 7 + 5  # marker + label + score + size + idle + " │  "
            max_path = term_width - prefix_len
            if max_path > 0 and len(path) > max_path:
                # Middle-truncate: keep start + end, prioritize the filename
                keep_end = min(len(path) // 2, max_path * 2 // 3)
                keep_start = max_path - keep_end - 1  # 1 for …
                if keep_start < 1: keep_start, keep_end = 1, max_path - 2
                path = path[:keep_start] + '…' + path[-keep_end:]
            print(f"{marker}{color}{label} {score_color}{score:4.0f}pt{ENDC} {color}{format_size(f['size']):>10} {format_idle(f):>6}  │  {path}{ENDC}")
        print(f"\n{BLUE}───────────────────────────────────────────────────────────────────────{ENDC}")
        saved = f"  {GREEN}{BOLD}Saved: {format_size(total_saved)}{ENDC}" if total_saved > 0 else ""
        sel_info = f"  {YELLOW}{len(selected)} selected ({format_size(sum(files[i]['size'] for i in selected))}){ENDC}" if selected else ""
        sort_label = f"  {CYAN}Sort: {SORT_MODES[sort_idx][0]} (T){ENDC}"
        print(f"{GREY}↑ ↓   |   S Select   |   O Open   |   D Delete   |   H Hide   |   Q Back   |   {idx + 1} of {len(files)}{ENDC}{sort_label}{sel_info}{saved}")
        key = getch()
        if key == '\x1b[A': idx = (idx - 1) % len(files)
        elif key == '\x1b[B': idx = (idx + 1) % len(files)
        elif key.lower() == 'q': return
        elif key.lower() == 't':
            sort_idx = (sort_idx + 1) % len(SORT_MODES)
            selected.clear()
            files.sort(key=SORT_MODES[sort_idx][1], reverse=True)
            idx = 0
        elif key.lower() == 's':
            if idx in selected: selected.discard(idx)
            else: selected.add(idx)
        elif key.lower() == 'o': subprocess.run(['open', '-R', files[idx]['path']])
        elif key.lower() == 'h':
            targets = sorted(selected, reverse=True) if selected else [idx]
            count = len(targets)
            print(f"\n{YELLOW}Hide {count} item{'s' if count > 1 else ''} from future results? (y/n){NC} ", end='', flush=True)
            if getch().lower() == 'y':
                add_hidden([files[i]['path'] for i in targets])
                for i in targets:
                    files.pop(i)
                selected.clear()
                idx = min(idx, len(files) - 1) if files else 0
                if not files: return
        elif key.lower() == 'd':
            targets = sorted(selected, reverse=True) if selected else [idx]
            if any(files[i]['kind'] in ('loose', 'git') for i in targets):
                print(f"\n{YELLOW}[LOOSE] and [GIT] rows can't be deleted from here — press O to open the folder. Press any key{NC} ", end='', flush=True)
                getch(); continue
            count = len(targets)
            total_size = sum(files[i]['size'] for i in targets)
            folders = sum(1 for i in targets if files[i]['kind'] != 'file')
            what = f"{count} item{'s' if count > 1 else ''}" + (f", {folders} of them whole folders" if folders and count > 1 else " (a whole folder)" if folders else "")
            print(f"\n{YELLOW}Permanently delete {what} ({format_size(total_size)})? (y/n){NC} ", end='', flush=True)
            if getch().lower() == 'y':
                print(f"y\n{GRAY}Deleting...{NC}", flush=True)   # instant feedback: a big folder can take seconds
                failed, need_admin = 0, []
                for i in targets:  # descending order, so pops don't shift pending indices
                    try:
                        delete_item(files[i])
                        total_saved += files[i]['size']
                        files.pop(i)
                    except PermissionError:
                        need_admin.append(files[i])
                    except OSError:
                        failed += 1
                if need_admin:
                    print(f"\n{YELLOW}{len(need_admin)} item{'s' if len(need_admin) > 1 else ''} in system folders need{'s' if len(need_admin) == 1 else ''} admin rights. Delete with sudo? (y/n){NC} ", end='', flush=True)
                    if getch().lower() == 'y':
                        print()
                        subprocess.run(['sudo', 'rm', '-rf', '--'] + [f['path'] for f in need_admin])
                    for f in need_admin:
                        if os.path.lexists(f['path']): failed += 1
                        else: total_saved += f['size']; files.remove(f)
                selected.clear()
                idx = min(idx, len(files) - 1) if files else 0
                if failed:
                    print(f"\n{YELLOW}{failed} item{'s' if failed > 1 else ''} could not be deleted (kept in list). Press any key{NC} ", end='', flush=True)
                    getch()
                if not files: return

def hidden_files_view():
    while True:
        hidden = sorted(load_hidden())
        print_big_clean_header()
        if not hidden:
            print(f"  {GRAY}No hidden files.{NC}")
            print(f"\n{GRAY}Q Back{NC}")
            getch()
            return
        idx = 0
        while True:
            print_big_clean_header()
            visible = os.get_terminal_size().lines - 11
            visible = max(visible, 5)
            half = visible // 2
            start = max(0, min(idx - half, len(hidden) - visible))
            end = min(len(hidden), start + visible)
            for i in range(start, end):
                path = hidden[i].replace(os.path.expanduser('~'), '~')
                if i == idx:
                    print(f"{PINK}➤ {path}{ENDC}")
                else:
                    print(f"  {path}")
            print(f"\n{BLUE}───────────────────────────────────────────────────────────────────────{ENDC}")
            print(f"{GREY}↑ ↓   |   U Unhide   |   Q Back   |   {idx + 1} of {len(hidden)}{ENDC}")
            key = getch()
            if key == '\x1b[A': idx = (idx - 1) % len(hidden)
            elif key == '\x1b[B': idx = (idx + 1) % len(hidden)
            elif key.lower() == 'q': return
            elif key.lower() == 'u':
                path = hidden[idx]
                short = path.replace(os.path.expanduser('~'), '~')
                print(f"\n{YELLOW}Unhide {short}? (y/n){NC} ", end='', flush=True)
                if getch().lower() == 'y':
                    remove_hidden(path)
                    hidden = sorted(load_hidden())
                    if not hidden: return
                    idx = min(idx, len(hidden) - 1)

def big_clean_submenu():
    global THRESHOLD_MB
    idx = 0
    while True:
        hidden = load_hidden()
        hidden_desc = f"Manage hidden paths ({len(hidden)} hidden)" if hidden else "Manage hidden paths (none)"
        options = [
            ("Quick Scan", "Downloads, Desktop, Movies, Documents, Caches, Trash"),
            ("Current Dir", "Scan current working directory"),
            ("Deep Scan", "Everything: home, /Library, /Applications, /Users/Shared, temp"),
            ("Threshold", f"Set minimum size ({THRESHOLD_MB} MB)"),
            ("Hidden Files", hidden_desc),
        ]
        print_big_clean_header()
        for i, (name, desc) in enumerate(options):
            show_menu_option(i + 1, name, desc, i == idx)
        print(f"\n{GRAY}↑↓   |   Enter   |   Q Back{NC}")
        key = getch()
        if key == '\x1b[A': idx = (idx - 1) % len(options)
        elif key == '\x1b[B': idx = (idx + 1) % len(options)
        elif key.lower() == 'q': return
        elif key in ('\r', '\n'):
            if idx == 3:
                print_big_clean_header(); sys.stdout.write(f"{YELLOW}New threshold (MB): {NC}"); sys.stdout.flush()
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, termios.tcgetattr(sys.stdin.fileno()))
                try: line = sys.stdin.readline(); THRESHOLD_MB = int(line.strip()); save_config()
                except: pass
                continue
            elif idx == 4:
                hidden_files_view()
                continue
            hidden = load_hidden()
            if idx == 0:
                quick_dirs = [os.path.expanduser(p) for p in [
                    '~/Downloads', '~/Desktop', '~/Movies', '~/Documents',
                    '~/Library/Caches', '~/.Trash',
                    '~/Library/Application Support/Adobe/Common/Media Cache Files',
                ]]
                results_view(find_files(quick_dirs, THRESHOLD_MB, hidden=hidden))
            elif idx == 1:
                results_view(find_files(['.'], THRESHOLD_MB, hidden=hidden))
            else:
                results_view(find_files(DEEP_SCAN_ROOTS, THRESHOLD_MB, hidden=hidden))

# ============================================================================
# MEMORY HOGS — find and kill heavy / forgotten processes
# ============================================================================
import signal
import getpass

# Never offer to kill these — killing them can hang or crash the session/OS.
PROTECTED_NAMES = {
    'WindowServer', 'kernel_task', 'launchd', 'loginwindow', 'Finder',
    'Dock', 'SystemUIServer', 'coreaudiod', 'cfprefsd', 'distnoted',
    'mds', 'mds_stores', 'mdworker', 'mdworker_shared', 'mdsync',
    'SkyLight', 'AppleNeuralEngine', 'hidd', 'powerd', 'bluetoothd',
    'Terminal', 'iTerm2', 'iTerm', 'ghostty', 'kitty', 'alacritty', 'WezTerm',
    'tmux', 'tmux: server', 'sshd', 'zsh', 'bash', 'python3', 'Python',
    'sketchybar', 'yabai',
}

# Browser processes whose many helpers get rolled into one grouped row.
BROWSER_PARENTS = {
    'Brave Browser': 'Brave Browser',
    'Google Chrome': 'Google Chrome',
    'Safari': 'Safari',
    'firefox': 'firefox',
    'Arc': 'Arc',
    'Microsoft Edge': 'Microsoft Edge',
}
BROWSER_HELPER_HINT = 'Helper'

# Dev-server / local-host process hints (matched against the full command).
DEV_HINTS = [
    'node', 'vite', 'webpack', 'next', 'nuxt', 'npm', 'pnpm', 'yarn', 'bun',
    'deno', 'http.server', 'flask', 'gunicorn', 'uvicorn', 'rails', 'puma',
    'php -S', 'ngrok', 'webpack-dev-server', 'ng serve', 'astro', 'remix',
    'esbuild', 'rollup', 'parcel', 'jekyll', 'hugo', 'streamlit',
]

def print_memory_header():
    os.system('clear')
    print(fr"""{GREEN}
  __  __ _____ __  __  ___  ______   __  _   _  ___   ____ ____
 |  \/  | ____|  \/  |/ _ \|  _ \ \ / / | | | |/ _ \ / ___/ ___|
 | |\/| |  _| | |\/| | | | | |_) \ V /  | |_| | | | | |  _\___ \
 | |  | | |___| |  | | |_| |  _ < | |   |  _  | |_| | |_| |___) |
 |_|  |_|_____|_|  |_|\___/|_| \_\|_|   |_| |_|\___/ \____|____/
{NC}         {GREEN}Find and kill heavy / forgotten processes.{NC}
""")

def current_user():
    try: return getpass.getuser()
    except: return os.environ.get('USER', '')

def friendly_name(command, comm):
    """Best-effort human name for a process from its full command string."""
    # 1) Prefer the deepest .app bundle name (e.g. "Google Chrome Helper" -> "Google Chrome").
    apps = re.findall(r'/([^/]+)\.app/', command)
    if apps:
        return apps[0]
    # 2) Framework/XPC services and other bundles -> use the bundle basename without extension.
    m = re.search(r'/([^/]+)\.(?:framework|xpc|bundle|appex)/', command)
    if m:
        return m.group(1)
    # 3) Otherwise the basename of the executable path (strip leading args).
    exe = command.split()[0] if command.split() else comm
    base = os.path.basename(exe)
    # A bare truncated comm (e.g. "coreau", "bi") is worse than the real basename.
    if base and base not in ('', '/'):
        return base
    return comm or '?'

def memory_pressure_summary():
    """Return a short human-readable memory / swap status line."""
    lines = []
    try:
        total_bytes = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize']).strip())
    except:
        total_bytes = 0
    try:
        out = subprocess.check_output(['vm_stat'], text=True)
        page_size = 4096
        m = re.search(r'page size of (\d+)', out)
        if m: page_size = int(m.group(1))
        stats = {}
        for line in out.splitlines():
            mm = re.match(r'"?([\w\s]+?)"?:\s+([\d.]+)\.?', line)
            if mm: stats[mm.group(1).strip()] = int(float(mm.group(2)))
        free = (stats.get('Pages free', 0) + stats.get('Pages inactive', 0)) * page_size
        wired = stats.get('Pages wired down', 0) * page_size
        compressed = stats.get('Pages occupied by compressor', 0) * page_size
        if total_bytes:
            lines.append(f"Total RAM: {format_size(total_bytes)}   "
                         f"Free-ish: {format_size(free)}   "
                         f"Wired: {format_size(wired)}   "
                         f"Compressed: {format_size(compressed)}")
    except Exception:
        pass
    try:
        # Current swap usage — the real tell for "out of memory" freezes.
        swap = subprocess.check_output(['sysctl', '-n', 'vm.swapusage'], text=True).strip()
        lines.append(f"Swap: {swap}")
    except Exception:
        pass
    try:
        # macOS's own pressure verdict.
        mp = subprocess.check_output(['memory_pressure', '-Q'], text=True, stderr=subprocess.DEVNULL).strip()
        mm = re.search(r'System-wide memory free percentage:\s*(\d+)%', mp)
        if mm: lines.append(f"System memory free: {mm.group(1)}%")
    except Exception:
        pass
    return lines

def scan_processes(group_browsers=True):
    """Return a list of process dicts sorted by memory. Browsers optionally grouped."""
    user = current_user()
    procs = []
    try:
        # pid, %cpu, rss(KB), user, elapsed-time, full command.
        # NOTE: no comm= — ps truncates comm to 15 chars AND glues it to command,
        # which corrupts the executable path. The full command gives the real path.
        out = subprocess.check_output(
            ['ps', '-axo', 'pid=,%cpu=,rss=,user=,etime=,command='],
            text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    self_pid = os.getpid()
    ppid_self = os.getppid()
    for line in out.splitlines():
        parts = line.split(None, 5)
        if len(parts) < 6: continue
        try:
            pid = int(parts[0]); cpu = float(parts[1]); rss_kb = int(parts[2])
        except ValueError:
            continue
        puser = parts[3]; etime = parts[4]
        command = parts[5]
        # Short name = basename of the (untruncated) executable path.
        comm = os.path.basename(command.split()[0]) if command.split() else command
        friendly = friendly_name(command, comm)
        procs.append({
            'pid': pid, 'cpu': cpu, 'rss': rss_kb * 1024, 'user': puser,
            'etime': etime, 'command': command, 'comm': comm, 'friendly': friendly,
        })
    # Determine killability.
    def killable(p):
        if p['pid'] < 500: return False
        if p['pid'] in (self_pid, ppid_self): return False
        if p['user'] not in (user, ''): return False  # only our own procs
        if p['comm'] in PROTECTED_NAMES or p['friendly'] in PROTECTED_NAMES: return False
        return True

    if group_browsers:
        grouped = {}
        singles = []
        for p in procs:
            parent = None
            for key, label in BROWSER_PARENTS.items():
                # Only group genuine browser processes: the friendly name is exactly
                # the browser (resolved from its .app bundle), or the command runs out
                # of that browser's .app bundle. A bare substring match wrongly sweeps
                # in unrelated XPC helpers (e.g. SafariPlatformSupport) for apps that
                # aren't even running.
                if p['friendly'] == key or f'/{key}.app/' in p['command']:
                    parent = label; break
            if parent:
                g = grouped.setdefault(parent, {
                    'friendly': parent, 'comm': parent, 'rss': 0, 'cpu': 0.0,
                    'pids': [], 'user': p['user'], 'etime': p['etime'],
                    'command': parent, 'is_group': True,
                })
                g['rss'] += p['rss']; g['cpu'] += p['cpu']; g['pids'].append(p['pid'])
            else:
                p['pids'] = [p['pid']]; p['is_group'] = False
                singles.append(p)
        result = list(grouped.values()) + singles
        for g in grouped.values():
            g['killable'] = all(pid >= 500 for pid in g['pids']) and g['user'] in (user, '')
        for s in singles:
            s['killable'] = killable(s)
    else:
        result = procs
        for p in result:
            p['pids'] = [p['pid']]; p['is_group'] = False; p['killable'] = killable(p)

    result.sort(key=lambda x: x['rss'], reverse=True)
    return result

def scan_dev_servers():
    """Return dev-server processes that are LISTENING on a TCP port."""
    user = current_user()
    self_pid = os.getpid()
    listeners = {}  # pid -> set of ports
    try:
        out = subprocess.check_output(
            ['lsof', '-nP', '-iTCP', '-sTCP:LISTEN'],
            text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    for line in out.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 9: continue
        try: pid = int(cols[1])
        except ValueError: continue
        addr = cols[-2] if cols[-1] == '(LISTEN)' else cols[-1]
        pm = re.search(r':(\d+)$', addr)
        if pm: listeners.setdefault(pid, set()).add(pm.group(1))
    if not listeners: return []
    servers = []
    for p in scan_processes(group_browsers=False):
        if p['pid'] not in listeners: continue
        cmd = p['command']
        if not any(h in cmd for h in DEV_HINTS): continue
        cwd = ''
        try:
            cwd_out = subprocess.check_output(
                ['lsof', '-a', '-p', str(p['pid']), '-d', 'cwd', '-Fn'],
                text=True, stderr=subprocess.DEVNULL)
            for l in cwd_out.splitlines():
                if l.startswith('n'): cwd = l[1:]; break
        except Exception:
            pass
        p['ports'] = sorted(listeners[p['pid']], key=lambda x: int(x))
        p['cwd'] = cwd
        p['killable'] = p['pid'] not in (self_pid, os.getppid()) and p['user'] in (user, '')
        servers.append(p)
    servers.sort(key=lambda x: int(x['ports'][0]) if x['ports'] else 0)
    return servers

def kill_pids(pids, label):
    """SIGTERM the pids; if any survive after a grace period, offer SIGKILL. Returns True if all gone."""
    for pid in pids:
        try: os.kill(pid, signal.SIGTERM)
        except ProcessLookupError: pass
        except PermissionError: pass
    time.sleep(2)
    survivors = []
    for pid in pids:
        try: os.kill(pid, 0); survivors.append(pid)
        except OSError: pass
    if not survivors:
        return True
    print(f"\n{YELLOW}{len(survivors)} process(es) of {label} ignored SIGTERM. Force-kill (SIGKILL)? (y/n){NC} ",
          end='', flush=True)
    if getch().lower() == 'y':
        for pid in survivors:
            try: os.kill(pid, signal.SIGKILL)
            except OSError: pass
        return True
    return False

def process_results_view(procs, mode):
    """Interactive kill view. mode: 'hogs' or 'dev'."""
    if not procs:
        print(f"\n✔ Nothing found."); getch(); return
    idx = 0
    selected = set()
    while True:
        print_memory_header()
        if mode == 'hogs':
            for l in memory_pressure_summary():
                print(f"  {GRAY}{l}{NC}")
            print()
        visible = os.get_terminal_size().lines - (18 if mode == 'hogs' else 13)
        visible = max(visible, 5)
        half = visible // 2
        start = max(0, min(idx - half, len(procs) - visible))
        end = min(len(procs), start + visible)
        term_width = os.get_terminal_size().columns

        # Column layout (widths shared by header + rows so they line up).
        NAME_W, SIZE_W, CPU_W, PROC_W = 26, 10, 8, 6
        if mode == 'hogs':
            header = (f"  {BOLD}{'PROCESS':<{NAME_W}} {'MEMORY':>{SIZE_W}}  {'CPU':>{CPU_W}}  "
                      f"{'PROCS':>{PROC_W}}{NC}")
        else:
            header = (f"  {BOLD}{'PORT':<8} {'PROCESS':<12} {'MEMORY':>{SIZE_W}}  {'DIRECTORY'}{NC}")
        print(header)
        print(f"{BLUE}{'─' * min(term_width, 90)}{ENDC}")

        for i in range(start, end):
            p = procs[i]
            is_selected = i in selected
            can_kill = p.get('killable', False)
            if i == idx:
                marker = f"{PINK}➤ " if not is_selected else f"{YELLOW}◉ "
                color = PINK if not is_selected else YELLOW
            else:
                marker = "  " if not is_selected else f"{YELLOW}● {ENDC}"
                color = ENDC if not is_selected else YELLOW
            rss = format_size(p['rss'])
            lock = f"  {GRAY}🔒{ENDC}" if not can_kill else ""
            if mode == 'hogs':
                grp = f"×{len(p['pids'])}" if p.get('is_group') and len(p['pids']) > 1 else ""
                name = p['friendly']
                if len(name) > NAME_W: name = name[:NAME_W - 1] + '…'
                print(f"{marker}{color}{name:<{NAME_W}} {rss:>{SIZE_W}}  "
                      f"{p['cpu']:>{CPU_W - 2}.1f}%  {GRAY}{grp:>{PROC_W}}{ENDC}{lock}")
            else:
                ports = ','.join(p.get('ports', [])) or '?'
                cwd = p.get('cwd', '').replace(os.path.expanduser('~'), '~')
                name = p['friendly']
                if len(name) > 12: name = name[:11] + '…'
                prefix_len = 2 + 8 + 13 + SIZE_W + 4
                max_cwd = max(10, term_width - prefix_len)
                if len(cwd) > max_cwd:
                    cwd = '…' + cwd[-(max_cwd - 1):]
                print(f"{marker}{color}:{ports:<7} {name:<12} {rss:>{SIZE_W}}{ENDC}  "
                      f"{GRAY}{cwd}{ENDC}{lock}")
        print(f"\n{BLUE}{'─' * min(term_width, 90)}{ENDC}")
        sel_info = (f"  {YELLOW}{len(selected)} selected ({format_size(sum(procs[i]['rss'] for i in selected))}){ENDC}"
                    if selected else "")
        print(f"{GREY}↑ ↓   |   S Select   |   K Kill   |   O Activity Monitor   |   Q Back   |   "
              f"{idx + 1} of {len(procs)}{ENDC}{sel_info}")
        key = getch()
        if key == '\x1b[A': idx = (idx - 1) % len(procs)
        elif key == '\x1b[B': idx = (idx + 1) % len(procs)
        elif key.lower() == 'q': return
        elif key.lower() == 's':
            if not procs[idx].get('killable', False): continue
            if idx in selected: selected.discard(idx)
            else: selected.add(idx)
        elif key.lower() == 'o':
            subprocess.run(['open', '-a', 'Activity Monitor'])
        elif key.lower() == 'k':
            targets = sorted(selected) if selected else [idx]
            targets = [i for i in targets if procs[i].get('killable', False)]
            if not targets:
                print(f"\n{GRAY}Nothing killable selected (protected process).{NC} ", end='', flush=True)
                getch(); continue
            count = len(targets)
            total_rss = sum(procs[i]['rss'] for i in targets)
            names = ', '.join(procs[i]['friendly'] for i in targets[:3]) + ('…' if count > 3 else '')
            print(f"\n{YELLOW}Kill {count} process group(s) — {names} ({format_size(total_rss)})? (y/n){NC} ",
                  end='', flush=True)
            if getch().lower() != 'y': continue
            for i in sorted(targets, reverse=True):
                p = procs[i]
                if kill_pids(p['pids'], p['friendly']):
                    procs.pop(i)
            selected.clear()
            idx = min(idx, len(procs) - 1) if procs else 0
            if not procs: return

def memory_hogs_submenu():
    idx = 0
    options = [
        ("Resource Hogs", "Biggest RAM / CPU consumers right now"),
        ("Dev Servers", "Local-host servers listening on a port"),
        ("Mem Pressure", "macOS RAM / swap health readout"),
    ]
    while True:
        print_memory_header()
        for i, (name, desc) in enumerate(options):
            show_menu_option(i + 1, name, desc, i == idx)
        print(f"\n{GRAY}↑↓   |   Enter   |   Q Back{NC}")
        key = getch()
        if key == '\x1b[A': idx = (idx - 1) % len(options)
        elif key == '\x1b[B': idx = (idx + 1) % len(options)
        elif key.lower() == 'q': return
        elif key in ('\r', '\n'):
            if idx == 0:
                print(f"\n{BLUE}Scanning processes...{ENDC}")
                process_results_view(scan_processes(group_browsers=True), 'hogs')
            elif idx == 1:
                print(f"\n{BLUE}Scanning listening ports...{ENDC}")
                process_results_view(scan_dev_servers(), 'dev')
            else:
                print_memory_header()
                lines = memory_pressure_summary()
                if not lines:
                    print(f"  {GRAY}Could not read memory stats.{NC}")
                for l in lines:
                    print(f"  {CYAN}{l}{NC}")
                print(f"\n{GRAY}Q Back{NC}")
                while getch().lower() != 'q': pass

def main():
    load_config()
    options = [
        ("Mole", "Automatic system cleanup"),
        ("Big Clean", "Find and remove oversized files"),
        ("Memory Hogs", "Find and kill heavy / forgotten processes"),
    ]
    idx = 0
    while True:
        print_main_header()
        for i, (name, desc) in enumerate(options):
            show_menu_option(i + 1, name, desc, i == idx)
        print(f"\n{GRAY}↑↓   |   Enter   |   Q Quit{NC}")
        key = getch()
        if key == '\x1b[A': idx = (idx - 1) % len(options)
        elif key == '\x1b[B': idx = (idx + 1) % len(options)
        elif key.lower() == 'q': sys.exit()
        elif key in ('\r', '\n'):
            if idx == 0: os.system(MOLE_PATH)
            elif idx == 1: big_clean_submenu()
            else: memory_hogs_submenu()

if __name__ == "__main__":
    main()
