# Hämtar recept från Trello-tavlan och skriver sidan till mappen _site
import json, os, re, shutil, urllib.request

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
cards = api("cards?fields=name,desc,labels,idList&attachments=true&checklists=all")
out = []
for l in lists:
    if l["name"] in SKIP:
        continue
    recipes = []
    for c in (c for c in cards if c["idList"] == l["id"]):
        if re.match(r"!\[|https?:", c["name"]):
            continue
        links = re.findall(r'https://[^\s\]\)"<>]+', c["desc"])
        image = None
        for a in c.get("attachments", []):
            if not a.get("isUpload"):
                links.append(a["url"])
            # Bara egna foton publiceras: döp bilagan så att namnet börjar med "eget"
            elif a["name"].lower().startswith("eget") and str(a.get("mimeType")).startswith("image/") and not image:
                ext = a["mimeType"].split("/")[1]
                image = "img/%s.%s" % (a["id"], ext)
                with open("_site/" + image, "wb") as f:
                    f.write(get(a["url"]))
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
print(sum(len(l["cards"]) for l in out), "recept")
