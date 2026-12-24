"""Moon Sweepers: українська замість російської. Без залежностей.
  python patch.py check     перевірити переклад проти файлів гри (нічого не змінює)
  python patch.py diff      після оновлення гри: які рядки нові, змінені й видалені проти uk.json (нічого не змінює)
  python patch.py apply     зробити копію resources.assets.orig і вписати українську (гра має бути закрита)
  python patch.py restore   повернути оригінал
Правити переклад у uk.json (ключ = англійський рядок); uk/0*.txt лише чернетки за номерами. Після
оновлення гри запусти apply ще раз, а нові рядки лишаються англійськими, доки їх не додати в uk.json.
Ключі uk.json, яких немає в каталозі гри, дописуються в його кінець: розробники забули їх туди внести.
code.json: написи, що гра бере з коду без перекладача (кг, м, кВт…), їх міняємо в global-metadata.dat.
"""
import collections, difflib, glob, json, mmap, os, re, shutil, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Moon Sweepers\MoonSweepers_Data"
ASSETS = os.environ.get("MS_ASSETS") or os.path.join(GAME, "resources.assets")  # MS_ASSETS: проба на копії
BACKUP = ASSETS + ".orig"
META = os.environ.get("MS_META") or os.path.join(GAME, "il2cpp_data", "Metadata", "global-metadata.dat")
MARK = b"# Moon Sweepers UA "
EXTRA = ["PlayerContract.russian", "Amendment.russian", "Slides.russian", "IntroSlides.russian"]
TOKEN = re.compile(r"\{[^}]*\}|<[^>]+>")


def unq(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m[1], m[1]), s)


def q(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")


def parse(text):
    out, cur, key = [], {}, None
    for line in text.split("\n") + [""]:
        line = line.rstrip("\r")
        if not line.strip():
            if "msgid" in cur:
                out.append(cur)
            cur, key = {}, None
        elif not line.startswith("#"):
            m = re.match(r'(msgctxt|msgid|msgstr) "(.*)"$', line)
            if m:
                key = m[1]
                cur[key] = unq(m[2])
            else:
                m = re.match(r'"(.*)"$', line)
                if not (m and key):
                    raise SystemExit(f"незнайомий рядок каталогу: {line[:100]!r}")
                cur[key] += unq(m[1])
    return out


def find(m, name):
    """TextAsset: u32 довжина імені, ім'я (вирівняне до 4), u32 довжина тексту, текст."""
    n = name.encode()
    head = struct.pack("<I", len(n)) + n + b"\0" * (-len(n) % 4)
    hits, i = [], m.find(head)
    while i >= 0:
        at = i + len(head)
        size = struct.unpack_from("<I", m, at)[0]
        if i % 4 == 0 and 200 < size < 3_000_000 and b"\0" not in m[at + 4:at + 4 + size]:
            hits.append((at + 4, size))
        i = m.find(head, i + 1)
    if len(hits) != 1:
        raise SystemExit(f"{name}: знайдено {len(hits)} записів замість одного, формат гри змінився")
    return hits[0]


def texture(m, name):
    """Texture2D: ім'я (вирівняне до 4), далі 132 байти полів, у кінці шлях до файлу з пікселями. Повертає зміщення полів."""
    n = name.encode()
    head = struct.pack("<I", len(n)) + n + b"\0" * (-len(n) % 4)
    tail = struct.pack("<I", 21) + b"resources.assets.resS\0\0\0"
    hits, i = [], m.find(head)
    while i >= 0:
        at = i + len(head)
        if i % 4 == 0 and m[at + 132 - len(tail):at + 132] == tail:
            hits.append(at)
        i = m.find(head, i + 1)
    if len(hits) != 1:
        raise SystemExit(f"прапор {name}: знайдено {len(hits)} замість одного, формат гри змінився")
    return hits[0]


def key(e):
    return e.get("msgctxt", "") + "\x04" + e["msgid"]


def build(src):
    """Повертає [(зміщення, старий розмір, нові байти)] і список зауважень."""
    uk = json.load(open(os.path.join(HERE, "uk.json"), encoding="utf8"))
    notes, parts = [], []
    with open(src, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        at, size = find(m, "russian")
        cat = parse(m[at:at + size].decode("utf8"))
        limit = {}
        for lang in ("russian", "polish", "german", "french"):
            a, s = find(m, lang)
            for e in parse(m[a:a + s].decode("utf8")):
                limit[key(e)] = max(limit.get(key(e), 0), len(e["msgstr"]))
        new, errors = {}, []
        for e in cat:
            en, ua = e["msgid"], uk.get(key(e))
            if ua is None:
                notes.append(f"немає перекладу: {en!r}")
                ua = en
            else:
                if collections.Counter(TOKEN.findall(en)) != collections.Counter(TOKEN.findall(ua)):
                    errors.append(f"підстановки: {en!r} -> {ua!r}")
                if en.count("\n") != ua.count("\n") or en != en.strip() and ua == ua.strip():
                    errors.append(f"переноси/пробіли: {en!r} -> {ua!r}")
                if re.search("[ыэъё]", ua, re.I) or not ua.strip():
                    errors.append(f"не українська або порожньо: {en!r} -> {ua!r}")
                if len(ua) > limit[key(e)] * 1.15 + 2:
                    notes.append(f"довше за інші мови ({len(ua)}/{limit[key(e)]}): {en!r} -> {ua!r}")
            new[key(e)] = ua
        if errors:
            raise SystemExit("ПОМИЛКИ:\n" + "\n".join(errors))
        # каталог лишається байт у байт, міняються тільки рядки msgstr; запас місця йде в кінцевий коментар
        blocks = []
        for block in m[at:at + size].decode("utf8").split("\n\n"):
            e = parse(block)
            if e:
                head = block[:block.index('msgstr "')]
                block = head + f'msgstr "{q(new[key(e[0])])}"'
            blocks.append(block)
        extra = [k for k in uk if k not in new]
        for k in extra:
            ctx, en = k.split("\x04")
            if collections.Counter(TOKEN.findall(en)) != collections.Counter(TOKEN.findall(uk[k])):
                raise SystemExit(f"підстановки: {en!r}")
            blocks.append((f'msgctxt "{q(ctx)}"\n' if ctx else "") + f'msgid "{q(en)}"\nmsgstr "{q(uk[k])}"')
        text = "\n\n".join(b.strip("\n") for b in blocks if b.strip("\n")) + "\n\n"
        if len(text.encode("utf8")) + len(MARK) > size:  # не влазить: прибрати посилання на код
            text = "\n".join(l for l in text.split("\n") if not l.startswith("#"))
        data = text.encode("utf8") + MARK
        parts.append((at, size, data + b"#" * (size - len(data))))
        assert [key(e) for e in parse(parts[0][2].decode("utf8"))] == [key(e) for e in cat] + extra
        for name in EXTRA:
            at, size = find(m, name)
            old = m[at:at + size].decode("utf8")
            new = open(os.path.join(HERE, "uk", name + ".txt"), encoding="utf8").read().rstrip("\n")
            shape = lambda t: [re.match(r"SLIDE \d|# |\*\*\d+\.|- |---|\*\*\[|\*\*[A-Z][a-z ]+:\*\*|\*\*|\*|$|", l.strip())[0]
                               for l in t.strip().split("\n")]
            if shape(old) != shape(new):
                raise SystemExit(f"{name}: структура не збігається з оригіналом")
            data = new.encode("utf8")
            parts.append((at, size, (data + b"\n").ljust(size) if len(data) < size else data))
        for orig in sorted(glob.glob(os.path.join(HERE, "fonts", "*.orig.ttf"))):
            old = open(orig, "rb").read()
            at = m.find(old)
            if at < 0:
                notes.append(f"шрифт у грі змінився, пропускаю: {os.path.basename(orig)}")
                continue
            parts.append((at, len(old), open(orig.replace(".orig.", ".ua."), "rb").read()))
        # прапор у меню мов: картинка «russian» показує пікселі прапора України, який у грі вже є (стоїть на Місяці)
        ua = texture(m, "ua")
        parts.append((texture(m, "russian"), 132, m[ua:ua + 132]))
        for at, size, data in parts:
            if len(data) != size:
                raise SystemExit(f"не влазить: {len(data)} байт замість {size}")
    return parts, notes


def literals(b):
    """Таблиця рядків коду: заголовок з 8-го байта, далі зміщення кожного рядка в суцільному блоці даних."""
    off, size, count, data, dsize = struct.unpack_from("<5I", b, 8)
    pos = struct.unpack_from(f"<{count}I", b, off)
    if size != count * 4 or data != off + size or pos[0] or list(pos) != sorted(pos) or pos[-1] > dsize:
        raise SystemExit("global-metadata.dat: формат змінився")
    return off, data, pos, [b[data + x:data + y] for x, y in zip(pos, pos[1:])]


def build_meta(b):
    """Нові метадані того самого розміру: зайві байти кирилиці беремо в довгих службових текстів рушія."""
    code = json.load(open(os.path.join(HERE, "code.json"), encoding="utf8"))
    off, data, pos, lits = literals(b)
    at = {x: i for i, x in enumerate(lits)}
    notes = [f"немає в коді гри: {k!r}" for k in code["texts"] if k.encode() not in at]
    out = list(lits)
    ids = {k.split("\x04")[1] for k in json.load(open(os.path.join(HERE, "uk.json"), encoding="utf8"))}
    assert not ids & set(code["texts"]), "рядок має бути або в uk.json, або в code.json"
    for k, v in code["texts"].items():
        if TOKEN.findall(k) != TOKEN.findall(v):
            raise SystemExit(f"підстановки: {k!r} -> {v!r}")
        if k.encode() in at:
            out[at[k.encode()]] = v.encode("utf8")
    need = sum(map(len, out)) - sum(map(len, lits))
    for k in code["donors"]:
        if need > 0 and k.encode() in at:
            cut = min(need, len(k) - 20)
            out[at[k.encode()]] = k.encode()[:len(k) - cut]
            need -= cut
    if need > 0:
        raise SystemExit(f"global-metadata.dat: бракує {need} байт, додай donors у code.json")
    out[-1] += b" " * -need
    new, x = [0], 0
    for t in out:
        x += len(t)
        new.append(x)
    assert x == pos[-1] and len(new) == len(pos)
    res = bytearray(b)
    struct.pack_into(f"<{len(new)}I", res, off, *new)
    res[data:data + x] = b"".join(out)
    assert len(res) == len(b) and literals(bytes(res))[3] == out
    return bytes(res), notes


def meta_patched(b):
    return "Українська".encode() in literals(b)[3]


def in_files(texts, paths):
    """Які з рядків записані у файлах Unity (u32 довжина, текст), тобто гра бере їх зі сцен чи об'єктів."""
    left = {t: struct.pack("<I", len(t.encode())) + t.encode() for t in texts}
    found = set()
    for path in paths:
        if not left or not os.path.getsize(path):
            continue
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            hit = {t for t, raw in left.items() if m.find(raw) >= 0}
        found |= hit
        left = {t: raw for t, raw in left.items() if t not in hit}
    return found


def pair(new, gone):
    """Зводить новий рядок зі схожим зниклим: це той самий текст, який розробники переписали. {новий: старий}"""
    near = []
    for n in new:
        s = difflib.SequenceMatcher(None, b=n.split("\x04")[1], autojunk=False)
        for g in gone:
            s.set_seq1(g.split("\x04")[1])
            if s.real_quick_ratio() >= 0.6 and s.quick_ratio() >= 0.6 and s.ratio() >= 0.6:
                near.append((s.ratio(), n.split("\x04")[0] == g.split("\x04")[0], n, g))
    pairs = {}
    for _, _, n, g in sorted(near, key=lambda x: x[:2], reverse=True):
        if n not in pairs and g not in pairs.values():
            pairs[n] = g
    return pairs


def diff(src, meta):
    """Порівнює каталог гри з uk.json. Помилки перекладу тут не заважають: їх шукає check."""
    uk = json.load(open(os.path.join(HERE, "uk.json"), encoding="utf8"))
    code = json.load(open(os.path.join(HERE, "code.json"), encoding="utf8"))["texts"]
    with open(src, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        at, size = find(m, "russian")
        cat = {key(e): None for e in parse(m[at:at + size].decode("utf8")) if e["msgid"]}
    lits = set(literals(meta)[3])
    new = [k for k in cat if k not in uk]
    # рядка немає в каталозі: або його прибрали з гри, або розробники забули внести його в каталог
    out = {k: k.split("\x04")[1] for k in uk if k not in cat}
    used = {t for t in out.values() if t.encode() in lits}
    data = os.path.dirname(ASSETS)
    files = [src] + sorted(glob.glob(os.path.join(glob.escape(data), "level*")) + glob.glob(os.path.join(glob.escape(data), "sharedassets*.assets")))
    used |= in_files(set(out.values()) - used, files)
    gone = [k for k, t in out.items() if t not in used]
    pairs = pair(new, gone)
    return {
        "new": [k for k in new if k not in pairs],
        "changed": [(pairs[k], k, uk[pairs[k]]) for k in new if k in pairs],
        "removed": [k for k in gone if k not in pairs.values()],
        "kept": len(out) - len(gone),
        "code": [k for k in code if k.encode() not in lits],
    }


def show(d):
    """Рядки друкуються так, як записані в uk.json, щоб їх можна було просто скопіювати."""
    js = lambda s: json.dumps(s, ensure_ascii=False)
    print(f"НОВІ ({len(d['new'])}): додати в uk.json і перекласти")
    for k in d["new"]:
        print(f' {js(k)}: "",')
    print(f"\nЗМІНЕНІ ({len(d['changed'])}): замінити рядок у uk.json і виправити переклад")
    for old, k, ua in d["changed"]:
        print(f"- {js(old)}: {js(ua)},\n+ {js(k)}: {js(ua)},")
    print(f"\nВИДАЛЕНІ ({len(d['removed'])}): у файлах гри не знайдено, перевірити й прибрати з uk.json")
    for k in d["removed"]:
        print(f" {js(k)}")
    if d["code"]:
        print(f"\nНАПИСИ З КОДУ ({len(d['code'])}): у грі не знайдено, перевірити code.json")
        for k in d["code"]:
            print(f" {js(k)}")
    print(f"\nПоза каталогом, але є у файлах гри (не чіпати): {d['kept']}")


def running():
    return "MoonSweepers.exe" in subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq MoonSweepers.exe"], capture_output=True, text=True, errors="replace").stdout


def patched(path):
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return m.find(MARK) >= 0


def main(cmd):
    if cmd == "diff":
        b = open(META, "rb").read()
        show(diff(BACKUP if patched(ASSETS) else ASSETS, open(META + ".orig", "rb").read() if meta_patched(b) else b))
        return
    if cmd == "check":
        parts, notes = build(BACKUP if patched(ASSETS) else ASSETS)
        b = open(META, "rb").read()
        notes += build_meta(open(META + ".orig", "rb").read() if meta_patched(b) else b)[1]
        print("\n".join(notes))
        print(f"OK: {len(parts)} частин, зауважень {len(notes)}")
        return
    if "MS_ASSETS" not in os.environ and running():
        raise SystemExit("Спершу закрий гру.")
    if cmd == "restore":
        if not patched(ASSETS):
            raise SystemExit("У грі й так оригінал.")
        shutil.copyfile(BACKUP, ASSETS)
        if meta_patched(open(META, "rb").read()):
            shutil.copyfile(META + ".orig", META)
        print("Оригінал повернуто.")
    elif cmd == "apply":
        if patched(ASSETS):
            src = BACKUP
        else:  # чистий файл (перший запуск або після оновлення гри): копію оновити
            shutil.copyfile(ASSETS, BACKUP)
            src = BACKUP
        parts, notes = build(src)
        if not meta_patched(open(META, "rb").read()):
            shutil.copyfile(META, META + ".orig")
        meta, more = build_meta(open(META + ".orig", "rb").read())
        notes += more
        with open(ASSETS, "r+b") as f:
            for at, _, data in parts:
                f.seek(at)
                f.write(data)
        with open(META, "r+b") as f:
            f.write(meta)
        assert os.path.getsize(ASSETS) == os.path.getsize(BACKUP) and patched(ASSETS)
        assert open(META, "rb").read() == meta and meta_patched(meta)
        print("\n".join(more))
        print(f"Готово, українська в грі. Без перекладу: {sum(n.startswith('немає') for n in notes)}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    main(sys.argv[1] if len(sys.argv) > 1 else "")
