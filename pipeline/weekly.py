"""Haftalik epizod (Mac'da har juma yasaladi, shanba 18:30 da chiqadi — scripts/weekly_mac.sh): Leo va oilasining hayotiy lahzalari.

1. GPT-5.5 reja tuzadi: 5 ta lahza × 3 ta klip (episodes/YYYY-MM-DD.json).
2. Higgsfield (Seedance 2.0 Fast, 720p, 8 s) har klipni qahramonlar rasmi bilan yasaydi (~20 kredit/klip).
3. Kliplardan ~2 daqiqalik 16:9 video yig'iladi. Shorts uchun har klip alohida tik (9:16) qilib ham yasaladi —
   telefonda ekran to'la bo'lsin (yana ~20 kredit/klip). Tik klip chiqmasa, Shorts 16:9 lahzadan xira fon bilan yig'iladi.
4. Hammasi YouTube'ga yopiq (private) yuklanadi, Telegram'ga "✅ Joyla / 🗑 O'chir" tugmalari bilan yuboriladi.
5. "Joyla" → publish-weekly.yml (GitHub): uzun video shanba 18:30 da (Toshkent) ochiladi, Shorts keyingi kunlari
   shu soatda bittadan. Reja faylida "publish_at" bo'lsa, o'sha vaqt ishlatiladi.

Yarim yo'lda to'xtasa, qayta ishga tushirish tayyor kliplarni qayta yasamaydi.
"""
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from PIL import Image

from pipeline import serial, video_builder
from pipeline.script_writer import ScriptWriter

ROOT = Path(__file__).resolve().parent.parent
CHARACTERS = ROOT / "assets" / "characters"
CLIP_ARGS = ["--mode", "fast", "--resolution", "720p", "--duration", "8", "--generate_audio", "true"]
VERTICAL_HINT = (" Vertical 9:16 phone framing: keep every character fully inside the frame and close to the center, "
                 "medium shot, faces clearly visible.")
PARALLEL = 4  # Plus tarifi bir vaqtda 6 tagacha video yasaydi
EPISODE_CREDITS = 670  # 15 ta 16:9 + 15 ta tik klip × 20 kredit + qayta urinishlar; balans bundan kam bo'lsa ogohlantiramiz
TOPUP_URL = "https://higgsfield.ai/mcp-credits?show_modal=buy_credits"
PUBLISH_WEEKDAY = 5  # shanba (Mac juma kuni yasaydi — tasdiqlashga vaqt qoladi)
PUBLISH_UTC = (13, 30)  # Toshkent 18:30


def run(cfg, series):
    try:
        _run(cfg, series)
    except Exception as e:
        notify(f"❌ Haftalik epizod yasalmadi.\n\n{str(e)[:3000]}\n\nQayta ishga tushirsangiz, tayyor kliplar saqlanib qoladi.")
        raise


def _run(cfg, series):
    if not _check_balance("SHU HAFTALIK EPIZODNI YASASH"):
        raise SystemExit("Higgsfield balansi yetmaydi — epizod yasalmadi")
    _ensure_new_character_image(series)
    plan = serial.load_or_create(ScriptWriter(cfg), series)
    print(f"Epizod #{plan.get('number')}: {plan['title']}")
    workdir = ROOT / "output" / f"weekly-{plan['date']}"
    workdir.mkdir(parents=True, exist_ok=True)

    jobs = [(mi, ci, clip) for mi, m in enumerate(plan["moments"]) for ci, clip in enumerate(m["clips"])]
    print(f"[1/4] {len(jobs)} ta klip Higgsfield'da yasalmoqda...")
    with ThreadPoolExecutor(PARALLEL) as pool:
        list(pool.map(lambda j: _make_clip(workdir / f"clip_{j[0]}_{j[1]}.mp4", j[2]), jobs))
    print(f"[1b/4] Shorts uchun {len(jobs)} ta tik klip yasalmoqda...")
    with ThreadPoolExecutor(PARALLEL) as pool:
        list(pool.map(lambda j: _make_clip(workdir / f"vclip_{j[0]}_{j[1]}.mp4", j[2], vertical=True, required=False),
                      jobs))

    print("[2/4] Video va Shorts yig'ilmoqda...")
    moments = [_concat([workdir / f"clip_{mi}_{ci}.mp4" for ci in range(len(m["clips"]))], workdir / f"moment_{mi}.mp4")
               for mi, m in enumerate(plan["moments"])]
    final = _concat(moments, workdir / "final.mp4")
    video_builder.master_loudness(final)
    shorts = []
    for mi, m in enumerate(plan["moments"]):
        vclips = [workdir / f"vclip_{mi}_{ci}.mp4" for ci in range(len(m["clips"]))]
        out = workdir / f"short_{mi}.mp4"
        if all(v.exists() for v in vclips):
            video_builder.master_loudness(_concat(vclips, out, size=(1080, 1920)))
        else:  # tik klip chiqmagan — eski usul: 16:9 lahza o'rtada, atrofi xira
            _vertical(moments[mi], out)
        shorts.append(out)
    thumb = make_thumbnail(plan, series, workdir, moments[0])

    print("[3/4] YouTube'ga yopiq yuklanmoqda...")
    if not plan.get("youtube"):
        from pipeline.uploader import upload
        yt_cfg = {**cfg["youtube"], "privacy": "private"}
        tags = plan.get("tags", [])
        ids = {"long": upload(final, {"title": plan["title"], "description": plan["description"], "tags": tags,
                                      "series": True, "format": "long"}, thumb, yt_cfg), "shorts": []}
        for m, short in zip(plan["moments"], shorts):
            ids["shorts"].append(upload(short, {"title": f"{m['title']} #Shorts", "tags": tags, "series": True,
                                                "description": f"{m['title']}\n\n{plan['description']}",
                                                "format": "short"}, None, yt_cfg))
        plan["youtube"] = ids
        serial.plan_path(plan["date"]).write_text(json.dumps(plan, indent=2, ensure_ascii=False))
    _git_push(plan)

    print("[4/4] Telegram'ga tasdiq uchun yuborilmoqda...")
    preview = video_builder.preview(final, workdir / "preview.mp4")
    caption = (f"🎬 Haftalik epizod #{plan.get('number')}\n{plan['title']}\n\n"
               f"~{_duration(final) / 60:.1f} daqiqalik video + {len(shorts)} ta Shorts YouTube'ga yopiq yuklandi.\n"
               f"\"Joyla\" bosilsa: video {_tashkent(_publish_time(plan))} da ochiladi, Shorts esa keyingi kunlari "
               f"shu soatda bittadan chiqadi.")
    _telegram("sendVideo", files={"video": open(preview, "rb")}, data={
        "caption": caption, "supports_streaming": "true",
        "reply_markup": json.dumps({"inline_keyboard": [[
            {"text": "✅ Joyla", "callback_data": f"wpub:{plan['date']}"},
            {"text": "🗑 O'chir", "callback_data": f"wdel:{plan['date']}"}]]})})
    _check_balance("KEYINGI JUMADAGI EPIZOD")
    print("Tayyor.")


def publish(cfg, date, action):
    """Telegram tugmasidan (publish-weekly.yml): pub — uzun video ochiladi, Shorts kunma-kun; del — hammasi o'chadi."""
    from pipeline.uploader import get_service
    plan = json.loads(serial.plan_path(date).read_text())
    ids = plan["youtube"]
    yt = get_service()
    if action == "del":
        for vid in [ids["long"], *ids["shorts"]]:
            yt.videos().delete(id=vid).execute()
        plan["youtube"]["deleted"] = True
        notify(f"🗑 Epizod #{plan.get('number')} o'chirildi — kanalga chiqmaydi.")
    else:
        when = _publish_time(plan)
        if when <= datetime.now(timezone.utc) + timedelta(minutes=5):  # vaqti o'tib ketgan — hozir ochiladi
            when = datetime.now(timezone.utc)
            _set_status(yt, ids["long"], {"privacyStatus": "public"})
        else:
            _set_status(yt, ids["long"], {"privacyStatus": "private", "publishAt": _rfc(when)})
        for i, vid in enumerate(ids["shorts"], 1):
            _set_status(yt, vid, {"privacyStatus": "private", "publishAt": _rfc(_slot(when + timedelta(days=i)))})
        plan["video"] = f"https://youtu.be/{ids['long']}"
        plan["schedule"] = {"long": _rfc(when), "shorts": [_rfc(_slot(when + timedelta(days=i)))
                                                          for i in range(1, len(ids["shorts"]) + 1)]}
        notify(f"✅ Epizod #{plan.get('number')} tasdiqlandi!\n\n{plan['title']}\n{plan['video']}\n\n"
               f"Video {_tashkent(when)} da ochiladi, {len(ids['shorts'])} ta Shorts keyingi kunlari 18:30 da bittadan.")
    serial.plan_path(date).write_text(json.dumps(plan, indent=2, ensure_ascii=False))


def _slot(day):
    return day.astimezone(timezone.utc).replace(hour=PUBLISH_UTC[0], minute=PUBLISH_UTC[1], second=0, microsecond=0)


def instagram_due():
    """Mac'da har kuni 18:45 (launchd): YouTube'da ochilib bo'lgan, lekin Instagram'ga hali chiqmagan epizod (45 s
    tik parcha) va Shorts'larni Reel qilib joylaydi. Mac o'chiq bo'lgan kunlarnikini keyingi safar to'ldiradi."""
    from pipeline import instagram
    if not instagram.enabled():
        print("Instagram sozlanmagan (INSTAGRAM_TOKEN yo'q)")
        return
    now, posted = datetime.now(timezone.utc), []
    for path in sorted(serial.EPISODES.glob("*.json")):
        plan = json.loads(path.read_text())
        ids = plan.get("youtube") or {}
        if not plan.get("video") or ids.get("deleted") or not ids.get("shorts"):
            continue  # hali tasdiqlanmagan yoki o'chirilgan
        workdir = ROOT / "output" / f"weekly-{plan['date']}"
        if not workdir.exists():
            continue
        sched = plan.get("schedule") or {}
        long_at = datetime.fromisoformat(sched.get("long", _rfc(_publish_time(plan))).replace("Z", "+00:00"))
        shorts_at = [datetime.fromisoformat(t.replace("Z", "+00:00")) for t in sched.get("shorts", [])] or \
                    [_slot(long_at + timedelta(days=i)) for i in range(1, len(ids["shorts"]) + 1)]
        done = plan.setdefault("instagram", {})
        base = {"description": plan.get("description", ""), "tags": plan.get("tags", [])}
        items = [("long", long_at, workdir / "final.mp4", {**base, "title": plan["title"]}, True)]
        items += [(f"short_{i}", at, workdir / f"short_{i}.mp4", {**base, "title": m["title"]}, False)
                  for i, (at, m) in enumerate(zip(shorts_at, plan["moments"]))]
        for key, at, video, script, excerpt in items:
            if key in done or at > now or not video.exists():
                continue
            try:
                if excerpt:
                    video = instagram.vertical_excerpt(video, workdir / "instagram_excerpt.mp4")
                url = instagram.publish_reel(video, instagram.caption_for(script, plan["video"], excerpt=excerpt))
            except Exception as e:  # bittasi o'tmasa, qolganlari baribir chiqsin; ertaga qayta urinamiz
                print(f"  ! {script['title']}: {e}")
                notify(f"⚠️ Instagram'ga joylanmadi: {script['title']}\n\nSabab: {' '.join(str(e).split())[:300]}")
                continue
            done[key] = url
            posted.append(f"{script['title']}\n{url}")
            print(f"  Instagram: {script['title']} → {url}")
            path.write_text(json.dumps(plan, indent=2, ensure_ascii=False))
    if posted:
        _git_commit_episodes(f"Instagram: {len(posted)} ta Reel [skip ci]")
        notify("📸 Instagram'ga joylandi:\n\n" + "\n\n".join(posted))


def _publish_time(plan):
    """Uzun video qachon ochiladi: rejadagi publish_at yoki reja sanasidan keyingi shanba 18:30 (Toshkent)."""
    if plan.get("publish_at"):
        return datetime.fromisoformat(plan["publish_at"].replace("Z", "+00:00"))
    day = datetime.fromisoformat(plan["date"]).replace(tzinfo=timezone.utc)
    return _slot(day + timedelta(days=(PUBLISH_WEEKDAY - day.weekday()) % 7))


def _rfc(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tashkent(when):
    return when.astimezone(serial.TASHKENT).strftime("%d.%m %H:%M")


def _set_status(yt, video_id, changes):
    status = yt.videos().list(part="status", id=video_id).execute()["items"][0]["status"]
    keep = {k: status[k] for k in ("selfDeclaredMadeForKids", "containsSyntheticMedia", "license", "embeddable")
            if k in status}
    yt.videos().update(part="status", body={"id": video_id, "status": {**keep, **changes}}).execute()


def make_thumbnail(plan, series, workdir, fallback_video):
    """Bolalar e'tiborini tortadigan muqova: qahramonlar katta, yorqin, yozuvsiz (Higgsfield, ~2 kredit).
    Chizib bo'lmasa — videodan kadr."""
    thumb = workdir / "thumbnail.jpg"
    if thumb.exists():
        return thumb
    idea = plan.get("thumbnail") or {}
    names = idea.get("characters") or plan["moments"][0]["clips"][0].get("characters", [])
    text = " , ".join([names] if isinstance(names, str) else names).lower()
    cast = [c for c in series["characters"] if c["name"].lower() in text and c.get("image")][:3]
    if not any(c["name"] == "Baby Leo" for c in cast):
        cast = [c for c in series["characters"] if c["name"] == "Baby Leo"] + cast[:2]
    scene = idea.get("scene") or f"{plan['moments'][0]['title']} — {plan['moments'][0]['clips'][0].get('action', '')}"
    who = "; ".join(f"{c['name']} (reference image {i}: {c['look']})" for i, c in enumerate(cast, 1))
    prompt = (f"YouTube thumbnail for a kids family cartoon, 16:9. {scene}. Characters: {who} — keep them exactly as in "
              f"the reference images. Close-up, the characters fill most of the frame, very big joyful surprised "
              f"expressions with wide sparkling eyes and open-mouth smiles, looking at the viewer. Super bright saturated "
              f"colors, strong rim light, simple uncluttered colorful background with soft bokeh, one big fun prop, "
              f"high contrast, crisp details. Soft glossy 3D animated movie style. No text, no letters, no logos.")
    refs = []
    for c in cast:
        refs += ["--image-references", str(CHARACTERS / c["image"])]
    try:
        raw = workdir / "thumbnail_raw.png"
        _download(_hf("nano_banana_2", "--prompt", prompt, *refs, "--aspect_ratio", "16:9", "--resolution", "2k"), raw)
        video_builder.thumbnail(raw, plan["title"], thumb)  # 1280x720 JPEG (YouTube cheklovi 2 MB)
    except Exception as e:
        print(f"  ! muqova chizilmadi, videodan kadr olinadi: {e}")
        frame = workdir / "frame.jpg"
        video_builder.extract_frame(fallback_video, frame, at=12)
        video_builder.thumbnail(frame, plan["title"], thumb)
    return thumb


def _check_balance(purpose):
    """Balans bitta epizodga yetmasa — Telegram'ga katta harfli bitta ogohlantirish. Yetsa True."""
    out = subprocess.run(["higgsfield", "account", "status", "--json"], capture_output=True, text=True)
    try:
        credits = json.loads(out.stdout)["credits"]
    except (ValueError, KeyError):
        print(f"  ! Higgsfield balansini bilib bo'lmadi: {(out.stderr or out.stdout)[-200:]}")
        return True
    print(f"  Higgsfield balansi: {credits:.0f} kredit")
    if credits >= EPISODE_CREDITS:
        return True
    notify(f"‼️‼️ HIGGSFIELD BALANSI KAM! ‼️‼️\n\n"
           f"QOLDI: {credits:.0f} KREDIT\n"
           f"{purpose} UCHUN KERAK: ~{EPISODE_CREDITS} KREDIT\n\n"
           f"👉 HISOBNI TO'LDIRING! (500 KREDIT = $29)\n{TOPUP_URL}\n\n"
           f"⚠️ TO'LDIRILMASA, VIDEO YASALMAYDI!")
    return False


def _ensure_new_character_image(series):
    """Navbatdagi yangi qahramon (cast.yaml upcoming) rasmini Leo uslubida chizib, cast.yaml ga yozadi."""
    new = (series.get("upcoming") or [None])[0]
    if not new or new.get("image"):
        return
    name = new["name"].lower()
    print(f"Yangi qahramon {new['name']} uchun rasm chizilmoqda...")
    url = _hf("nano_banana_2", "--prompt",
              f"Character reference image of {new['name']}: {new['look']}. Exactly the same soft glossy 3D cartoon "
              f"render style, proportions and lighting as the baby in the reference image (same animated family). "
              f"Full body, front view, friendly smile, plain white background, no text.",
              "--image-references", str(CHARACTERS / "baby.png"), "--aspect_ratio", "3:4", "--resolution", "2k")
    png = CHARACTERS / f"{name}.png"
    _download(url, png)
    img = Image.open(png).convert("RGB")
    img.thumbnail((900, 1200))
    img.save(CHARACTERS / f"{name}.jpg", "JPEG", quality=88)
    png.unlink()
    new["image"] = f"{name}.jpg"
    cast = CHARACTERS / "cast.yaml"
    cast.write_text(cast.read_text().replace(f"  - name: {new['name']}\n",
                                             f"  - name: {new['name']}\n    image: {name}.jpg\n", 1))


def _make_clip(path, clip, attempts=2, vertical=False, required=True):
    if path.exists():
        return
    prompt = clip["prompt"] + (VERTICAL_HINT if vertical else "")
    aspect = ["--aspect_ratio", "9:16" if vertical else "16:9"]
    refs = []
    for img in clip.get("refs", []):
        refs += ["--image-references", str(CHARACTERS / img)]
    for attempt in range(1, attempts + 1):
        try:
            _download(_hf("seedance_2_0", "--prompt", prompt, *refs, *CLIP_ARGS, *aspect), path)
            print(f"  ✓ {path.name}")
            return
        except Exception as e:
            print(f"  ! {path.name} ({attempt}-urinish): {e}")
            if attempt == attempts and required:
                raise


def _hf(model, *params):
    """Higgsfield CLI: ish yaratadi, tugashini kutadi va natija havolasini qaytaradi."""
    out = subprocess.run(["higgsfield", "generate", "create", model, *params, "--wait", "--wait-timeout", "25m",
                          "--json"], capture_output=True, text=True, timeout=1800)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout).strip()[-500:])
    job = json.loads(out.stdout)
    job = job[0] if isinstance(job, list) else job
    if job.get("status") != "completed" or not job.get("result_url"):
        raise RuntimeError(f"Higgsfield: {job.get('status')} {job.get('error') or ''}".strip())
    return job["result_url"]


def _download(url, path):
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    Path(path).write_bytes(r.content)


def _concat(parts, out, size=(1280, 720)):
    """Kliplarni bitta videoga ulaydi: 1280x720 (Shorts uchun 1080x1920), 30 fps; ovozsiz klipga jimlik qo'shiladi."""
    w, h = size
    inputs, chains, labels = [], [], ""
    for i, p in enumerate(parts):
        inputs += ["-i", str(p)]
        chains.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                      f"setsar=1,fps=30,format=yuv420p[v{i}]")
        if _has_audio(p):
            chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:
            chains.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={_duration(p):.3f}[a{i}]")
        labels += f"[v{i}][a{i}]"
    graph = ";".join(chains) + f";{labels}concat=n={len(parts)}:v=1:a=1[v][a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(out)], check=True)
    return out


def _vertical(video, out):
    """Shorts: 16:9 lahza tik 1080x1920 kadrga — o'rtadagi 4:3 qismi katta, orqasida xira fon."""
    graph = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30[bg];"
             "[b]crop=ih*4/3:ih,scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-filter_complex", graph, "-map", "[v]",
                    "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(out)], check=True)
    video_builder.master_loudness(out)
    return out


def _has_audio(path):
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                                "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip())


def _duration(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(path)], capture_output=True, text=True, check=True).stdout)


def _git_push(plan):
    """Reja (YouTube id'lari bilan) va yangi qahramon rasmi GitHub'ga — "Joyla" tugmasi shu fayldan o'qiydi."""
    files = [str(serial.plan_path(plan["date"])), "assets/characters"]
    subprocess.run(["git", "add", *files], cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-q", "-m", f"Haftalik epizod #{plan.get('number')}: {plan['title']} [skip ci]"],
                   cwd=ROOT, check=True)
    subprocess.run(["git", "pull", "-q", "--rebase", "--autostash", "origin", "main"], cwd=ROOT, check=True)
    subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT, check=True)


def _git_commit_episodes(message):
    subprocess.run(["git", "add", "episodes"], cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=ROOT, check=True)
    subprocess.run(["git", "pull", "-q", "--rebase", "--autostash", "origin", "main"], cwd=ROOT, check=True)
    subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT, check=True)


def _telegram(method, **kwargs):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat):
        print("Telegram sozlanmagan")
        return
    kwargs.setdefault("data", {})["chat_id"] = chat
    r = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=300, **kwargs)
    if not r.ok:
        print(f"  ! Telegram: {r.text[:300]}")


def notify(text):
    _telegram("sendMessage", data={"text": text, "link_preview_options": json.dumps({"is_disabled": True})})
