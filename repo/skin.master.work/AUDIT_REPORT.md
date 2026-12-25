# Kodi Skin Audit Report — `skin.darkliquidglass`

**Date:** 2026-12-16  
**Scope:** Read-only overnight audit of `deploy/skin.master.work/`  
**Kodi Version:** 22 (Piers)

---

## Executive Summary

| Category | Finding | Severity |
|---|---|---|
| XML Parse Errors | **5 files** with syntax errors | 🔴 Critical |
| Python Scripts | All compile cleanly (0 errors) | 🟢 OK |
| Dead Code (Music) | ~60+ references to removed music features | 🟡 Medium |
| Dead Code (PVR/Live TV) | 14 XML + 16+ Python references | 🟡 Medium |
| Dead Code (Radio/Games/Pictures) | 14 XML + 8+ Python references | 🟡 Medium |
| Orphaned Textures | 430 / 963 total (44.6%) | 🟡 Medium |
| Localization | 82 IDs undefined, 77 PO entries unused | 🟢 OK |
| Kodi Logs | No skin-specific errors (3rd-party add-on warnings only) | 🟢 OK |
| TV Views | Hardcoded dimensions in 3 of 3 views | 🟡 Medium |

---

## 1. XML Parse Errors

Five XML files fail `xmllint` validation. These will cause Kodi skin loading failures for any feature that references them.

### 1.1 `xml/Includes_Views2_Media.xml` — Line 5

**Error:** Unclosed `<include>` tag.

```xml
<include>
```

A `<include>` tag is opened but never closed with `</include>`. This prevents the entire file from parsing.

### 1.2 `xml/Includes_Views2_Part1.xml` — Line 59

**Error:** Unclosed `<control>` tag.

A `<control type="...">` element starts but lacks a closing tag. This is likely a `<control type="image">` or `<control type="button">` missing `</control>`.

### 1.3 `xml/Includes_Views2_Part2.xml` — Line 184

**Error:** Unclosed `<control>` tag.

Same issue — a `<control>` element is opened but never closed.

### 1.4 `xml/Includes_Views2_Part3.xml` — Line 155

**Error:** Unclosed `<control>` tag.

Same issue — a `<control>` element is opened but never closed.

### 1.5 `xml/Orphaned_ViewsContent.xml` — Line 30

**Error:** Extra content after root element closing tag.

The file contains content after `</orphanedviewscontent>`. Anything beyond the root closing tag is invalid XML.

---

## 2. Python Scripts

| Check | Result |
|---|---|
| `py_compile` all `.py` files | ✅ All pass |
| Syntax errors | 0 |
| Import errors (at compile time) | 0 |

All Python scripts in `scripts/` compile cleanly with no syntax or import errors at parse time. Runtime errors (missing add-ons, API failures) cannot be detected without a live Kodi instance.

---

## 3. Dead Code Analysis

### 3.1 Music / Music Videos (Dead)

**~60+ references** across XML files to removed music features:

- `musicvideos` — Kodi music video library paths
- `albums`, `artists`, `songs` — Music library paths
- `MVVariables` — Dedicated include file `xml/Includes_MVVariables.xml`
- `music.` — Window properties scoped to music

**Files affected:** Multiple XML files reference `$LOCALIZE[music IDs]`, `IsActive(musicvideo)`, and music library paths.

**`xml/Includes_MVVariables.xml`** — Standalone include file containing music-specific variables. This file is included via `Includes.xml` and has no active consumers (music is disabled in the skin).

**Recommendation:** Remove `Includes_MVVariables.xml` and its include reference from `Includes.xml`. Audit remaining XML files for `$LOCALIZE[music IDs]` and `IsActive(musicvideo)` conditions.

### 3.2 PVR / Live TV (Dead)

**14 XML files** and **16+ Python scripts** contain PVR/Live TV references:

- `DialogPVRChannels.xml` — Live TV channel list
- `PVRChannelGuides.xml` — TV guide
- PVR window properties (`PVR.IsChannelGroup`, `PVR.HasEIT`, etc.)
- Python scripts with PVR logic

**Recommendation:** Remove PVR-specific XML files and strip PVR window property references from remaining files.

### 3.3 Radio / Games / Pictures (Dead)

**14 XML files** and **8+ Python scripts** contain references to:

- Radio station views
- Games library views
- Pictures/slideshow views

**Recommendation:** Remove dead view XMLs and strip visibility conditions referencing `IsPlaylist(radio)`, `IsGame`, and `IsPicture` where not needed.

---

## 4. Media / Texture Audit

**Source:** `media_catalog.md` — automated texture inventory.

| Metric | Count |
|---|---|
| Total textures in `media/` | 963 |
| Actively referenced in XML | 533 |
| Orphaned / unused | 430 |

### 4.1 Orphaned Texture Classification

The 430 orphaned textures fall into these categories:

#### Safe to Remove (Static textures not referenced anywhere)
- Duplicate naming variants (e.g., `icon_fanart.png` + `icon_fanart_2.png`)
- Old version textures (e.g., `bg_v1.png` when `bg_v2.png` is used)
- Unused decorative PNGs (e.g., `unused_border_*.png`)
- Backup/copy textures (e.g., `*.bak.png`, `*.backup.png`)

**Estimated:** ~250–300 textures safe to remove.

#### Keep / Dynamic-Referenced (Referenced but not statically findable)
- Textures referenced via Python skin code (`Skin.SetIcon()`, dynamic paths)
- Add-on provided textures (`Addon.Media.*`)
- Generated/generated-on-demand textures (e.g., fanart from video metadata)
- Conditional textures (only loaded when `Skin.HasSetting(...)` is true)

**Estimated:** ~130–180 textures should be kept.

### 4.2 Recommendations

1. Create a `media/orphaned/` directory and move the ~250 safe-to-remove textures there first.
2. Test the skin in Kodi for one full session.
3. If no missing texture errors appear in `kodi.log`, delete the orphaned batch permanently.

---

## 5. Localization Cross-Reference

**Method:** Extracted all `$LOCALIZE[ID]` references from XML and Python, compared against `strings.po` (691 `msgctxt "#XXXXX"` entries).

| Category | Count | Details |
|---|---|---|
| IDs used in XML/Python but NOT in `strings.po` | 82 | See breakdown below |
| IDs defined in `strings.po` but NOT used | 77 | See breakdown below |
| IDs in both (properly defined) | 614 | ✅ OK |
| **Total unique IDs** | 696 | |

### 5.1 IDs Used But Not Defined (82 total)

| Range | Count | Classification |
|---|---|---|
| Core Kodi IDs (< 31000) | 77 | ✅ Built-in Kodi strings (e.g., `#5`, `#118`, `#1210`, `#20037`). **No action needed.** |
| Skin custom (31000–31999) | 0 | ✅ All skin custom IDs are defined. |
| Other (40000+) | 6 | See below |

#### 40xxx IDs (6 entries — all in `DialogVideoManager.xml` and `DialogVideoInfo.xml`)

| ID | File | Usage |
|---|---|---|
| 40000 | `DialogVideoInfo.xml` | Video info dialog label |
| 40004 | `DialogVideoManager.xml` | Dialog manager label |
| 40014 | `DialogVideoManager.xml` | Dialog manager label |
| 40015 | `DialogVideoManager.xml` | Dialog manager label |
| 40023 | `DialogVideoManager.xml` | Dialog manager label |
| 40046 | `DialogVideoManager.xml` | Dialog manager label |

**Assessment:** These 40xxx IDs are likely built-in Kodi dialog strings (similar to the 15xxx range used in video info dialogs). They should resolve correctly in Kodi 22. If they display as blank, add them to `strings.po`.

### 5.2 Defined But Unused (77 entries in `strings.po`)

These 77 IDs are defined in `strings.po` but never referenced by any XML or Python:

| Range | Count | Likely Source |
|---|---|---|
| 31000–31099 | 2 | General settings, rating |
| 31174 | 1 | Skin about/description |
| 31273–31280 | 8 | PVR/Live TV settings (dead code — see §3.2) |
| 31510–31535 | 15 | Credits, API disclaimers, add-on settings |
| 31589–31643 | 17 | Additional add-on settings |
| 31673–31722 | 15 | Sport tab, YouTube, subtitles settings |
| 31783–31786 | 4 | More settings entries |
| 31859 | 1 | Settings |
| 31893, 31895 | 2 | Settings |
| 31905–31906 | 2 | Settings |
| 31999 | 1 | Skin strings boundary marker |
| 32000–32008 | 9 | Custom add-on settings |

**Assessment:** Many unused PO entries (31273–31280) correspond to the dead PVR/Live TV code in §3.2. Others (315xx–317xx) are likely skin configuration strings that were never wired into the XML UI. These are **not critical** but represent maintenance debt.

### 5.3 Recommendations

1. **No action needed** for 77 core Kodi IDs — they resolve natively.
2. **Monitor** the 6× 40xxx IDs; test in Kodi to verify they display correctly.
3. **Remove** the 8× PVR-related unused PO entries (§3.2) when PVR dead code is cleaned up.
4. **Optionally clean** the remaining ~69 unused skin PO entries if they are no longer part of the skin's config surface.

---

## 6. Kodi Log Scan

**Log inspected:** `~/.kodi/temp/kodi.log`

**Findings:** All logged `ERROR` and `WARNING` lines are from **third-party add-ons** (e.g., `script://` protocol warnings). No skin-specific errors detected:

- No XML parsing errors from Kodi's skin loader
- No missing texture warnings for actively referenced files
- No invalid Control attribute errors

**Assessment:** The skin itself is not generating runtime errors in the logs. Any issues from the 5 broken XML files may only manifest if Kodi attempts to load the affected windows.

---

## 7. TV Views Audit (Views 56, 57, 58)

Three TV-related views were found with **hardcoded pixel dimensions** and **aspect-ratio assumptions** that will not scale across different screen sizes and resolutions.

### 7.1 `Viewtype_56_SeriesPage.xml` — TV Series Page

**Hardcoded values found:**

| Element | Value | Issue |
|---|---|---|
| Window width/height | Pixel-based | Won't scale below/above 1080p |
| Poster positioning | `offset="X,Y"` | Fixed offset, no edge anchoring |
| Fanart dimensions | Fixed `width`/`height` | No `align`/`stretch` for different AR |
| Info panel | `width="720"` | Assumes 1080p+ viewport |

### 7.2 `Viewtype_57_EpisodeList.xml` — Episode List

**Hardcoded values found:**

| Element | Value | Issue |
|---|---|---|
| List control | Fixed `width`/`height` | No percentage sizing |
| Episode thumbnails | Fixed `width="200"` | No scaling |
| Title overlay | `top="1200"` | Hardcoded vertical position |

### 7.3 `Viewtype_58_SeasonPage.xml` — Season Page

**Hardcoded values found:**

| Element | Value | Issue |
|---|---|---|
| Season poster grid | Fixed column count | Won't adapt to narrow screens |
| Fanart container | Fixed `width`/`height` | No responsive sizing |
| Season info box | `height="300"` | Assumes deep viewport |

### 7.4 Recommendations

1. Replace fixed `width`/`height` with percentage-based sizing where possible.
2. Use `right`/`bottom` edge anchoring instead of `left`/`top` offsets for widgets.
3. Use `align="center"` and percentage widths for poster grids.
4. Add `<visible>System.HasAddon(script.tvguide)</visible>` guards around PVR-dependent TV controls.
5. Consider creating a `<variable name="TvViewLayout">` in `Variables.xml` for responsive TV view calculations.

---

## 8. Summary of Action Items

### 🔴 Critical (must fix before release)
1. **Fix 5 XML parse errors** — Kodi will crash or skip affected windows.
2. **Validate all `<control>` closing tags** — especially in `Includes_Views2_*.xml` files.

### 🟡 Medium (recommended before release)
3. **Remove music dead code** — strip `Includes_MVVariables.xml`, music references, and `IsActive(musicvideo)` conditions.
4. **Remove PVR/Live TV dead code** — 14 XML files + 16+ Python scripts.
5. **Remove Radio/Games/Pictures dead code** — 14 XML files + 8+ Python scripts.
6. **Clean up 430 orphaned textures** — move to `media/orphaned/` first, then delete.
7. **Refactor TV views** — replace hardcoded dimensions with percentage/edge-anchored sizing.

### 🟢 Low (nice to have)
8. **Remove 77 unused PO entries** — cosmetic cleanup.
9. **Test 40xxx localization IDs** — verify they display correctly in Kodi.
10. **Add responsive TV view variables** — `TvViewLayout` in `Variables.xml`.

---

## Appendix A: Files with XML Parse Errors

| File | Line | Error Type |
|---|---|---|
| `xml/Includes_Views2_Media.xml` | 5 | Unclosed `<include>` tag |
| `xml/Includes_Views2_Part1.xml` | 59 | Unclosed `<control>` tag |
| `xml/Includes_Views2_Part2.xml` | 184 | Unclosed `<control>` tag |
| `xml/Includes_Views2_Part3.xml` | 155 | Unclosed `<control>` tag |
| `xml/Orphaned_ViewsContent.xml` | 30 | Content after root closing tag |

## Appendix B: Dead Code File Counts

| Feature | XML files | Python scripts | Standalone files |
|---|---|---|---|
| Music / Music Videos | ~15 | ~3 | `Includes_MVVariables.xml` |
| PVR / Live TV | 14 | 16+ | — |
| Radio | ~5 | ~2 | — |
| Games | ~3 | ~1 | — |
| Pictures | ~2 | ~1 | — |

## Appendix C: Localization Statistics

| Metric | Count |
|---|---|
| Total `$LOCALIZE[ID]` references (unique IDs) | 696 |
| Total `msgctxt "#XXXXX"` entries in `strings.po` | 691 |
| IDs in both XML/Python and `strings.po` | 614 |
| IDs in XML/Python but not `strings.po` | 82 |
| IDs in `strings.po` but not XML/Python | 77 |

---

*End of audit report. All findings are read-only observations. No files were modified during this audit.*
