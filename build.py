# Hämtar recept från Trello-tavlan och skriver sidan till mappen _site
import json, os, re, shutil, urllib.request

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
cards = api("cards?fields=name,desc,labels,idList&attachments=true")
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
            "name": c["name"].split(" | ")[0],
            "labels": [x["name"] for x in c["labels"] if x["name"]],
            "links": list(dict.fromkeys(u for u in links if u.startswith("https://") and "trello.com" not in u)),
            "image": image,
        })
    if recipes:
        out.append({"name": l["name"], "cards": recipes})

with open("_site/data.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)
print(sum(len(l["cards"]) for l in out), "recept")
