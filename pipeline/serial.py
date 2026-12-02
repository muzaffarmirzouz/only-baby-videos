"""Davomli serial: har hafta yangi epizod, qahramonlar oldingi epizodlarni "eslaydi".

Epizod rejasi episodes/YYYY-MM-DD.json da: har dushanba Mac'da pipeline/weekly.py tuzadi, kliplarni Higgsfield'da
yasaydi, video va Shorts'ni yig'adi; YouTube havolalari ham shu faylga yoziladi.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPISODES = ROOT / "episodes"
TASHKENT = timezone(timedelta(hours=5))


def today():
    return datetime.now(TASHKENT).strftime("%Y-%m-%d")


def plan_path(day=None):
    return EPISODES / f"{day or today()}.json"


def history(limit=10):
    """Oldingi epizodlar (eng yangisi oxirida)."""
    files = sorted(EPISODES.glob("*.json"))
    return [json.loads(f.read_text()) for f in files if f.stem != today()][-limit:]


def introduced():
    """Oldingi epizodlarda kiritilgan yangi qahramonlar nomlari (cast.yaml dagi upcoming dan)."""
    return {json.loads(f.read_text()).get("new_character") for f in EPISODES.glob("*.json")} - {None}


def load_or_create(writer, series):
    path = plan_path()
    if path.exists():
        return json.loads(path.read_text())
    past = history()
    plan = writer.plan_episode(series, past)
    plan["date"] = today()
    plan["number"] = (past[-1].get("number", len(past)) if past else 0) + 1
    EPISODES.mkdir(exist_ok=True)
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False))
    return plan


def topic_for(plan):
    """23:00 dagi uzun video uchun batafsil prompt."""
    beats = " ".join(f"{i + 1}) {b}" for i, b in enumerate(plan.get("beats", [])))
    return (f"Episode {plan.get('number', '')} of the season: \"{plan['title']}\". {plan['summary']} "
            f"Story beats: {beats} Lesson: {plan.get('lesson', '')}")


def record(plan, video_url=None, title=None):
    plan["video"] = video_url
    if title:
        plan["video_title"] = title
    plan_path(plan.get("date")).write_text(json.dumps(plan, indent=2, ensure_ascii=False))
