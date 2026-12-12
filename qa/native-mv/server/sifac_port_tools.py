"""The tool trees of a port_song run: this checkout, its gitlinked ModTools and the pinned noesis tools.

port_song imports the Elichika server modules, ModTools and the noesis tools of the config's "tools" entry, and the
stage compose runs on the same trees. resolve() builds that entry from the host file's tools paths and refuses any tree
that is not at its pin:
- Elichika: this checkout (the directory this file is in). A host file that names another Elichika tree
  (elichikaServer / elichika) is refused: an older tree would build with older rules.
- ModTools: the commit this checkout's HEAD records for the modtools gitlink (git ls-tree HEAD modtools). The tree is
  the host's tools.modtools, else this checkout's modtools submodule; its HEAD must equal the gitlink and its tracked
  files must be unmodified.
- noesis: NOESIS_TOOLS_PIN (origin/codex/sifac-group-stage-placement, which contains the P7 lineage commit 62300fb).
  The host's tools.noesisTools is the tools/ directory of a noesis-llsifac checkout at that commit, unmodified.
The Elichika checkout's own HEAD and whether its tracked files are modified go into the entry's "pins" (recorded, not
refused: the checkout is the code that runs).
"""

from pathlib import Path
import subprocess

NOESIS_TOOLS_PIN = "0408763b2f75250d2c806452fc0dca9ecc49d2a6"
CHECKOUT = Path(__file__).resolve().parents[3]
SERVER = CHECKOUT / "qa/native-mv/server"


class ToolPinError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ToolPinError(message)


def _git(path, *args):
    try:
        done = subprocess.run(["git", "-C", str(path), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True)
    except FileNotFoundError as error:
        raise ToolPinError(f"git is not installed; it is needed to check the tool tree {path} against its pin") \
            from error
    return done.returncode, done.stdout.strip()


def tree_head(path):
    """(HEAD, modified) of a git work tree whose top level is exactly `path`; ToolPinError otherwise."""
    path = Path(path).resolve()
    require(path.is_dir(), f"the tool tree {path} is not a directory")
    rc, top = _git(path, "rev-parse", "--show-toplevel")
    require(rc == 0 and Path(top).resolve() == path,
            f"the tool tree {path} is not the top of a git checkout" + (f" (it is inside {top})" if rc == 0 else ""))
    rc, head = _git(path, "rev-parse", "HEAD")
    require(rc == 0 and len(head) == 40, f"the tool tree {path} has no HEAD commit")
    rc, status = _git(path, "status", "--porcelain", "--untracked-files=no")
    require(rc == 0, f"git status failed in the tool tree {path}")
    return head, bool(status)


def modtools_pin(checkout=CHECKOUT):
    """The ModTools commit this checkout's HEAD records for its modtools gitlink."""
    rc, line = _git(checkout, "ls-tree", "HEAD", "modtools")
    fields = line.split()
    require(rc == 0 and len(fields) == 4 and fields[:2] == ["160000", "commit"],
            f"the Elichika checkout {checkout} records no modtools gitlink at HEAD")
    return fields[2]


def resolve(host_tools, *, checkout=CHECKOUT, noesis_pin=NOESIS_TOOLS_PIN):
    """The config "tools" entry from the host file's tools paths ({"modtools": ..., "noesisTools": ...})."""
    host_tools = dict(host_tools or {})
    checkout = Path(checkout).resolve()
    server = checkout / "qa/native-mv/server"
    for key, expected in (("elichika", checkout), ("elichikaServer", server)):
        if key in host_tools:
            require(Path(host_tools[key]).resolve() == expected,
                    f"the host file names the Elichika tree {host_tools[key]} for tools.{key}; port_song runs on its "
                    f"own checkout {expected} (drop tools.{key} from the host file)")
    head, dirty = tree_head(checkout)
    pin = modtools_pin(checkout)
    modtools = Path(host_tools.get("modtools") or checkout / "modtools").resolve()
    found, modified = tree_head(modtools)
    require(found == pin, f"ModTools {modtools} is at {found}, not the gitlink {pin} of the Elichika checkout "
                          f"{checkout} (HEAD {head[:12]}); check out {pin[:12]} there")
    require(not modified, f"ModTools {modtools} (at the gitlink {pin[:12]}) has modified tracked files")
    require("noesisTools" in host_tools, "the host file's tools need noesisTools (tools/ of a noesis-llsifac checkout "
                                         f"at {noesis_pin[:12]})")
    noesis_tools = Path(host_tools["noesisTools"]).resolve()
    require(noesis_tools.name == "tools", f"tools.noesisTools {noesis_tools} is not the tools/ directory of a "
                                          "noesis-llsifac checkout")
    found, modified = tree_head(noesis_tools.parent)
    require(found == noesis_pin, f"the noesis tools {noesis_tools} are at {found}, not the pin {noesis_pin} "
                                 "(origin/codex/sifac-group-stage-placement); check out the pin there")
    require(not modified, f"the noesis checkout {noesis_tools.parent} (at the pin) has modified tracked files")
    return {"elichikaServer": str(server), "elichika": str(checkout), "modtools": str(modtools),
            "noesisTools": str(noesis_tools),
            "coreSkeleton": str(noesis_tools / "data/sifas_core_skeleton.json"),
            "nodescaleGate": str(server / "nodescale_safe.py"),
            "pins": {"elichika": head, "elichikaModified": dirty, "modtools": pin, "noesis": noesis_pin}}


def verify(tools, *, checkout=CHECKOUT):
    """Check a config "tools" entry (from resolve) still matches the trees: the same checkout, ModTools at this
    checkout's gitlink, noesis at its recorded pin. Returns the entry re-resolved."""
    found = resolve({"elichika": tools["elichika"], "elichikaServer": tools["elichikaServer"],
                     "modtools": tools["modtools"], "noesisTools": tools["noesisTools"]}, checkout=checkout)
    return found
