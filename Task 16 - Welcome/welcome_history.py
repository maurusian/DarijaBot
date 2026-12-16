"""Persistent T16 history. Importing this module never contacts Wikipedia."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


CHECKPOINT_FORMAT = '%Y-%m-%d %H:%M:%S'


def checkpoint_start(folder, runtime, end):
    path = runtime / 'last_run.txt'
    if not path.exists():
        path = folder / 'last_run.txt'
    try:
        value = path.read_text(encoding='utf-8-sig').strip()
    except (FileNotFoundError, UnicodeDecodeError):
        value = ''
    for fmt in (CHECKPOINT_FORMAT, '%Y-%m-%d %H:%M'):
        try:
            start = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if start <= end:
            return max(start, end - timedelta(hours=24))
    print(f'No valid T16 checkpoint at {path}. Looking back 24 hours.')
    return end - timedelta(hours=24)


def save_checkpoint(runtime, end):
    runtime.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=runtime, delete=False, mode='w', encoding='utf-8') as out:
        temporary = Path(out.name)
        out.write(end.astimezone(timezone.utc).strftime(CHECKPOINT_FORMAT))
    temporary.replace(runtime / 'last_run.txt')


def runtime_dir():
    home = Path.home()
    base = home if home == Path('/data/project/darijabot') else home / '.local/share/darijabot'
    return Path(os.environ.get('DARIJABOT_T16_DIR', base / 'runtime/T16'))


def key(name):
    return name.replace('_', ' ').strip()


def read_names(path):
    with path.open(encoding='utf-8-sig') as source:
        return {key(line) for line in source if line.strip()}


class WelcomeHistory:
    def __init__(self, folder, runtime):
        runtime.mkdir(parents=True, exist_ok=True)
        self.path = runtime / 'save_users.txt'
        seed = folder / 'save_users_initial.txt'
        legacy = folder / 'save_users.txt'
        self.names = read_names(seed)
        if legacy.exists():
            self.names.update(read_names(legacy))
        existing = read_names(self.path) if self.path.exists() else set()
        missing = self.names - existing
        if self.path.exists() and self.path.stat().st_size:
            with self.path.open('rb+') as out:
                out.seek(-1, os.SEEK_END)
                if out.read(1) != b'\n':
                    out.write(b'\n')
        if missing or not self.path.exists():
            with self.path.open('a', encoding='utf-8') as out:
                for name in sorted(missing):
                    out.write(name + '\n')
        self.names.update(existing)

    def __contains__(self, name):
        return key(name) in self.names

    def record(self, name):
        if name in self:
            return
        with self.path.open('a', encoding='utf-8') as out:
            out.write(key(name) + '\n')
        self.names.add(key(name))
