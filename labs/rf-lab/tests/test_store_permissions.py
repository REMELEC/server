import os
import stat

from rf_lab.store import LocalStore


def test_store_creates_private_paths_but_does_not_modify_existing_permissions(tmp_path):
    parent = tmp_path / "existing"
    parent.mkdir(mode=0o755)
    database = parent / "new" / "nested" / "sessions.sqlite3"
    old_umask = os.umask(0)
    try:
        store = LocalStore(database)
        store.close()
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE((parent / "new").stat().st_mode) == 0o700
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(parent.stat().st_mode) == 0o755
    database.chmod(0o644)
    store = LocalStore(database)
    store.close()
    assert stat.S_IMODE(database.stat().st_mode) == 0o644
    memory = LocalStore(":memory:")
    memory.close()
