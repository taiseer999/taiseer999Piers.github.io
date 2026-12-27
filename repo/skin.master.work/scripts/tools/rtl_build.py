# -*- coding: utf-8 -*-
"""MasterWork RTL (0.78.0): builds xml/Includes_RTL.xml - the Arabic, right-to-left Home screen.

Kodi has no right-to-left layout of its own, so the Home screen is mirrored:
  * the whole screen is mirrored round its upright middle line (zoom -100 % across) - everything that was on the left
    is now on the right: the menu starts at the right, rows run from right to left, the info sits on the right;
  * every picture with content (posters, fanart, logos, icons) and every text is turned back round its own middle,
    so it reads and looks as before, only in its mirrored place; texts are aligned to the right (right <-> left);
  * plain shapes (rounded boxes, fades, masks, dock edges, the arrow) stay mirrored - they belong to the layout;
  * keymap.py swaps Left and Right on the Home screen, so the arrow keys go where they point.
Controls of the Home screen live in the include MWHomeLTR (Includes_Home_Body.xml); this script copies it and every
include it uses into Includes_RTL.xml (names + "_RTL") with the changes above. Run it again after editing them:
    python3 scripts/tools/rtl_build.py            (from the skin folder)
"""
import copy
import os
import re
import sys

try:
    import lxml.etree as ET
    LXML = True
except ImportError:                       # Kodi's Python: plain ElementTree (comments are dropped, the result is the same)
    import xml.etree.ElementTree as ET
    LXML = False

SKIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
XML = os.path.join(SKIN, 'xml')
ROOT_INCLUDE = 'MWHomeLTR'
SUFFIX = '_RTL'
OUT = os.path.join(XML, 'Includes_RTL.xml')

# controls that draw text or content: turned back upright in their mirrored place
TEXT = {'label', 'fadelabel', 'textbox', 'button', 'togglebutton', 'radiobutton', 'edit'}
UPRIGHT = TEXT | {'multiimage', 'videowindow', 'visualisation', 'rss'}
# plain shapes: these may stay mirrored (they are symmetric or belong to the left/right of the layout)
SHAPE = re.compile(r'^(rr\d+.*|white|mask_.*|pill.*|grad_.*|tint_glow|dock_.*|caelestia_fillet_.*|vignette|panel.*|'
                   r'ring_.*|spinner|icons/arrow_right|icons/arrow_left|shadow.*|glow.*|fade.*|bg_.*)\.png$', re.I)
# 0.78.1: a zoom of -100 % across (not rotatey): Kodi turns rotatey round x and z, and center="auto" put the
# y middle into z - the screen moved 1080 back and showed at half size (screen video 2026-12-27)
FLIP = ('<animation effect="zoom" start="-100,100" end="-100,100" time="0" center="auto" '
        'condition="true">Conditional</animation>')


def parse(path):
    if LXML:
        return ET.parse(path, ET.XMLParser(remove_blank_text=False, recover=True))
    return ET.parse(path)


def include_files():
    tree = parse(os.path.join(XML, 'Includes.xml'))
    files = ['Includes.xml'] + [el.get('file') for el in tree.getroot().iter('include') if el.get('file')]
    return [f for f in files if os.path.basename(f) != os.path.basename(OUT)]


def index():
    defs = {}
    for name in include_files():
        path = os.path.join(XML, name)
        if not os.path.isfile(path):
            continue
        for el in parse(path).getroot():
            if getattr(el, 'tag', None) == 'include' and el.get('name'):
                defs.setdefault(el.get('name'), el)
    return defs


def refs(el):
    """names of the includes used under el."""
    out = []
    for inc in el.iter('include'):
        if inc.get('name'):
            continue
        name = inc.get('content') or (inc.text or '').strip()
        if name and '$' not in name:
            out.append(name)
    return out


def has_control(el, defs, seen):
    if any(True for _ in el.iter('control')):
        return True
    for n in refs(el):
        if n in defs and n not in seen:
            seen.add(n)
            if has_control(defs[n], defs, seen):
                return True
    return False


def static_texture(ctl):
    tex = ctl.find('texture')
    if tex is None or tex.text is None:
        return None
    t = tex.text.strip()
    return None if ('$' in t or not t) else t


def first_child(ctl, el):
    ctl.insert(0, el)


def mirror_align(ctl, kind):
    al = ctl.find('align')
    cur = (al.text or '').strip().lower() if al is not None else ''
    if cur in ('center', 'justify'):
        return
    new = 'left' if cur == 'right' else 'right'
    el = ET.Element('align')
    el.text = new
    el.tail = ctl.text
    first_child(ctl, el)


DISPLAY = {'image', 'label', 'fadelabel', 'group', 'textbox', 'multiimage', 'progress'}


def display_row(ctl):
    """0.78.2: a horizontal grouplist that only shows things (the ratings row): turned upright as one piece and aligned
    to the right. Its items keep their own order and spacing - turned one by one, labels of width auto and the
    trailing space after a value put the logos on top of the numbers."""
    if (ctl.get('type') or '').lower() != 'grouplist':
        return False
    o = ctl.find('orientation')
    if o is None or (o.text or '').strip().lower() != 'horizontal':
        return False
    return all((c.get('type') or '').lower() in DISPLAY for c in ctl.iter('control') if c is not ctl)


def num(ctl, tag):
    el = ctl.find(tag)
    try:
        return float(el.text) if el is not None and el.text and '%' not in el.text else None
    except ValueError:
        return None


def row_flip(ctl):
    """0.78.3: center="auto" put a grouplist (the clock row) off its place: its middle is given here when the numbers
    are known (left + width, or right + width at the screen edge)."""
    w, l, r = num(ctl, 'width'), num(ctl, 'left'), num(ctl, 'right')
    if w is not None and l is not None:
        cx = l + w / 2
    elif w is not None and r is not None:
        cx = SCREEN - r - w / 2
    else:
        return FLIP
    h, t = num(ctl, 'height') or 0, num(ctl, 'top') or 0
    return FLIP.replace('center="auto"', 'center="%g,%g"' % (cx, t + h / 2))


SCREEN = 1920


def transform(node, rename):
    skip = set()
    for ctl in node.iter('control'):
        if ctl not in skip and display_row(ctl):
            skip.update(c for c in ctl.iter('control') if c is not ctl)
    for ctl in list(node.iter('control')):
        if ctl in skip:
            continue
        kind = (ctl.get('type') or '').lower()
        if display_row(ctl):
            mirror_align(ctl, kind)
            anim = ET.fromstring(row_flip(ctl))
            anim.tail = '\n'
            ctl.append(anim)
            continue
        upright = False
        if kind in UPRIGHT:
            upright = True
        elif kind == 'image':
            t = static_texture(ctl)
            upright = not (t and SHAPE.match(t))
        if not upright:
            continue
        if kind in TEXT:
            mirror_align(ctl, kind)
        if kind == 'image':
            ar = ctl.find('aspectratio')
            if ar is not None and ar.get('align') in ('left', 'right'):
                ar.set('align', 'right' if ar.get('align') == 'left' else 'left')
        anim = ET.fromstring(FLIP)
        anim.tail = '\n'
        ctl.append(anim)
    for inc in node.iter('include'):
        if inc.get('name'):
            continue
        if inc.get('content') in rename:
            inc.set('content', rename[inc.get('content')])
        elif (inc.text or '').strip() in rename:
            inc.text = rename[inc.text.strip()]


def build():
    defs = index()
    if ROOT_INCLUDE not in defs:
        sys.exit('%s not found' % ROOT_INCLUDE)
    todo, reach = [ROOT_INCLUDE], []
    while todo:
        n = todo.pop()
        if n in reach or n not in defs:
            continue
        reach.append(n)
        todo.extend(refs(defs[n]))
    clones = [n for n in reach if has_control(defs[n], defs, set())]
    rename = {n: n + SUFFIX for n in clones}
    root = ET.Element('includes')
    root.text = '\n'
    if LXML:
        root.append(ET.Comment(' made by scripts/tools/rtl_build.py - do not edit, run the script again '))
    for n in clones:
        el = copy.deepcopy(defs[n])
        el.set('name', rename[n])
        transform(el, rename)
        el.tail = '\n'
        root.append(el)
    # 0.78.3: the clock / weather row at the left edge (the right edge before the mirror), level with the top bar
    for inc in root:
        if inc.get('name') == 'ClockWeather' + SUFFIX:
            g = inc.find('control')
            for tag, val in (('right', '40'), ('top', '10')):
                g.find(tag).text = val
            for al in g.findall('align')[1:]:
                g.remove(al)
            g.find('align').text = 'left'           # turned upright: its own left is the left of the screen
            for a in g.findall('animation'):
                g.remove(a)
            g.append(ET.fromstring(row_flip(g)))
    # 0.78.3: the trailer video windows are not mirrored (Kodi draws the video in its own place): they are taken out and
    # put before the mirror, with their left edge mirrored by the numbers
    videos = []
    for inc in root:
        if inc.get('name') == ROOT_INCLUDE + SUFFIX:
            for v in [c for c in inc if getattr(c, 'tag', None) == 'control' and c.get('type') == 'videowindow']:
                inc.remove(v)
                for a in v.findall('animation'):
                    if a.get('effect') == 'zoom' and a.get('start') == '-100,100':
                        v.remove(a)
                l, w = num(v, 'left'), num(v, 'width')
                if l is not None and w is not None:
                    v.find('left').text = '%g' % (SCREEN - l - w)
                videos.append(v)
    # the mirror itself, round the middle of the screen
    wrap = ET.SubElement(root, 'include', name='MWHomeRTL')
    for v in videos:
        wrap.append(v)
    grp = ET.SubElement(wrap, 'control', type='group')
    grp.append(ET.fromstring(FLIP))
    inc = ET.SubElement(grp, 'include')
    inc.text = ROOT_INCLUDE + SUFFIX
    data = ET.tostring(root, encoding='utf-8')
    with open(OUT, 'wb') as fh:
        fh.write(b'<?xml version="1.0" encoding="UTF-8"?>\n' + data + b'\n')
    return len(clones)


if __name__ == '__main__':
    print('Includes_RTL.xml: %d includes' % build())
