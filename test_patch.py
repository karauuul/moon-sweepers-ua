"""Резервні копії patch.py на файлах-замінниках (гра не потрібна): python test_patch.py"""
import json, os, re, struct, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["MS_ASSETS"] = os.environ["MS_META"] = "-"  # щоб випадково не зачепити справжню гру
import patch


def load(*path):
    with open(os.path.join(HERE, *path), "rb") as f:
        return f.read()


def named(name, body):
    n = name.encode()
    return struct.pack("<I", len(n)) + n + b"\0" * (-len(n) % 4) + body


def text(name, t, size=0):
    b = t.encode().ljust(size, b"#")
    return named(name, struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4))


def fake_assets(version=b"1"):
    """Ті самі структури, що їх шукає patch.py, але з вигаданим вмістом. Довжина від version не залежить."""
    cat = ""
    for k, v in json.loads(load("uk.json")).items():
        ctx, en = k.split("\x04")
        cat += (f'msgctxt "{patch.q(ctx)}"\n' if ctx else "") + f'msgid "{patch.q(en)}"\nmsgstr "{"x" * len(v)}"\n\n'
    out = b"VERSION" + version
    out += text("russian", cat, len(cat.encode()) * 2)
    out += b"".join(text(lang, cat) for lang in ("polish", "german", "french"))
    for name in patch.EXTRA:
        out += text(name, re.sub("[а-яіїєґ]", "xx", load("uk", name + ".txt").decode().replace("\r\n", "\n")))
    for font in ("Jost-61128", "Jost-61136"):
        b = load("fonts", font + ".orig.ttf")
        out += b + b"\0" * (-len(b) % 4)
    for i, name in enumerate(("russian", "ua")):
        out += named(name, bytes([i + 1]) * 104 + struct.pack("<I", 21) + b"resources.assets.resS\0\0\0")
    return out + b"END!"


def fake_meta():
    code = json.loads(load("code.json"))
    lits = [s.encode() for s in list(code["texts"]) + code["donors"] + ["the end"]]
    pos = [0]
    for s in lits:
        pos.append(pos[-1] + len(s))
    size = len(pos) * 4
    return b"\0" * 8 + struct.pack("<5I", 28, size, len(pos), 28 + size, pos[-1]) + struct.pack(f"<{len(pos)}I", *pos) + b"".join(lits)


CLEAN, META = fake_assets(), fake_meta()


class Backups(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.assets, self.meta = os.path.join(tmp.name, "resources.assets"), os.path.join(tmp.name, "global-metadata.dat")
        self.orig, self.backup = self.assets + ".orig", self.assets + ".ua-backup"
        self.put(self.assets, CLEAN)
        self.put(self.meta, META)

    put = staticmethod(patch.save)
    get = staticmethod(patch.read)

    def run_patch(self, cmd, ok=True):
        r = subprocess.run([sys.executable, os.path.join(HERE, "patch.py"), cmd], capture_output=True, encoding="utf8",
                           env={**os.environ, "MS_ASSETS": self.assets, "MS_META": self.meta})
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return r.stdout + r.stderr

    def applied(self, remove=()):
        self.run_patch("apply")
        self.assertIn(patch.MARK, self.get(self.assets))
        for path in remove:
            os.remove(path)
        return self.get(self.assets)

    def restored(self, expected=CLEAN):
        self.run_patch("restore")
        self.assertEqual(self.get(self.assets), expected)
        self.assertEqual(self.get(self.meta), META)

    def test_only_installer_backup(self):
        done = self.applied(remove=[self.orig])
        self.run_patch("check")
        self.assertFalse(os.path.exists(self.orig))  # check нічого не пише
        self.assertEqual(self.applied(), done)
        self.assertEqual(self.get(self.orig), CLEAN)
        os.remove(self.orig)
        self.restored()

    def test_only_old_orig(self):
        done = self.applied(remove=[self.backup])
        self.run_patch("check")
        self.assertEqual(self.applied(remove=[self.backup]), done)
        self.assertEqual(self.get(self.orig), CLEAN)
        self.restored()

    def test_no_backup(self):
        done = self.applied(remove=[self.orig, self.backup])
        for cmd in ("check", "apply", "restore"):
            self.assertIn("Steam", self.run_patch(cmd, ok=False))
        self.assertEqual(self.get(self.assets), done)
        self.assertFalse(os.path.exists(self.orig) or os.path.exists(self.backup))

    def test_patched_orig_refused(self):
        done = self.applied(remove=[self.backup])
        self.put(self.orig, done)
        for cmd in ("check", "apply", "restore"):
            self.run_patch(cmd, ok=False)
        self.assertEqual(self.get(self.assets), done)

    def test_patched_orig_replaced_from_installer_backup(self):
        self.put(self.orig, self.applied())
        self.applied()
        self.assertEqual(self.get(self.orig), CLEAN)

    def test_damaged_installer_backup_falls_back_to_orig(self):
        self.applied()
        good = self.get(self.backup)
        for bad in (b"", good[:30], good[:-9], good[:-1] + bytes([good[-1] ^ 1])):
            self.put(self.backup, bad)
            self.run_patch("check")
        self.restored()

    def test_game_update_refreshes_both(self):
        self.applied()
        fresh = fake_assets(b"2")
        self.put(self.assets, fresh)
        self.applied()
        self.assertEqual(self.get(self.orig), fresh)
        self.put(self.orig, CLEAN)  # стара .orig такої самої довжини не має переважити звірену копію
        self.restored(fresh)

    def test_interrupted_restore(self):
        done = self.applied(remove=[self.orig])
        half = CLEAN[:len(CLEAN) // 2] + done[len(CLEAN) // 2:]  # мітки вже нема, решта ще перекладена
        self.assertNotIn(patch.MARK, half)
        self.assertNotEqual(half, CLEAN)
        self.put(self.assets, half)
        self.applied()
        self.assertEqual(self.get(self.orig), CLEAN)

    def test_interrupted_install(self):
        done = self.applied()
        copies = self.get(self.orig), self.get(self.backup)
        at, size = patch.find(done, "russian")
        for part in (4096, size // 4):  # каталог обірвано до мітки, прапор ще старий
            half = done[:at + part] + CLEAN[at + part:]
            self.assertNotIn(patch.MARK, half)
            for cmd in ("apply", "restore"):
                self.put(self.assets, half)
                self.run_patch(cmd)
                self.assertEqual((self.get(self.orig), self.get(self.backup)), copies)
            self.assertEqual(self.get(self.assets), CLEAN)

    def test_update_inside_patched_parts(self):
        """Оновлення тієї самої довжини, що змінило лише перекладні шматки: копія «сходиться», але вона стара."""
        for old, new in ((b'msgstr "x', b'msgstr "y'), ("Х".encode(), "Ц".encode())):
            self.put(self.assets, CLEAN)
            self.applied()
            fresh = CLEAN.replace(old, new, 1)
            self.assertNotEqual(fresh, CLEAN)
            self.put(self.assets, fresh)
            self.run_patch("restore")
            self.assertEqual(self.get(self.assets), fresh)
            self.applied()
            self.assertEqual(self.get(self.orig), fresh)
            self.restored(fresh)

    def test_unusable_file_keeps_old_copies(self):
        self.applied()
        copies = self.get(self.orig), self.get(self.backup)
        self.put(self.assets, b"broken")
        self.run_patch("apply", ok=False)
        self.assertEqual((self.get(self.orig), self.get(self.backup)), copies)

    def test_foreign_translation_refused(self):
        self.put(self.assets, CLEAN.replace(b"x" * 20, "їжак".encode() + b"x" * 12))
        self.run_patch("apply", ok=False)
        self.assertFalse(os.path.exists(self.orig))

    def test_missing_meta_copy(self):
        self.applied(remove=[self.meta + ".orig"])
        self.run_patch("apply", ok=False)
        self.run_patch("restore", ok=False)
        self.assertEqual(self.get(self.assets), CLEAN)  # основний файл усе одно повернуто


if __name__ == "__main__":
    unittest.main()
