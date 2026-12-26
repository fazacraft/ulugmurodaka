"""Skrinshotdagi login va parolni xotirada o'qib, buyruqni OSS_LOGIN va OSS_PASSWORD bilan ishga tushiradi.

    python rasmdan.py SKRINSHOT.png                       faqat tekshiradi: login va parolning shakli
    python rasmdan.py SKRINSHOT.png -- BUYRUQ ARGUMENT…   buyruqni shu login bilan bajaradi

Parol ekranga ham, faylga ham chiqmaydi. Matnni macOS'ning o'zidagi OCR (Vision) o'qiydi.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

OCR = r"""
ObjC.import('Vision'); ObjC.import('Foundation');
function run(files) {
  return JSON.stringify(files.map(file => {
    const handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(file), $.NSDictionary.dictionary);
    const request = $.VNRecognizeTextRequest.alloc.init;
    request.recognitionLevel = 0; request.usesLanguageCorrection = false; request.recognitionLanguages = $(['en-US']);
    handler.performRequestsError($.NSArray.arrayWithObject(request), null);
    return Array.from({length: request.results.count}, (_, i) => {
      const found = request.results.objectAtIndex(i), box = found.boundingBox;
      return {text: found.topCandidates(1).objectAtIndex(0).string.js, x: box.origin.x,
              y: 1 - box.origin.y - box.size.height, w: box.size.width, h: box.size.height};
    });
  }));
}"""
LOGIN = re.compile(r"[\w.-]+\\[\w.-]+")  # uztelecom\v.aliyev
SCALES = (1, 2, 3, 4)


def sips(*args: object) -> str:
    return subprocess.run(["sips", *map(str, args)], check=True, capture_output=True, text=True).stdout


def ocr(*files: Path) -> list[list[dict]]:
    done = subprocess.run(["osascript", "-l", "JavaScript", "-", *map(str, files)], input=OCR, check=True,
                          capture_output=True, text=True)
    return json.loads(done.stdout)


def read(shot: Path, box: dict, size: tuple[int, int], folder: Path) -> str:
    """Bitta qatorni to'rt xil kattalikda o'qiydi. Kamida uchtasi bir xil chiqmasa, taxmin qilmaydi."""
    width, height = size
    pad = box["h"] * height * 0.4
    # Kamida 1: --cropOffset 0 0 ni sips «rasmning o'rtasi» deb tushunadi
    left, top = max(int(box["x"] * width - pad), 1), max(int(box["y"] * height - pad), 1)
    w, h = min(int(box["w"] * width + 2 * pad), width - left), min(int(box["h"] * height + 2 * pad), height - top)
    crop, scaled = folder / "crop.png", [folder / f"x{k}.png" for k in SCALES]
    sips("--cropToHeightWidth", h, w, "--cropOffset", top, left, shot, "--out", crop)
    for k, path in zip(SCALES, scaled):
        sips("-z", h * k, w * k, crop, "--out", path)
    seen = Counter(" ".join(line["text"] for line in lines).strip() for lines in ocr(*scaled))
    text, votes = seen.most_common(1)[0]
    if votes < 3 or not text:
        sys.exit("Rasmdagi yozuv aniq o'qilmadi. Login va parolni matn qilib so'rang.")
    return text


def access(shot: Path) -> tuple[str, str]:
    if not shot.is_file():
        sys.exit(f"Bunday rasm yo'q: {shot}")
    size = tuple(int(n) for n in re.findall(r"pixel\w+: (\d+)", sips("-g", "pixelWidth", "-g", "pixelHeight", shot)))
    lines = sorted(ocr(shot)[0], key=lambda line: line["y"])
    at = next((i for i, line in enumerate(lines) if LOGIN.search(line["text"])), None)
    if at is None:
        sys.exit("Rasmda domen\\ism ko'rinishidagi login topilmadi. Login va parolni matn qilib so'rang.")
    # Parol keyingi xabar: login ostida, shu ustunda, bitta so'z («Forwarded from: …» va yonidagi soat emas)
    below = [line for line in lines[at + 1:]
             if abs(line["x"] - lines[at]["x"]) < 0.02 and not re.search(r"\s|^\d\d:\d\d$|^https?:", line["text"])]
    if not below:
        sys.exit("Rasmda login ostida parol topilmadi. Parolni matn qilib so'rang.")
    with tempfile.TemporaryDirectory() as folder:
        login, password = (read(shot, line, size, Path(folder)) for line in (lines[at], below[0]))
    found = LOGIN.fullmatch(login)
    if not found or re.search(r"\s", password):
        sys.exit("Rasmdagi login yoki parol tushunarsiz. Ularni matn qilib so'rang.")
    return login, password


def shape(text: str) -> str:
    return re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", text)))


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[2:] and (sys.argv[2] != "--" or len(sys.argv) < 4):
        sys.exit(__doc__)
    login, password = access(Path(sys.argv[1]))
    print(f"login: {login}, parol: {len(password)} belgi, shakli {shape(password)}", file=sys.stderr, flush=True)
    if command := sys.argv[3:]:
        os.execvpe(command[0], command, os.environ | {"OSS_LOGIN": login, "OSS_PASSWORD": password})
