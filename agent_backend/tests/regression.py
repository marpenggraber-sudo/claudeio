"""全端点回归测试脚本（对运行中的服务发真实请求，不依赖 mock）。

用法：
    1. 启动服务:  cd agent_backend && python -m uvicorn app.main:app --port 8080
    2. 跑回归:    python tests/regression.py [base_url]   # 默认 http://127.0.0.1:8080

覆盖：账号/网易云授权/音乐功能/排行榜/知识库/对话全部意图。
依赖真实容器（MySQL/Redis/网易云网关）与 LLM key；网关不可达的路径只测降级行为。
"""
from __future__ import annotations

import json
import sys
import uuid

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
M = f"{BASE}/api/music"
U = f"{BASE}/api/user"
R = f"{BASE}/api/rank"

_client = httpx.Client(timeout=180)
_results: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((ok, name, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f"  -- {detail}" if detail and not ok else ""))


def chat(uid: int, msg: str) -> dict:
    r = _client.post(f"{M}/chat", json={"message": msg, "userId": uid})
    assert r.status_code == 200, f"chat {msg!r} HTTP {r.status_code}: {r.text[:200]}"
    return r.json()


def main() -> int:
    suffix = uuid.uuid4().hex[:6]
    acct_a, acct_b = f"reg_a_{suffix}", f"reg_b_{suffix}"
    pw = f"pw_{suffix}"

    print(f"=== 回归测试 -> {BASE}\n")

    # ---------- 基础 ----------
    r = _client.get(f"{BASE}/health")
    check("health", r.status_code == 200 and r.json()["status"] == "ok")

    # ---------- 账号（/api/user 与 /api/music 双路径） ----------
    r = _client.post(f"{U}/register", json={"account": acct_a, "password": pw, "cookie": "MUSIC_U=reg_c1"})
    check("user/register", r.status_code == 200 and r.json()["userId"] is not None, r.text[:120])
    uid_a = r.json()["userId"]

    r = _client.post(f"{M}/register", json={"account": acct_b, "password": pw, "cookie": "MUSIC_U=reg_c2"})
    check("music/register", r.status_code == 200 and r.json()["userId"] is not None, r.text[:120])
    uid_b = r.json()["userId"]

    r = _client.post(f"{U}/register", json={"account": acct_a, "password": pw, "cookie": "MUSIC_U=x"})
    check("register 重复 -> 用户名已存在", r.json().get("message") == "用户名已存在", r.text[:120])

    r = _client.post(f"{M}/login", json={"account": acct_a, "password": "wrong", "cookie": "MUSIC_U=x"})
    check("login 密码错误", r.json().get("message") == "密码错误", r.text[:120])

    r = _client.post(f"{U}/login", json={"account": acct_a, "password": pw, "cookie": "MUSIC_U=reg_c3"})
    d = r.json()
    check("user/login + cookie 更新", r.status_code == 200 and d["userId"] == uid_a and d["message"] == acct_a, r.text[:150])

    r = _client.post(f"{U}/update-nickname", json={"userId": uid_a, "nickname": "回归测试昵称"})
    check("user/update-nickname", r.status_code == 200 and r.json()["success"] is True, r.text[:120])
    r = _client.post(f"{M}/login", json={"account": acct_a, "password": pw, "cookie": "MUSIC_U=x"})
    check("昵称已生效", r.json().get("message") == "回归测试昵称", r.text[:120])

    r = _client.post(f"{M}/login", json={"account": "no_such_user_xyz", "password": pw, "cookie": "MUSIC_U=x"})
    check("login 用户不存在", r.json().get("message") == "用户不存在", r.text[:120])

    r = _client.post(f"{M}/login", json={"account": acct_a, "password": "", "cookie": "MUSIC_U=x"})
    check("校验失败 -> {message,field}", r.status_code == 400 and "message" in r.json() and "field" in r.json(), r.text[:150])

    # ---------- 音乐功能 ----------
    r = _client.get(f"{M}/search", params={"keywords": "周杰伦", "userId": uid_a})
    songs = r.json().get("songs", [])
    check("music/search", r.status_code == 200 and len(songs) >= 3 and all("id" in s and "name" in s and "artist" in s for s in songs), r.text[:150])

    r = _client.get(f"{M}/cache-song-id", params={"index": 1, "userId": uid_a})
    check("music/cache-song-id", r.status_code == 200 and isinstance(r.json(), int), r.text[:100])

    r = _client.get(f"{M}/cache-song-id", params={"index": 999, "userId": uid_a})
    check("cache-song-id 越界 -> null", r.status_code == 200 and r.json() is None, r.text[:100])

    song_id = songs[0]["id"] if songs else 186016
    r = _client.get(f"{M}/play-url", params={"songId": song_id, "userId": uid_a})
    check("music/play-url", r.status_code == 200 and r.json()["songId"] == song_id, r.text[:120])

    r = _client.get(f"{M}/lyric/new", params={"id": 186016})
    d = r.json()
    check("music/lyric/new", r.status_code == 200 and ("lrc" in d or "yrc" in d), r.text[:120])

    # 播放历史 + 偏好
    for song in [(509781655, "想你就写信 (Live)", "周杰伦"), (5257138, "屋顶", "周杰伦/温岚"), (210049, "布拉格广场", "蔡依林/周杰伦")]:
        r = _client.post(f"{M}/play-history", json={"userId": uid_b, "songId": song[0], "songName": song[1], "artist": song[2], "duration": 100, "completed": True})
    check("music/play-history POST", r.status_code == 200 and r.json()["success"] is True, r.text[:100])

    r = _client.post(f"{M}/play-history", json={"userId": uid_b, "songId": 509781655, "songName": "想你就写信 (Live)", "artist": "周杰伦", "duration": 10, "completed": False})
    check("play-history 去重请求", r.status_code == 200)

    r = _client.get(f"{M}/play-history", params={"userId": uid_b})
    rows = r.json()
    check("play-history GET 去重≤50", r.status_code == 200 and len(rows) == 3 and all("songId" in x and "createdAt" in x for x in rows), f"len={len(rows)}")

    r = _client.get(f"{M}/user-preference", params={"userId": uid_b})
    d = r.json()
    check("user-preference", d["totalArtists"] == 3 and d["completedPlaysCount"] == 3 and len(d["topArtists"]) == 3, r.text[:200])

    # ---------- 风格 ----------
    r = _client.get(f"{M}/genre", params={"songId": 210049, "songName": "布拉格广场", "artist": "蔡依林/周杰伦"})
    d = r.json()
    conf_map = {"CACHE": 100, "DATABASE": 95, "AI": 85, "DEFAULT": 50}
    check("genre 三级缓存", d["genre"] == "pop" and d["source"] in conf_map and d["confidence"] == conf_map[d["source"]], r.text[:120])

    r = _client.post(f"{M}/genres/batch", json=[{"id": 5257138, "name": "屋顶", "artist": "周杰伦/温岚"}])
    check("genres/batch", r.status_code == 200 and str(5257138) in r.json(), r.text[:120])

    # ---------- 网易云授权（错误路径，无需真实账号） ----------
    r = _client.post(f"{M}/netease-login", json={"loginType": "phone", "account": "13800000000", "password": "regress_x"})
    check("netease-login 失败路径", r.status_code == 200 and r.json()["success"] is False and r.json()["errorMessage"], r.text[:150])

    r = _client.post(f"{M}/netease-login", json={"loginType": "weixin", "account": "a", "password": "b"})
    check("netease-login 非法类型 -> 400", r.status_code == 400, r.text[:100])

    r = _client.get(f"{M}/cookie-status", params={"cookie": "no-music-u-cookie"})
    check("cookie-status 缺 MUSIC_U -> invalid", r.json().get("valid") is False, r.text[:80])

    r = _client.post(f"{M}/send-captcha", params={"phone": "12345"})
    check("send-captcha 非法手机号", r.json().get("success") is False, r.text[:80])

    r = _client.post(f"{M}/captcha-login", json={"phone": "13800000000", "captcha": "000000"})
    check("captcha-login 错误验证码", r.status_code == 200 and r.json()["success"] is False, r.text[:120])

    r = _client.get(f"{M}/qr-key")
    d = r.json()
    check("qr-key", d["success"] is True and d["unikey"], r.text[:100])

    if d.get("unikey"):
        key = d["unikey"]
        r = _client.get(f"{M}/qr-create", params={"key": key})
        check("qr-create", r.status_code == 200 and r.json()["success"] is True and r.json().get("qrimg"), r.text[:80])
        r = _client.get(f"{M}/qr-check", params={"key": key})
        check("qr-check 等待扫码 801", r.json().get("code") in (801, 802), r.text[:80])

    r = _client.post(f"{M}/qr-login", params={"cookie": ""})
    check("qr-login 空 cookie -> 400", r.status_code == 400, r.text[:80])

    # ---------- 排行榜 ----------
    ok_types = True
    for t in ("hot", "new", "rising"):
        rr = _client.get(f"{R}/list", params={"type": t})
        data = rr.json()
        fields_ok = data and all({"songId", "songName", "artist", "playCount"} <= set(x) for x in data[:3])
        ok_types = ok_types and rr.status_code == 200 and len(data) <= 100 and fields_ok
    check("rank/list 三榜", ok_types)

    r = _client.post(f"{R}/refresh-all")
    d = r.json()
    check("rank/refresh-all", r.status_code == 200 and d["success"] and set(d["refreshed"]) == {"hot", "new", "rising"}, r.text[:120])

    # ---------- 知识库 ----------
    r = _client.get(f"{M}/knowledge/search", params={"query": "中国风是什么音乐风格", "limit": 3})
    d = r.json()
    check("knowledge/search 向量命中", d and d[0]["title"] == "中国风音乐" and d[0]["relevanceScore"] >= 0.6, r.text[:200])

    title = f"回归测试知识_{suffix}"
    r = _client.post(f"{M}/knowledge/add", json={"title": title, "content": "回归测试知识内容，用于验证新增知识立即可检索。", "type": "genre", "keywords": "回归,测试"})
    check("knowledge/add", r.status_code == 200 and r.json()["id"] > 0 and r.json()["knowledgeType"] == "genre", r.text[:120])

    r = _client.get(f"{M}/knowledge/search", params={"query": "回归测试知识内容", "limit": 2})
    check("新增知识立即可检索", any(x["title"] == title for x in r.json()), r.text[:150])

    r = _client.post(f"{M}/knowledge/rebuild-index")
    check("knowledge/rebuild-index", r.status_code == 200 and "重建完成" in r.text, r.text[:80])

    r = _client.post(f"{M}/knowledge/init-default")
    check("knowledge/init-default", r.status_code == 200 and "默认知识库" in r.text, r.text[:80])

    # ---------- 对话（11 种意图） ----------
    d = chat(uid_a, "你好")
    check("chat GREETING", d["reply"] and not d["songs"], d["reply"][:60])

    d = chat(uid_a, "推荐几首周杰伦的歌")
    check("chat SEARCH+缓存", d["reply"] and len(d["songs"]) >= 3 and all(s["name"] != "缓存歌曲" for s in d["songs"]), json.dumps(d, ensure_ascii=False)[:150])

    d = chat(uid_a, "推荐一些伤感歌曲")
    sad_ok = len(d["songs"]) >= 3
    check("chat SEARCH 约束(伤感)", sad_ok, json.dumps(d["songs"][:2], ensure_ascii=False)[:100])

    d = chat(uid_a, "播放第2首")
    check("chat PLAY_BY_INDEX", d["songId"] is not None and d["songs"] and d["songs"][0]["name"] == "缓存歌曲", json.dumps(d, ensure_ascii=False)[:120])

    d = chat(uid_a, "播放屋顶")
    check("chat PLAY_BY_KEYWORD", d["reply"] and len(d["songs"]) >= 1, json.dumps(d, ensure_ascii=False)[:120])

    d = chat(uid_b, "我最近听过什么歌")
    check("chat MUSIC_MEMORY", d["reply"] and len(d["songs"]) == 3, json.dumps(d, ensure_ascii=False)[:120])

    d = chat(uid_a, "周杰伦是谁")
    check("chat KNOWLEDGE", len(d["reply"]) > 10, d["reply"][:60])

    d = chat(uid_a, "暂停播放")
    check("chat PLAYER_CONTROL", d["action"] == "pause_music" and d["reply"] == "已暂停播放。", json.dumps(d, ensure_ascii=False)[:100])

    d = chat(uid_a, "音量调到80")
    check("chat PLAYER volume", d["action"] == "set_volume:80", json.dumps(d, ensure_ascii=False)[:100])

    d = chat(uid_a, "我想听听音乐放松一下心情")
    check("chat 闲聊/上下文", d["reply"], d["reply"][:60])

    # 切换账号流程
    d = chat(uid_a, f"切换账号到 {acct_b}")
    check("chat SWITCH 缺密码 -> 追问", d["reply"] == "请把这个账号的密码发给我。", d["reply"][:60])
    d = chat(uid_a, f"密码是 {pw}")
    check("chat SWITCH 成功", d["action"] == "switch_account" and d["newUserId"] == uid_b and d["newNickname"] == acct_b, json.dumps(d, ensure_ascii=False)[:120])

    d = chat(uid_a, "退出登录")
    check("chat LOGOUT", d["action"] == "logout", json.dumps(d, ensure_ascii=False)[:100])

    r = _client.get(f"{M}/greeting", params={"userId": uid_a})
    d = r.json()
    check("greeting", d["reply"] and len(d["songs"]) <= 5 and len(d["songs"]) >= 1, json.dumps(d, ensure_ascii=False)[:120])

    # 清空播放历史（前端"清空记录"功能）
    r = _client.delete(f"{M}/play-history", params={"userId": uid_b})
    check("play-history DELETE 清空", r.status_code == 200 and r.json().get("success") is True, r.text[:80])
    r = _client.get(f"{M}/play-history", params={"userId": uid_b})
    check("清空后历史为空", r.status_code == 200 and r.json() == [], r.text[:80])

    # ---------- 汇总 ----------
    passed = sum(1 for ok, _, _ in _results if ok)
    failed = [(n, det) for ok, n, det in _results if not ok]
    print(f"\n=== 结果: {passed}/{len(_results)} 通过 ===")
    for name, det in failed:
        print(f"  FAIL: {name}  {det[:150]}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
