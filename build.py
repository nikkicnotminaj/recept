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
            m = re.search(r"\d+(?:\s*[–-]\s*\d+)?\s*(?:pers\w*|portion\w*|port|st|bitar|kakor|glas|spett|rullar|limpa)\b|för [^)]+", title, re.I)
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

# Sidan är öppen: bilder och recept publiceras okrypterade. Cachen i repot är fortfarande krypterad.
def publish(cached, cid):
    blob = open(cached, "rb").read()
    path = "img/%s.jpg" % cid
    with open("_site/" + path, "wb") as f:
        f.write(AESGCM(KEY).decrypt(blob[:12], blob[12:], None))
    return path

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

def seal_image(raw, name, palette=0):
    im = ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert("RGB")
    im.thumbnail((1600, 1600))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=85)
    path = "img/%s.bin" % name
    seal(buf.getvalue(), "_site/" + path)
    return path

# Akvarellillustrationer från Canva. images.json: {kort-id: {"media": Canva-id, "url": tillfällig nedladdningslänk}}.
# Varje bild hämtas en gång, får zine-touch, krypteras och sparas i cache/ (som arbetsflödet sparar i repot).
ILLU = json.load(open("images.json", encoding="utf-8")) if os.path.exists("images.json") else {}
os.makedirs("cache", exist_ok=True)
CACHE_INDEX = json.load(open("cache/index.json")) if os.path.exists("cache/index.json") else {}
KEY_ID = __import__("hashlib").sha256(KEY).hexdigest()[:12]

# Inkorg: bilder som Claude krypterar till en publik nyckel (inbox/<kort-id>.bin). Den privata nyckeln
# räknas fram ur lösenordet och finns bara här i bygget. Den publika sparas i cache/inbox.pub.
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import serialization
INBOX_KEY = X25519PrivateKey.from_private_bytes(
    HKDF(algorithm=hashes.SHA256(), length=32, salt=SALT, info=b"larder-inbox").derive(KEY))
with open("cache/inbox.pub", "w") as f:
    f.write(INBOX_KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex())

def from_inbox(cid):
    blob = open("inbox-%s.bin" % cid, "rb").read()
    shared = INBOX_KEY.exchange(X25519PublicKey.from_public_bytes(blob[:32]))
    k = HKDF(algorithm=hashes.SHA256(), length=32, salt=blob[:32], info=b"larder-inbox-file").derive(shared)
    return AESGCM(k).decrypt(blob[32:44], blob[44:], None)

def illustration(c, palette):
    entry, cid = ILLU[c["id"]], c["id"]
    cached = "cache/%s.bin" % cid
    if CACHE_INDEX.get(cid) == [entry["media"], KEY_ID] and os.path.exists(cached):
        return publish(cached, cid)
    try:
        from zine import zine
        raw = from_inbox(cid) if entry.get("inbox") else fetch_public(entry["url"])[0]
        if entry.get("inbox"):
            os.remove("inbox-%s.bin" % cid)   # använd: tas bort ur repot av arbetsflödet
        im = zine(Image.open(BytesIO(raw)), palette)
        buf = BytesIO()
        im.save(buf, "JPEG", quality=86)
        seal(buf.getvalue(), cached)
        CACHE_INDEX[cid] = [entry["media"], KEY_ID]
        return publish(cached, cid)
    except Exception as e:
        print("Illustration gick inte att hämta:", c["name"], e)
        return None

# Bilder avstängda tills vi bestämt hur de ska se ut. Sätt till True för att slå på igen.
SHOW_PHOTOS = False
def photo(c, list_name, links, palette=0):
    if c["id"] in ILLU:
        return illustration(c, palette)
    if not SHOW_PHOTOS:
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

with open("_site/data.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)
with open("cache/index.json", "w") as f:
    json.dump(CACHE_INDEX, f, indent=1, sort_keys=True)
print(sum(1 for l in out for c in l["cards"] if c["image"]), "bilder")
print(sum(len(l["cards"]) for l in out), "recept")
