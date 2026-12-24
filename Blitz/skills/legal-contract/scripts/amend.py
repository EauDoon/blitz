#!/usr/bin/env python3
"""amend.py: edit a contract .docx in place, word by word, without touching its format.

  scan    IN.docx                          fingerprint as JSON (fonts, layout, hidden text parts, protection, signatures)
  apply   IN.docx OUT.docx PLAN.json       clean copy: replacements, heading spacers, keep chain on the signature block
  track   IN.docx OUT.docx PLAN.json --author NAME [--layout]   redline copy: the same changes as tracked changes; --layout also applies spacers and the keep chain
  compare A.docx B.docx                    word level diff of body text, paragraph by paragraph

PLAN.json:
{
  "replacements": [{"id": 1, "old": "exact existing text", "new": "exact new text"}],
  "paragraphs":   [{"insert_after": "<text of an existing paragraph>", "text": "<new sub-clause>"}, {"delete": "<text of an existing paragraph>"}],
  "spacers":      [{"after": "SUBLETTING", "add": 2}, {"after": "DIPLOMATIC CLAUSE", "remove": 6}],
  "keep":         {"start": "^(IN WITNESS|SIGNED|EXECUTED)", "stop": "^(List of|LIST OF|Schedule|SCHEDULE|Annex|ANNEX|Appendix|APPENDIX|Inventory|INVENTORY)"}
}
Every "old" must occur exactly once across all text parts, or nothing is written.
"""
import sys, re, json, copy, zipfile, difflib, datetime
from lxml import etree

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS = {'w': W}
def q(tag): return f'{{{W}}}{tag}'
TEXT_PARTS = re.compile(r'^word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$')
STOP_DEFAULT = r'^(List of|LIST OF|Schedule|SCHEDULE|Annex|ANNEX|Appendix|APPENDIX|Inventory|INVENTORY)'
START_DEFAULT = r'^(IN WITNESS|SIGNED,? (SEALED|by|BY|for|FOR)|Signed,? (sealed|by|for)|EXECUTED (by|BY|as|AS)|Executed (by|as))'


class Docx:
    def __init__(self, path):
        self.path = path
        try:
            with zipfile.ZipFile(path) as z:
                self.names = z.namelist()
                self.raw = {n: z.read(n) for n in self.names}
            self.xml = {n: etree.fromstring(self.raw[n]) for n in self.names if TEXT_PARTS.match(n)}
        except Exception as e:  # damaged data raises zipfile, zlib, lxml and other types
            raise SystemExit(f'{path!r} does not open as a .docx ({e}); pasted or extracted text is not a base file')
        if 'word/document.xml' not in self.xml:
            raise SystemExit(f'{path!r} has no word/document.xml; it is not a Word document')

    def save(self, out):
        zo = zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED)
        order = ['[Content_Types].xml'] + [n for n in self.names if n != '[Content_Types].xml']
        for n in order:
            if n.endswith('/'):
                continue
            data = self.raw[n]
            if n in self.xml:
                data = etree.tostring(self.xml[n], xml_declaration=True, encoding='UTF-8', standalone=True)
            zo.writestr(n, data)
        zo.close()

    def max_id(self):
        m = 0
        for root in self.xml.values():
            for el in root.iter():
                v = el.get(q('id'))
                if v and v.lstrip('-').isdigit():
                    m = max(m, int(v))
        return m


# ---------- text model: a paragraph as characters mapped back to w:t nodes ----------

def ptext(p):
    return ''.join(t.text or '' for t in p.iter(q('t')) if t.getparent().getparent() is not None and not _in_del(t))

def _in_del(el):
    """Deleted text, or the old place of text that a tracked move took elsewhere."""
    a = el.getparent()
    while a is not None:
        if a.tag in (q('del'), q('moveFrom')):
            return True
        a = a.getparent()
    return False

def para_chars(p):
    """List of (t_element, index_in_t, char) for the paragraph's live text; tabs count as one char."""
    chars = []
    for r in p.iter(q('r')):
        if _in_del(r):
            continue
        for child in r:
            if child.tag == q('t'):
                for i, ch in enumerate(child.text or ''):
                    chars.append((child, i, ch))
            elif child.tag == q('tab'):
                chars.append((child, 0, '\t'))
            elif child.tag in (q('br'), q('cr'), q('sym'), q('noBreakHyphen'), q('softHyphen'), q('fldChar'), q('instrText'), q('drawing'), q('pict')):
                chars.append((child, 0, '\n'))
    return chars

def find_matches(doc, old):
    hits = []
    for name, root in doc.xml.items():
        for p in root.iter(q('p')):
            chars = para_chars(p)
            s = ''.join(c for _, _, c in chars)
            start = 0
            while True:
                i = s.find(old, start)
                if i < 0:
                    break
                hits.append((name, p, chars, i))
                start = i + 1
    return hits

def set_t(t, text):
    t.text = text
    if text.startswith(' ') or text.endswith(' ') or '  ' in text:
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')

def text_span(chars, i, n):
    """The span chars[i:i+n] as {w:t: (start, end)} in document order; refused unless every character is plain text."""
    span = {}
    for t, k, _ in chars[i:i + n]:
        if t.tag != q('t'):
            raise SystemExit('replacement span starts on or crosses a tab, break or field; split the change in two')
        span[t] = (span.get(t, (k, 0))[0], k + 1)
    return span

def replace_span(chars, i, n, new):
    """Replace chars[i:i+n] with new, writing into the first w:t of the span and blanking the rest."""
    for t, (lo, hi) in text_span(chars, i, n).items():
        txt = t.text or ''
        set_t(t, txt[:lo] + new + txt[hi:])
        new = ''


# ---------- apply ----------

def blank(p):
    return not p.xpath('.//w:t[normalize-space(.)!=""] | .//w:delText | .//w:tab | .//w:br | .//w:fldChar | .//w:fldSimple | .//w:bookmarkStart | .//w:drawing | .//w:pict', namespaces=NS)

def spacer_ops(doc, ops):
    body = doc.xml['word/document.xml']
    for op in ops:
        heads = [p for p in body.iter(q('p')) if ptext(p).strip() == op['after']]
        if len(heads) != 1:
            raise SystemExit(f"heading {op['after']!r} found {len(heads)} times, need exactly 1")
        h = heads[0]
        parent = h.getparent()
        sibs = [e for e in parent if e.tag == q('p')]
        idx = sibs.index(h)
        following = sibs[idx + 1:]
        if op.get('add'):
            template = next((s for s in following if blank(s)), None)
            if template is None:
                template = next((s for s in sibs if blank(s)), None)
            if template is None:
                raise SystemExit('no blank paragraph to clone in this cell')
            for _ in range(op['add']):
                h.addnext(copy.deepcopy(template))
        if op.get('remove'):
            removed = 0
            for s in following:
                if removed == op['remove']:
                    break
                if not blank(s):
                    break
                if s is sibs[-1]:
                    raise SystemExit('refusing to remove the last paragraph of a cell')
                parent.remove(s); removed += 1
            if removed != op['remove']:
                raise SystemExit(f"could remove only {removed} of {op['remove']} blanks after {op['after']!r}")

def _para_by_text(doc, text):
    body = doc.xml['word/document.xml']
    ps = [p for p in body.iter(q('p')) if ptext(p).strip() == text.strip()]
    if len(ps) != 1:
        raise SystemExit(f"paragraph {text[:50]!r} found {len(ps)} times, need exactly 1")
    return ps[0]

def _props(el):
    """A copy of w:rPr or w:pPr for new text, without the revision marks and section break of the original."""
    new = copy.deepcopy(el)
    for tag in ('rPrChange', 'pPrChange', 'sectPr', 'numberingChange'):
        for old in list(new.iter(q(tag))):
            old.getparent().remove(old)
    marks = ('ins', 'del', 'moveFrom', 'moveTo')
    for mark in new.xpath(' | '.join(f'self::w:rPr/w:{m} | w:rPr/w:{m}' for m in marks), namespaces=NS):
        mark.getparent().remove(mark)
    return new

def _mark(tag, rev, author, date):
    el = etree.Element(q(tag)); el.set(q('id'), str(rev)); el.set(q('author'), author); el.set(q('date'), date)
    return el

def paragraph_ops(doc, ops, tracked):
    """ops: [{"insert_after": "<existing paragraph text>", "text": "<new>"}, {"delete": "<existing paragraph text>"}].
    tracked: None for the clean copy, else (next_id_list, author, date) to write revision marks."""
    for op in ops:
        if 'insert_after' in op:
            anchor = _para_by_text(doc, op['insert_after'])
            new = copy.deepcopy(anchor)
            runs = [r for r in new.iter(q('r'))]
            rpr = _props(runs[0].find(q('rPr'))) if runs and runs[0].find(q('rPr')) is not None else None
            for el in list(new):
                new.remove(el)
            if anchor.find(q('pPr')) is not None:
                new.append(_props(anchor.find(q('pPr'))))
            r = etree.SubElement(new, q('r'))
            if rpr is not None:
                r.append(rpr)
            t = etree.SubElement(r, q('t')); set_t(t, op['text'])
            if tracked:
                ids, author, date = tracked
                ppr = new.find(q('pPr'))
                if ppr is None:
                    ppr = etree.Element(q('pPr')); new.insert(0, ppr)
                prpr = ppr.find(q('rPr'))
                if prpr is None:
                    prpr = etree.SubElement(ppr, q('rPr'))
                prpr.insert(0, _mark('ins', ids[0], author, date)); ids[0] += 1
                ins = _mark('ins', ids[0], author, date); ids[0] += 1
                new.remove(r); ins.append(r); new.append(ins)
            anchor.addnext(new)
        elif 'delete' in op:
            p = _para_by_text(doc, op['delete'])
            cell = p.getparent()
            others = [e.tag for e in cell if e is not p and e.tag in (q('p'), q('tbl'), q('sdt'))]
            if not tracked and cell.tag in (q('tc'), q('sdtContent')) and others[-1:] in ([], [q('tbl')]):
                for el in list(p):  # a cell must end with a paragraph, so keep this one empty
                    if el.tag != q('pPr'):
                        p.remove(el)
            elif not tracked:
                cell.remove(p)
            else:
                ids, author, date = tracked
                ppr = p.find(q('pPr'))
                if ppr is None:
                    ppr = etree.Element(q('pPr')); p.insert(0, ppr)
                # schema order: w:rPr comes before w:sectPr and w:pPrChange, and w:del after w:ins
                prpr = ppr.find(q('rPr'))
                if prpr is None:
                    prpr = etree.Element(q('rPr'))
                    late = next((el for el in ppr if el.tag in (q('sectPr'), q('pPrChange'))), None)
                    ppr.append(prpr) if late is None else late.addprevious(prpr)
                prpr.insert(len(prpr.findall(q('ins'))), _mark('del', ids[0], author, date)); ids[0] += 1
                # runs can sit inside a hyperlink, a content control or an earlier insertion, not only under w:p
                own = [r for r in p.iter(q('r')) if not _in_del(r) and next(r.iterancestors(q('p'))) is p]
                for r in own:
                    d = _mark('del', ids[0], author, date); ids[0] += 1
                    r.getparent().replace(r, d); d.append(r)
                    for tag, deleted in (('t', 'delText'), ('instrText', 'delInstrText')):
                        for el in r.findall(q(tag)):
                            el.tag = q(deleted)
        else:
            raise SystemExit(f'unknown paragraph op {op}')

def keep_chain(doc, cfg):
    body = doc.xml['word/document.xml']
    start = re.compile(cfg.get('start') or START_DEFAULT)
    stop = re.compile(cfg.get('stop') or STOP_DEFAULT)
    paras = list(body.iter(q('p')))
    texts = [ptext(p).strip() for p in paras]
    starts = [k for k, t in enumerate(texts) if start.match(t)]
    if not starts:
        print('WARNING: no signature block found (no paragraph matches the start pattern); no keep chain set. Check the last page by eye.')
        return None
    i = starts[0]
    j = next((k for k in range(i + 1, len(paras)) if stop.match(texts[k])), len(paras))
    while j - 1 > i and not texts[j - 1]:
        j -= 1
    chain = paras[i:j]
    if len(chain) > 40 and not cfg.get('start'):
        raise SystemExit(f"keep chain would span {len(chain)} paragraphs from {texts[i][:30]!r}; that is not a signature block. Set keep.start to the exact first line of the block")
    rows = []
    for k, p in enumerate(chain):
        ppr = p.find(q('pPr'))
        if ppr is None:
            ppr = etree.Element(q('pPr')); p.insert(0, ppr)
        # schema order inside w:pPr: pStyle, keepNext, keepLines, then the rest
        for tag in (['keepNext', 'keepLines'] if k < len(chain) - 1 else ['keepLines']):
            if ppr.find(q(tag)) is None:
                pos = 0
                for el in ppr:
                    if el.tag in (q('pStyle'), q('keepNext')) and not (tag == 'keepNext' and el.tag == q('keepNext')):
                        pos = ppr.index(el) + 1
                ppr.insert(pos, etree.Element(q(tag)))
        tr = p.getparent()
        while tr is not None and tr.tag != q('tr'):
            tr = tr.getparent()
        if tr is not None and tr not in rows:
            rows.append(tr)
    for tr in rows:
        trpr = tr.find(q('trPr'))
        if trpr is None:
            trpr = etree.Element(q('trPr')); tr.insert(0, trpr)
        if trpr.find(q('cantSplit')) is None:
            trpr.append(etree.Element(q('cantSplit')))
    return len(chain), texts[i], texts[j - 1]

def locate(doc, plan):
    """Match every row on the unedited text, so the clean copy and the redline take the same rows.
    Returns (row, chars, start), last position of a paragraph first: an edit leaves the earlier positions valid."""
    found = []
    for rp in plan.get('replacements', []):
        hits = find_matches(doc, rp['old'])
        if len(hits) != 1:
            raise SystemExit(f"row {rp.get('id')}: old text found {len(hits)} times, need exactly 1: {rp['old'][:60]!r}")
        _, p, chars, i = hits[0]
        text_span(chars, i, len(rp['old']))
        found.append((rp, p, chars, i))
    found.sort(key=lambda x: (id(x[1]), -x[3]))
    for (late, p, _, start), (early, other, _, i) in zip(found, found[1:]):
        if p is other and i + len(early['old']) > start:
            raise SystemExit(f"row {early.get('id')} overlaps row {late.get('id')} in the same paragraph; merge them into one row")
    return [(rp, chars, i) for rp, _, chars, i in found]

def do_apply(inp, out, plan):
    doc = Docx(inp)
    if any(n.startswith('_xmlsignatures/') for n in doc.names):
        raise SystemExit('this file carries a digital signature; editing invalidates it. Stop and ask.')
    found = locate(doc, plan)
    for rp, chars, i in found:
        replace_span(chars, i, len(rp['old']), rp['new'])
    paragraph_ops(doc, plan.get('paragraphs', []), tracked=None)
    spacer_ops(doc, plan.get('spacers', []))
    info = None
    if plan.get('keep') is not None:
        info = keep_chain(doc, plan['keep'])
    doc.save(out)
    print(f"applied {len(found)} replacement(s), {len(plan.get('paragraphs', []))} paragraph op(s), {len(plan.get('spacers', []))} spacer op(s)" +
          (f", keep chain of {info[0]} paragraphs from {info[1][:30]!r} to {info[2][:30]!r}" if info else ', no keep chain'))


# ---------- track ----------

def split_run_at(t, k):
    """Split the run holding w:t `t` before character k. The rest of the run moves to a new run after it:
    t's text[k:] and every tab, break or text node that follows t, in order. Returns the w:t that starts the new run."""
    r = t.getparent()
    r2 = etree.Element(r.tag, r.attrib)
    rpr = r.find(q('rPr'))
    if rpr is not None:
        r2.append(copy.deepcopy(rpr))
    after = list(t.itersiblings())
    text = t.text or ''
    if k == 0:
        t2 = t
        r2.append(t)
    elif k < len(text):
        t2 = etree.SubElement(r2, q('t'))
        set_t(t2, text[k:])
        set_t(t, text[:k])
    else:
        t2 = None
    for el in after:
        r2.append(el)
    r.addnext(r2)
    return t2

def starts_run(t):
    return all(el.tag == q('rPr') for el in t.itersiblings(preceding=True))

def isolate(t, lo, hi):
    """Give characters lo to hi of w:t `t` a run of their own, in place, and return that run."""
    if hi < len(t.text or '') or t.getnext() is not None:
        split_run_at(t, hi)
    if lo > 0 or not starts_run(t):
        t = split_run_at(t, lo)
    return t.getparent()

def do_track(inp, out, plan, author, layout=False):
    doc = Docx(inp)
    if any(n.startswith('_xmlsignatures/') for n in doc.names):
        raise SystemExit('this file carries a digital signature; editing invalidates it. Stop and ask.')
    next_id = doc.max_id() + 1
    date = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    for rp, chars, i in locate(doc, plan):
        runs = [isolate(t, lo, hi) for t, (lo, hi) in text_span(chars, i, len(rp['old'])).items()]
        # Mark each run where it stands. A note reference, comment mark or earlier deletion inside the span
        # keeps its place, so accepting gives the clean copy and rejecting gives the original.
        dels = []
        for r in runs:
            for t in r.findall(q('t')):
                t.tag = q('delText')
            if dels and r.getprevious() is dels[-1]:
                dels[-1].append(r)
            else:
                d = _mark('del', next_id, author, date); next_id += 1
                r.getparent().replace(r, d); d.append(r); dels.append(d)
        ins = _mark('ins', next_id, author, date); next_id += 1
        nr = etree.SubElement(ins, q('r'))
        rpr = runs[0].find(q('rPr'))
        if rpr is not None:
            nr.append(_props(rpr))
        nt = etree.SubElement(nr, q('t')); set_t(nt, rp['new'])
        dels[0].addnext(ins)
    ids = [next_id]
    paragraph_ops(doc, plan.get('paragraphs', []), tracked=(ids, author, date))
    next_id = ids[0]
    if layout:
        spacer_ops(doc, plan.get('spacers', []))
        if plan.get('keep') is not None:
            keep_chain(doc, plan['keep'])
    # a split run or a cloned spacer copies a formatting revision; give each copy an id of its own
    seen = set()
    for root in doc.xml.values():
        for change in root.iter(q('rPrChange')):
            if change.get(q('id')) in seen:
                change.set(q('id'), str(next_id)); next_id += 1
            seen.add(change.get(q('id')))
    doc.save(out)
    print(f"tracked {len(plan.get('replacements', []))} replacement(s) and {len(plan.get('paragraphs', []))} paragraph op(s) under {author!r}, revision ids up to {next_id - 1}" + (', layout applied' if layout else ''))


# ---------- compare ----------

def body_paras(path):
    doc = Docx(path)
    out = []
    for name in ['word/document.xml'] + sorted(n for n in doc.xml if n != 'word/document.xml'):
        for p in doc.xml[name].iter(q('p')):
            t = ptext(p)
            if t.strip():
                out.append(t if name == 'word/document.xml' else f'[{name.split("/")[-1]}] {t}')
    tracked = sum(len(r.findall(f'.//{q(tag)}')) for r in doc.xml.values() for tag in ('ins', 'del', 'moveFrom', 'moveTo'))
    return out, tracked

def do_compare(a, b):
    pa, ta = body_paras(a)
    pb, tb = body_paras(b)
    sm = difflib.SequenceMatcher(None, pa, pb, autojunk=False)
    changes = 0
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op == 'equal':
            continue
        changes += 1
        print(f'--- paragraph {a1 + 1} ({op})')
        for x in pa[a1:a2]:
            print('  OLD: ' + x)
        for y in pb[b1:b2]:
            print('  NEW: ' + y)
        if op == 'replace' and a2 - a1 == 1 and b2 - b1 == 1:
            wa, wb = pa[a1].split(), pb[b1].split()
            wm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
            for wop, i1, i2, j1, j2 in wm.get_opcodes():
                if wop != 'equal':
                    print(f'      {wop}: {" ".join(wa[i1:i2])!r} -> {" ".join(wb[j1:j2])!r}')
    print(f'COMPARE: {changes} changed paragraph block(s); tracked-change marks in B: {tb}')


# ---------- scan ----------

def do_scan(inp):
    doc = Docx(inp)
    body = doc.xml['word/document.xml']
    d = doc.raw['word/document.xml'].decode('utf8', 'replace')
    settings = doc.raw.get('word/settings.xml', b'').decode('utf8', 'replace')
    paras = list(body.iter(q('p')))
    texts = [ptext(p).strip() for p in paras]
    typed = sum(1 for t in texts if re.match(r'^(\(?[0-9]+[\.\)]|\([a-z]\)|[a-z]\)|[ivx]+\))\s', t))
    auto = sum(1 for p in paras if p.find(f'{q("pPr")}/{q("numPr")}') is not None)
    tbls = body.findall(f'.//{q("tbl")}')
    heading_col = None
    for ti, t in enumerate(tbls):
        for row in t.findall(q('tr')):
            cells = row.findall(q('tc'))
            for ci, c in enumerate(cells):
                ps = [ptext(p).strip() for p in c.iter(q('p'))]
                nonblank = [x for x in ps if x]
                if len(ps) >= 6 and nonblank and sum(1 for x in nonblank if x.isupper() and len(x) < 50) >= 0.6 * len(nonblank):
                    heading_col = {'table_index': ti, 'cell_index': ci, 'headings': len(nonblank), 'blank_spacers': len(ps) - len(nonblank)}
    split_hint = None
    if heading_col is not None:
        t = tbls[heading_col['table_index']]
        cols = [int(g.get(q('w'))) for g in t.findall(f'{q("tblGrid")}/{q("gridCol")}')]
        sect0 = body.find(f'.//{q("sectPr")}')
        pgw = int(sect0.find(q('pgSz')).get(q('w'))) if sect0 is not None and sect0.find(q('pgSz')) is not None else None
        left = int(sect0.find(q('pgMar')).get(q('left'))) if sect0 is not None and sect0.find(q('pgMar')) is not None else 0
        ind = t.find(f'{q("tblPr")}/{q("tblInd")}')
        left += int(ind.get(q('w'))) if ind is not None and ind.get(q('w')) else 0
        if cols and pgw:
            split_hint = round((left + sum(cols[:heading_col['cell_index']])) / pgw - 0.02, 2)
        heading_col['split_hint'] = split_hint
    sect = body.find(f'.//{q("sectPr")}')
    pg = sect.find(q('pgSz')) if sect is not None else None
    mar = sect.find(q('pgMar')) if sect is not None else None
    info = {
        'file': inp,
        'signed': any(n.startswith('_xmlsignatures/') for n in doc.names),
        'protection': re.findall(r'<w:documentProtection[^>]*w:edit="([^"]+)"', settings),
        'embedded_fonts': 'embedTrueTypeFonts' in settings or any(n.startswith('word/fonts/') for n in doc.names),
        'fonts': sorted(set(re.findall(r'(?:w:ascii|w:hAnsi)="([^"]+)"', d + doc.raw.get('word/styles.xml', b'').decode('utf8', 'replace'))
                            + re.findall(r'<a:latin typeface="([^"]+)"', doc.raw.get('word/theme/theme1.xml', b'').decode('utf8', 'replace'))) - {''}),
        'sizes_half_points': sorted(set(re.findall(r'<w:sz w:val="(\d+)"', d)), key=int),
        'page': {'w': pg.get(q('w')) if pg is not None else None, 'h': pg.get(q('h')) if pg is not None else None,
                 'margins': {k: mar.get(q(k)) for k in ('top', 'bottom', 'left', 'right')} if mar is not None else None},
        'paragraphs': len(paras), 'tables': len(tbls), 'sections': d.count('<w:sectPr'),
        'numbering': {'auto': auto, 'typed': typed},
        'heading_column': heading_col,
        'text_parts': [n for n in doc.xml if any(t.text for t in doc.xml[n].iter(q('t')))],
        'hidden_text': {'content_controls': d.count('<w:sdt>') + d.count('<w:sdt '), 'text_boxes': d.count('<w:txbxContent'),
                        'fields': d.count('<w:fldChar') + d.count('<w:fldSimple'), 'bookmarks': d.count('<w:bookmarkStart'),
                        'comments': 'word/comments.xml' in doc.names, 'tracked_changes': sum(d.count(f'<w:{tag} ') for tag in ('ins', 'del', 'moveFrom', 'moveTo'))},
        'signature_block_starts': [t[:40] for t in texts if re.match(START_DEFAULT, t)],
    }
    print(json.dumps(info, indent=2))


def read_plan(path):
    try:
        with open(path, encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(f'cannot read plan {path!r} ({e}); it must be UTF-8 JSON shaped like PLAN.json in the header of amend.py')


def main(argv):
    need = {'scan': 3, 'apply': 5, 'track': 5, 'compare': 4}
    if len(argv) < 2 or argv[1] not in need:
        print(__doc__); return 2
    if len(argv) < need[argv[1]]:
        raise SystemExit(f'{argv[1]} needs {need[argv[1]] - 2} file argument(s), got {len(argv) - 2}; usage is in the header of amend.py')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')  # a legacy Windows console cannot print every clause
    cmd = argv[1]
    if cmd == 'scan':
        do_scan(argv[2])
    elif cmd == 'apply':
        do_apply(argv[2], argv[3], read_plan(argv[4]))
    elif cmd == 'track':
        author = argv[argv.index('--author') + 1] if '--author' in argv[:-1] else None
        if not author:
            raise SystemExit('track needs --author "Name as he signs"')
        do_track(argv[2], argv[3], read_plan(argv[4]), author, layout='--layout' in argv)
    elif cmd == 'compare':
        do_compare(argv[2], argv[3])
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv))
