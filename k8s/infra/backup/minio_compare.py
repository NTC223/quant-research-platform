import sys

EXPORT = "/export"
IGNORED = ("/export/.minio.sys", "/export/.velero")


def _user(path):
    return path.startswith(EXPORT + "/") and not any(path == p or path.startswith(p + "/") for p in IGNORED)


def _parse_restored(lines):
    files, dirs = {}, set()
    for line in lines:
        line = line.rstrip("\n")
        if not line:
            continue
        size, rest = line.split(" ", 1)
        kind, path = (("directory", rest[len("directory "):]) if rest.startswith("directory ")
                      else (rest.rsplit(" /", 1)[0], "/" + rest.rsplit(" /", 1)[1]))
        if not _user(path):
            continue
        if kind == "directory":
            dirs.add(path)
        else:
            files[path] = int(size)
    return files, dirs


def _parse_live(lines):
    entries = {}
    for line in lines:
        line = line.rstrip("\n")
        if not line:
            continue
        size, mtime, path = line.split("\t", 2)
        if _user(path):
            entries[path] = (int(size), int(mtime))
    paths = sorted(entries)
    leaves = {p for i, p in enumerate(paths) if not (i + 1 < len(paths) and paths[i + 1].startswith(p + "/"))}
    return {p: entries[p] for p in leaves}


def compare(restored_lines, live_lines, start):
    files, dirs = _parse_restored(restored_lines)
    live = _parse_live(live_lines)
    matched, deleted, new, missing, changed = 0, [], [], [], []
    for path, size in files.items():
        if path not in live:
            deleted.append(path)
        elif live[path][0] == size:
            matched += 1
        elif live[path][1] >= start:
            new.append(path)
        else:
            changed.append(path)
    for path, (size, mtime) in live.items():
        if path in files or path in dirs:
            continue
        (new if mtime >= start else missing).append(path)
    ok = not missing and not changed
    msg = (f"{matched} file khớp, {len(deleted)} xoá sau backup, {len(new)} mới/ghi đè sau backup, "
           f"{len(missing)} THIẾU, {len(changed)} SAI KÍCH THƯỚC")
    if not ok:
        msg += " -- vd: " + ", ".join((missing + changed)[:3])
    return ok, msg


def main(argv):
    restored, live, start = argv[1], argv[2], int(argv[3])
    with open(restored) as r, open(live) as l:
        ok, msg = compare(r.readlines(), l.readlines(), start)
    print(("PASS " if ok else "FAIL ") + msg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
