#!/usr/bin/env python3
"""Archive Jack's "information" pictures (screenshots, downloads, WhatsApp pictures,
documents, IDs, screens, receipts, labels, parts) so they leave the timeline and the TV
Screensaver album. Run nightly by info-archive.timer, before the screensaver sync. Each
picture is judged once, after Immich has finished smart search, OCR and face detection on it; picture IDs already judged are kept
in seen.txt, so anything Jack unarchives stays unarchived. `--backfill` lifts the size guard."""
import json, os, re, subprocess, sys, urllib.request

HERE = "/opt/immich/info-archive"
API = "http://127.0.0.1:2283/api"
KEY = open(f"{HERE}/api-key").read().strip()
SEEN = f"{HERE}/seen.txt"
OWNER = "133bd102-8e69-4925-bae5-b9644c7ee9c8"      # Jack
MODEL = "ViT-SO400M-16-SigLIP2-384__webli"           # cut-offs below were checked by eye on this model only
MAX_PER_RUN = 1000                                   # a normal night is a handful; more means something changed
INFO = ["a screenshot of a phone screen", "a screenshot of a computer screen",
        "a photo of a computer monitor or tv screen", "a photo of a document or paper",
        "a photo of a receipt", "a photo of a medical form or prescription",
        "a photo of a label or serial number", "a photo of a whiteboard",
        "a photo of a product box or packaging", "a photo of a sign with text",
        "a photo of a bill or invoice", "a photo of a card or id card",
        "a photo of a broken appliance part", "a photo of cables or electronics"]
MEMORY = ["a photo of people", "a photo of a dog", "a photo of a landscape",
          "a photo of a family gathering", "a photo of food at a restaurant", "a vacation photo",
          "a photo of a child", "a selfie", "a photo of a pet", "a photo of a city street",
          "a photo of a beach or nature", "a photo of a house or garden", "graffiti art",
          "a drawing or painting on paper", "a photo of a car", "a photo of a room interior",
          "a photo of a concert", "a photo of art in a museum", "a photo of plants or trees",
          "a photo of a baby"]

def sh(*cmd, inp=None):
    return subprocess.run(cmd, input=inp, capture_output=True, text=True, check=True).stdout

def sql(q):
    return [l.split("\t") for l in sh("docker", "exec", "-i", "immich_postgres", "psql", "-U", "postgres",
            "-d", "immich", "-At", "-F", "\t", "-v", "ON_ERROR_STOP=1", inp=q).splitlines() if l]

def embed(text):
    entries = json.dumps({"clip": {"textual": {"modelName": MODEL}}})
    vec = json.loads(sh("docker", "exec", "immich_server", "curl", "-sf", "-F", "entries=" + entries,
                        "-F", "text=" + text, "http://immich_machine_learning:3003/predict"))["clip"]
    assert vec.startswith("[") and vec.count(",") > 100, "bad embedding"
    return vec

CAMERA_NAME = re.compile(r"^(IMG_|PXL_|DSC|MVIMG|Burst|Photo |\d{8}_\d{6}|0+PORTRAIT)", re.I)

def is_download(name, make):
    """WhatsApp pictures, and pictures with no camera that aren't named like a camera's
    (Reddit, browser, Instagram and AI downloads)."""
    return bool(re.search(r"-WA\d+\.", name, re.I)) or (not make and not CAMERA_NAME.match(name))

def is_info(name, make, ocr, faces, margin):
    """margin = (distance to nearest memory prompt) - (distance to nearest info prompt);
    positive leans info. ocr = characters of text Immich read in the picture."""
    if (re.search(r"screenshot", name, re.I) or is_download(name, make)
            or (name.lower().endswith((".png", ".webp")) and not make)):
        return True
    if faces:   # a face needs stronger evidence: IDs and screens qualify, people holding things don't
        return margin > 0.06 or (margin > 0 and ocr >= 20)
    return margin > 0.04 or (margin > 0 and ocr >= 20)

model = sql("select value->'machineLearning'->'clip'->>'modelName' from system_metadata where key='system-config';")
if not model or model[0][0] != MODEL:
    sys.exit(f"smart-search model is {model}, not {MODEL}; retune the cut-offs before archiving")

seen = set(open(SEEN).read().split()) if os.path.exists(SEEN) else set()
vecs = {t: embed(t) for t in INFO + MEMORY}
dist = lambda ts: "least(" + ",".join(f"s.embedding <=> '{vecs[t]}'::vector" for t in ts) + ")"
rows = sql(f"""
select a.id, a.visibility, a."originalFileName", coalesce(e.make, ''), coalesce(length(o.text), 0),
  (select count(*) from asset_face f where f."assetId"=a.id and f."deletedAt" is null and f."isVisible"),
  {dist(MEMORY)} - {dist(INFO)}
from asset a
join smart_search s on s."assetId"=a.id
join asset_job_status j on j."assetId"=a.id and j."ocrAt" is not null and j."facesRecognizedAt" is not null
left join asset_exif e on e."assetId"=a.id
left join ocr_search o on o."assetId"=a.id
where a."ownerId"='{OWNER}' and a."deletedAt" is null and a.type='IMAGE';""")
new = [r for r in rows if r[0] not in seen]
archive = [r[0] for r in new if r[1] == "timeline" and is_info(r[2], r[3], int(r[4]), int(r[5]), float(r[6]))]
if len(archive) > MAX_PER_RUN and "--backfill" not in sys.argv:
    sys.exit(f"{len(archive)} pictures to archive exceeds {MAX_PER_RUN}; check, then run with --backfill")

for i in range(0, len(archive), 500):
    req = urllib.request.Request(API + "/assets", method="PUT",
        data=json.dumps({"ids": archive[i:i+500], "visibility": "archive"}).encode(),
        headers={"x-api-key": KEY, "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=120).read()
with open(SEEN, "a") as f:
    f.writelines(r[0] + "\n" for r in new)
print(f"judged {len(new)} new pictures, archived {len(archive)}")
