"""个人空间模块：全局聚合搜索 / 番茄钟记录 / 网络信息（全部 require_admin）。

聚合搜索只查标题/摘要类短字段（LIKE），返回分类分组的轻量结果；
番茄钟仅落库记录（前端 localStorage 保活，完成后上报）。
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.database import db
from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.space import service as space_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/space", tags=["space"])


class PomodoroBody(BaseModel):
    label: str = Field(default="", max_length=120)
    minutes: int = Field(default=25, ge=1, le=180)
    completed: bool = True
    todo_id: int = Field(default=0, ge=0)      # 关联的待办（可选）
    project_id: int = Field(default=0, ge=0)   # 关联的项目（可选，可由待办推导）


@router.get("/search")
def space_search(q: str = "", user: dict = Depends(require_admin)):
    return space_service.search(q)


@router.get("/pomodoro")
def list_pomodoro(limit: int = 20, offset: int = 0, project_id: int = -1,
                  user: dict = Depends(require_admin)):
    return space_service.list_pomodoro(limit, offset, project_id)


@router.post("/pomodoro")
def create_pomodoro(body: PomodoroBody, request: Request, user: dict = Depends(require_admin)):
    try:
        new_id = space_service.create_pomodoro(
            body.label, body.minutes, body.completed, body.todo_id, body.project_id,
            user=user, ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _announce_focus(new_id, body, user)
    return {"ok": True, "id": new_id}


def _announce_focus(new_id: int, body: "PomodoroBody", user: dict) -> None:
    """一次真实完成的专注 → 一条 `focus_done` 播报（窗口 = 当天，scope = 这次会话）。

    只在 `completed=True` 时播：中途放弃的番茄钟没有值得说的成果，
    播它等于把"没做成"变成提醒，纯打扰。
    """
    if not body.completed or int(body.minutes or 0) <= 0:
        return
    try:
        from app.modules.assistant import events as assistant_events

        uid = int((user or {}).get("id") or 0)
        if uid <= 0:
            return
        today_minutes = int(
            (space_service.focus_summary(1).get("today") or {}).get("minutes") or 0)
        assistant_events.emit(
            uid, "focus_done", scope=f"focus:{new_id}",
            window=assistant_events.day_window(),
            payload={"session_id": int(new_id), "minutes": int(body.minutes),
                     "label": body.label or "", "today_minutes": today_minutes},
            source_type="pomodoro", source_ref=str(new_id))
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant: focus_done 播报失败 pomodoro_id=%s", new_id, exc_info=True)


@router.get("/focus-summary")
def focus_summary(days: int = 7, user: dict = Depends(require_admin)):
    """专注去向：今日分钟数 + 最近 N 天按项目 / 按天聚合。"""
    return space_service.focus_summary(days)


@router.get("/netinfo")
def net_info(request: Request, user: dict = Depends(require_admin)):
    """本机连接信息：出口 IP / UA / 请求头快照（网络工具用，无外部请求，规避 SSRF）。"""
    from app.core.ratelimit import client_ip
    from datetime import datetime
    headers = {k.lower(): v for k, v in request.headers.items()
               if k.lower() in ("user-agent", "accept-language", "host")}
    return {"ip": client_ip(request), "time": datetime.now().isoformat(timespec="seconds"),
            "headers": headers}


# ---------- 天气（v1.0 参考图侧边栏信息，代理 wttr.in，30 分钟缓存） ----------
import json as _json          # noqa: E402
import os as _os              # noqa: E402
import time as _time          # noqa: E402
import urllib.parse as _parse # noqa: E402
import urllib.request as _req # noqa: E402

_WEATHER_TTL = 1800
_weather_cache: dict = {"at": 0.0, "data": None}


@router.get("/weather")
def get_weather(user: dict = Depends(require_admin)) -> dict:
    """wttr.in 代理：避免浏览器 CORS；城市可用环境变量 WEATHER_CITY 覆盖（默认珠海）。

    失败返回 ok=False（离线/超时），前端显示"—"，不影响其它功能。
    """
    city = (_os.environ.get("WEATHER_CITY") or "珠海").strip() or "珠海"
    now = _time.time()
    if _weather_cache["data"] and now - _weather_cache["at"] < _WEATHER_TTL:
        return _weather_cache["data"]
    try:
        url = f"https://wttr.in/{_parse.quote(city)}?format=j1&lang=zh"
        rq = _req.Request(url, headers={"User-Agent": "curl/8.0"})
        with _req.urlopen(rq, timeout=4) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
        cur = (data.get("current_condition") or [{}])[0]
        desc = ""
        for d in cur.get("weatherDesc") or []:
            desc = (d.get("value") or "").strip()
            if desc:
                break
        # 显示请求的城市名：wttr.in 的 nearest_area 常给出最近气象站（如"Dangan"），
        # 对用户没有意义，不如直接展示请求的城市。
        out = {"ok": True, "city": city, "temp": str(cur.get("temp_C", "")), "desc": desc}
    except Exception as exc:                                # noqa: BLE001
        logger.warning("weather 代理失败: %s", exc)
        out = {"ok": False, "city": city, "temp": "", "desc": ""}
    _weather_cache.update(at=now, data=out)
    return out


# ---------- 新闻（v1.0 参考图"新闻资讯"，RSS 代理，30 分钟缓存） ----------
import xml.etree.ElementTree as _ET   # noqa: E402

_NEWS_TTL = 1800
_news_cache: dict = {"at": 0.0, "items": None}


@router.get("/news")
def get_news(user: dict = Depends(require_admin)) -> dict:
    """RSS 代理（默认 Solidot，可用环境变量 NEWS_RSS_URL 换源）。

    只取标题/链接/时间，正文不落地；失败返回 ok=False，前端显示占位。
    """
    url = (_os.environ.get("NEWS_RSS_URL") or "https://www.solidot.org/index.rss").strip()
    now = _time.time()
    if _news_cache["items"] is not None and now - _news_cache["at"] < _NEWS_TTL:
        return {"ok": True, "items": _news_cache["items"]}
    try:
        rq = _req.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with _req.urlopen(rq, timeout=6) as resp:
            raw = resp.read()
        root = _ET.fromstring(raw)
        nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        items = []
        for n in nodes[:8]:
            title = (n.findtext("title") or n.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
            link = (n.findtext("link") or n.findtext("{http://www.w3.org/2005/Atom}link") or "").strip()
            if link.startswith("http") is False and n.find("{http://www.w3.org/2005/Atom}link") is not None:
                link = n.find("{http://www.w3.org/2005/Atom}link").get("href", "") or link
            date = (n.findtext("pubDate") or n.findtext("{http://www.w3.org/2005/Atom}updated") or "").strip()
            if title:
                items.append({"title": title[:80], "link": link, "date": date[:24]})
        out = {"ok": True, "items": items}
    except Exception as exc:                                # noqa: BLE001
        logger.warning("news RSS 失败: %s", exc)
        out = {"ok": False, "items": []}
    _news_cache.update(at=now, items=out["items"])
    return out
