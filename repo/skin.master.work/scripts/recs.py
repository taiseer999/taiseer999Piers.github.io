# -*- coding: utf-8 -*-
"""Recommendation engine for Dark Liquid Glass skin.

Rebuilds ``basedonwatched_movies.xsp``, ``basedonwatched_tv.xsp``, and
per-composer smart playlists in the skin's profile addon_data folder
using Kodi's JSON-RPC API.
"""

import json
import os
import random
import re

import xbmc
import xbmcvfs

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ADDON_DATA = xbmcvfs.translatePath(
    "special://profile/addon_data/skin.master.work/"
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_list(field, item):
    """Return a set of unique stripped strings from *field* of *item*."""
    val = item.get(field)
    if val is None:
        return set()
    if isinstance(val, list):
        return set(str(v).strip() for v in val if v)
    return {str(val).strip()}


def _jsonrpc(request):
    """Send a JSON-RPC request and return the parsed result dict."""
    response = xbmc.executeJSONRPC(json.dumps(request))
    return json.loads(response)


def _get_movies():
    """Fetch all movies from the video library."""
    result = _jsonrpc({
        "jsonrpc": "2.0",
        "method": "VideoLibrary.GetMovies",
        "params": {
            "properties": [
                "title", "year", "rating", "playcount", "imdbnumber",
                "uniqueid", "tag", "genre", "director", "writer", "cast",
                "lastplayed"
            ]
        },
        "id": 1
    })
    if result.get("result", {}).get("movies"):
        return result["result"]["movies"]
    return []


def _get_tvshows():
    """Fetch all TV shows from the video library."""
    result = _jsonrpc({
        "jsonrpc": "2.0",
        "method": "VideoLibrary.GetTVShows",
        "params": {
            "properties": [
                "title", "year", "genre", "director", "writer",
                "cast", "tag", "playcount", "lastplayed"
            ]
        },
        "id": 2
    })
    if result.get("result", {}).get("tvshows"):
        return result["result"]["tvshows"]
    return []


def _find_last_watched(items):
    """Return the most recently played item (playcount > 0, max lastplayed)."""
    watched = [
        it for it in items
        if it.get("playcount", 0) > 0 and it.get("lastplayed")
    ]
    if not watched:
        return None
    return max(watched, key=lambda x: x["lastplayed"])


def _score_unwatched(items, last):
    """Score unwatched items by shared attributes with *last* watched item.

    Returns a dict mapping item -> score (higher is more relevant).
    Tier mapping:
        7 shared   -> Tier 1 (best match)
        6 shared   -> Tier 2
        5 shared   -> Tier 3
        4 shared   -> Tier 4
        3 shared   -> Tier 5
        2 shared   -> Tier 6
        1 shared   -> Tier 7
        0 shared   -> Tier 8 (unwatched, no match)
    """
    last_genres = _get_list("genre", last)
    last_tags = _get_list("tag", last)
    last_directors = _get_list("director", last)
    last_writers = _get_list("writer", last)
    last_actors = _get_list("cast", last)
    last_year = str(last.get("year", ""))
    last_plot = str(last.get("plot", "")).lower()

    scored = {}
    for item in items:
        if item.get("playcount", 0) > 0:
            continue  # skip watched
        item_genres = _get_list("genre", item)
        item_tags = _get_list("tag", item)
        item_directors = _get_list("director", item)
        item_writers = _get_list("writer", item)
        item_actors = _get_list("cast", item)
        item_year = str(item.get("year", ""))
        item_plot = str(item.get("plot", "")).lower()

        score = 0
        if last_genres and item_genres:
            score += 2 if last_genres & item_genres else 0
        if last_tags and item_tags:
            score += 1 if last_tags & item_tags else 0
        if last_directors and item_directors:
            score += 1 if last_directors & item_directors else 0
        if last_writers and item_writers:
            score += 1 if last_writers & item_writers else 0
        if last_actors and item_actors:
            score += 1 if last_actors & item_actors else 0
        if last_year and item_year:
            score += 1 if last_year == item_year else 0
        if last_plot and item_plot:
            common_words = set(last_plot.split()) & set(item_plot.split())
            if common_words:
                score += 1

        scored[item["movieid" if "movieid" in item else "tvshowid"]] = score

    return scored


def _tier_groups(scored, items_lookup):
    """Group scored items into 7 tiers and shuffle within each tier."""
    tiers = {}
    for item_id, score in scored.items():
        tier = max(1, 8 - score) if score > 0 else 8
        if tier not in tiers:
            tiers[tier] = []
        tiers[tier].append(item_id)

    ordered = []
    for tier in sorted(tiers.keys()):
        items_in_tier = tiers[tier]
        random.shuffle(items_in_tier)
        ordered.extend(items_in_tier)
    return ordered


def _write_playlist(filepath, item_ids, item_type):
    """Write an XSP playlist file from a list of item IDs."""
    xml_header = '<?xml version="1.0" encoding="UTF-8"?>\n'
    type_attr = "movies" if item_type == "movie" else "tvshows"

    lines = [
        xml_header,
        '<smartplaylist type="{}">'.format(type_attr),
        '    <name>Recommended {}</name>'.format(item_type.title() + "s"),
        '    <rules>',
    ]

    if item_ids:
        lines.append('        <rule field="{}id" operator="is">'.format(item_type))
        lines.append('            <value>{}</value>'.format(item_ids[0]))
        lines.append('        </rule>')
    else:
        lines.append('        <!-- No recommendations available -->')
        lines.append('        <rule field="playcount" operator="is">')
        lines.append('            <value>0</value>')
        lines.append('        </rule>')

    lines.extend([
        '    </rules>',
        '    <order direction="random">random</order>',
        '    <limit>9999</limit>',
        '</smartplaylist>',
    ])

    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _load_omdb_cache():
    """Load the OMDB composer cache and return a dict mapping movie title → set of composers."""
    cache_path = os.path.join(ADDON_DATA, "omdb_cache.json")
    if not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}

    composers_map = {}
    # Support both a list of movie entries and a dict keyed by title
    if isinstance(data, list):
        for entry in data:
            title = entry.get("title", "")
            # Check top-level "Composer" field (OMDB style)
            composer_str = entry.get("Composer", "")
            if composer_str:
                names = _split_composers(composer_str)
                for name in names:
                    composers_map.setdefault(name, set()).add(title)
            # Also scan "tag" list for Composer: tags
            for tag in entry.get("tag", []):
                if isinstance(tag, str) and tag.startswith("Composer:"):
                    names = _split_composers(tag[len("Composer:"):])
                    for name in names:
                        composers_map.setdefault(name, set()).add(title)
    elif isinstance(data, dict):
        for title, entry in data.items():
            if not isinstance(entry, dict):
                continue
            composer_str = entry.get("Composer", "")
            if composer_str:
                names = _split_composers(composer_str)
                for name in names:
                    composers_map.setdefault(name, set()).add(title)
            for tag in entry.get("tag", []):
                if isinstance(tag, str) and tag.startswith("Composer:"):
                    names = _split_composers(tag[len("Composer:"):])
                    for name in names:
                        composers_map.setdefault(name, set()).add(title)
    return composers_map


_COMPOSER_SPLIT_RE = re.compile(r"[,\;\s]+and\s+|[\,\;\s]+")


def _split_composers(text):
    """Split a composer string on commas, semicolons, ' & ' or ' and '."""
    # Normalize: replace ' & ' with comma first
    text = re.sub(r'\s*&\s*', ',', text)
    # Split on comma or whitespace sequences
    parts = _COMPOSER_SPLIT_RE.split(text.strip())
    return {p.strip() for p in parts if p.strip()}


def rebuild_composers():
    """Build per-composer smart playlists from library + OMDB cache data.

    Ranks composers by ``(movie_count * 10) + (watched_count * 5) + avg_rating``
    descending, keeps the top 100, and writes one smart playlist per composer
    into ``ADDON_DATA + "composers/"``.
    """
    composers_dir = os.path.join(ADDON_DATA, "composers")
    os.makedirs(composers_dir, exist_ok=True)

    # 1. Gather all movies with composer-relevant fields
    movies = _get_movies()
    if not movies:
        return

    # Per-composer tracking: name -> {"titles": set, "watched": int, "ratings": list}
    composer_data = {}

    for movie in movies:
        title = movie.get("title", "")
        if not title:
            continue
        year = movie.get("year", 0)
        rating = movie.get("rating", 0)
        if not isinstance(rating, (int, float)):
            try:
                rating = float(rating)
            except (ValueError, TypeError):
                rating = 0
        playcount = movie.get("playcount", 0)
        is_watched = playcount > 0

        # Collect composers from tags
        composers_from_tags = set()
        for tag in _get_list("tag", movie):
            if tag.startswith("Composer:"):
                names = _split_composers(tag[len("Composer:"):])
                composers_from_tags.update(names)

        if not composers_from_tags:
            continue

        for composer in composers_from_tags:
            if composer not in composer_data:
                composer_data[composer] = {
                    "titles": set(),
                    "watched": 0,
                    "ratings": [],
                }
            composer_data[composer]["titles"].add(title)
            if is_watched:
                composer_data[composer]["watched"] += 1
            if rating > 0:
                composer_data[composer]["ratings"].append(rating)

    # 2. Augment with OMDB cache (unwatched movies may have composer credits)
    omdb_composers = _load_omdb_cache()
    for composer, titles in omdb_composers.items():
        for title in titles:
            # Only add if this movie isn't already in our data for this composer
            if composer not in composer_data:
                composer_data[composer] = {
                    "titles": set(),
                    "watched": 0,
                    "ratings": [],
                }
            composer_data[composer]["titles"].add(title)
            # OMDB cache entries are unwatched by default (no playcount there)

    if not composer_data:
        # Clean stale composer playlists
        for fname in os.listdir(composers_dir):
            if fname.endswith(".xsp"):
                os.remove(os.path.join(composers_dir, fname))
        return

    # 3. Rank composers
    def rank_key(name):
        d = composer_data[name]
        movie_count = len(d["titles"])
        watched_count = d["watched"]
        avg_rating = (
            sum(d["ratings"]) / len(d["ratings"]) if d["ratings"] else 0
        )
        return (movie_count * 10) + (watched_count * 5) + avg_rating

    ranked = sorted(composer_data.keys(), key=rank_key, reverse=True)[:100]

    # 4. Remove stale .xsp files
    existing = set()
    if os.path.isdir(composers_dir):
        for fname in os.listdir(composers_dir):
            if fname.endswith(".xsp"):
                existing.add(fname)
    for fname in existing:
        os.remove(os.path.join(composers_dir, fname))

    # 5. Write one smart playlist per composer
    for idx, composer in enumerate(ranked, start=1):
        titles = sorted(composer_data[composer]["titles"])
        # Build XSP: match exactly one title at a time (OR rule)
        composer_name_clean = re.sub(r'[^a-zA-Z0-9 ]', '', composer).strip()
        playlist_name = composer_name_clean if composer_name_clean else composer
        filename = "001_Composer_{}.xsp".format(playlist_name.replace(" ", "_"))
        filepath = os.path.join(composers_dir, filename)

        xml_header = '<?xml version="1.0" encoding="UTF-8"?>\n'
        lines = [
            xml_header,
            '<smartplaylist type="movies">',
            '    <name>Composer: {}</name>'.format(playlist_name),
            '    <rules>',
            '        <rule field="title" operator="is">',
            '            <value>{}</value>'.format(titles[0]),
            '        </rule>',
            '    </rules>',
            '    <order direction="descending">rating</order>',
            '    <limit>9999</limit>',
            '</smartplaylist>',
        ]
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def rebuild():
    """Main entry-point: rebuild recommendation playlists."""
    os.makedirs(ADDON_DATA, exist_ok=True)

    # --- Movies ---
    movies = _get_movies()
    movie_last = _find_last_watched(movies)
    if movie_last:
        movie_ids = [m["movieid"] for m in movies if m.get("playcount", 0) == 0]
        movies_lookup = {m["movieid"]: m for m in movies}
        scored = _score_unwatched(movies, movie_last)
        ordered_ids = _tier_groups(scored, movies_lookup)
        # Keep only IDs that are in the ordered list
        valid_ids = [mid for mid in movie_ids if mid in scored]
    else:
        valid_ids = [m["movieid"] for m in movies if m.get("playcount", 0) == 0]

    _write_playlist(
        os.path.join(ADDON_DATA, "basedonwatched_movies.xsp"),
        valid_ids,
        "movie"
    )

    # --- TV Shows ---
    tvshows = _get_tvshows()
    tv_last = _find_last_watched(tvshows)
    if tv_last:
        tv_ids = [t["tvshowid"] for t in tvshows if t.get("playcount", 0) == 0]
        tvs_lookup = {t["tvshowid"]: t for t in tvshows}
        scored = _score_unwatched(tvshows, tv_last)
        ordered_ids = _tier_groups(scored, tvs_lookup)
        valid_ids = [tid for tid in tv_ids if tid in scored]
    else:
        valid_ids = [t["tvshowid"] for t in tvshows if t.get("playcount", 0) == 0]

    _write_playlist(
        os.path.join(ADDON_DATA, "basedonwatched_tv.xsp"),
        valid_ids,
        "tvshow"
    )

    # --- Composer Playlists ---
    rebuild_composers()


if __name__ == "__main__":
    rebuild()
