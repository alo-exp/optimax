"""Containment-checked file publication for Optimax scripts."""
import os
from pathlib import Path
import stat
import tempfile


def contained_path(path, root, *, follow_leaf=True):
    """Resolve a write destination against an explicitly authorized directory.

    For operations on the directory entry itself (rename/replacement), still
    check the parent but do not follow the leaf at publication time.
    """
    path = Path(path)
    try:
        resolved = path.resolve() if follow_leaf or path.name == ".." else path.parent.resolve() / path.name
        boundary = Path(root).resolve()
    except RuntimeError as exc:  # pathlib reports symlink loops as RuntimeError on Python 3.9.
        raise OSError("cannot resolve write destination {}: {}".format(path, exc)) from exc
    try:
        resolved.relative_to(boundary)
    except ValueError:
        raise PermissionError("{} resolves outside its authorized root {}; refusing to write".format(path, root)) from None
    return resolved


def preserve_bom(text, original):
    """Restore the UTF-8 signature stripped while decoding an existing file."""
    return "\ufeff" + text if original is not None and original.startswith(b"\xef\xbb\xbf") else text


def atomic_write(path, text, *, root, mode=0o600, private_dir=False,
                 preserve_mode=False, follow_leaf=True, check_target=None, sync_directory=False):
    """Write text or bytes atomically, preserving authorized symlinks by default."""
    # Pin the root and destination before staging. Replace a directory entry,
    # never follow a symlink substituted for the leaf during staging.
    root = Path(root).resolve()
    target = contained_path(path, root, follow_leaf=follow_leaf)
    data = text if isinstance(text, (bytes, bytearray)) else text.encode("utf-8", "surrogateescape")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700 if private_dir else 0o777)
    if preserve_mode:
        try:
            mode = stat.S_IMODE(target.stat().st_mode)
        except OSError:
            pass
    fd, temporary = tempfile.mkstemp(prefix="." + target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        if check_target is not None:
            check_target(target)
        if contained_path(target, root, follow_leaf=False) != target:
            raise PermissionError("write destination directory changed: {}".format(target))
        os.replace(temporary, str(target))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    if sync_directory and os.name != "nt":
        try:
            directory = os.open(str(target.parent), os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass


def backup_file(source, destination, *, root, source_root=None):
    """Back up bytes between authorized roots, without following the backup leaf."""
    source = contained_path(source, root if source_root is None else source_root)
    atomic_write(destination, source.read_bytes(), root=root, follow_leaf=False)


def replace_contained(source, destination, *, root):
    """Rename entries without following either leaf, checking both destinations."""
    source = contained_path(source, root, follow_leaf=False)
    destination = contained_path(destination, root, follow_leaf=False)
    os.replace(source, destination)


def open_append(path, *, root):
    """Open a contained append-only destination for logging or locking."""
    target = contained_path(path, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    return open(target, "a+b")
