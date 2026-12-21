"""Додає в Jost з гри літери І Ї Є Ґ і ї є ґ (номери старих гліфів не міняються, розмір файлу той самий). Треба fonttools."""
import glob, io, os
from fontTools.ttLib import TTFont
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.reverseContourPen import ReverseContourPen

here = os.path.dirname(os.path.abspath(__file__))
for path in glob.glob(os.path.join(here, "fonts", "*.orig.ttf")):
    size = os.path.getsize(path)
    f = TTFont(path)
    cmap, gs, glyf, hmtx = f.getBestCmap(), f.getGlyphSet(), f["glyf"], f["hmtx"]
    add = {0x406: cmap[ord("I")], 0x456: cmap[ord("i")], 0x407: cmap[0xCF], 0x457: cmap[0xEF]}

    def new(name, draw, width):
        pen = TTGlyphPen(None)
        draw(pen)
        g = pen.glyph()
        g.recalcBounds(glyf)
        f.setGlyphOrder(f.getGlyphOrder() + [name]) if name not in f.getGlyphOrder() else None
        glyf.glyphs[name] = g
        glyf.glyphOrder = f.getGlyphOrder()
        hmtx[name] = (width, g.xMin)

    def flat(ch):
        rec = DecomposingRecordingPen(gs)
        gs[cmap[ord(ch)]].draw(rec)
        return rec

    for code, src, name in ((0x404, "Э", "uni0404"), (0x454, "э", "uni0454")):  # є = дзеркальне э
        w, rec = hmtx[cmap[ord(src)]][0], flat(src)
        new(name, lambda p: rec.replay(TransformPen(ReverseContourPen(p), (-1, 0, 0, 1, w, 0))), w)
        add[code] = name
    for code, src, name in ((0x490, "Г", "uni0490"), (0x491, "г", "uni0491")):  # ґ = г із гачком угору
        g = glyf[cmap[ord(src)]]
        g.recalcBounds(glyf)
        stem = max(40, round(hmtx[cmap[ord("l")]][0] - 2 * hmtx[cmap[ord("l")]][1]))
        x, y, up = g.xMax, g.yMax, round((g.yMax - g.yMin) * 0.2)
        rec = flat(src)

        def draw(p):
            rec.replay(p)
            p.moveTo((x - stem, y - stem // 2)); p.lineTo((x - stem, y + up)); p.lineTo((x, y + up)); p.lineTo((x, y - stem // 2)); p.closePath()
        new(name, draw, hmtx[cmap[ord(src)]][0])
        add[code] = name
    for t in f["cmap"].tables:
        if t.isUnicode():
            t.cmap.update(add)
    for t in ("fpgm", "prep", "cvt ", "gasp", "DSIG", "hdmx", "VDMX", "LTSH"):  # хінтинг для SDF не потрібен, звільняє місце
        if t in f:
            del f[t]
    for n in f.getGlyphOrder():
        if hasattr(glyf[n], "program"):
            glyf[n].program.fromBytecode(b"")
    f["post"].formatType = 3.0
    buf = io.BytesIO()
    f.save(buf)
    data = buf.getvalue()
    print(os.path.basename(path), size, "->", len(data))
    assert len(data) <= size, "не влазить"
    open(path.replace(".orig.", ".ua."), "wb").write(data + b"\0" * (size - len(data)))
