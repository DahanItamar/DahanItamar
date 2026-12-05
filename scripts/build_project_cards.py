import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "assets" / "components" / "cards.json"
OUT = ROOT / "assets" / "components"

SYS = "-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif"
VERD = "Verdana,Geneva,DejaVu Sans,sans-serif"
THEMES = {
    "light": {"fg": "#1f2328", "sub": "#424a53", "muted": "#59636e", "border": "#d1d9e0"},
    "dark": {"fg": "#f0f6fc", "sub": "#d1d7e0", "muted": "#9198a1", "border": "#3d444d"},
}
HUE = {
    "blue": ("#0a58ca", "#79b8ff"),
    "violet": ("#6639ba", "#b9a2f2"),
    "teal": ("#0b6b66", "#4cc9bd"),
    "amber": ("#8a5a00", "#e0b04a"),
    "rose": ("#b0276f", "#f28cbf"),
    "green": ("#2d6a1f", "#8fd36b"),
}


class ApiError(Exception):
    pass


def api_get(path):
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-project-cards",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise ApiError("GET %s failed with HTTP %d" % (path, e.code))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ApiError("GET %s failed: %s" % (path, e))


def fetch_counts(repo):
    tree = api_get("/repos/%s/git/trees/HEAD?recursive=1" % repo)
    if not isinstance(tree, dict) or tree.get("truncated") is not False or not isinstance(tree.get("tree"), list):
        raise ApiError("incomplete tree for " + repo)
    meta = api_get("/repos/%s/contents/.claude-plugin/marketplace.json" % repo)
    if not isinstance(meta, dict) or meta.get("encoding") != "base64" or not isinstance(meta.get("content"), str):
        raise ApiError("marketplace.json unavailable for " + repo)
    try:
        market = json.loads(base64.b64decode(meta["content"]).decode("utf-8"))
        entries = market["plugins"]
        sources = [e["source"] for e in entries]
    except (ValueError, KeyError, TypeError):
        raise ApiError("invalid marketplace.json for " + repo)
    if not all(isinstance(x, str) for x in sources):
        raise ApiError("invalid marketplace.json for " + repo)
    folders = set()
    for src in sources:
        folder = src.strip().removeprefix("./").strip("/")
        if folder:
            folders.add(folder)
    plugins = len(sources)
    skills = 0
    for item in tree["tree"]:
        path = item.get("path", "")
        if (
            path.endswith("/SKILL.md")
            and "/examples/" not in path
            and "/fixtures/" not in path
            and any(path.startswith(f + "/") for f in folders)
        ):
            skills += 1
    if plugins == 0 or skills == 0:
        raise ApiError("zero plugin or skill count for " + repo)
    return plugins, skills


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")


def text(x, y, txt, fill, size, weight=None, ls=None, font=None):
    s = '<text x="%s" y="%s" fill="%s" font-size="%s"' % (x, y, fill, size)
    if weight:
        s += ' font-weight="%s"' % weight
    if ls:
        s += ' letter-spacing="%s"' % ls
    if font:
        s += ' font-family="%s"' % font
    return s + ">" + esc(txt) + "</text>"


def proof_text(card, counts):
    proof = card["proof"]
    parts = []
    if proof.get("text"):
        parts.append(proof["text"])
    if proof.get("tree_counts"):
        parts.append(plural(counts[0], "plugin"))
        parts.append(plural(counts[1], "skill"))
    return " · ".join(parts)


def render(card, theme, illustrations, counts):
    c = THEMES[theme]
    h = HUE[card["hue"]][0 if theme == "light" else 1]
    label = card["name"] + ": " + card["description"]
    s = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="420" height="190" viewBox="0 0 420 190" '
        'role="img" aria-label="%s"><title>%s</title>' % (esc(label), esc(label))
    )
    s += '<g font-family="%s"><rect x=".5" y=".5" width="419" height="189" fill="none" stroke="%s"/>' % (SYS, c["border"])
    s += text(24, 31, card["category"], c["muted"], 9, "700", "1.2", VERD)
    s += (
        '<g transform="translate(332 24)" color="%s" fill="none" stroke="%s" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</g>'
        % (h, h, illustrations[card["illustration"]])
    )
    s += text(24, 64, card["name"], c["fg"], 26, "700")
    for i, line in enumerate(card["lines"]):
        s += text(24, 96 + i * 20, line, c["sub"], 14)
    s += '<path d="M24 136.5H396" stroke="%s"/>' % c["border"]
    ptxt = proof_text(card, counts)
    if ptxt:
        s += text(24, 162, ptxt, c["sub"], 13, "600")
    return s + "</g></svg>\n"


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    counts = {}
    try:
        for card in data["cards"]:
            if card["proof"].get("tree_counts"):
                counts[card["repo"]] = fetch_counts(card["repo"])
                print("%s: plugins=%d skills=%d" % ((card["repo"],) + counts[card["repo"]]))
    except ApiError as e:
        print("error: " + str(e), file=sys.stderr)
        return 1
    outputs = {}
    for card in data["cards"]:
        cnt = counts.get(card["repo"])
        for theme in ("light", "dark"):
            name = card["file"] + "-card" + ("-light" if theme == "light" else "") + ".svg"
            outputs[name] = render(card, theme, data["illustrations"], cnt).encode("utf-8")
    written = 0
    for name, content in outputs.items():
        path = OUT / name
        if path.exists() and path.read_bytes() == content:
            continue
        path.write_bytes(content)
        written += 1
        print("wrote " + name)
    print("%d file(s) written" % written)
    return 0


if __name__ == "__main__":
    sys.exit(main())
