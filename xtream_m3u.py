import os, re, time, urllib.request
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import RedirectResponse
import uvicorn

M3U_URL = os.getenv("M3U_URL", "https://raw.githubusercontent.com/jmsoldera/listas-m3u/refs/heads/main/vipcanais_tv_epg.m3u")
USER = os.getenv("XTREAM_USER", "teste")
PASS = os.getenv("XTREAM_PASS", "teste")
app = FastAPI()
cache = {"ts": 0, "cats": [], "streams": [], "by_id": {}, "epg": ""}

def load_m3u():
    if cache["streams"] and (time.time() - cache["ts"] < 1800):
        return
    req = urllib.request.Request(M3U_URL, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    m = re.search(r'(?:url-tvg|x-tvg-url)="([^"]+)"', lines[0] if lines else "")
    cache["epg"] = m.group(1) if m else ""
    cats, streams, by_id, sid, meta = {}, [], {}, 1, {}
    for l in lines:
        if l.startswith("#EXTINF"):
            g = re.search(r'group-title="([^"]*)"', l)
            lg = re.search(r'tvg-logo="([^"]*)"', l)
            ti = re.search(r'tvg-id="([^"]*)"', l)
            cname = g.group(1).strip() if g and g.group(1).strip() else "Geral"
            if cname not in cats:
                cats[cname] = str(len(cats) + 1)
            meta = {"name": l.split(",")[-1].strip(), "cid": cats[cname], "logo": lg.group(1) if lg else "", "tid": ti.group(1) if ti else ""}
        elif not l.startswith("#") and meta:
            item = {"num": sid, "name": meta["name"], "stream_type": "live", "stream_id": sid, "stream_icon": meta["logo"], "epg_channel_id": meta["tid"], "added": "1700000000", "category_id": meta["cid"], "custom_sid": "", "tv_archive": 0, "direct_source": "", "tv_archive_duration": 0, "url": l}
            streams.append(item)
            by_id[str(sid)] = item
            sid += 1
            meta = {}
    cache.update({"cats": [{"category_id": v, "category_name": k, "parent_id": 0} for k, v in cats.items()], "streams": streams, "by_id": by_id, "ts": time.time()})

def auth(u, p):
    if u != USER or p != PASS:
        raise HTTPException(status_code=401)

@app.api_route("/player_api.php", methods=["GET", "POST"])
async def api(request: Request):
    q = dict(request.query_params)
    if request.method == "POST":
        q.update(dict(await request.form()))
    auth(q.get("username", ""), q.get("password", ""))
    load_m3u()
    act = q.get("action", "")
    if not act:
        return {"user_info": {"username": USER, "password": PASS, "message": "OK", "auth": 1, "status": "Active", "exp_date": "1893456000", "is_trial": "0", "active_cons": "0", "created_at": "1700000000", "max_connections": "5", "allowed_output_formats": ["m3u8", "ts"]}, "server_info": {"url": "vnic-arm.tail7473dc.ts.net", "port": "443", "https_port": "443", "server_protocol": "https", "rtmp_port": "1935", "timezone": "America/Sao_Paulo", "timestamp_now": int(time.time()), "time_now": time.strftime("%Y-%m-%d %H:%M:%S")}}
    if act == "get_live_categories":
        return cache["cats"]
    if act == "get_live_streams":
        cid = q.get("category_id")
        return [{k: v for k, v in s.items() if k != "url"} for s in cache["streams"] if not cid or s["category_id"] == cid]
    if act in ("get_short_epg", "get_simple_data_table"):
        return {"epg_listings": []}
    return []

@app.get("/get.php")
def get_m3u(username: str = "", password: str = ""):
    auth(username, password)
    return Response(content=urllib.request.urlopen(M3U_URL, timeout=20).read(), media_type="audio/x-mpegurl")

@app.get("/xmltv.php")
def xmltv(username: str = "", password: str = ""):
    auth(username, password)
    load_m3u()
    return RedirectResponse(cache["epg"]) if cache["epg"] else Response(content="<tv></tv>", media_type="application/xml")

@app.get("/live/{u}/{p}/{sid}")
@app.get("/{u}/{p}/{sid}")
def play(u: str, p: str, sid: str):
    auth(u, p)
    load_m3u()
    item = cache["by_id"].get(sid.split(".")[0])
    if not item:
        raise HTTPException(status_code=404)
    return RedirectResponse(url=item["url"], status_code=302)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
