"""Validated, atomic record storage with daily and monthly recovery snapshots."""
import hashlib
import json
import os
import tempfile
import contextlib
from datetime import date, timedelta
from pathlib import Path


def validate(records):
    if not isinstance(records, list) or not records:
        raise ValueError('Records must be a non-empty list; refusing to overwrite history')
    keys = set()
    for record in records:
        if not isinstance(record, dict) or 'gachaTs' not in record or 'pos' not in record:
            raise ValueError('Record lacks gachaTs/pos')
        int(record['gachaTs'])
        key = (record['gachaTs'], record['pos'])
        if key in keys:
            raise ValueError('Duplicate record identity')
        keys.add(key)
    return records


def load(path):
    path = Path(path)
    if not path.exists():
        if (path.parent / 'backups').exists():
            raise ValueError('History missing while backups exist; restore before fetching')
        return []
    return validate(json.loads(path.read_text(encoding='utf-8')))


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if Path(temporary).read_bytes() != data:
            raise IOError('Temporary file verification failed')
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextlib.contextmanager
def locked(path):
    if os.name == "nt":
        # Windows releases this advisory lock even if the process crashes.
        import msvcrt
        with open(str(path) + '.lock', 'a+b') as stream:
            stream.seek(0, 2)
            if stream.tell() == 0:
                stream.write(b'0')
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl
    with open(str(path) + '.lock', 'a+b') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def verify_backup(path):
    path = Path(path)
    data = path.read_bytes()
    expected = path.with_suffix('.sha256').read_text(encoding='ascii').strip()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Backup checksum mismatch: {path}')
    validate(json.loads(data))
    return data


def snapshot(path, data, today):
    root = Path(path).parent / 'backups'
    for folder, stamp in [('daily', today.isoformat()), ('monthly', today.strftime('%Y-%m'))]:
        target = root / folder / (stamp + '.json')
        if target.exists():
            verify_backup(target)
        else:
            # Publish the checksum first; interruption never publishes unchecked JSON.
            atomic_write(target.with_suffix('.sha256'), hashlib.sha256(data).hexdigest().encode('ascii'))
            atomic_write(target, data)
            verify_backup(target)


def save(path, incoming, merge, today=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    today = today or date.today()
    validate(incoming)
    with locked(path):
        existing = load(path)
        merged = validate(merge(existing, incoming))
        indexed = {(r['gachaTs'], r['pos']): r for r in merged}
        if any(indexed.get((r['gachaTs'], r['pos'])) != r for r in existing):
            raise ValueError('Merge lost or changed historical records')
        data = json.dumps(merged, ensure_ascii=False, indent=2).encode('utf-8')
        if validate(json.loads(data)) != merged:
            raise ValueError('JSON round-trip failed')
        snapshot(path, path.read_bytes() if existing else data, today)
        atomic_write(path, data)
        # Prune only verified daily snapshots, after successful replacement.
        for old in (path.parent / 'backups' / 'daily').glob('*.json'):
            stamp = date.fromisoformat(old.stem)
            if stamp < today - timedelta(days=29):
                verify_backup(old)
                old.unlink()
                old.with_suffix('.sha256').unlink()
        return existing, merged


def restore(backup, destination):
    """Restore into a NEW path for review; never overwrite production history."""
    data = verify_backup(backup)
    with open(destination, 'xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if Path(destination).read_bytes() != data:
        raise IOError('Restored bytes differ')
