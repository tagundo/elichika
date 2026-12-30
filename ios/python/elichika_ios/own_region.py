"""Let the model tools start with the Japanese game in the app that carries it.

The shared tools serve both games. Without a choice they take the Global one, or the Japanese one on a Japanese
page. The app of the Japanese game takes its own game in every language. What the player chooses still wins.
"""

DEFAULTS = ((b'=== "ja" ? "jp" : "gl"', b'=== "ja" ? "jp" : "jp"'), (b'|| "gl"', b'|| "jp"'),
            (b'region: region.value || ""', b'region: region.value || "jp"'))


def script(source):
    """A script of the model tools with the Japanese game wherever it falls back on a region."""
    for default, own in DEFAULTS:
        source = source.replace(default, own)
    return source


def forms(tools):
    """The same for the game region in the tool forms (webtools.tools.registry.TOOLS); a region can also be one of a body."""
    for tool in tools:
        for field in tool.get("fields", ()):
            if (field.get("name"), field.get("default")) == ("region", "gl"):
                field["default"] = "jp"
