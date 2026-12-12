"""SIFAS member formation (m_live_member_mapping rows) of a SIFAC port, from the source slot list and motion only.

Source facts (research r12 camformation, PS4 originals): the s_music_datas slot list is not left-to-right; the MIDDLE
slot is the song's centre (n >= 6: middle slot |median x| < 0.25 m in 56/64 songs, nearest to x=0 in 53/64, the
R12 corrected figures; 3 members: slot 2 in 31/31; solos at x~0); 2-member songs have no centre. A member's stage
position is the X of its <Name>_xrot translation (root and trans are static zero), world +X = screen right. SIFAS GL
mapping rows: position 1 is the centre (is_center 1, x_2d 0), the others alternate outward in x_2d, and a 2-member
mapping can have two centre rows.

Rule (formation_rows):
  - SIFAS position k keeps slot k's member and suit and its Timeline binding (Member{k} plays slot k's motion), and
    card_position = position (the order the 3D deck is built in; the stock 10015 order (3,2,1) reversed the sides of a
    port, SIFAS-Client susume-0340-compose normalizeCardPositions);
  - its 2D formation (is_center, x_2d, y_2d, z_2d) is the one of the template row its place matches:
      odd count: the middle slot takes the template's position 1 (centre) row; the other slots, ordered by source X,
      take the template's other rows ordered by x_2d, so they alternate outward on the side they stand on;
      even count: no centre; every slot by source X rank against every row by x_2d;
  - a warning (ledgered, the rule is kept) when the middle slot is not the slot nearest x=0, when a slot gets a row on
    the other side of its source X, or when the template does not have exactly its position 1 as centre row.
A solo keeps the template row unchanged (its card_position is already 1).

DEVICE CHECK (unproven, every receipt carries it as "deviceCheck"): the rule takes a negative SIFAS x_2d to be screen
left, so a slot standing left in the source (negative X) gets a negative x_2d row. The stock 10001 rows fit that
reading but do not prove it, and no device run has shown which side a negative x_2d draws on (R12 open item "what
card_position and x_2d change on device"). If it is the other way, every non-centre pair of a port swaps its 2D
sides. Likewise card_position = position keeping the native 3D side order is shown only by the SIFAS-Client Susume
normalisation.
"""

import statistics

FORMATION = ("is_center", "x_2d", "y_2d", "z_2d")
SCHEMA = "sifac-port-formation/1"
DEVICE_CHECK = (
    "x_2d sign: a negative x_2d is assumed to draw the member on the screen left (source X < 0); not shown on a "
    "device. If it draws on the right, every non-centre pair swaps its 2D sides.",
    "card_position = position is assumed to keep the native 3D side order (SIFAS-Client Susume normalisation only); "
    "not shown on a device.",
)


class FormationError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise FormationError(message)


def median_x(positions):
    """Median X of a P3 source-root.json 'positions' list ([x, y, z] per time)."""
    check(len(positions) > 0, "The source root has no positions.")
    return float(statistics.median(float(position[0]) for position in positions))


def motion_median_x(raw, name, bmarc):
    """Median X of the <Name>_xrot translation keys of one SIFAC motion BMARC (noesis sifac_bmarc as `bmarc`)."""
    animation = bmarc.parse_bmarc(raw, name).animations[0]
    xrot = [track for track in animation.tracks if track.bone_name.endswith("_xrot")]
    check(len(xrot) == 1 and xrot[0].translation, f"{name}: no single keyed _xrot translation track")
    return float(statistics.median(key[1].x for key in xrot[0].translation))


def _sign(value):
    return (value > 0) - (value < 0)


def formation_rows(slots, template_rows, source_x, *, centre_slot=None):
    """slots: SIFAC chara ids in s_music_datas order (slot k is SIFAS position k). template_rows: the template's
    m_live_member_mapping rows (dicts with position and FORMATION), one per position. source_x: the source median X
    of each slot, in slot order. Returns {"rows": [per position k: position, formationPosition, card_position,
    FORMATION...], "centreSlot", "warnings"}."""
    count = len(slots)
    check(count >= 1 and len(source_x) == count, "One source X per slot is required.")
    by_position = {int(row["position"]): row for row in template_rows}
    check(sorted(by_position) == list(range(1, count + 1)),
          f"The template has positions {sorted(by_position)} for {count} slots.")
    x = [float(value) for value in source_x]
    warnings = []
    centres = sorted(position for position, row in by_position.items() if row["is_center"])
    if count == 1:
        centre, pairs = 1, [(1, 1)]
    elif count % 2:
        centre = (count + 1) // 2 if centre_slot is None else centre_slot
        check(1 <= centre <= count, "Invalid centre position.")
        if centres != [1]:
            warnings.append(f"The template's centre rows are positions {centres}, not position 1 alone; every row "
                            "keeps its own is_center.")
        nearest = min(range(1, count + 1), key=lambda slot: (abs(x[slot - 1]), slot))
        if nearest != centre:
            warnings.append(f"The middle slot {centre} (chara {slots[centre - 1]}, x {x[centre - 1]:+.3f} m) is not "
                            f"the slot nearest x=0 (slot {nearest}, chara {slots[nearest - 1]}, x "
                            f"{x[nearest - 1]:+.3f} m); the middle slot stays the centre.")
        others = sorted((slot for slot in range(1, count + 1) if slot != centre), key=lambda slot: (x[slot - 1], slot))
        rows = sorted((position for position in by_position if position != 1),
                      key=lambda position: (by_position[position]["x_2d"], position))
        pairs = [(centre, 1), *zip(others, rows)]
    else:
        centre = None
        ordered = sorted(range(1, count + 1), key=lambda slot: (x[slot - 1], slot))
        rows = sorted(by_position, key=lambda position: (by_position[position]["x_2d"], position))
        pairs = list(zip(ordered, rows))
    out = {}
    for slot, position in pairs:
        row = by_position[position]
        if slot != centre and _sign(row["x_2d"]) not in (0, _sign(x[slot - 1])):
            warnings.append(f"Slot {slot} (chara {slots[slot - 1]}, x {x[slot - 1]:+.3f} m) takes the row of template "
                            f"position {position} (x_2d {row['x_2d']}) on the other side.")
        out[slot] = {"position": slot, "formationPosition": position, "card_position": slot,
                     **{key: row[key] for key in FORMATION}}
    return {"schema": SCHEMA, "rows": [out[slot] for slot in range(1, count + 1)], "centreSlot": centre,
            "sourceX": x, "warnings": warnings, "deviceCheck": list(DEVICE_CHECK)}


def template_mapping(db, template_live):
    """(mapping id, rows) of a template live: the rows are keyed by m_live.live_member_mapping_id, which differs from
    the live id for many lives (9999 -> 10001, 4xxxx -> 1xxxx)."""
    found = db.execute("SELECT live_member_mapping_id FROM m_live WHERE live_id=?", (template_live,)).fetchone()
    check(found is not None and found[0] is not None, f"The template live {template_live} has no member mapping.")
    mapping_id = found[0]
    cursor = db.execute("SELECT * FROM m_live_member_mapping WHERE mapping_id=? ORDER BY position", (mapping_id,))
    columns = [column[0] for column in cursor.description]
    return mapping_id, [dict(zip(columns, values)) for values in cursor.fetchall()]


def projected_formation(db, template, slots, source_x, stock_rows):
    """Only the 2D picker uses these coordinates. Never reorder member, body, or costume bindings."""
    from sifac_port_slots import CASTS

    song = template["projection"]
    expected, (live, count, asset, _) = CASTS[song]
    check(tuple(slots) == expected and template["liveId"] == live and template["assetId"] == asset
          and len(stock_rows) == count, "Unexpected projected template or cast.")
    n = len(slots)
    centre = None
    if n == 6:
        # Six symmetric inner rows of GL's dual-centre formation.
        rows = template_mapping(db, 12034)[1][:6]
    elif n == 7:
        rows = stock_rows[:7]
    else:
        # The 12-person deck has no row at X=0. Use a real centre row and retain the
        # other template's side rows in order of increasing distance from centre.
        centre = min(range(1, n + 1), key=lambda k: abs(source_x[k - 1]))
        rows = template_mapping(db, 10012)[1][:1]
        for side in (-1, 1):
            need = sum(_sign(x) == side for k, x in enumerate(source_x, 1) if k != centre)
            available = sorted((r for r in stock_rows if _sign(r["x_2d"]) == side and not r["is_center"]),
                               key=lambda r: abs(r["x_2d"]))
            check(len(available) >= need, "The stock side rows cannot fit this cast.")
            rows.extend(available[:need])
    check(len(rows) == n and len({r["x_2d"] for r in rows}) == n and
          sum(r["is_center"] for r in rows) == (2 if n == 6 else 1), "Invalid projected 2D formation.")
    placed = formation_rows(slots, [dict(row, position=k) for k, row in enumerate(rows, 1)], source_x,
                            centre_slot=centre)
    placed["projection"] = song
    placed["centreSlots"] = [row["position"] for row in placed["rows"] if row["is_center"]]
    return placed
