"""The local web server behind the app window.

The window shows web pages (in app/web/), and those pages ask this server to do the real work:
save scripts, record audio, render videos. It only listens on 127.0.0.1, which means
"this Mac only", so nothing is reachable from the internet or your network.
"""

import io
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import brand, cards, cleanup, music, projects, render, timing, variety
from app.drawing import icon_names
from app.recorder import Recorder, RecorderError, audio_path, list_mics
from app.recorder import list_takes as takes_summary

APP_NAME = "Shorts Studio"
WEB_DIR = Path(__file__).parent / "web"

app = FastAPI(title=APP_NAME)


@app.get("/api/health")
def health():
    """A simple 'are you alive?' check, used by the tests."""
    return {"status": "ok", "app": APP_NAME}


# ---------- Projects (M1) ----------
# These shapes describe what the page is allowed to send. FastAPI checks every request
# against them and refuses anything that doesn't fit.

class SectionIn(BaseModel):
    id: str | None = None
    name: str = ""
    lines: list[str] = []
    visual: dict | None = None


class ProjectEdit(BaseModel):
    name: str
    sections: list[SectionIn]


class NewProject(BaseModel):
    name: str = ""
    template: str = "blank"


class LastOpened(BaseModel):
    project_id: str | None


def user_error(err: projects.ProjectError) -> HTTPException:
    return HTTPException(status_code=404 if isinstance(err, projects.ProjectNotFound) else 400, detail=str(err))


@app.get("/api/templates")
def get_templates():
    return projects.load_templates()


@app.get("/api/projects")
def get_projects():
    return {"projects": projects.list_projects(), "last_opened": projects.get_last_opened()}


@app.post("/api/projects")
def create_project(body: NewProject):
    try:
        project = projects.create_project(body.name, body.template)
    except projects.ProjectError as err:
        raise user_error(err)
    projects.set_last_opened(project["id"])
    return project


@app.get("/api/projects/{project_id}")
def open_project(project_id: str):
    try:
        project = projects.load_project(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    projects.set_last_opened(project_id)
    return project


@app.put("/api/projects/{project_id}")
def save_project(project_id: str, body: ProjectEdit):
    try:
        return projects.save_project(project_id, body.name, [s.model_dump() for s in body.sections])
    except projects.ProjectError as err:
        raise user_error(err)


class TipEdit(BaseModel):
    hidden: bool


@app.put("/api/projects/{project_id}/tip")
def hide_tip(project_id: str, body: TipEdit):
    """The "×" on the teleprompter's "make it yours" tip (M10) hides it for this project."""
    try:
        return projects.set_tip_hidden(project_id, body.hidden)
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/last-opened")
def set_last_opened(body: LastOpened):
    projects.set_last_opened(body.project_id)
    return {"ok": True}


# ---------- Settings (remembered between sessions) ----------

class SettingsEdit(BaseModel):
    teleprompter_wpm: int  # teleprompter speed in words per minute


@app.get("/api/settings")
def get_settings():
    return projects.get_settings()


@app.put("/api/settings")
def save_settings(body: SettingsEdit):
    return projects.set_teleprompter_wpm(body.teleprompter_wpm)


# ---------- Recording (M2) ----------
# One shared Recorder for the whole app: only one microphone and one take at a time.
recorder = Recorder()


class MicChoice(BaseModel):
    name: str | None = None  # None means "the Mac's default microphone"


class TakeStart(BaseModel):
    project_id: str
    section_id: str


@app.get("/api/mics")
def get_mics():
    try:
        return {"mics": list_mics()}
    except Exception as err:  # e.g. the Mac's audio system isn't reachable
        raise HTTPException(status_code=500, detail=f"Couldn't list microphones: {err}")


@app.post("/api/recorder/open")
def open_mic(body: MicChoice):
    try:
        recorder.open(body.name)
    except RecorderError as err:
        raise user_error(err)
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Couldn't open the microphone: {err}")
    projects.set_mic(body.name)  # remembered only once it has opened successfully
    return recorder.status()


@app.post("/api/recorder/close")
def close_mic():
    recorder.close()
    return {"ok": True}


@app.get("/api/recorder/status")
def recorder_status():
    return recorder.status()


@app.post("/api/recorder/start")
def start_take(body: TakeStart):
    try:
        recorder.start_take(body.project_id, body.section_id)
    except projects.ProjectError as err:
        raise user_error(err)
    return recorder.status()


@app.post("/api/recorder/stop")
def stop_take():
    try:
        return recorder.stop_take()
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/recorder/cancel")
def cancel_take():
    recorder.cancel_take()
    return {"ok": True}


@app.get("/api/projects/{project_id}/takes")
def get_takes(project_id: str):
    try:
        takes = takes_summary(project_id)
        for section_id, take in takes.items():
            take["cleaned"] = cleanup.cleaned_info(project_id, section_id)  # None: missing or out of date
            timed = timing.timing_info(project_id, section_id)  # None: missing or out of date
            take["timing"] = timed and {"words_heard": timed["words_heard"], "words_total": timed["words_total"]}
        return takes
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/audio/{section_id}.wav")
def get_take_audio(project_id: str, section_id: str):
    try:
        path = audio_path(project_id, section_id)
    except projects.ProjectError as err:
        raise user_error(err)
    if not path.exists():
        raise HTTPException(status_code=404, detail="This section hasn't been recorded yet.")
    # no-store: after a redo, the page must play the new take, never a remembered old one
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ---------- Audio cleanup (M3) ----------

class ProjectSettingsEdit(BaseModel):
    shorten_pauses: bool


@app.get("/api/projects/{project_id}/settings")
def get_project_settings(project_id: str):
    try:
        return projects.get_project_settings(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/projects/{project_id}/settings")
def save_project_settings(project_id: str, body: ProjectSettingsEdit):
    try:
        return projects.update_project_settings(project_id, **body.model_dump())
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/projects/{project_id}/cleanup/{section_id}")
def clean_section(project_id: str, section_id: str):
    """Make the cleaned version of one section (or reuse it if it's already up to date)."""
    try:
        return cleanup.ensure_cleaned(project_id, section_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/cleaned/{section_id}.wav")
def get_cleaned_audio(project_id: str, section_id: str):
    try:
        path = cleanup.cleaned_audio_path(project_id, section_id)
    except projects.ProjectError as err:
        raise user_error(err)
    if not path.exists():
        raise HTTPException(status_code=404, detail="This section hasn't been cleaned yet.")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ---------- Word timing (M4) ----------

@app.post("/api/projects/{project_id}/timing/{section_id}")
def time_section(project_id: str, section_id: str):
    """When each script word is said in this section's take (timed now, or reused if up to date).
    Cleans the take first if needed. Takes a few seconds; the very first time also loads the model."""
    try:
        return timing.ensure_timed(project_id, section_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/words")
def get_video_words(project_id: str):
    """Every word of the whole video, with times, in section order (sections not timed yet are listed as missing)."""
    try:
        return timing.video_words(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


# ---------- Music (M5) ----------

class MusicEdit(BaseModel):
    # Each field is optional: the page sends only what changed.
    source: Literal["generated", "file"] | None = None
    file: str | None = None
    volume: int | None = Field(default=None, ge=0, le=100)


def music_state(project_id: str) -> dict:
    """The project's music choices, plus what the Music page needs to show them."""
    settings = music.get_music_settings(project_id)
    return {**settings, "track": music.describe_track(settings["seed"]),
            "files": music.list_music_files(), "folder": str(music.music_dir())}


@app.get("/api/projects/{project_id}/music")
def get_music(project_id: str):
    try:
        return music_state(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/projects/{project_id}/music")
def save_music(project_id: str, body: MusicEdit):
    try:
        music.update_music_settings(project_id, **body.model_dump(exclude_none=True))
        return music_state(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/projects/{project_id}/music/new-track")
def new_music_track(project_id: str):
    try:
        music.new_track(project_id)
        return music_state(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/projects/{project_id}/mix")
def mix_project(project_id: str):
    """Make (or reuse) the full mix: all recorded sections' cleaned voice with ducked music under it."""
    try:
        return music.ensure_mix(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/mix.wav")
def get_mix_audio(project_id: str):
    try:
        path = music.mix_audio_path(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    if not path.exists():
        raise HTTPException(status_code=404, detail="The mix hasn't been made yet.")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ---------- Render (M6) ----------

class VideoEdit(BaseModel):
    # Each field is optional: the page sends only what changed.
    series_label: str | None = Field(default=None, max_length=200)
    header_style: Literal["numbered", "named"] | None = None
    progress_style: Literal["numbered", "plain", "none"] | None = None
    theme: str | None = Field(default=None, max_length=64)


@app.get("/api/projects/{project_id}/video")
def get_video_settings(project_id: str):
    try:
        return render.get_video_settings(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/projects/{project_id}/video")
def save_video_settings(project_id: str, body: VideoEdit):
    try:
        return render.update_video_settings(project_id, **body.model_dump(exclude_none=True))
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/projects/{project_id}/timeline")
def get_timeline(project_id: str):
    """The video's sections and length. Cleans and times any recorded section that needs it first."""
    try:
        return render.timeline_summary(render.build_timeline(project_id))
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/preview.jpg")
def get_preview_frame(project_id: str, t: float = 0.0):
    """One frame of the video at t seconds, as a full-size picture."""
    try:
        image = render.preview_frame(project_id, t)
    except projects.ProjectError as err:
        raise user_error(err)
    data = io.BytesIO()
    image.save(data, "JPEG", quality=92)
    return Response(data.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{project_id}/render")
def start_render(project_id: str):
    try:
        return render.start_render(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/render")
def render_status(project_id: str):
    try:
        return render.render_status(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


def finished_video(project_id: str) -> Path:
    try:
        path = render.export_path(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    if not path.exists():
        raise HTTPException(status_code=404, detail="This video hasn't been rendered yet.")
    return path


@app.get("/api/projects/{project_id}/export.mp4")
def get_video(project_id: str):
    return FileResponse(finished_video(project_id), media_type="video/mp4", headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{project_id}/export/open")
def open_video(project_id: str):
    """Open the finished video in the Mac's video player (QuickTime, unless you've picked another)."""
    subprocess.run(["open", str(finished_video(project_id))], check=False)
    return {"ok": True}


@app.post("/api/projects/{project_id}/export/reveal")
def reveal_video(project_id: str):
    """Show the finished video in Finder (M7)."""
    finished_video(project_id)  # a clear "not rendered yet" first
    try:
        render.show_in_finder(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    return {"ok": True}


# ---------- Themes and brand (M7) ----------

class ThemeIn(BaseModel):
    """One of your own palettes, from the "My brand" editor."""
    name: str = Field(default="My brand", max_length=200)
    colors: dict[str, str]
    motion: Literal["calm", "drift", "lively"] = "drift"
    vary_glows: bool = True
    vary_motion: bool = True


class BrandEdit(BaseModel):
    # Each field is optional: the page sends only what changed.
    caption_size: int | None = None
    caption_position: int | None = None


@app.get("/api/themes")
def get_themes():
    """Every theme: the ready-made ones, then yours."""
    return {"themes": render.list_themes()}


@app.post("/api/themes")
def create_theme(body: ThemeIn):
    try:
        return render.save_custom_theme(body.name, body.colors, body.motion, body.vary_glows, body.vary_motion)
    except projects.ProjectError as err:
        raise user_error(err)


@app.put("/api/themes/{theme_id}")
def update_theme(theme_id: str, body: ThemeIn):
    try:
        return render.save_custom_theme(body.name, body.colors, body.motion, body.vary_glows, body.vary_motion,
                                        theme_id=theme_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.delete("/api/themes/{theme_id}")
def delete_theme(theme_id: str):
    try:
        render.delete_custom_theme(theme_id)
    except projects.ProjectError as err:
        raise user_error(err)
    return {"ok": True}


@app.post("/api/projects/{project_id}/theme-preview.jpg")
def preview_unsaved_theme(project_id: str, body: ThemeIn, t: float = 0.0):
    """One frame of the video in a palette that isn't saved yet (the palette editor's live preview)."""
    try:
        data = render.theme_data(body.name, body.colors, body.motion, body.vary_glows, body.vary_motion)
        image = render.preview_frame(project_id, t, theme=data)
    except projects.ProjectError as err:
        raise user_error(err)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return Response(out.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/brand")
def get_brand():
    """The channel's brand settings: the same for every project."""
    return brand.get_brand()


@app.put("/api/brand")
def save_brand(body: BrandEdit):
    try:
        return brand.update_brand(**body.model_dump(exclude_none=True))
    except projects.ProjectError as err:
        raise user_error(err)


# ---------- Cards (M8a) ----------

@app.get("/api/cards")
def get_card_types():
    """Every card type with its fields and layouts, so the editor can build each card's form."""
    return cards.describe()


@app.get("/api/icons")
def get_icons():
    """The names of all the Lucide icons cards can show."""
    return {"icons": icon_names()}


@app.get("/api/projects/{project_id}/cards")
def get_card_report(project_id: str):
    """For each section: its cards' layouts in use (Auto's picks included), elements, and cue states
    (ok, broken, or none)."""
    try:
        project = projects.load_project(project_id)
    except projects.ProjectError as err:
        raise user_error(err)
    return {s["id"]: cards.cue_report(s) for s in variety.resolved_sections(project)}


@app.get("/api/projects/{project_id}/sections/{section_id}/preview")
def get_section_preview_info(project_id: str, section_id: str):
    """How long a section is in its preview, and whether its timing is from your voice or estimated."""
    try:
        return render.section_preview_info(project_id, section_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.get("/api/projects/{project_id}/sections/{section_id}/preview.jpg")
def get_section_preview_frame(project_id: str, section_id: str, t: float = 0.0):
    """One frame, t seconds into the section."""
    try:
        image = render.section_preview_frame(project_id, section_id, t)
    except projects.ProjectError as err:
        raise user_error(err)
    data = io.BytesIO()
    image.save(data, "JPEG", quality=90)
    return Response(data.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------- Variety (M8b) ----------

@app.get("/api/projects/{project_id}/variety")
def get_variety(project_id: str):
    """How this video compares with recent renders of other projects (repeat warning, "very similar" note)."""
    try:
        return variety.check(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


@app.post("/api/projects/{project_id}/variety/mix")
def mix_it_up(project_id: str):
    """Re-pick the layouts and animation of every card on Auto."""
    try:
        return variety.mix_it_up(project_id)
    except projects.ProjectError as err:
        raise user_error(err)


# Serve the web pages. This line must come after the /api routes above.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def find_free_port() -> int:
    """Ask the Mac for an unused port, so we never clash with other programs."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BackgroundServer:
    """Runs the server in a background thread so the app window can run in the foreground."""

    def __init__(self, port: int | None = None):
        self.port = port or find_free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def start(self, timeout: float = 10.0) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("The Shorts Studio server did not start.")
            time.sleep(0.05)

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)
