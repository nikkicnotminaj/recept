# Hämtar recept från Trello-tavlan och skriver sidan till mappen _site
import base64, json, os, re, shutil, urllib.parse, urllib.request
from io import BytesIO

WRITTEN = json.load(open("recipes.json", encoding="utf-8"))
# Kockens tips, nyckel = kortets id i Trello
NOTES = json.load(open("notes.json", encoding="utf-8")) if os.path.exists("notes.json") else {}

def from_desc(desc):
    # Nya recept: skriv "Ingredienser" och "Gör så här" i kortets beskrivning, en rad per punkt
    parts, key = {"ingredients": [], "steps": []}, None
    for line in desc.splitlines():
        t = re.sub(r"^[\s\-*#>]+|^\d+\.\s+|[*:\s]+$", "", line.replace("\\", ""))
        if t.lower() == "ingredienser": key = "ingredients"
        elif t.lower() == "gör så här": key = "steps"
        elif key and t: parts[key].append(t)
    return parts if parts["ingredients"] or parts["steps"] else None

def clean(text):
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text.replace("\t", " "))
    t = re.sub(r"\\([\\`*_{}\[\]()#+\-.!>~])", r"\1", t)
    t = re.sub(r"^\s*(?:[-•▢]|\*(?!\*))\s*", "", t).strip()
    bold = re.fullmatch(r"\*\*(.+?)\*\*\s*:?", t)
    t = t.replace("**", "").strip()
    # "# " = underrubrik på sidan (ingen kryssruta)
    return "# " + t.rstrip(":") if t and (bold or (t.endswith(":") and len(t) < 50)) else t

def merge_amounts(items):
    # Listor skrivna som "Zucchini", "500 g", ... slås ihop till "500 g zucchini"
    amount = lambda x: len(x) <= 8 and bool(re.match(r"[\d½¼¾]", x))
    n = len(items) // 2
    if n >= 3 and len(items) % 2 == 0 and sum(map(amount, items[1::2])) >= .8 * n and sum(map(amount, items[::2])) <= .2 * n:
        return [a + " " + name[0].lower() + name[1:] for name, a in zip(items[::2], items[1::2])]
    return items

def from_checklists(checklists):
    ing, steps, portions = [], [], None
    filled = sorted((k for k in checklists if k["checkItems"]), key=lambda k: k["pos"])
    for n, k in enumerate(filled):
        title = k["name"].strip()
        if re.match(r"ingred", title, re.I): is_ing = True
        elif re.search(r"how|gör", title, re.I): is_ing = False
        else: is_ing = n == 0  # namnlösa listor: den första är ingredienser
        items = [clean(i["name"]) for i in sorted(k["checkItems"], key=lambda i: i["pos"])]
        items = [i for i in items if i]
        if is_ing:
            m = re.search(r"\d+\s*(?:pers\w*|portioner|st)\b|för [^)]+", title, re.I)
            portions = m.group(0) if m else portions
            ing += items
        else:
            steps += items
    if not steps:  # instruktioner som hamnat i ingredienslistan
        is_step = lambda x: bool(re.match(r"\d{1,2}\)", x)) or (len(x) > 30 and bool(re.match(r"(Sätt|Vispa|Dela|Grädda|Skär|Blanda|Koka|Stek|Hacka|Värm|Rör|Tillsätt|Lägg)\b", x)))
        steps = [i for i in ing if is_step(i)]
        ing = [i for i in ing if not is_step(i)]
    steps = [re.sub(r"^\d{1,2}\s*[.)]\s*(?=\D)", "", s) for s in steps]
    return {"portions": portions, "ingredients": merge_amounts(ing), "steps": steps}

def recipe_for(card):
    # Checklistorna på kortet gäller, annars beskrivningen eller recipes.json
    own = from_checklists(card.get("checklists", []))
    other = from_desc(card["desc"]) or WRITTEN.get(card["id"]) or {}
    r = {key: own[key] or other.get(key) or ([] if key != "portions" else None) for key in own}
    return r if r["ingredients"] or r["steps"] else None

# Lösenordsskydd: allt som publiceras krypteras med lösenordet (GitHub-secret SITE_PASSWORD)
PASSWORD = os.environ.get("SITE_PASSWORD", "")
if not PASSWORD:
    raise SystemExit("SITE_PASSWORD saknas. Lägg in lösenordet som secret i GitHub. Inget publicerades.")
from PIL import Image, ImageOps
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
SALT, ITER = b"larder-nikkicnotminaj-v1", 250000   # samma värden finns i index.html
KEY = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=SALT, iterations=ITER).derive(PASSWORD.encode())

def seal(data, path):
    iv = os.urandom(12)
    with open(path, "wb") as f:
        f.write(iv + AESGCM(KEY).encrypt(iv, data, None))

# Listor där kortens egna bilder visas (testar med Kött först). Bilder som heter "eget..." visas överallt.
PHOTO_LISTS = set()   # t.ex. {"Kött"} för att visa kortens egna bilder i en lista

# Bilder från webben, nyckel = kortets id i Trello. De går före bilderna på korten.
WEB_PHOTOS = json.load(open("photos.json", encoding="utf-8")) if os.path.exists("photos.json") else {}

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
# En rad "Bild: https://..." i kortets beskrivning väljer bilden (direkt bildadress eller en sida med bild)
BILD = re.compile(r"^\W*bild\W*:?\W*\[?(https?://[^\s\]\)<>]+)[^\n]*", re.I | re.M)

def fetch_public(url, want_html=False):
    url = urllib.parse.quote(url, safe=":/?&=,()%~+;@!$*'#")   # å, é, – i adressen
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html" if want_html else "image/*"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(), r.headers.get_content_type()

def og_image(page_url):
    html = fetch_public(page_url, want_html=True)[0].decode("utf-8", "ignore")
    for pat in (r'<meta[^>]+(?:property|name)=["\']og:image(?::secure_url)?["\'][^>]*content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']og:image'):
        m = re.search(pat, html, re.I)
        if m:
            return urllib.parse.urljoin(page_url, m.group(1).replace("&amp;", "&"))
    return None

def picture_from(url):
    raw, kind = fetch_public(url)
    if not kind.startswith("image/"):          # en receptsida: ta sidans huvudbild
        img = og_image(url)
        if not img:
            raise ValueError("hittade ingen bild på sidan")
        raw, kind = fetch_public(img)
    return raw

from riso import riso
RISO = True   # alla bilder trycks om i riso-stil i kategorins färger

def seal_image(raw, name, palette=0):
    im = ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert("RGB")
    im = riso(im, palette) if RISO else im
    im.thumbnail((1600, 1600))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=85)
    path = "img/%s.bin" % name
    seal(buf.getvalue(), "_site/" + path)
    return path

# Bilder avstängda tills vi bestämt hur de ska se ut. Sätt till True för att slå på igen.
SHOW_PHOTOS = False
# Test: bara de här korten får bild medan vi provar riso-stilen
TEST_PHOTOS = {"617c0487615ca286d9f87180", "65040934391792bed227353b", "651830783e28661e3a5b1fb7",
               "669e8c5e3866e3ec036b64f6", "654751194241a17d7aac5c1d", "64c910a8fb723730687577e0", "6a53c3e4bb827758862f28c6"}

def photo(c, list_name, links, palette=0):
    if not SHOW_PHOTOS and c["id"] not in TEST_PHOTOS:
        return None
    m = BILD.search(c["desc"])
    for url in ([m.group(1).rstrip(")>].,")] if m else []) + ([WEB_PHOTOS[c["id"]]] if c["id"] in WEB_PHOTOS else []):
        try:
            return seal_image(picture_from(url), "w" + c["id"], palette)
        except Exception as e:
            print("Webbild gick inte att hämta:", c["name"], url, e)
    imgs = [a for a in c.get("attachments", []) if a.get("isUpload") and str(a.get("mimeType")).startswith("image/")]
    own = [a for a in imgs if a["name"].lower().startswith("eget")]
    if own:
        pick = own[0]
    elif list_name in PHOTO_LISTS and imgs:
        pick = next((a for a in imgs if a["id"] == c.get("idAttachmentCover")), imgs[0])
    else:
        # Sist: huvudbilden på receptsidan som kortet länkar till
        for url in links[:1]:
            try:
                return seal_image(picture_from(url), "w" + c["id"], palette)
            except Exception as e:
                print("Ingen bild från länken:", c["name"], url, e)
        return None
    try:
        return seal_image(get(pick["url"].replace("https://trello.com/1/", "https://api.trello.com/1/")), pick["id"], palette)
    except Exception as e:
        print("Bild hoppades över:", c["name"], e)
        return None

BOARD = "U06EckAP"
SKIP = {"Matsedel", "Idéer"}
AUTH = 'OAuth oauth_consumer_key="%s", oauth_token="%s"' % (os.environ["TRELLO_KEY"], os.environ["TRELLO_TOKEN"])

def get(url):
    req = urllib.request.Request(url, headers={"Authorization": AUTH})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()

def api(path):
    return json.loads(get("https://api.trello.com/1/boards/%s/%s" % (BOARD, path)))

os.makedirs("_site/img", exist_ok=True)
shutil.copy("index.html", "_site/index.html")
lists = api("lists?fields=name")
cards = api("cards?fields=name,desc,labels,idList,idAttachmentCover&attachments=true&checklists=all")
out = []
for l in lists:
    if l["name"] in SKIP:
        continue
    recipes = []
    for c in (c for c in cards if c["idList"] == l["id"]):
        if re.match(r"!\[|https?:", c["name"]):
            continue
        links = re.findall(r'https://[^\s\]\)"<>]+', BILD.sub("", c["desc"]))
        for a in c.get("attachments", []):
            if not a.get("isUpload"):
                links.append(a["url"])
        links = [u for u in links if "trello.com" not in u]
        image = photo(c, l["name"], links, len(out))
        recipes.append({
            "id": c["id"],
            "recipe": recipe_for(c),
            "name": c["name"].split(" | ")[0],
            "labels": [x["name"] for x in c["labels"] if x["name"]],
            "links": list(dict.fromkeys(u for u in links if u.startswith("https://") and "trello.com" not in u)),
            "image": image,
            "note": NOTES.get(c["id"]),
        })
    if recipes:
        out.append({"name": l["name"], "cards": recipes})

seal(json.dumps(out, ensure_ascii=False).encode("utf-8"), "_site/data.bin")
print(sum(len(l["cards"]) for l in out), "recept")
