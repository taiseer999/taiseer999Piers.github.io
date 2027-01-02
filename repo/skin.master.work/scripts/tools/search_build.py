# -*- coding: utf-8 -*-
"""Builds xml/script-skinvariables-multisearch.xml: MasterWork's window for the search of Arctic Fuse 3 (the multi search
of script.skinvariables). That script fills edit 100, keys 101, buttons 102-107, close button 109 and lists 501-510.
    python3 scripts/tools/search_build.py      (from the skin folder)"""
P = "Window.Property(SkinVariables.MultiSearch."
RESULTS = "ControlGroup(49).HasFocus()"
ROWS = [(501, "$LOCALIZE[342]", "poster"), (502, "$LOCALIZE[20434]", "poster"), (503, "$LOCALIZE[20343]", "poster"),
        (504, "$LOCALIZE[33054]", "poster"), (505, "$LOCALIZE[20360]", "land"), (506, "$LOCALIZE[20389]", "land"),
        (507, "$LOCALIZE[133]", "square"), (508, "$LOCALIZE[132]", "square"), (509, "$LOCALIZE[134]", "square"),
        (510, "$LOCALIZE[31350]", "poster")]
SIZE = {"poster": (200, 300, "mask_poster.png", "$VAR[ItemPoster]"), "land": (400, 225, "mask_landscape.png", "$VAR[ItemLandscape]"),
        "square": (225, 225, "mask_square.png", "$INFO[ListItem.Icon]")}


def card(kind, focus, cid):
    w, h, mask, art = SIZE[kind]
    ring = (f'<control type="image"><left>-6</left><top>-6</top><width>{w + 12}</width><height>{h + 12}</height>'
            f'<texture border="14" colordiffuse="focus">rr14_edge.png</texture><visible>Control.HasFocus({cid})</visible></control>') if focus else ""
    return f'''<control type="group"><left>10</left><top>12</top><width>{w}</width><height>{h + 50}</height>
                                <control type="image"><width>{w}</width><height>{h}</height><texture border="14" colordiffuse="card_focus">rr14.png</texture></control>
                                <control type="image"><width>{w}</width><height>{h}</height><aspectratio scalediffuse="false">scale</aspectratio><texture diffuse="{mask}" background="true">{art}</texture></control>
                                {ring}
                                <control type="label"><top>{h + 10}</top><width>{w}</width><height>36</height><font>dlg_small</font><align>center</align><textcolor>{"text" if focus else "text3"}</textcolor><scroll>{"true" if focus else "false"}</scroll><label>$INFO[ListItem.Label]</label></control>
                            </control>'''


def row(n):
    cid, label, kind = ROWS[n]
    w, h = SIZE[kind][:2]
    up = ROWS[n - 1][0] if n else 103
    down = ROWS[n + 1][0] if n + 1 < len(ROWS) else cid
    return f'''
                <control type="group">
                    <height>{h + 120}</height>
                    <visible>Integer.IsGreater(Container({cid}).NumItems,0)</visible>
                    <control type="label"><left>90</left><top>0</top><width>1740</width><height>44</height><font>font_heading_small</font><textcolor>text</textcolor><label>{label}$INFO[Container({cid}).NumItems, (,)]</label></control>
                    <control type="list" id="{cid}">
                        <left>80</left><top>44</top><width>1840</width><height>{h + 76}</height>
                        <orientation>horizontal</orientation>
                        <scrolltime tween="cubic" easing="out">260</scrolltime>
                        <onup>{up}</onup><ondown>{down}</ondown><onleft>noop</onleft><onright>noop</onright>
                        <onback condition="Integer.IsGreater(Container({cid}).CurrentItem,1)">SetFocus({cid},0,absolute)</onback>
                        <onback condition="!Integer.IsGreater(Container({cid}).CurrentItem,1)">SetFocus(100)</onback>
                        <itemlayout width="{w + 24}" height="{h + 76}">{card(kind, False, cid)}</itemlayout>
                        <focusedlayout width="{w + 24}" height="{h + 76}">{card(kind, True, cid)}</focusedlayout>
                    </control>
                </control>'''


def button(cid, label, prev, nxt):
    return f'''
                <control type="button" id="{cid}"><width min="120" max="520">auto</width><height>54</height><font>dlg_small</font><align>center</align><textoffsetx>26</textoffsetx>
                    <texturefocus border="14" colordiffuse="focus">rr14.png</texturefocus><texturenofocus border="14" colordiffuse="glass_strong">rr14.png</texturenofocus>
                    <onleft>{prev}</onleft><onright>{nxt}</onright><onup>101</onup><ondown>501</ondown><onback>SetFocus(100)</onback><label>{label}</label></control>'''


def info(field):
    """A label of the focused result, whichever row it is in."""
    return [f'<value condition="Control.HasFocus({cid})">{field.replace("@", f"Container({cid}).ListItem")}</value>' for cid, _l, _k in ROWS]


BUTTONS = [(102, "$LOCALIZE[31338]: $VAR[MWSearchSources]"), (107, "$LOCALIZE[31339]: $VAR[MWSearchType]"),
           (103, f"$LOCALIZE[31340]$INFO[{P}SortBy),: ]"), (104, "$LOCALIZE[515]: $VAR[MWSearchGenre]"),
           (105, "$LOCALIZE[31341]: $VAR[MWSearchDecade]"), (106, "$LOCALIZE[13007]")]
ids = [b[0] for b in BUTTONS]
buttons = "".join(button(c, l, ids[i - 1] if i else ids[-1], ids[(i + 1) % len(ids)]) for i, (c, l) in enumerate(BUTTONS))
rows = "".join(row(n) for n in range(len(ROWS)))
hasres = " | ".join(f"Integer.IsGreater(Container({c}).NumItems,0)" for c, _l, _k in ROWS)
key = '<control type="label"><width>56</width><height>50</height><font>font13</font><align>center</align><textcolor>{c}</textcolor><label>$INFO[ListItem.Label]</label></control>'

WINDOW = f'''<?xml version="1.0" encoding="UTF-8"?>
<!-- made by scripts/tools/search_build.py - do not edit, run the script again -->
<window>
    <defaultcontrol always="false">100</defaultcontrol>
    <controls>
        <control type="image"><width>100%</width><height>100%</height><texture colordiffuse="bg">white.png</texture></control>
        <control type="image"><width>100%</width><height>100%</height><aspectratio>scale</aspectratio><fadetime>300</fadetime><texture background="true">$VAR[MWSearchFanart]</texture><animation effect="fade" start="28" end="28" condition="true">Conditional</animation><visible>{RESULTS}</visible></control>
        <control type="button" id="109"><left>-50</left><top>-50</top><width>1</width><height>1</height><texturefocus/><texturenofocus/><label/></control>

        <!-- search field, quick keys and options -->
        <control type="group">
            <animation effect="fade" start="0" end="100" time="200">Visible</animation>
            <animation effect="fade" start="100" end="0" time="120">Hidden</animation>
            <visible allowhiddenfocus="true">!{RESULTS}</visible>
            <control type="group">
                <left>460</left><top>60</top><width>1000</width><height>78</height>
                <control type="image"><left>-4</left><top>-4</top><width>1008</width><height>86</height><texture border="14" colordiffuse="focus">rr14_edge.png</texture><visible>Control.HasFocus(100)</visible></control>
                <control type="image"><width>1000</width><height>78</height><texture border="14" colordiffuse="field">rr14.png</texture></control>
                <control type="image"><left>26</left><top>23</top><width>32</width><height>32</height><aspectratio>keep</aspectratio><texture colordiffuse="text4">icons/search.png</texture></control>
                <control type="edit" id="100">
                    <left>76</left><top>0</top><width>890</width><height>78</height>
                    <font>font13</font><align>left</align><aligny>center</aligny><textoffsetx>0</textoffsetx><textcolor>text2</textcolor><focusedcolor>text</focusedcolor>
                    <hinttext>[COLOR text4]$LOCALIZE[31093][/COLOR]</hinttext><label/>
                    <texturefocus/><texturenofocus/>
                    <onup>noop</onup><ondown>101</ondown>
                    <onback>SendClick(109)</onback>
                </control>
            </control>
            <control type="panel" id="101">
                <left>568</left><top>158</top><width>784</width><height>100</height><orientation>vertical</orientation>
                <onup>100</onup><ondown>102</ondown><onleft>noop</onleft><onright>noop</onright><onback>SetFocus(100)</onback>
                <itemlayout width="56" height="50">{key.format(c="text3")}</itemlayout>
                <focusedlayout width="56" height="50">
                    <control type="image"><left>3</left><width>50</width><height>50</height><texture border="14" colordiffuse="focus">rr14.png</texture><visible>Control.HasFocus(101)</visible></control>
                    <control type="group"><visible>Control.HasFocus(101)</visible>{key.format(c="on_focus")}</control>
                    <control type="group"><visible>!Control.HasFocus(101)</visible>{key.format(c="text3")}</control>
                </focusedlayout>
            </control>
            <control type="grouplist" id="9200">
                <left>40</left><top>290</top><width>1840</width><height>54</height><orientation>horizontal</orientation><align>center</align><itemgap>14</itemgap><usecontrolcoords>true</usecontrolcoords>{buttons}
            </control>
        </control>

        <!-- the focused result -->
        <control type="group">
            <animation effect="fade" start="0" end="100" time="250">Visible</animation>
            <visible>{RESULTS}</visible>
            <left>90</left><top>50</top>
            <control type="label"><width>1500</width><height>70</height><font>font_heading</font><textcolor>text</textcolor><label>$VAR[MWSearchTitle]</label></control>
            <control type="label"><top>74</top><width>1500</width><height>40</height><font>font13</font><textcolor>text3</textcolor><label>$VAR[MWSearchYear]$VAR[MWSearchRating]$VAR[MWSearchGenres]</label></control>
            <control type="textbox"><top>126</top><width>1300</width><height>190</height><font>font_body</font><textcolor>text2</textcolor><align>left</align><label>$VAR[MWSearchPlot]</label></control>
        </control>

        <!-- results: a row for each kind of title -->
        <control type="group" id="49">
            <control type="grouplist" id="48">
                <left>0</left><top>390</top><width>1920</width><height>690</height><orientation>vertical</orientation><itemgap>10</itemgap>
                <scrolltime tween="cubic" easing="out">260</scrolltime>{rows}
            </control>
            <!-- the script always asks for the list of all results; MasterWork shows the rows, so it stays empty -->
            <control type="list" id="50"><left>-100</left><top>-100</top><width>10</width><height>10</height><itemlayout width="10" height="10"/><focusedlayout width="10" height="10"/></control>
        </control>

        <control type="group">
            <left>460</left><top>560</top>
            <visible>!{RESULTS} + ![{hasres}]</visible>
            <control type="label"><width>1000</width><height>60</height><align>center</align><font>font_heading_small</font><textcolor>text2</textcolor><label>$LOCALIZE[31342]</label><visible>String.IsEmpty({P}Busy))</visible></control>
            <control type="group"><left>468</left><top>0</top><visible>!String.IsEmpty({P}Busy))</visible><include content="Spinner"><param name="size">64</param></include></control>
        </control>
    </controls>
</window>
'''
DB = [("movie", 20338), ("set", 20434), ("tvshow", 36903), ("season", 20373), ("episode", 20359), ("musicvideo", 20391), ("artist", 557), ("album", 558), ("song", 179)]


def var(name, values):
    return f'    <variable name="{name}">\n        ' + "\n        ".join(values) + "\n    </variable>\n"


def chosen(name, prop):
    return var(name, [f'<value condition="!String.IsEmpty({P}{prop}))">$INFO[{P}{prop})]</value>', "<value>$LOCALIZE[593]</value>"])


VARS = '<?xml version="1.0" encoding="UTF-8"?>\n<!-- made by scripts/tools/search_build.py -->\n<includes>\n' + "".join([
    chosen("MWSearchSources", "Sources.Label"), chosen("MWSearchGenre", "Genre"), chosen("MWSearchDecade", "Decade"),
    var("MWSearchType", [f'<value condition="String.IsEqual({P}DBType),{t})">$LOCALIZE[{i}]</value>' for t, i in DB] + ["<value>$LOCALIZE[593]</value>"]),
    var("MWSearchTitle", info("$INFO[@.Label]")), var("MWSearchPlot", info("$INFO[@.Plot]")), var("MWSearchFanart", info("$INFO[@.Art(fanart)]")),
    var("MWSearchYear", info("$INFO[@.Year]")), var("MWSearchRating", info("$INFO[@.Rating,  •  ★ ]")), var("MWSearchGenres", info("$INFO[@.Genre,  •  ]"))]) + "</includes>\n"

if __name__ == "__main__":
    open("xml/script-skinvariables-multisearch.xml", "w", encoding="utf-8").write(WINDOW)
    open("xml/Includes_Search.xml", "w", encoding="utf-8").write(VARS)
