"""Compile the GTD semantic tokens in place without a CSS build dependency."""
import argparse
import json
from pathlib import Path
import re
import sys
from textwrap import indent

ROOT = Path(__file__).resolve().parents[1]
START = "/* Generated from design/tokens.json. Run python scripts/design_tokens.py --fix */"
END = "/* End design tokens */"
QUERY = re.compile(r"(/\* bp:([\w-]+) \*/ @(?:media|container) \((min|max)-width: )\d+px\)")
TARGETS = {
    "desktop/ui/styles.css": "desktop",
    "static/css/index.css": "web",
    "static/css/theme.css": "light",
    "static/css/extract_audio.css": None,
    "desktop/ui/media-tools.css": None,
}


def rule(selector, scheme, values):
    fields = "".join(f"  --{name}: {value};\n" for name, value in values.items())
    return f"{selector} {{\n  color-scheme: {scheme};\n{fields}}}"


def generate(tokens, target):
    colors, shadow = tokens["color"], tokens["shadow"]
    common = {}
    for group in ("typography", "spacing", "grid", "radius", "components", "motion"):
        common.update(tokens[group])
    if target == "light":
        return rule(':root[data-theme="light"]', "light", colors["web"]["light"])
    dark = common | colors["common"]["dark"] | colors[target]["dark"]
    if target == "web":
        return rule(":root", "dark", dark | tokens["web"] | shadow["web"])
    light = colors["desktop"]["light"] | shadow["light"]
    system = rule(':root[data-theme="system"]', "light", light)
    return "\n\n".join([
        rule(":root", "dark", dark | shadow["dark"]),
        rule(':root[data-theme="light"]', "light", light),
        "@media (prefers-color-scheme: light) {\n" + indent(system, "  ") + "\n}",
    ])


def compile_css(source, tokens, target):
    if target:
        if source.count(START) != 1 or source.count(END) != 1 or source.index(START) > source.index(END):
            raise ValueError(f"Missing or ambiguous {target} token block")
        first, last = source.split(START)[0], source.split(END)[1]
        source = "\n".join((first + START, generate(tokens, target), END + last))

    def breakpoint(match):
        width = tokens["breakpoints"][match[2]]
        return f"{match[1]}{width + (match[3] == 'min')}px)"

    if re.search(r"@(?:media|container) \((?:max|min)-width:", QUERY.sub("", source)):
        raise ValueError("Use a named /* bp:name */ annotation for width queries")
    return QUERY.sub(breakpoint, source)


def sync(fix=False, root=ROOT):
    tokens = json.loads((root / "design/tokens.json").read_text(encoding="utf-8"))
    changed = {}
    for filename, target in TARGETS.items():
        path = root / filename
        source = path.read_text(encoding="utf-8")
        rendered = compile_css(source, tokens, target)
        if source != rendered:
            changed[path] = rendered
    for path, rendered in changed.items():
        if fix:
            path.write_text(rendered, encoding="utf-8")
        print("Updated" if fix else "Design token drift in", path)
    return fix or not changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix", action="store_true")
    sys.exit(int(not sync(parser.parse_args().fix)))
