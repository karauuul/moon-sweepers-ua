"""Moon Sweepers: українська замість російської. Без залежностей.
  python patch.py lint      перевірити uk.json без файлів гри (це ж запускає GitHub)
  python patch.py check     перевірити переклад проти файлів гри (нічого не змінює)
  python patch.py diff      після оновлення гри: які рядки нові, змінені й видалені проти uk.json (нічого не змінює)
  python patch.py apply     зробити копію оригіналу і вписати українську (гра має бути закрита)
  python patch.py restore   повернути оригінал
Копій дві: повна resources.assets.orig і коротка resources.assets.ua-backup, спільна з програмою-інсталятором
(installer/Installer.cs). Тож ставити й повертати оригінал можна будь-чим із двох, у будь-якому порядку.
Правити переклад у uk.json (ключ = англійський рядок); uk/0*.txt лише чернетки за номерами. Після
оновлення гри запусти apply ще раз, а нові рядки лишаються англійськими, доки їх не додати в uk.json.
Ключі uk.json, яких немає в каталозі гри, дописуються в його кінець: розробники забули їх туди внести.
code.json: написи, що гра бере з коду без перекладача (кг, м, кВт…), їх міняємо в global-metadata.dat.
"""
import collections, difflib, glob, hashlib, json, mmap, os, re, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Moon Sweepers\MoonSweepers_Data"
ASSETS = os.environ.get("MS_ASSETS") or os.path.join(GAME, "resources.assets")  # MS_ASSETS: проба на копії
ORIG = ASSETS + ".orig"
BACKUP = ASSETS + ".ua-backup"  # формат інсталятора: лише змінені шматки й SHA-256 цілого оригіналу
MAGIC = b"\x05MSUA1"  # так BinaryWriter у C# пише рядок "MSUA1"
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


def problems(en, ua):
    """Помилки одного перекладу, які видно без файлів гри."""
    out = []
    if collections.Counter(TOKEN.findall(en)) != collections.Counter(TOKEN.findall(ua)):
        out.append(f"підстановки: {en!r} -> {ua!r}")
    if en.count("\n") != ua.count("\n") or en != en.strip() and ua == ua.strip():
        out.append(f"переноси/пробіли: {en!r} -> {ua!r}")
    if re.search("[ыэъё]", ua, re.I) or not ua.strip():
        out.append(f"не українська або порожньо: {en!r} -> {ua!r}")
    return out


def lint(path):
    """Перевіряє uk.json сам по собі: англійський оригінал є в ключах. Повертає (кількість рядків, помилки)."""
    try:
        with open(path, encoding="utf8") as f:
            pairs = json.load(f, object_pairs_hook=lambda p: p)
    except ValueError as e:  # і зламаний JSON, і не UTF-8
        return 0, [f"не читається як JSON: {e}"]
    if not isinstance(pairs, list) or not pairs or not all(isinstance(p, tuple) for p in pairs):
        return 0, ["має бути непорожній об'єкт «ключ: переклад»"]
    errors = [f"ключ повторюється: {k!r}" for k, n in collections.Counter(k for k, _ in pairs).items() if n > 1]
    for k, ua in pairs:
        if k.count("\x04") != 1:
            errors.append(f"у ключі має бути рівно один \\u0004: {k!r}")
        elif not isinstance(ua, str):
            errors.append(f"переклад має бути рядком: {k!r}")
        else:
            errors += problems(k.split("\x04")[1], ua)
    return len(pairs), errors


def build(src):
    """src: байти оригіналу. Повертає [(зміщення, старий розмір, нові байти)] і список зауважень."""
    uk = json.load(open(os.path.join(HERE, "uk.json"), encoding="utf8"))
    notes, parts = [], []
    with mmap.mmap(-1, len(src)) as m:
        m.write(src)
        m.seek(0)  # find шукає від поточної позиції
        at, size = find(m, "russian")
        text = m[at:at + size].decode("utf8")
        if sum(c in "іїєґ" for c in text) > 1000:  # та сама перевірка, що в інсталяторі
            raise SystemExit("У грі вже є інший український переклад, це не оригінал.")
        cat = parse(text)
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
                errors += problems(en, ua)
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


def in_files(texts, src, paths):
    """Які з рядків записані у файлах Unity (u32 довжина, текст), тобто гра бере їх зі сцен чи об'єктів."""
    left = {t: struct.pack("<I", len(t.encode())) + t.encode() for t in texts}
    found = {t for t, raw in left.items() if raw in src}
    left = {t: raw for t, raw in left.items() if t not in found}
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
    """src, meta: байти оригіналів. Порівнює каталог гри з uk.json. Помилки перекладу тут не заважають: їх шукає check."""
    uk = json.load(open(os.path.join(HERE, "uk.json"), encoding="utf8"))
    code = json.load(open(os.path.join(HERE, "code.json"), encoding="utf8"))["texts"]
    at, size = find(src, "russian")
    cat = {key(e): None for e in parse(src[at:at + size].decode("utf8")) if e["msgid"]}
    lits = set(literals(meta)[3])
    new = [k for k in cat if k not in uk]
    # рядка немає в каталозі: або його прибрали з гри, або розробники забули внести його в каталог
    out = {k: k.split("\x04")[1] for k in uk if k not in cat}
    used = {t for t in out.values() if t.encode() in lits}
    data = os.path.dirname(ASSETS)
    files = sorted(glob.glob(os.path.join(glob.escape(data), "level*")) + glob.glob(os.path.join(glob.escape(data), "sharedassets*.assets")))
    used |= in_files(set(out.values()) - used, src, files)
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


def read(path):
    with open(path, "rb") as f:
        return f.read()


def save(path, data):
    """Через тимчасовий файл: обірваний запис не зіпсує того, що вже лежить на місці."""
    with open(path + ".tmp", "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def load_backup(cur):
    """Оригінал із копії .ua-backup або None, якщо копії немає чи вона не від цього файлу (SHA-256 не збігся)."""
    if not os.path.exists(BACKUP):
        return None
    b, res, pos = read(BACKUP), bytearray(cur), len(MAGIC) + 44
    try:
        size, sha, count = struct.unpack_from("<q32si", b, len(MAGIC))
        if not b.startswith(MAGIC) or size != len(cur):
            return None
        for _ in range(count):
            at, n = struct.unpack_from("<qi", b, pos)
            res[at:at + n] = b[pos + 12:pos + 12 + n]
            pos += 12 + n
    except struct.error:
        return None
    return bytes(res) if hashlib.sha256(res).digest() == sha else None


def save_backup(orig, parts):
    out = [MAGIC, struct.pack("<q32si", len(orig), hashlib.sha256(orig).digest(), len(parts))]
    for at, size, _ in parts:
        out += [struct.pack("<qi", at, size), orig[at:at + size]]
    save(BACKUP, b"".join(out))


def interrupted(cur, orig):
    """Мітки нема, але запис обірвався. Каталог пишеться першим, а прапор останнім, тож видно обидва випадки:
    після обірваного встановлення в каталозі більше українських літер, після обірваного повернення прапор ще підмінений."""
    def letters(b):
        at, size = find(b, "russian")
        return sum(c in "іїєґІЇЄҐ" for c in b[at:at + size].decode("utf8", "replace"))
    ru, ua = texture(cur, "russian"), texture(cur, "ua")
    return cur[ru:ru + 132] == cur[ua:ua + 132] or letters(cur) > letters(orig)


def original(cur):
    """Оригінал для поточного файлу гри. Файл із нашою міткою оригіналом не вважаємо ніколи."""
    orig = load_backup(cur)  # першою, бо тільки її можна звірити
    # Без мітки файл чистий: перший запуск або оновлення гри. Сама лише копія, що зійшлася, цього не спростовує:
    # оновлення могло змінити тільки ті шматки, які вона підставляє.
    if MARK not in cur and not (orig and interrupted(cur, orig)):
        return cur
    if orig and MARK not in orig:
        return orig
    if os.path.exists(ORIG) and os.path.getsize(ORIG) == len(cur):
        orig = read(ORIG)
        if MARK not in orig:
            return orig
    raise SystemExit("Переклад уже в грі, а придатної копії оригіналу (.ua-backup чи .orig) немає. "
                     "Перевір цілісність файлів гри у Steam і запусти ще раз.")


def meta_original(cur):
    if not meta_patched(cur):
        return cur
    if os.path.exists(META + ".orig"):
        orig = read(META + ".orig")
        if len(orig) == len(cur) and not meta_patched(orig):
            return orig
    raise SystemExit("global-metadata.dat уже перекладено, а придатної копії .orig немає. "
                     "Перевір цілісність файлів гри у Steam і запусти ще раз.")


def main(cmd):
    if cmd == "lint":
        count, errors = lint(os.path.join(HERE, "uk.json"))
        if errors:
            raise SystemExit("ПОМИЛКИ:\n" + "\n".join(errors))
        print(f"OK: {count} рядків")
        return
    if cmd not in ("check", "diff", "apply", "restore"):
        raise SystemExit(__doc__)
    if cmd not in ("check", "diff") and "MS_ASSETS" not in os.environ and running():
        raise SystemExit("Спершу закрий гру.")
    cur = read(ASSETS)
    orig = original(cur)
    if cmd == "diff":
        show(diff(orig, meta_original(read(META))))
        return
    if cmd == "restore":
        if orig != cur:
            save(ASSETS, orig)
        cur_meta = read(META)
        orig_meta = meta_original(cur_meta)
        if orig_meta != cur_meta:
            save(META, orig_meta)
        print("У грі й так оригінал." if orig == cur and orig_meta == cur_meta else "Оригінал повернуто.")
        return
    parts, notes = build(orig)
    orig_meta = meta_original(read(META))
    meta, more = build_meta(orig_meta)
    if cmd == "check":
        print("\n".join(notes + more))
        print(f"OK: {len(parts)} частин, зауважень {len(notes + more)}")
        return
    new = bytearray(orig)
    for at, size, data in parts:
        new[at:at + size] = data
    # копії оновлюємо лише тепер, коли з оригіналу точно вийшло зібрати переклад
    save(ORIG, orig)
    save_backup(orig, parts)
    save(META + ".orig", orig_meta)
    save(ASSETS, new)
    save(META, meta)
    assert MARK in new and load_backup(read(ASSETS)) == orig
    assert read(META) == meta and meta_patched(meta)
    print("\n".join(more))
    print(f"Готово, українська в грі. Без перекладу: {sum(n.startswith('немає') for n in notes)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    main(sys.argv[1] if len(sys.argv) > 1 else "")
