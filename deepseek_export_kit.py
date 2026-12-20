#!/usr/bin/env python3
"""离线检查和转换 DeepSeek 聊天备份。"""
import argparse
import json
import re
import sys
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


def timestamp(value):
    if value is None:
        return None
    try:
        if isinstance(value, str) and not re.fullmatch(r"-?\d+(\.\d+)?", value):
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        n = float(value)
        return datetime.fromtimestamp(n / 1000 if abs(n) >= 1e12 else n, timezone.utc)
    except (ValueError, TypeError, OSError, OverflowError):
        return None


def iso(dt):
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def dates(record):
    for key in ("inserted_at", "create_time", "updated_at", "update_time"):
        dt = timestamp(record.get(key))
        if dt:
            yield dt


def key(value):
    return None if value is None else str(value)


def content(value):
    if isinstance(value, dict):
        return "".join(content(part) for part in value.get("parts", []))
    return value if isinstance(value, str) else ""


def attachments(record):
    return [item if isinstance(item, dict) else {"file_name": str(item)}
            for field in ("files", "attachments") for item in record.get(field) or []]


@dataclass
class Message:
    role: str
    body: str
    thoughts: list
    files: list
    times: list


def parse_message(m, role):
    body, thoughts, files = [], [], attachments(m)
    if m.get("reasoning_content"):
        thoughts.append((content(m["reasoning_content"]), m.get("elapsed_secs")))
    for part in m.get("fragments") or []:
        kind = part.get("type")
        if kind in ("REQUEST", "RESPONSE", "TEMPLATE_RESPONSE"):
            body.append(content(part.get("content")))
        elif kind == "THINK":
            thoughts.append((content(part.get("content")), part.get("elapsed_secs")))
        elif kind == "FILE":
            files.extend(attachments(part) or [part])
    return Message(role, "".join(body) or content(m.get("content")), thoughts, files, list(dates(m)))


class Session:
    def __init__(self, data, warnings):
        self.sid = data.get("id")
        self.title = str(data.get("title") or data.get("id") or "未命名会话")
        self.times = list(dates(data))
        self.nodes = {}
        parents = {}
        if isinstance(data.get("mapping"), dict):
            self.kind = "classic"
            current = key(data.get("current_node"))
            records = ((k, row.get("parent"), row.get("message") or {})
                       for k, row in data["mapping"].items())
        else:
            self.kind = "v3"
            current = key(data.get("current_message_id"))
            records = ((key(m["id"]), m.get("parent_id"), m) for m in data["messages"])
        for k, parent, m in records:
            if k is None or k in parents:
                raise ValueError("消息 ID 为空或重复")
            parents[k] = key(parent)
            role = str(m.get("role") or (m.get("author") or {}).get("role")).lower()
            if role in ("user", "assistant"):
                self.nodes[k] = parse_message(m, role)
                self.times.extend(self.nodes[k].times)

        # 先断开环，再穿透虚拟节点。每条父链只需检查一次。
        done = set()
        for start in parents:
            seen = set()
            k = start
            while k in parents and k not in done:
                seen.add(k)
                if parents[k] in seen:
                    warnings.add("发现循环父指针，已截断")
                    parents[k] = None
                k = parents[k]
            done.update(seen)
        self.parents = {}
        for k in self.nodes:
            p = parents[k]
            while p in parents and p not in self.nodes:
                p = parents[p]
            self.parents[k] = p if p in self.nodes else None
        children = Counter(self.parents.values())
        self.forks = sum(n > 1 for p, n in children.items() if p is not None)
        self.leaves = [k for k in self.nodes if not children[k]]
        self.current = current if current in self.nodes else (self.leaves or [None])[-1]

    def path(self, k):
        chain = []
        while k is not None:
            chain.append(self.nodes[k])
            k = self.parents[k]
        return list(reversed(chain))


def sessions(data, warnings):
    for row in data if isinstance(data, list) else [data]:
        if not isinstance(row, dict):
            continue
        if isinstance(row.get("mapping"), dict) or (
                row.get("id") is not None and isinstance(row.get("messages"), list)):
            yield Session(row, warnings)


def entry_name(info, warnings):
    name = info.filename
    if not info.flag_bits & 0x800 and not name.isascii():
        raw = name.encode("cp437")
        try:
            name = raw.decode("utf-8")
            encoding = "UTF-8"
        except UnicodeDecodeError:
            name = raw.decode("gb18030")
            encoding = "GB18030"
        warnings.add(f"路径缺少 UTF-8 标志位，已按 {encoding} 解码")
    return name.replace("\\", "/").removeprefix("./")


def check_files(session, root, names, warnings, sid):
    for node in session.nodes.values():
        for f in node.files:
            path = f.get("export_path") or f.get("path")
            if not path and f.get("id") and f.get("file_name"):
                path = f"chat_sessions/{sid}_files/{f['id']}_{f['file_name']}"
            if path:
                path = str(path).replace("\\", "/").removeprefix("./")
                if root + path not in names:
                    warnings.add(f"附件缺失或为空：{path}")


def archive(z, warnings):
    bad = z.testzip()
    if bad is not None:
        raise zipfile.BadZipFile(f"CRC 校验失败：{bad}")
    entries = []
    for info in z.infolist():
        name = entry_name(info, warnings)
        if any(p in ("__MACOSX", ".DS_Store") or p.startswith("._") for p in name.split("/")):
            warnings.add("已忽略 macOS 元数据")
        elif not info.is_dir():
            entries.append((name, info))
    names = {name for name, info in entries if info.file_size}
    repacked = bool(warnings)
    manifests, records = set(), []
    for name, info in entries:
        if not name.lower().endswith(".json"):
            continue
        base = name.rsplit("/", 1)[-1]
        if re.search(r"(?:^|/)chat_sessions/[^/]+_files/", name):
            continue
        data = json.loads(z.read(info))
        if base == "manifest.json":
            if isinstance(data, dict) and data.get("export_format_version") == 3:
                manifests.add(name[:-len(base)])
        elif base != "chat_session_index.json":
            records.extend((name, s) for s in sessions(data, warnings))
    for name, session in records:
        root, sep, _ = name.rpartition("chat_sessions/")
        if not sep:
            root = name[:name.rfind("/") + 1]
        if root:
            warnings.add("已识别外层父目录：" + root)
            repacked = True
        if session.kind == "v3":
            if root not in manifests:
                warnings.add("缺少有效的 manifest.json，已按会话结构恢复")
                repacked = True
            if not sep:
                warnings.add("已识别散装会话 JSON")
                repacked = True
        check_files(session, root, names, warnings, session.sid)
    result = [s for _, s in records]
    kind = "v3-zip-repacked" if repacked else "v3-zip"
    return ("classic-zip" if all(s.kind == "classic" for s in result) else kind), result


class InputError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read(path):
    warnings = set()
    with path.open("rb") as src:
        head = src.read(512)
        src.seek(0)
        prefix = head.lstrip().removeprefix(b"\xef\xbb\xbf").lstrip().lower()
        if path.suffix.lower() in (".html", ".htm") or prefix.startswith(
                (b"<!doctype html", b"<html", b"<head", b"<body", b"<!--")):
            raise InputError("HTML_NOT_ARCHIVE", "这是网页，请从邮件中的下载链接重新保存原始 ZIP。")
        if head.startswith((b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c")):
            raise InputError("UNSUPPORTED_ARCHIVE_CONTAINER", "这是 RAR 或 7z，请解压后选择 JSON 或重新压成 ZIP。")
        if head.startswith(b"PK") or zipfile.is_zipfile(src):
            src.seek(0)
            with zipfile.ZipFile(src) as z:
                fmt, result = archive(z, warnings)
        else:
            src.seek(0)
            result = list(sessions(json.load(src), warnings))
            fmt = result[0].kind + "-json" if result else None
    if not result:
        raise InputError("CORRUPT_ARCHIVE_OR_JSON", "未找到会话，请选择含 messages 或 mapping 的完整 JSON 或 ZIP。")
    return fmt, result, sorted(warnings)


LABELS = dict(session_count="会话数", message_count="消息数", round_count="轮数",
              total_chars="正文总字数", thinking_chars="思考字数", branch_count="分叉点数",
              attachment_count="附件数", earliest_at="最早时间", latest_at="最晚时间")


def stats(items):
    """正文和思考计入全部可见节点，共享祖先仅计一次。轮数只看激活分支。"""
    times = [dt for s in items for dt in s.times]
    nodes = [m for s in items for m in s.nodes.values()]
    rounds = 0
    for s in items:
        chain = s.path(s.current)
        rounds += sum(m.role == "user" for m in chain) or len(chain)
    return dict(session_count=len(items), message_count=len(nodes), round_count=rounds,
                total_chars=sum(len(m.body) for m in nodes),
                thinking_chars=sum(len(t) for m in nodes for t, _ in m.thoughts),
                branch_count=sum(s.forks for s in items),
                attachment_count=sum(len(m.files) for m in nodes),
                earliest_at=iso(min(times, default=None)), latest_at=iso(max(times, default=None)))


def show(row):
    if not row.get("ok", True):
        print(row["path"], row["error_code"], row["message"])
        return
    print(row["path"], row["format"])
    print("  " + "  ".join(f"{label}：{row[k] if row[k] is not None else '未知'}"
                         for k, label in LABELS.items()))
    for warning in row["warnings"]:
        print("  提醒：" + warning)


def render(session, args):
    md = args.format == "md"
    lines = [("# " if md else "") + session.title]
    if session.times:
        lines.append("时间：" + iso(min(session.times)) + " — " + iso(max(session.times)))
    ends = session.leaves if args.all_branches and session.leaves else [session.current]
    for i, end in enumerate(ends, 1):
        if args.all_branches:
            active = "（当前激活分支）" if end == session.current else ""
            lines.append(("## " if md else "") + f"分支 {i}/{len(ends)}{active}")
        for m in session.path(end):
            label = "用户" if m.role == "user" else "助手"
            if m.times:
                label += " · " + iso(m.times[0])
            lines.append(("### " if args.all_branches else "## ") + label if md else f"[{label}]")
            if not args.no_thinking:
                for thought, seconds in m.thoughts:
                    duration = f"（耗时 {seconds}s）" if seconds is not None else ""
                    if md:
                        lines.append(f"<details><summary>深度思考{duration}</summary>\n\n{thought}\n</details>")
                    else:
                        lines.append(f"[深度思考]{duration}\n{thought}")
            if m.body:
                lines.append(m.body)
            for f in m.files:
                name = f.get("file_name") or f.get("name") or f.get("export_path") or f.get("id")
                lines.append("[附件] " + str(name or "未命名附件"))
    return "\n\n".join(lines) + "\n"


def safe_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]|\.{2,}', "_", title)
    name = name.encode("utf-8")[:200].decode("utf-8", "ignore").strip(" .") or "未命名会话"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(\.|$)", name, re.I):
        name = "_" + name
    return name


def export(session, args):
    args.out.mkdir(parents=True, exist_ok=True)
    stem = safe_name(session.title)
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        dest = args.out / f"{stem}{suffix}.{args.format}"
        try:
            with dest.open("x", encoding="utf-8") as stream:
                stream.write(render(session, args))
            print("已导出", dest)
            return
        except FileExistsError:
            number += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="检查格式和统计信息")
    inspect.add_argument("paths", nargs="+", type=Path)
    inspect.add_argument("--json", action="store_true")
    convert = commands.add_parser("export", help="导出会话")
    convert.add_argument("paths", nargs="+", type=Path)
    convert.add_argument("--out", required=True, type=Path)
    convert.add_argument("--format", choices=("md", "txt"), default="md")
    convert.add_argument("--all-branches", action="store_true")
    convert.add_argument("--no-thinking", action="store_true")
    args = parser.parse_args()
    files, items = [], []
    for path in args.paths:
        try:
            fmt, batch, warnings = read(path)
        except InputError as exc:
            files.append(dict(path=str(path), ok=False, error_code=exc.code, message=str(exc)))
            continue
        except (OSError, ValueError, RuntimeError, EOFError, KeyError, TypeError, AttributeError,
                zipfile.BadZipFile, zlib.error) as exc:
            message = "文件不可读、ZIP 损坏或 JSON 会话结构无效，请检查路径或重新下载完整导出包。"
            if isinstance(exc, (OSError, json.JSONDecodeError, zipfile.BadZipFile)):
                message += str(exc)
            files.append(dict(path=str(path), ok=False, error_code="CORRUPT_ARCHIVE_OR_JSON", message=message))
            continue
        if args.command == "export":
            for session in batch:
                try:
                    export(session, args)
                except OSError as exc:
                    files.append(dict(path=str(path), ok=False, error_code="EXPORT_FAILED", message=str(exc)))
            continue
        items.extend(batch)
        files.append(dict(path=str(path), ok=True, format=fmt, warnings=warnings, **stats(batch)))
    if args.command == "export":
        for failure in files:
            show(failure)
        return int(bool(files))
    valid = [f for f in files if f["ok"]]
    ok = len(valid) == len(files)
    summary = dict(path="汇总", format=sorted({f["format"] for f in valid}),
                   warnings=sorted({w for f in valid for w in f["warnings"]}), **stats(items))
    if args.json:
        print(json.dumps(dict(ok=ok, files=files, summary=summary), ensure_ascii=False, indent=2))
    else:
        for row in files:
            show(row)
        if len(files) > 1:
            show(summary)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
