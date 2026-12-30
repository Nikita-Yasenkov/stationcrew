"""Writes stationcrew/voice_files.json: every file dictation downloads, with its size and checksum.

Change V for another version of sherpa-onnx, then run: uv run python tools/voice/pins.py stationcrew/voice_files.json
"""

import json, re, sys, urllib.request

get = lambda u: json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "curl/8"})))
V = "2.0.4"
plats = {
    "win_amd64": "win-x64",
    "win_arm64": "win-arm64",
    "macosx_10_15_x86_64": "mac-x64",
    "macosx_11_0_arm64": "mac-arm64",
    "manylinux2014_x86_64": "linux-x64",
    "manylinux2014_aarch64": "linux-arm64",
}
engine = {}


def pins(p):
    for f in get(f"https://pypi.org/pypi/{p}/{V}/json")["urls"]:
        m = re.fullmatch(r"\w+-[\d.]+-(cp31[1-4]|py3)-(?:cp31[1-4]|none)-(\w+?)(?:\.manylinux_\w+)?\.whl", f["filename"])
        if m and m[2] in plats:
            yield m[1], plats[m[2]], {"url": f["url"], "size": f["size"], "sha256": f["digests"]["sha256"]}


for tag, plat, pin in pins("sherpa-onnx"):
    engine[f"{plat}-{tag}"] = pin
core = {plat: pin for _, plat, pin in pins("sherpa-onnx-core")}
rel = get("https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/asr-models")


def asset(name):
    page = 1
    while True:
        got = get(f"https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/{rel['id']}/assets?per_page=100&page={page}")
        for a in got:
            if a["name"] == name:
                return {"url": a["browser_download_url"], "size": a["size"], "sha256": a["digest"].split(":")[1]}
        if not got:
            raise SystemExit(name)
        page += 1


out = {
    "version": V,
    "library": dict(sorted(engine.items())),
    "core": dict(sorted(core.items())),
    "model": asset("sherpa-onnx-nemo-parakeet-tdt-0.6b-redux-int4.tar.bz2"),
    "pauses": asset("silero_vad.onnx"),
}
json.dump(out, open(sys.argv[1], "w", newline="\n"), indent=2)
print(len(engine), len(core), out["model"], out["pauses"])
