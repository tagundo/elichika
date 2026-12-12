"""Build the committed SIFAC facial id -> SIFAS face carrier map (data/sifac_face_map.json, schema sifac-face-map/1).

usage: python3 -I -B build_sifac_face_map.py --facial-map FACIAL_MAP.json [--out qa/native-mv/server/data/sifac_face_map.json]

FACIAL_MAP.json is the read-only research map of round 1211i (facial_map.json: SIFAC facial_datas / preset ids, the
chr/cNN/motion facial motions of the research ZIP, the SIFAS LiveFacial clip survey and the least-squares projection
of each SIFAC eye morph onto the member's SIFAS eye clips). This script keeps what port_song needs, with the map's
own provenance (its sha256, the motion file names and sha256 per member and id):
  ids      role (mouth / eye / brow / ...) and the facial_datas record (type, suppressMask, flags) of every id
  members  per SIFAC chara: the SIFAS member, and per eye id the SIFAS MemberEyeClip index and weight (the projected
           weight for partial lids; 1.0 for a pulse id, whose map text is kept as weightNote) and the motion file the port reads at P7 (checked by its sha256). Saint Snow (21,
           22) has no SIFAS member: the map's "ifStandIn" carrier (projection onto the chara's own blink100) is kept
           and flagged standIn, for the stand-in face bank port_song uses
The ordinary blink 1100 stays with blink_cues (sifac_native_eye_binding); every other eye id with a carrier is an
expression the face step binds (sifac_port_expression).
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path

SCHEMA = "sifac-face-map/1"


def build(document, digest):
    ids = {}
    for facial_id, entry in sorted(document["idCatalogue"].items(), key=lambda item: int(item[0])):
        members = [m for m in document["members"].values() if facial_id in m["ids"]]
        datas = next((m["ids"][facial_id].get("facialDatas") for m in members
                      if m["ids"][facial_id].get("facialDatas")), None) or entry.get("facialDatas") or {}
        ids[facial_id] = {"role": entry["role"], "type": datas.get("type"), "suppressMask": datas.get("suppressMask"),
                          "flags": datas.get("flags")}
    members = {}
    for key, member in sorted(document["members"].items()):
        chara = int(key[1:])
        eye = {}
        for facial_id, entry in sorted(member["ids"].items(), key=lambda item: int(item[0])):
            sifas = entry.get("sifas") or {}
            stand_in = False
            if sifas.get("track") is None and isinstance(sifas.get("ifStandIn"), dict):
                sifas, stand_in = sifas["ifStandIn"], True
            if sifas.get("track") != "MemberEyeClip" or "motion" not in entry:
                continue
            weight = sifas.get("weight", 1.0)
            note = None
            if type(weight) not in (int, float):  # a pulse id: the map describes its curve; the clip weight is 1.0
                weight, note = 1.0, weight
            eye[facial_id] = {"index": sifas["index"], "indexName": sifas.get("indexName"),
                              "weight": float(weight), "weightNote": note, "timing": sifas.get("timing"),
                              "confidence": entry.get("confidence"), "standIn": stand_in,
                              "motion": entry["motion"]["file"], "motionSha256": entry["motion"]["sha256"],
                              "curve": {key: entry["curve"].get(key) for key in ("kind", "endFrame", "peak")}
                              if entry.get("curve") else None}
        members[str(chara)] = {"name": member["name"], "group": member["group"],
                               "sifasMember": member.get("sifasMemberId"), "standIn": member.get("sifasMemberId") is None,
                               "eye": eye}
    return {"schema": SCHEMA, "source": {"facialMapSha256": digest, "item": document.get("item"),
                                          "researchZip": Path(document["origin"].get("researchZip", "")).name,
                                          "unproven": document.get("unproven", [])},
            "ids": ids, "members": members}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--facial-map", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "data" / "sifac_face_map.json")
    args = parser.parse_args(argv)
    raw = args.facial_map.read_bytes()
    result = build(json.loads(raw), sha256(raw).hexdigest())
    body = json.dumps(result, sort_keys=True, ensure_ascii=False)
    result["sha256"] = sha256(body.encode()).hexdigest()
    args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"members": len(result["members"]), "ids": len(result["ids"]), "sha256": result["sha256"]}))


if __name__ == "__main__":
    main()
