import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted((ROOT / "fixtures").glob("*"))


class KitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.out = self.tmp / "export"

    def cli(self, *args, status=0):
        p = subprocess.run([sys.executable, ROOT / "deepseek_export_kit.py", *args],
                           capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def inspect(self, *paths, status=0):
        return json.loads(self.cli("inspect", *paths, "--json", status=status))

    def test_fixtures(self):
        report = self.inspect(*FILES)
        self.assertTrue(report["ok"])
        self.assertEqual([f["format"] for f in report["files"]],
                         ["v3-zip", "v3-zip-repacked", "v3-zip-repacked", "v3-json", "classic-json"])
        for i, f in enumerate(report["files"]):
            self.assertTrue(f["ok"])
            self.assertEqual(f["session_count"], 1)
            self.assertEqual(f["message_count"], 3)
            self.assertEqual(f["round_count"], 1)
            self.assertEqual(f["branch_count"], 1)
            self.assertEqual(f["attachment_count"], int(i < 4))
        self.assertEqual(report["summary"]["message_count"], 15)

    def test_counts_and_dates(self):
        report = self.inspect(*FILES)
        for f in report["files"]:
            self.assertEqual((f["total_chars"], f["thinking_chars"]), (49, 29))
        s = report["summary"]
        self.assertEqual((s["total_chars"], s["thinking_chars"], s["attachment_count"]), (245, 145, 4))
        self.assertEqual(s["earliest_at"], "2025-11-18T00:00:00Z")
        self.assertEqual(s["latest_at"], "2026-11-18T00:00:20Z")
        self.assertEqual(report["files"][0]["warnings"], [])
        self.assertIn("macOS", str(report["files"][1]["warnings"]))
        self.assertIn("manifest.json", str(report["files"][2]["warnings"]))
        text = self.cli("inspect", *FILES)
        self.assertIn("汇总", text)
        for path in FILES:
            self.assertIn(path.name, text)

    def test_errors_and_partial_success(self):
        bad = {}
        for i, marker in enumerate([b"<!Doctype HTML", b"<html", b"<HEAD", b"<body", b"<!--"]):
            bad[str(i)+".zip"] = (b"\xef\xbb\xbf  \n" + marker, "HTML_NOT_ARCHIVE")
        bad["page.HTM"] = (b"test", "HTML_NOT_ARCHIVE")
        for i, magic in enumerate([b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c"]):
            bad[str(i)+".rar"] = (magic, "UNSUPPORTED_ARCHIVE_CONTAINER")
        raw = FILES[0].read_bytes()
        for i, data in enumerate([raw[:-40], raw.replace(b"PNG", b"PNX"), b"{", b"{}", b"[]", b"PK"]):
            bad[str(i)+".bad"] = (data, "CORRUPT_ARCHIVE_OR_JSON")
        for name, (data, _) in bad.items():
            (self.tmp / name).write_bytes(data)
        r = self.inspect(FILES[0], *(self.tmp / n for n in bad), status=1)
        self.assertFalse(r["ok"])
        self.assertEqual(r["summary"]["session_count"], 1)
        self.assertEqual([f["error_code"] for f in r["files"][1:]], [v[1] for v in bad.values()])
        for f in r["files"][1:]:
            self.assertFalse(f["ok"])
            self.assertTrue(f["message"])
        self.assertIn("网页", self.cli("inspect", self.tmp / "page.HTM", status=1))

    def export(self, *args):
        self.cli("export", *args, "--out", self.out)
        return [p.read_text(encoding="utf-8") for p in sorted(self.out.iterdir())]

    def test_export_matrix(self):
        for fmt in ("md", "txt"):
            for branches in (False, True):
                for hide in (False, True):
                    with self.subTest(fmt=fmt, branches=branches, hide=hide):
                        self.out = self.tmp / f"{fmt}-{branches}-{hide}"
                        args = ["--format", fmt]
                        if branches:
                            args.append("--all-branches")
                        if hide:
                            args.append("--no-thinking")
                        docs = self.export(*FILES, *args)
                        self.assertEqual(len(docs), 5)
                        self.assertEqual({p.suffix for p in self.out.iterdir()}, {"."+fmt})
                        for doc in docs:
                            self.assertIn("雾停在灯塔", doc)
                            self.assertIn("00:00:20Z", doc)
                            self.assertEqual("列车晚点" in doc, branches)
                            self.assertEqual("分支 1/2" in doc, branches)
                            self.assertEqual("分支 2/2（当前激活分支）" in doc, branches)
                            self.assertEqual("突出孤立感" in doc, not hide)
                            self.assertEqual("深度思考" in doc, not hide)
                            if not hide:
                                label = "[深度思考]" if fmt == "txt" else (
                                    "<details><summary>深度思考</summary>" if "经典格式" in doc
                                    else "<details><summary>深度思考（耗时 4s）</summary>")
                                self.assertIn(label, doc)

    def write_json(self, data):
        path = self.tmp / "data.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_unflagged_paths(self):
        for codec in ("gbk", "utf-8"):
            with self.subTest(codec=codec):
                self.out = self.tmp / codec
                target = self.tmp / "nested.zip"
                raw = "灯塔".encode(codec)
                marker = b"x" * len(raw)
                with zipfile.ZipFile(FILES[0]) as src, zipfile.ZipFile(target, "w") as dest:
                    for name in src.namelist():
                        dest.writestr("dir/" + marker.decode() + "/" + name, src.read(name))
                target.write_bytes(target.read_bytes().replace(marker, raw))
                with zipfile.ZipFile(target) as z:
                    self.assertTrue(all(not (info.flag_bits & 0x800) for info in z.infolist()))
                f = self.inspect(target)["files"][0]
                self.assertEqual(f["format"], "v3-zip-repacked")
                warnings = str(f["warnings"])
                self.assertIn("灯塔", warnings)
                self.assertIn("GB18030" if codec == "gbk" else "按 UTF-8", warnings)
                self.assertNotIn("附件缺失", warnings)
                self.assertIn("pixel.png", self.export(target)[0])

    def test_attachment_and_loose_zip(self):
        target = self.tmp / "loose.zip"
        with zipfile.ZipFile(target, "w") as z:
            z.write(FILES[3], "demo.json")
        f = self.inspect(target)["files"][0]
        self.assertEqual(f["format"], "v3-zip-repacked")
        self.assertIn("img_pixel.png", str(f["warnings"]))
        self.assertEqual(f["attachment_count"], 1)

    def test_classic_virtual_nodes_and_timestamps(self):
        data = json.loads(FILES[4].read_bytes())[0]
        tree = data["mapping"]
        tree["hidden"] = {"parent": "node-1", "message": {"author": {"role": "system"}, "content": "不可见"}}
        tree["node-3"]["parent"] = "hidden"
        tree["node-3"]["message"].update(content="新回答", attachments=[{"name": "插图"}],
                                         create_time=1763424020125)
        data["update_time"] = "2025-11-18T08:00:20+08:00"
        target = self.tmp / "classic.zip"
        with zipfile.ZipFile(target, "w") as z:
            z.writestr("folder/conversations.json", json.dumps(data))
        f = self.inspect(target)["files"][0]
        self.assertEqual(f["format"], "classic-zip")
        self.assertEqual(f["latest_at"], "2025-11-18T00:00:20.125000Z")
        self.assertEqual((f["branch_count"], f["attachment_count"]), (1, 1))
        doc = self.export(target)[0]
        for text in ("给小说", "新回答", "插图"):
            self.assertIn(text, doc)
        self.assertNotIn("不可见", doc)
        self.assertNotIn("旧车站", doc)

    def test_active_branch_and_fallback(self):
        data = json.loads(FILES[3].read_bytes())
        data["current_message_id"] = "2"
        data["messages"][1]["parent_id"] = "1"
        self.assertIn("列车晚点", self.export(self.write_json(data))[0])
        self.out = self.tmp / "fallback"
        data["current_message_id"] = "invalid"
        data["messages"][2]["fragments"][1]["type"] = "TEMPLATE_RESPONSE"
        self.assertIn("雾停在灯塔", self.export(self.write_json(data))[0])
        del data["current_message_id"]
        data["messages"] = data["messages"][1:]
        self.assertEqual(self.inspect(self.write_json([data]))["summary"]["round_count"], 1)

    def test_cycle_and_unsafe_names(self):
        data = json.loads(FILES[3].read_bytes())
        data["messages"][0]["parent_id"] = 3
        names = ["../../evil", "../../evil", "CON", "a\\b:*?<>|\x01", "塔"*300]
        src = self.write_json([dict(data, title=t) for t in names])
        self.assertIn("循环", str(self.inspect(src)["summary"]["warnings"]))
        self.export(src, "--all-branches")
        paths = list(self.out.iterdir())
        self.assertEqual(len(paths), len(names))
        for p in paths:
            self.assertTrue(p.is_file())
            self.assertNotRegex(p.name, r'\.\.|[\\:*?<>|\x01]|^CON\.')
        paths[0].write_text("保留", encoding="utf-8")
        self.export(src)
        self.assertEqual(paths[0].read_text(encoding="utf-8"), "保留")
        self.assertEqual(len(list(self.out.iterdir())), 10)

    def test_original_png_and_zip_layout(self):
        import struct
        import zlib
        with zipfile.ZipFile(FILES[0]) as z:
            self.assertEqual(z.read("chat_sessions/demo.json"), FILES[3].read_bytes())
            png = z.read("chat_sessions/demo_files/img_pixel.png")
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", png[16:24]), (1, 1))
            i = 8
            while i < len(png):
                size = int.from_bytes(png[i:i+4], "big")
                chunk = png[i+4:i+8+size]
                self.assertEqual(zlib.crc32(chunk), int.from_bytes(png[i+8+size:i+12+size], "big"))
                if chunk[:4] == b"IDAT":
                    self.assertEqual(len(zlib.decompress(chunk[4:])), 3)
                i += 12 + size
            self.assertEqual(chunk, b"IEND")

    def test_json_attachment_is_not_a_session(self):
        target = self.tmp / "nested.zip"
        with zipfile.ZipFile(FILES[0]) as src, zipfile.ZipFile(target, "w") as dest:
            for name in src.namelist():
                dest.writestr(name, src.read(name))
            dest.writestr("chat_sessions/demo_files/other.json", FILES[3].read_bytes())
        self.assertEqual(self.inspect(target)["summary"]["session_count"], 1)

    def test_crc_diagnostic(self):
        path = self.tmp / "crc.zip"
        path.write_bytes(FILES[0].read_bytes().replace(b"PNG", b"PNX"))
        self.assertIn("CRC", self.cli("inspect", path, status=1))
        self.cli("export", path, "--out", self.out, status=1)
        self.assertFalse(self.out.exists())
