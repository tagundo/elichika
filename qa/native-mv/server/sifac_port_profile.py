"""The m_live profile of a SIFAC base port, from the song's own cast (PROFILE_RULE).

GL's song list, song filter and live info read seven m_live columns: member_group, member_unit, original_deck_name,
copyright, source, jacket_asset_path and background_asset_path. Registration copies all seven from the template live,
so a port without a SIFAS match showed the template's unit and credits (the bulk 0690 B1 pack, a lily white song on
template 10015: Printemps, deck "Printemps", the credit line of another song).

The stock GL conventions (masterdata, 553 lives; sifac_mv_catalog_check checks the unit one at G-INSTALL):
  - a unit live: member_unit is the unit (m_member_unit 1 Printemps, 2 BiBi, 3 lily white, 4 CYaRon!, 5 AZALEA,
    6 Guilty Kiss, ...), its cast is exactly the unit's m_member_unit_detail members, and original_deck_name is the
    deck name the stock lives of that unit use (k.m_dic_group_name_<unit>);
  - the whole group: member_unit NULL, original_deck_name the group's m_member_group.group_name;
  - a solo: member_unit NULL, original_deck_name k.m_dic_member_name_<member>;
  - any other subset: member_unit 99 (the song filter's "other"), original_deck_name the group's name (stock 11021,
    51021: Aqours);
  - copyright is NOT NULL and is the song's own credit text (k.song_copyright_so<id>); source is NULL on 325 lives;
    background_asset_path is 'SI' on every live.

The rule for a port (cast_profile):
  - member_group: the SIFAC source group (s_music_datas +0x10: 0 mu's -> 1, 1 Aqours -> 2, 2 Saint Snow -> 2, the
    Sunshine!! group); every cast member that is not a stand-in must belong to it;
  - a cast with a Saint Snow stand-in (SIFAC c21 / c22, sifac_port_stock.STAND_INS): member_unit 99 and the Aqours
    group name. "Saint Snow" has no GL dictionary text and a pack carries only its title key
    (mv_song_catalog_delta accepts no other m_dictionary row), so this is ledgered "approximated";
  - otherwise solo, whole group, unit, other, as the stock lives do; the cast is checked against the source unit field
    (s_music_datas +0x14: 0 / 4 whole group, 5 / 6 solo, 1-3 the mu's units, 7-9 the Aqours units, 10 Saint Snow,
    -1 other) when the P0 receipt has it, and a disagreement is refused;
  - a SIFAS 2D live of the same song (inventory sifas.matches) supplies copyright, source, jacket and background (the
    0540 rule); the unit columns still come from the cast;
  - with no match: copyright is the pack's own title key k.elichika_mv_studio_<live> (the one dictionary row a pack
    carries; the SIFAC source has no credit text, and another song's credit is never used), source NULL, and the
    registered title card and template background stay (no SIFAC jacket image in the port inputs, gap G8b), ledgered "approximated".
"""

from collections import Counter

PROFILE_RULE = ("sifac-port-profile/2: member_group = source group (0->1, 1/2->2); unit and deck from the cast "
                "(unit = its m_member_unit_detail members + the stock deck name of that unit; whole group = NULL + "
                "group name; solo = NULL + k.m_dic_member_name_<id>; else 99 + group name; a Saint Snow stand-in = "
                "99 + group name); copyright = a SIFAS match's, else the pack's title key; source = a match's, else "
                "NULL; jacket/background = a match's, else a title card and the template background")
COLUMNS = ("member_group", "member_unit", "original_deck_name", "copyright", "source", "jacket_asset_path",
           "background_asset_path")
OTHER_UNIT = 99
TITLE_KEY = "k.elichika_mv_studio_{live}"
SOURCE_GROUPS = {0: 1, 1: 2, 2: 2}  # SIFAC group -> GL member_group (Saint Snow are Love Live! Sunshine!! characters)
# s_music_datas +0x14 (the inventory's unit_dw5) -> the cast case it names, read off every SIFAC song row
SOURCE_UNITS = {0: ("group", None), 4: ("group", None), 5: ("solo", None), 6: ("solo", None), 1: ("unit", 1),
                2: ("unit", 2), 3: ("unit", 3), 7: ("unit", 4), 8: ("unit", 5), 9: ("unit", 6),
                10: ("saint-snow", None), -1: ("other", None)}


class ProfileError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise ProfileError(message)


def _one(db, sql, args=()):
    row = db.execute(sql, args).fetchone()
    return None if row is None else row[0]


def _song_lives(db):
    """MV-only songs (their m_live rows hold template values, not stock conventions)."""
    if _one(db, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_elichika_mv_studio_song'") is None:
        return set()
    return {row[0] for row in db.execute("SELECT live_id FROM _elichika_mv_studio_song")}


def unit_deck_name(db, unit):
    """The original_deck_name most stock lives of the unit use (ties: the smaller key), or None."""
    songs = _song_lives(db)
    names = Counter(name for live, name in db.execute(
        "SELECT live_id, original_deck_name FROM m_live WHERE member_unit=? AND original_deck_name IS NOT NULL",
        (unit,)) if live not in songs)
    return min(names, key=lambda name: (-names[name], name)) if names else None


def cast_case(db, cast, *, group, stand_ins):
    """(case, member_unit, original_deck_name) of a cast (SIFAS member ids, stand-ins included)."""
    group_name = _one(db, "SELECT group_name FROM m_member_group WHERE member_group=?", (group,))
    check(group_name, f"m_member_group has no group {group}.")
    members = set(cast)
    if stand_ins:
        return "saint-snow", OTHER_UNIT, group_name
    if len(members) == 1:
        return "solo", None, f"k.m_dic_member_name_{cast[0]}"
    everyone = {row[0] for row in db.execute("SELECT id FROM m_member WHERE member_group=?", (group,))}
    if members == everyone:
        return "group", None, group_name
    units = {}
    for member, unit in db.execute("SELECT member_m_id, member_unit FROM m_member_unit_detail"):
        units.setdefault(unit, set()).add(member)
    for unit in sorted(units):
        if units[unit] == members:
            deck = unit_deck_name(db, unit)
            if deck is not None:
                return "unit", unit, deck
    return "other", OTHER_UNIT, group_name


def source_check(case, unit, source_unit):
    """The cast case against the SIFAC unit field: {"field", "names", "agrees"}; a disagreement is refused."""
    if source_unit is None:
        return {"field": None, "names": None, "agrees": None, "note": "the P0 receipt predates the unit field"}
    named = SOURCE_UNITS.get(source_unit)
    if named is None:
        return {"field": source_unit, "names": None, "agrees": None, "note": "an unknown SIFAC unit value"}
    if case == "saint-snow":  # 1380 (Aqours + Saint Snow) is a "whole group" row; the stand-ins make it 99
        return {"field": source_unit, "names": list(named), "agrees": None,
                "note": "a Saint Snow stand-in decides the case"}
    agrees = named == (case, unit if case == "unit" else None)
    check(agrees, f"The cast is {case} {unit}, but the SIFAC unit field {source_unit} names {named[0]} {named[1]}.")
    return {"field": source_unit, "names": list(named), "agrees": True}


def cast_profile(db, *, live_id, cast, base, title_key, slots=None, source_group=None, source_unit=None, match=None,
                 title_card=False):
    """The seven profile columns of a registered port and how each was decided.

    db: the masterdata (sqlite3 connection). cast: SIFAS member ids in slot order. base: the registered m_live columns
    (the template's). title_key: the song's m_live.name (the pack's own dictionary key). slots: SIFAC chara ids (Saint
    Snow detection). source_group / source_unit: s_music_datas +0x10 / +0x14. match: a SIFAS match live's columns."""
    from sifac_port_stock import STAND_INS

    check(title_key == TITLE_KEY.format(live=live_id), f"The song's name key {title_key!r} is not the pack's own key.")
    check(cast, "The cast is empty.")
    stand_ins = [chara for chara in (slots or ()) if chara in STAND_INS]
    groups = {member: _one(db, "SELECT member_group FROM m_member WHERE id=?", (member,)) for member in set(cast)}
    check(None not in groups.values(), f"A cast member has no m_member row: {groups}.")
    own = {group for member, group in groups.items() if member not in {STAND_INS[c]["member"] for c in stand_ins}}
    if source_group is not None:
        check(source_group in SOURCE_GROUPS, f"Unknown SIFAC group {source_group}.")
        group = SOURCE_GROUPS[source_group]
    else:
        check(len(own) == 1, f"The cast spans member groups {sorted(own)}.")
        group, = own
    check(own <= {group}, f"The cast's own members are in groups {sorted(own)}, not the source group {group}.")
    case, unit, deck = cast_case(db, cast, group=group, stand_ins=bool(stand_ins))
    checked = source_check(case, unit, source_unit)
    columns = {"member_group": group, "member_unit": unit, "original_deck_name": deck}
    decided = {"member_group": "source group", "member_unit": case, "original_deck_name": case}
    approximated = {}
    if case == "saint-snow":
        reason = ("Saint Snow has no GL deck name text and a pack carries only its title key, so the Aqours group name "
                  "and member_unit 99 (other) stand in; the cast plays SIFAS stand-ins "
                  f"{[STAND_INS[chara]['member'] for chara in stand_ins]}.")
        approximated["original_deck_name"] = approximated["member_unit"] = reason
    check(not (title_card and match is not None), "A stock match cannot replace an owned title card.")
    if match is not None:
        for column in ("copyright", "source", "jacket_asset_path", "background_asset_path"):
            columns[column] = match[column]
            decided[column] = "SIFAS match"
        approximated["jacket_asset_path"] = f"The SIFAS stock jacket {match['jacket_asset_path']!r} is reused (G8a)."
    else:
        columns.update(copyright=title_key, source=None, jacket_asset_path=base["jacket_asset_path"],
                       background_asset_path=base["background_asset_path"])
        decided.update(copyright="pack title key", source="none", jacket_asset_path="title card" if title_card else "template",
                       background_asset_path="template")
        approximated["copyright"] = ("The SIFAC source has no credit text and a pack carries only its title key, so "
                                     "the credit line shows the song's own title (never another song's credit).")
        approximated["jacket_asset_path"] = (
            "PS4 jacket image not supplied (G8b). The pack includes its own song number and title card."
            if title_card else "No owned jacket was registered. The template image remains (G8b).")
    return {"rule": PROFILE_RULE, "case": case, "columns": columns, "decided": decided,
            "sourceUnit": checked, "approximated": approximated,
            "base": {column: base[column] for column in COLUMNS},
            **({"matchUnit": {column: match[column] for column in COLUMNS[:3]}} if match is not None else {})}
