"""Local Markdown task store. Python 3.10+, standard library only."""
import argparse
import json
import os
import re
import secrets
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(os.getenv("TASK_MEMORY_HOME") or Path.home() / ".task-memory")
ACTIVE, DONE = ROOT / "进行中", ROOT / "已完成"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(content, encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load(path):
    head, body = path.read_text(encoding="utf8").split("\n", 1)
    return json.loads(head[5:-4]), body


def save(path, meta, body):
    head = json.dumps(meta, ensure_ascii=False).replace("--", r"\u002d\u002d")
    atomic(path, f"<!-- {head} -->\n{body}")


def index():
    rows = ["# Task Memory"]
    for folder in (ACTIVE, DONE):
        rows.append("\n## " + folder.name)
        for path in sorted(folder.glob("T*.md")):
            m, _ = load(path)
            rows.append(f"- [{path.stem} {m['name']}]({folder.name}/{path.name}) "
                        f"{m['updated']} · {m['summary']}")
    atomic(ROOT / "INDEX.md", "\n".join(rows) + "\n")


def pending():
    """List active tasks without acquiring write permissions or reading archives."""
    try:
        paths = sorted(p for p in ACTIVE.iterdir() if re.fullmatch(r"T[0-9]{3,}\.md", p.name))
    except FileNotFoundError:
        paths = []
    if not paths:
        print(f"没有进行中的任务（{ACTIVE}）。可回到原对话发送「交接」。")
    for path in paths:
        with path.open(encoding="utf8") as f:
            meta = json.loads(f.readline().rstrip()[5:-4])
        print(path.stem, meta["name"], meta["updated"], meta["summary"], sep="\t")


def run(a):
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    cmd = a.action
    if cmd in ("list", "done"):
        for p in sorted((DONE if cmd == "done" else ACTIVE).glob("T*.md")):
            m, _ = load(p)
            print(p.stem, m["name"], m["updated"], m["summary"])
        return
    if cmd == "new":
        require(a.name and a.name.strip(), "缺少名称")
        counter = ROOT / ".counter"
        last = max([int(counter.read_text()) if counter.exists() else 0] +
                   [int(p.stem[1:]) for f in (ACTIVE, DONE) for p in f.glob("T*.md")])
        atomic(counter, str(last + 1))
        a.id = f"T{last+1:03}"
    require(re.fullmatch("T[0-9]{3,}", a.id or ""), "任务编号无效")
    p = ACTIVE / (a.id + ".md")
    q = DONE / p.name
    if cmd == "new":
        m = dict(name=a.name, created=now, version=0, windows={}, summary="待交接")
        body = "# " + a.id + "\n"
    else:
        source = q if cmd in ("restore", "history") else p
        require(source.is_file(), "任务不存在或状态已改变，请重新列出")
        m, body = load(source)
    if cmd in ("show", "history"):
        print(source.read_text(encoding="utf8"))
        return
    if cmd == "restore":
        require(not p.exists(), "编号冲突")
        q.replace(p)
    elif cmd in ("new", "join"):
        key = secrets.token_hex(6)
        m["windows"][key] = dict(role=a.role or ("主控" if cmd == "new" else "协作"),
                                 updated=now)
        print("window", key)
    else:
        require(a.version == m["version"], "版本已变化，请重新读取并合并")
        require(a.window in m["windows"], "窗口已失效，请重新接管")
        w = m["windows"][a.window]
        require(w["role"] != "只读", "只读窗口")
        if cmd == "update":
            data = a.input.read_text(encoding="utf-8-sig").strip() if a.input else ""
            require(data and "<!-- tm:" not in data, "内容为空或含保留标记")
            marker = f"<!-- tm:{a.window} -->"
            section = f"{marker}\n## {w['role']} · {a.window}\n{data}\n"
            if marker in body:
                before, tail = body.split(marker, 1)
                _, sep, after = tail.partition("<!-- tm:")
                body = before + section + sep + after
            else:
                body += section
            w["updated"] = now
            if a.summary:
                m["summary"] = a.summary
        elif cmd == "rename":
            require(a.name and a.name.strip(), "缺少名称")
            m["name"] = a.name
        elif cmd == "leave":
            del m["windows"][a.window]
        else:
            verb = "结束" if cmd == "finish" else "放弃"
            phrase = "确认" + verb + " " + a.id
            token = f"{cmd}-{a.id}-{a.window}-{a.version}"
            pending = ROOT / (".pending-" + a.id)
            if not a.confirm:
                atomic(pending, token)
                print(m["name"], m["windows"], "等待用户回复", phrase)
                return
            require(a.confirm == phrase and pending.exists() and
                    pending.read_text() == token, "缺少匹配的确认请求")
            pending.unlink()
            if cmd == "drop":
                p.unlink()
                print("已删除任务记忆", a.id)
                return
            require(not q.exists(), "已存在同编号归档")
            m["windows"] = {}
    (ROOT / (".pending-" + a.id)).unlink(missing_ok=True)
    m["updated"] = now
    m["version"] += 1
    save(p, m, body)
    if cmd == "finish":
        p.replace(q)
    print(a.id, "version", m["version"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices="pending list done new join show update leave rename finish drop restore history".split())
    parser.add_argument("id", nargs="?")
    for field in ("name", "role", "summary", "window", "confirm"):
        parser.add_argument("--" + field)
    parser.add_argument("--version", type=int)
    parser.add_argument("--input", type=Path)
    args = parser.parse_args()
    if args.action == "pending":
        pending()
        raise SystemExit(0)
    for directory in (ACTIVE, DONE):
        directory.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(ROOT / ".lock", timeout=15) as lock:
        lock.execute("BEGIN IMMEDIATE")
        profile = ROOT / "PROFILE.md"
        if not profile.exists():
            atomic(profile, "# 长期偏好\n")
        run(args)
        index()
