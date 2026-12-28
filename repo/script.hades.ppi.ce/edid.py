"""What the TV declares: the few fields of its EDID that the System page shows.

Read from the raw EDID (CTA-861 blocks) of the Amlogic HDMI driver. Pure functions; nothing here needs Kodi.
"""
OUI_HDMI, OUI_HF, OUI_DV, OUI_HDR10P = 0x000C03, 0xC45DD8, 0x00D046, 0x90848B
FRL = {1: (3, 3), 2: (3, 6), 3: (4, 6), 4: (4, 8), 5: (4, 10), 6: (4, 12)}  # value -> lanes, Gb/s per lane
SPEAKERS = (('FL', 'FR'), ('LFE',), ('FC',), ('BL', 'BR'), ('BC',), ('FLOC', 'FROC'), (), (),
            ('TFL', 'TFR'), ('TC',), ('TFC',))


def pq_nits(code):
    """A 12-bit PQ code (SMPTE ST 2084) in cd/m2."""
    e = max(0.0, min(1.0, code / 4095.0)) ** (1 / 78.84375)
    return 10000.0 * (max(e - 0.8359375, 0.0) / (18.8515625 - 18.6875 * e)) ** (1 / 0.1593017578125)


def nits(v):
    if v is None:
        return ''
    if v >= 10:
        return str(int(round(v)))
    return ('%.4f' % v).rstrip('0').rstrip('.') or '0'


def _dv(d):
    """The Dolby vendor-specific video block; d starts after the OUI."""
    out = {'dv': 'unread'}
    if not d:
        return out
    ver = d[0] >> 5
    out['dvversion'] = str(ver)
    if ver == 0 and len(d) >= 16:
        out.update(dv='std', dvblack=pq_nits(d[14] << 4 | d[13] >> 4), dvpeak=pq_nits(d[15] << 4 | d[13] & 0xF))
    elif ver == 1 and len(d) >= 7:
        out.update(dv='stdll' if len(d) < 10 and d[3] & 3 == 1 else 'std',
                   dvpeak=100 + 50 * (d[1] >> 1), dvblack=((d[2] >> 1) / 127.0) ** 2)
    elif ver == 2 and len(d) >= 7:
        out.update(dv='stdll' if d[2] & 3 >= 2 else 'll',
                   dvblack=pq_nits(20 * (d[1] >> 3)), dvpeak=pq_nits(2055 + 65 * (d[2] >> 3)))
    return out


def _audio(sads):
    names, best = [], 0
    for a, b, c in sads:
        fmt, ch = a >> 3 & 15, (a & 7) + 1
        if fmt == 1:
            best = max(best, ch)
            continue
        name = {2: 'DD', 6: 'AAC', 7: 'DTS', 10: 'DD+', 11: 'DTS-HD', 12: 'TrueHD'}.get(fmt)
        if fmt in (10, 12) and c & 1:
            name += ' Atmos'
        if name and name not in names:
            names.append(name)
    if best:
        names.insert(0, 'PCM %s' % {1: '1.0', 2: '2.0', 6: '5.1', 8: '7.1'}.get(best, '%d ch' % best))
    return ', '.join(names)


def parse(raw):
    """dict of the declared features, {} for something that is not an EDID."""
    if len(raw) < 128 or raw[:8] != b'\x00\xff\xff\xff\xff\xff\xff\x00':
        return {}
    out = {'name': '', 'hdr': [], 'dv': '', 'frl': '', 'vrrmin': 'none', 'features': [], 'audio': '', 'speakers': []}
    m = raw[8] << 8 | raw[9]
    maker = ''.join(chr(64 + (m >> s & 31)) for s in (10, 5, 0))
    for i in range(54, 126, 18):
        if raw[i:i + 4] == b'\x00\x00\x00\xfc':
            out['name'] = raw[i + 5:i + 18].split(b'\n')[0].decode('ascii', 'replace').strip()
    out['name'] = out['name'] or maker
    sads = []
    for base in range(128, len(raw) - 127, 128):
        blk = raw[base:base + 128]
        if blk[0] != 2:
            continue
        i, end = 4, min(blk[2] or 127, 127)
        while i < end:
            tag, n = blk[i] >> 5, blk[i] & 31
            d = blk[i + 1:i + 1 + n]
            i += n + 1
            if tag == 1:
                sads += [tuple(d[k:k + 3]) for k in range(0, len(d) - 2, 3)]
            elif tag == 4 and len(d) >= 2:
                bits = d[0] | d[1] << 8
                spk = [s for k, names in enumerate(SPEAKERS) if bits >> k & 1 for s in names]
                # with rear centres (bit 6) the "back" pair of a 7.1 layout is the side pair
                if bits >> 6 & 1:
                    spk = [{'BL': 'SL', 'BR': 'SR'}.get(s, s) for s in spk] + ['BL', 'BR']
                out['speakers'] = spk
            elif tag == 3 and len(d) >= 5:
                oui = d[0] | d[1] << 8 | d[2] << 16
                if oui == OUI_HDMI:
                    out['address'] = '%d.%d.%d.%d' % (d[3] >> 4, d[3] & 15, d[4] >> 4, d[4] & 15)
                    if len(d) > 6 and d[6]:
                        out.setdefault('tmds', d[6] * 5)
                elif oui == OUI_HF:
                    _forum(out, d[3:])
            elif tag == 7 and d:
                _extended(out, d)
    out['audio'] = _audio(sads)
    return out


def _forum(out, d):
    """HDMI Forum block (HF-VSDB / HF-SCDB) after its OUI."""
    if len(d) > 1 and d[1]:
        out['tmds'] = d[1] * 5
    if len(d) > 3:
        out['frl'] = d[3] >> 4
    if len(d) > 4:
        for bit, name in ((1, 'ALLM'), (6, 'QMS')):
            if d[4] >> bit & 1 and name not in out['features']:
                out['features'].append(name)
    if len(d) > 6 and d[5] & 63:
        out['vrrmin'], out['vrrmax'] = d[5] & 63, (d[5] & 0xC0) << 2 | d[6]


def _extended(out, d):
    ext, d = d[0], d[1:]
    if ext == 1 and len(d) >= 3:
        oui = d[0] | d[1] << 8 | d[2] << 16
        if oui == OUI_DV:
            out.update(_dv(d[3:]))
        elif oui == OUI_HDR10P and 'HDR10+' not in out['hdr']:
            out['hdr'].append('HDR10+')
    elif ext == 6 and d:
        out['hdr'] = [n for b, n in ((2, 'HDR10'), (3, 'HLG')) if d[0] >> b & 1] + out['hdr']
        if len(d) > 2 and d[2]:
            out['hdrpeak'] = 50 * 2 ** (d[2] / 32.0)
    elif ext == 5 and d and d[0] & 0xC0:
        out['features'].append('BT.2020')
    elif ext == 0x79 and len(d) > 3:
        _forum(out, d[2:])
