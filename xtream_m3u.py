import os, re, time
from urllib.parse import urljoin, quote, unquote
import httpx
from fastapi import FastAPI, Request, HTTPException, Response
import uvicorn

M3U_URL = os.getenv("M3U_URL", "https://raw.githubusercontent.com/jmsoldera/listas-m3u/refs/heads/main/vipcanais_tv_epg.m3u")
USER = os.getenv("XTREAM_USER", "teste")
PASS = os.getenv("XTREAM_PASS", "teste")
BASE_URL = os.getenv("BASE_URL", "https://vnic-arm.tail7473dc.ts.net")
DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

app = FastAPI()
cache = {"ts": 0, "cats": [], "streams": [], "by_id": {}, "epg": ""}

def parse_pipe(raw_url: str):
    parts = raw_url.split("|")
    clean = parts[0].strip()
    hdrs = {"User-Agent": DEFAULT_UA}
    for p in parts[1:]:
        if "=" in p:
            k, v = p.split("=", 1)
            kl = k.strip().lower()
            if kl == "referer":
                hdrs["Referer"] = v.strip()
                hdrs["Origin"] = v.strip().rstrip("/")
            elif kl == "user-agent":
                hdrs["User-Agent"] = v.strip()
    return clean, hdrs

async def load_m3u():
    if cache["streams"] and (time.time() - cache["ts"] < 1800):
        return
    async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
        r = await client.get(M3U_URL, headers={"User-Agent": DEFAULT_UA})
        raw = r.text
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
    await load_m3u()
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
async def get_m3u(username: str = "", password: str = ""):
    auth(username, password)
    async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
        r = await client.get(M3U_URL, headers={"User-Agent": DEFAULT_UA})
    return Response(content=r.content, media_type="audio/x-mpegurl")

@app.get("/xmltv.php")
async def xmltv(username: str = "", password: str = ""):
    auth(username, password)
    await load_m3u()
    if not cache["epg"]:
        return Response(content="<tv></tv>", media_type="application/xml")
    async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
        r = await client.get(cache["epg"], headers={"User-Agent": DEFAULT_UA})
    return Response(content=r.content, media_type="application/xml")

async def proxy_hls(raw_target: str):
    clean_url, hdrs = parse_pipe(raw_target)
    ref_suffix = f"|Referer={hdrs['Referer']}" if "Referer" in hdrs else ""
    async with httpx.AsyncClient(follow_redirects=True, timeout=15) as client:
        r = await client.get(clean_url, headers=hdrs)
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code)
        ctype = r.headers.get("content-type", "")
        final_url = str(r.url)
        if ".m3u8" in final_url or "mpegurl" in ctype or r.text.lstrip().startswith("#EXTM3U"):
            out_lines = []
            for line in r.text.splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    abs_u = urljoin(final_url, s) + ref_suffix
                    out_lines.append(f"{BASE_URL}/seg?u={quote(abs_u, safe='')}")
                else:
                    out_lines.append(line)
            return Response(content="\n".join(out_lines), media_type="application/vnd.apple.mpegurl")
        return Response(content=r.content, media_type=ctype or "video/mp2t")

@app.get("/seg")
async def seg(u: str):
    return await proxy_hls(unquote(u))

@app.get("/live/{u}/{p}/{sid}")
@app.get("/{u}/{p}/{sid}")
async def play(u: str, p: str, sid: str):
    auth(u, p)
    await load_m3u()
    item = cache["by_id"].get(sid.split(".")[0])
    if not item:
        raise HTTPException(status_code=404)
    return await proxy_hls(item["url"])

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
