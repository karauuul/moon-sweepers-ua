"""Тест команди diff на вигаданих файлах-замінниках: python test_diff.py (гра не потрібна)."""
import contextlib, io, json, os, struct, subprocess, sys, tempfile, unittest
from unittest import mock

import patch, test_patch


def text_asset(name, text):
    n, t = name.encode(), text.encode()
    return struct.pack("<I", len(n)) + n + b"\0" * (-len(n) % 4) + struct.pack("<I", len(t)) + t + b"\0" * (-len(t) % 4)


def catalog(*ids):
    head = "# " + "x" * 200 + "\n\n"
    return head + "\n\n".join(
        (f'msgctxt "{patch.q(c)}"\n' if c else "") + f'#: Code.cs:1\nmsgid "{patch.q(i)}"\nmsgstr "ru"' for c, i in ids) + "\n\n"


def metadata(*texts):
    raw = [t.encode() for t in texts]
    pos = [sum(map(len, raw[:i])) for i in range(len(raw) + 1)]
    table = struct.pack(f"<{len(pos)}I", *pos)
    return b"\0" * 8 + struct.pack("<5I", 28, len(table), len(pos), 28 + len(table), pos[-1]) + table + b"".join(raw)


UK = {
    "\x04Same": "Те саме",
    "move\x04Same": "Те саме, інший контекст",
    "\x04Sweep the dust into a pile.": "Змети пил у купу.",
    "\x04Obsolete lamp": "Стара лампа",
    "\x04Forgotten in code": "Забуте в коді",
    "\x04Forgotten in a scene": "Забуте в сцені",
}


class Diff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.assets, self.meta = self.path("resources.assets"), self.path("global-metadata.dat")
        self.write("uk.json", json.dumps(UK).encode())
        self.write("code.json", json.dumps({"texts": {" kg": " кг", " old": " старе"}, "donors": []}).encode())
        self.write("global-metadata.dat", metadata("Forgotten in code", " kg", "end"))
        self.write("level0", b"\0" * 8 + struct.pack("<I", 20) + b"Forgotten in a scene")
        for name, value in dict(HERE=self.dir, ASSETS=self.assets, ORIG=self.assets + ".orig", BACKUP=self.assets + ".ua-backup", META=self.meta).items():
            p = mock.patch.object(patch, name, value)
            p.start()
            self.addCleanup(p.stop)

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, data):
        with open(self.path(name), "wb") as f:
            f.write(data)

    def run_diff(self, *ids):
        self.write("resources.assets", text_asset("russian", catalog(*ids)))
        before = {n: open(self.path(n), "rb").read() for n in os.listdir(self.dir)}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            patch.main("diff")
        self.assertEqual(before, {n: open(self.path(n), "rb").read() for n in os.listdir(self.dir)}, "diff змінив файли")
        return patch.diff(patch.read(self.assets), patch.read(self.meta)), out.getvalue()

    def test_new_changed_removed(self):
        d, out = self.run_diff(("", "Same"), ("move", "Same"), ("", "Sweep the dust into a neat pile."), ("", 'Brand "new"\n{0} item'))
        self.assertEqual(d["new"], ['\x04Brand "new"\n{0} item'])
        self.assertEqual(d["changed"], [("\x04Sweep the dust into a pile.", "\x04Sweep the dust into a neat pile.", "Змети пил у купу.")])
        self.assertEqual(d["removed"], ["\x04Obsolete lamp"])
        self.assertEqual((d["kept"], d["code"]), (2, [" old"]))
        self.assertIn(r' "\u0004Brand \"new\"\n{0} item": "",', out)
        self.assertIn(r'+ "\u0004Sweep the dust into a neat pile.": "Змети пил у купу.",', out)

    def test_context_matters(self):
        d, _ = self.run_diff(("", "Same"), ("store", "Same"), ("", "Sweep the dust into a pile."), ("", "Obsolete lamp"))
        self.assertEqual(d["changed"], [("move\x04Same", "store\x04Same", "Те саме, інший контекст")])
        self.assertEqual((d["new"], d["removed"]), ([], []))

    def test_nothing_changed(self):
        d, _ = self.run_diff(*(k.split("\x04") for k in list(UK)[:4]))
        self.assertEqual((d["new"], d["changed"], d["removed"], d["kept"]), ([], [], [], 2))

    def test_patched_game_uses_original(self):
        """Переклад уже стоїть, а з копій лишилась тільки коротка від інсталятора."""
        env = {**os.environ, "MS_ASSETS": self.assets, "MS_META": self.meta}
        self.write("resources.assets", test_patch.CLEAN)
        self.write("global-metadata.dat", test_patch.META)
        run = lambda cmd: subprocess.run([sys.executable, os.path.join(test_patch.HERE, "patch.py"), cmd], env=env, capture_output=True, encoding="utf8")
        clean = run("diff")
        self.assertEqual((clean.returncode, clean.stdout.count("(0)")), (0, 3), clean.stderr)
        self.assertEqual(run("apply").returncode, 0)
        os.remove(self.assets + ".orig")
        self.assertEqual(run("diff").stdout, clean.stdout)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
