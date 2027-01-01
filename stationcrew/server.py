"""FastAPI UI for local Claude, Codex, and Cursor agents."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr
from starlette.requests import ClientDisconnect

from . import agent_files
from . import agents
from . import at_login
from . import attachments
from . import awake
from . import browser
from . import chats
from . import edits
from . import envfile
from . import explorer
from . import files
from . import flow_book
from . import launch
from . import security
from . import shifts
from . import mcps
from . import notices
from . import once
from . import outside
from . import programs
from . import providers
from . import push
from . import runs
from . import skills
from . import tags
from . import terminals
from . import variables
from . import views
from . import voice
from . import worker_book

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
# Windows lets other programs change this type, and browsers refuse scripts with a wrong one.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")


def page_version() -> str:
    """Changes when any file of the page does. An open page compares it with the one it started with."""
    found = hashlib.sha256()
    for path in sorted((STATIC / "app").rglob("*")):
        if path.is_file():
            found.update(path.name.encode() + path.read_bytes())
    return found.hexdigest()[:12]


# Read once: a new version counts from the restart, when the server fits the page again.
VERSION = page_version()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.browser = browser.Browser()
    app.state.terminals = terminals.Terminals()
    agents.backfill_timeline()
    agents.resume_loop()
    views.tidy()
    voice.begin()
    variables.begin()
    await outside.door.start(app)
    notices.notices.begin()
    awake.awake.begin()
    shifts.rota.begin()  # after the work that was cut off is picked up
    yield
    await asyncio.to_thread(shifts.rota.end)
    await asyncio.to_thread(awake.awake.end)
    await notices.notices.end()
    await outside.door.stop()
    await asyncio.to_thread(voice.close)
    await app.state.terminals.stop()
    await app.state.browser.stop()


app = FastAPI(title="stationcrew", lifespan=lifespan)
app.middleware("http")(security.guard)


class PageFiles(StaticFiles):
    """The workspace is many files. Browsers must ask for changes, or an update could mix old and new ones."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static/app", PageFiles(directory=STATIC / "app"), name="app")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class CreateAgentBody(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    runtime: str
    role: str = Field(min_length=1, max_length=80)
    instructions: str = ""
    model: str = ""
    effort: str = ""
    parallel: bool | None = None


class TaggedLines(BaseModel):
    path: str
    lines: tuple[int, int]
    text: str


class AttachedFile(BaseModel):
    attached: str


class SendBody(BaseModel):
    message: str = ""  # Only a flow that asks for nothing starts without one.
    files: list[str | TaggedLines | AttachedFile] = []  # Full paths the user tagged, lines of a file, or a file that was attached.
    again: bool = False  # Go on with the last request, with what was tagged for it.
    key: str = Field("", max_length=64, pattern=r"^[\w-]*$")  # See once.py.
    flow: str = ""  # Start this flow with the message, see flows.py.
    instead: dict[str, str] = {}  # Who does the steps of agents that are no longer on the team.
    make: str = ""  # The message describes a flow: "new", or the id of the one to change.


class MemoryBody(BaseModel):
    text: str = ""
    before: str | None = None  # What the page was editing.
    group: str = ""  # A named project has a memory of its own, besides those of its folders.
    project: str | None = None


class NewChatBody(SendBody):
    project: str | None = None
    group: str = ""
    focus: str = Field("", max_length=1000)  # The folder of that project to work in. Nothing means all of them.
    models: dict[str, str | dict[str, str]] = {}


class ModelBody(BaseModel):
    agent: str
    model: str = ""
    runtime: str = ""
    effort: str = ""


class AgentBody(BaseModel):
    to: str = Field("", max_length=80)
    text: str = Field("", max_length=100_000)
    asked: int = 0
    files: list[str | TaggedLines | AttachedFile] = []
    key: str = Field("", max_length=64, pattern=r"^[\w-]*$")  # See once.py.


class NameBody(BaseModel):
    who: str = Field(min_length=1, max_length=80)


OWN_TAB = r"^[\w-]{1,40}$"  # The page makes up these names.


class OwnTabBody(BaseModel):
    tab: str = Field(pattern=OWN_TAB)


class FolderBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    pinned: bool = True
    group: str = ""


class FocusBody(BaseModel):
    path: str = Field("", max_length=1000)


class PartBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    note: str = Field("", max_length=500)


class ProjectBody(BaseModel):
    id: str = ""
    name: str = Field("", max_length=200)
    folders: list[PartBody]
    start: str = ""  # The folder that becomes a project.


class CommandItem(BaseModel):
    name: str
    action: str
    usage: str = ""
    help: str = ""
    enabled: bool = True


class BoxBody(BaseModel):
    """Where a floating pane is on the canvas, in pixels. The highest z is in front."""

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    z: int = Field(0, ge=0)


class TileBody(BaseModel):
    """Where a pane is beside the others, in parts of the work side. All of it is 12000 wide and 12000 high."""

    x: int = Field(ge=0, lt=12000)
    y: int = Field(ge=0, lt=12000)
    w: int = Field(gt=0, le=12000)
    h: int = Field(gt=0, le=12000)


class PaneBody(BaseModel):
    tabs: list[Annotated[str, Field(min_length=1, max_length=2000)]]
    on: int = Field(0, ge=0)
    tile: TileBody | None = None
    box: BoxBody | None = None  # Only when the panes float.


PANES = 50  # Far more than anyone can use at once.


class LayoutBody(BaseModel):
    wide: bool = False
    free: bool | None = None  # The panes float on a canvas. Otherwise they are side by side and fill the work side.
    panes: list[PaneBody] = Field([], max_length=PANES)
    root: str | None = None  # The folder that the paths in the tabs start from.
    others: dict[str, Annotated[list[PaneBody], Field(max_length=PANES)]] | None = None  # In a new chat: the panes of the projects it was in before, by folder.


class TagItem(BaseModel):
    path: str
    name: str
    dir: bool = False
    lines: tuple[int, int] | None = None
    text: str = ""
    attached: str | None = None
    size: int | None = None


class ViewBody(BaseModel):
    layout: LayoutBody | None = None
    draft: str | None = None
    tags: list[TagItem] | None = None


class CommandsBody(BaseModel):
    commands: list[CommandItem]


class PresetBody(BaseModel):
    runtime: str
    model: str | None = None
    effort: str | None = None
    parallel: bool | None = None
    role: str = Field(min_length=1, max_length=80)
    instructions: str = ""


class FlagBody(BaseModel):
    value: bool = True


class TitleBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class SkillBody(BaseModel):
    text: str = Field(min_length=1, max_length=500_000)
    version: str


class SkillPlaceBody(BaseModel):
    to: str = Field(default="", max_length=4096)  # One of the user's folders, or nothing for all projects.
    keep: bool = False  # Copy it, and keep the original.


class ImportBody(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


class McpAddBody(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    runtimes: list[str]
    url: str = Field(default="", max_length=2000)
    command: str = Field(default="", max_length=4000)
    fields: dict[str, str] = {}


# Server names may contain almost any character, so they travel in the body, not the address.
class McpBody(BaseModel):
    id: str
    on: bool = True


class ReadBody(BaseModel):
    upto: int


def api_error(exc: agents.AgentError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@app.get("/")
def index(request: Request) -> Response:
    policy = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    page = (STATIC / "app" / "index.html").read_text(encoding="utf-8")
    if request.scope.get("outside"):
        page = page.replace("<html ", '<html data-away="yes" ', 1)  # The page leaves out what is refused there.
    return HTMLResponse(page, headers={"Content-Security-Policy": policy, "Cache-Control": "no-cache"})


# What the page needs to start. The editor and the viewers load later, and need stationcrew anyway.
STARTS_WITH = {"lib/marked.js", "lib/dompurify.js", "lib/xterm.css"}


def kept_files() -> list[str]:
    folder = STATIC / "app"
    names = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())
    return ["/", *(f"/static/app/{name}" for name in names if name != "sw.js" and (not name.startswith("lib/") or name in STARTS_WITH))]


@app.get("/sw.js")
def service_worker() -> Response:
    """Opens the page while the server is stopped. It is served here, because it can only cover its own folder."""
    code = (STATIC / "app" / "sw.js").read_text(encoding="utf-8")
    said = json.loads((STATIC / "app" / "strings-extra.json").read_text(encoding="utf-8"))
    texts = {name: said[f"push.{name}"] for name in ("nothing", "away")}
    return Response(f"const VERSION = {json.dumps(VERSION)}, FILES = {json.dumps(kept_files())}, TEXTS = {json.dumps(texts)};\n{code}", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/workspace")
@app.get("/old")
@app.get("/classic")
def earlier_pages() -> RedirectResponse:
    """For bookmarks: where this page was while it was being built, and the two it replaced."""
    return RedirectResponse("/")


@app.exception_handler(agents.AgentError)
@app.exception_handler(attachments.AttachError)
@app.exception_handler(chats.ChatError)
@app.exception_handler(skills.SkillError)
@app.exception_handler(mcps.McpError)
@app.exception_handler(files.FileError)
@app.exception_handler(programs.ProgramError)
@app.exception_handler(terminals.TerminalError)
@app.exception_handler(variables.VariableError)
@app.exception_handler(outside.OutsideError)
@app.exception_handler(push.PushError)
@app.exception_handler(worker_book.WorkerError)
@app.exception_handler(at_login.LoginError)
def user_error(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
def wrong_input(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer repeats what was sent, which can be a key."""
    return JSONResponse(status_code=422, content={"detail": [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in exc.errors()]})


@app.get("/api/chats")
def get_chats() -> dict:
    project = agents.current_project()
    shared = getattr(app.state, "browser", None)
    browsing = sorted({space.chat for space in list(shared.spaces.values()) if space.pages}) if shared else []
    return {"version": VERSION, "outside": outside.door.open, "chats": [{**chat, "pages": shared.waiting(chat["id"]) if shared else []} for chat in agents.list_chats()], "workers": shifts.troubled(), "browsing": browsing, "project": str(project) if project else None, "folder": agents.default_folder(), "group": agents.default_group(), "projects": agents.list_projects()}


@app.get("/api/settings")
def get_settings() -> dict:
    return {"restart_silent": bool(agents.load_config().get("restart_silent"))}


@app.post("/api/settings/restart_silent")
def post_restart_silent(body: FlagBody) -> dict:
    agents.set_restart_silent(body.value)
    return get_settings()


class AwakeBody(BaseModel):
    mode: Literal["never", "work", "devices"] | None = None
    shifts: Literal["never", "before", "always"] | None = None  # before a worker's next shift


@app.get("/api/awake")
def get_awake() -> dict:
    return awake.awake.status()


@app.post("/api/awake")
def post_awake(body: AwakeBody) -> dict:
    if body.mode:
        awake.set_mode(body.mode)
    if body.shifts:
        awake.set_for_shifts(body.shifts)
    return awake.awake.status()


class LoginBody(BaseModel):
    on: bool


# Whether stationcrew starts when the user logs in to this computer. Not for their other devices.
@app.get("/api/at-login")
def get_at_login() -> dict:
    return at_login.status()


@app.post("/api/at-login")
def post_at_login(body: LoginBody) -> dict:
    at_login.turn(body.on)
    return at_login.status()


# The user's other devices. None of this is on the list in outside.py, so it only works on this computer.
@app.get("/api/outside")
def get_outside() -> dict:
    return outside.status()


@app.post("/api/outside")
async def post_outside(body: FlagBody) -> dict:
    await outside.door.turn(app, body.value)
    return outside.status()


class ConnectBody(BaseModel):
    name: str = Field(max_length=100)
    token: str = Field(max_length=200)


@app.post("/api/outside/name")
async def post_outside_name(body: ConnectBody) -> dict:
    await outside.door.connect(app, body.name, body.token)
    return outside.status()


@app.delete("/api/outside/name")
async def delete_outside_name() -> dict:
    await outside.door.forget(app)
    return outside.status()


@app.get("/api/outside/firewall")
def get_outside_firewall() -> dict:
    return outside.firewall()


@app.post("/api/outside/firewall")
def post_outside_firewall() -> dict:
    return outside.open_firewall()


@app.delete("/api/outside/firewall")
def delete_outside_firewall() -> dict:
    return outside.close_firewall()


@app.post("/api/outside/code")
def post_outside_code() -> dict:
    return outside.new_code()


@app.post("/api/outside/code/drop")
def post_outside_code_drop() -> dict:
    outside.drop_code()
    return outside.status()


@app.delete("/api/outside/devices/{device_id}")
def delete_outside_device(device_id: str) -> dict:
    outside.sign_out(device_id)
    return outside.status()


# Notifications, which only the user's other devices get. Who asks is known from the door it came through.
class PushBody(BaseModel):
    endpoint: str = Field(max_length=2000)


def device(request: Request) -> str:
    id = request.scope.get("outside")
    if not id:
        raise HTTPException(400, "This is for your other devices.")
    return id


@app.get("/api/push")
def get_push(request: Request) -> dict:
    return {"key": push.public_key(), "on": device(request) in outside.wanted()}


@app.post("/api/push")
def post_push(request: Request, body: PushBody) -> dict:
    outside.want(device(request), push.check(body.endpoint))
    return get_push(request)


@app.post("/api/push/off")
def post_push_off(request: Request) -> dict:
    outside.want(device(request), "")
    return get_push(request)


@app.post("/api/push/test")
def post_push_test(request: Request) -> dict:
    notices.notices.test(device(request))
    return {"ok": True}


@app.get("/api/news")
def get_news(request: Request) -> dict:
    return notices.notices.news(device(request))


# Dictation. An error's text is a code here, and the page has the words for it.
@app.get("/api/voice")
def get_voice() -> dict:
    return voice.status()


@app.post("/api/voice")
def post_voice(body: FlagBody) -> dict:
    voice.set_on(body.value)
    return voice.status()


@app.post("/api/voice/{action}")
def post_voice_action(action: Literal["install", "cancel", "remove"]) -> dict:
    try:
        {"install": voice.install, "cancel": voice.cancel, "remove": voice.remove}[action]()
    except voice.VoiceError as exc:
        return {**voice.status(), "error": str(exc)}
    return voice.status()


@app.websocket("/api/voice/listen")
async def listen(socket: WebSocket) -> None:
    """The user's voice one way, as 16-bit numbers at 16 kHz, and what was said the other. Closing it throws the rest away."""
    if not security.socket_allowed(socket):
        await socket.close(1008)
        return
    await socket.accept()
    ear = voice.Ear()

    async def show() -> None:
        while True:
            message = await ear.heard.get()
            await socket.send_json(message)
            if message.get("done") or message.get("error"):
                return

    async def take() -> None:
        while (message := await socket.receive())["type"] != "websocket.disconnect":
            if data := message.get("bytes"):
                await asyncio.to_thread(ear.sound, data)
            elif message.get("text") == "finish":
                await asyncio.to_thread(ear.finish)

    jobs: list[asyncio.Task] = []
    try:
        await asyncio.to_thread(ear.start)
        jobs = [asyncio.create_task(job()) for job in (show, take)]
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    except voice.VoiceError as exc:
        await socket.send_json({"error": str(exc)})
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await asyncio.to_thread(ear.close)
    try:
        await socket.close()
    except (RuntimeError, WebSocketDisconnect):
        pass  # the page closed it first


@app.get("/api/flows")
def get_flows() -> dict:
    return {"flows": agents.offered_flows(), "removed": flow_book.removed(agents.flows_book())}


class FlowBody(BaseModel):
    name: str = ""
    version: int | None = None  # Undo only if this is still the last change.


@app.post("/api/flows/{flow_id}/{what}")
def post_flow(flow_id: str, what: Literal["rename", "copy", "undo", "remove", "restore"], body: FlowBody) -> dict:
    change = {"rename": flow_book.rename, "copy": flow_book.copied, "undo": flow_book.undo, "remove": flow_book.remove, "restore": flow_book.restore}[what]
    flow = agents.change_flows(change, flow_id, *({"rename": [body.name], "undo": [body.version]}.get(what) or []))
    if not flow:
        shifts.flow_is_gone(flow_id)
    return {**get_flows(), "id": flow["id"] if flow else None}


@app.get("/api/workers")
def get_workers() -> dict:
    return shifts.overview()


@app.get("/api/workers/{worker_id}")
def get_worker(worker_id: str) -> dict:
    return shifts.detail(worker_id)


class WorkerBody(BaseModel):
    worker: dict[str, Any]  # As in worker_book.check, which says what is wrong with it.
    project: str | None = None
    group: str = ""
    fresh: bool = False  # Take the flow as it is now, not the copy that the worker has.
    version: int = 0  # Then also which version of it the user saw.
    seen: str = ""  # The mark of the worker that the user changed, see worker_book.same.


@app.post("/api/workers")
def post_worker(body: WorkerBody) -> dict:
    return shifts.save(body.worker, body.project, body.group)


@app.post("/api/workers/{worker_id}")
def post_worker_change(worker_id: str, body: WorkerBody) -> dict:
    return shifts.save(body.worker, body.project, body.group, worker_id, body.fresh, body.seen, body.version)


class WorkerStartBody(BaseModel):
    draft: bool = False  # Try the change that waits, or a worker that was never on.
    seen: str = ""  # Its mark, if it is a draft.


@app.post("/api/workers/{worker_id}/start")
def post_worker_start(worker_id: str, body: WorkerStartBody, request: Request) -> dict:
    if body.draft and request.scope.get("outside"):
        raise HTTPException(403, "A worker can only be tried on the computer that runs stationcrew.")
    return {"chat": chats.get_chat(shifts.rota.start_now(worker_id, body.draft, body.seen if body.draft else None))}


class NoteBody(BaseModel):
    text: str = ""  # nothing clears it
    seen: str = ""  # the note as the user had it in front of them


@app.post("/api/workers/{worker_id}/note")
def post_worker_note(worker_id: str, body: NoteBody) -> dict:
    return shifts.change_note(worker_id, body.text, body.seen)


class WorkerSeenBody(BaseModel):
    seen: str = ""  # To switch it on: the mark of what the user has seen.


@app.post("/api/workers/{worker_id}/{what}")
def post_worker_state(worker_id: str, what: Literal["on", "off", "drop", "remove", "restore"], body: WorkerSeenBody | None = None) -> dict:
    if what == "on":
        shifts.change(worker_book.turn_on, worker_id, shifts.rota.now(), shifts.rota.zone, body.seen if body else "")
    else:
        shifts.change({"off": worker_book.turn_off, "drop": worker_book.drop_draft, "remove": worker_book.remove, "restore": worker_book.restore}[what], worker_id)
    return shifts.overview()


@app.get("/api/start")
def get_start() -> dict:
    return {"command": launch.command()}


@app.post("/api/chats")
async def post_chat(body: NewChatBody, request: Request) -> dict:
    if request.scope.get("outside") and body.project and not body.group:
        # On this computer the user can pick any folder. From outside only those that are known already.
        if body.project not in {item["path"] for item in (await asyncio.to_thread(agents.list_folders))["folders"]}:
            raise HTTPException(403, "This folder isn't one of your projects.")
    given = tagged(body.files, request)
    chat = chats.get_chat(await asyncio.to_thread(once.once, body.key, lambda: agents.send_chat(None, body.message, body.project, body.models, body.group, files=given, flow=body.flow, instead=body.instead, make=body.make, focus=body.focus)["id"]))
    shared = getattr(app.state, "browser", None)
    # Pages the user opened before the first message belong to the chat now, and its agents can go on in them.
    # They were opened on this computer, so a chat that another device starts doesn't get them.
    space = shared and not request.scope.get("outside") and shared.spaces.pop((views.NEW_CHAT, browser.USER), None)
    if space:
        space.chat = chat["id"]
        shared.spaces[(space.chat, space.who)] = space
    return {"chat": chat}


@app.get("/api/folders")
def get_folders(request: Request) -> dict:
    found = agents.list_folders()
    # Folders next to the user's projects are only offered on this computer. The others needn't know their names.
    return {**found, "nearby": []} if request.scope.get("outside") else found


@app.post("/api/folders/pin")
def post_folder_pin(body: FolderBody) -> dict:
    agents.pin_folder(body.path, body.pinned)
    return agents.list_folders()


@app.post("/api/folders/default")
def post_folder_default(body: FolderBody) -> dict:
    return {"folder": agents.set_default_folder(body.path, body.group), "group": body.group}


@app.post("/api/projects")
def post_project(body: ProjectBody) -> dict:
    return {"project": agents.save_project(body.id, body.name, [item.model_dump() for item in body.folders], body.start)}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, variables_too: bool = False) -> dict:
    if variables_too:
        for one in variables.only_for(f"project:{project_id}"):
            variables.remove(one)
    return {"folder": agents.remove_project(project_id)}


@app.post("/api/folders/pick")
def post_folder_pick() -> dict:
    start = agents.default_folder()
    chosen = agents.choose_folder(Path(start) if start else Path.home())
    return {"path": str(agents.check_folder(chosen)) if chosen else None}


@app.post("/api/chats/{chat_id}/folder")
def post_chat_folder(chat_id: str, body: FolderBody) -> dict:
    return {"chat": agents.move_chat(chat_id, body.path, body.group)}


@app.post("/api/chats/{chat_id}/focus")
def post_chat_focus(chat_id: str, body: FocusBody) -> dict:
    return {"chat": agents.focus_chat(chat_id, body.path)}


@app.post("/api/chats/{chat_id}/model")
def post_chat_model(chat_id: str, body: ModelBody) -> dict:
    models = agents.set_chat_models(chat_id, {body.agent: {"runtime": body.runtime, "model": body.model, "effort": body.effort}})
    agents.go_on_signed_in(set(), chat_id)  # it may have been paused, because its old provider is signed out
    return {"models": models}


@app.get("/api/models/{runtime}")
def get_models(runtime: str) -> dict:
    return agents.list_models(runtime)


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str) -> dict:
    return agents.chat_detail(chat_id)


@app.get("/api/chats/{chat_id}/runs/{alias}")
def get_run(chat_id: str, alias: str, after: int = 0) -> dict:
    chats.get_chat(chat_id)
    return runs.read(chat_id, alias, after)


@app.get("/api/views")
def get_views() -> dict:
    return {"views": views.load()}


@app.post("/api/views/{chat_id}")
def post_view(chat_id: str, body: ViewBody) -> dict:
    views.save(chat_id, **body.model_dump(exclude_none=True))
    return {"ok": True}


def tagged(items: list[str | TaggedLines | AttachedFile], request: Request) -> list[str | dict[str, Any]]:
    if request.scope.get("outside") and not all(isinstance(item, AttachedFile) for item in items):
        raise HTTPException(403, "Files of a project can only be tagged on the computer that runs stationcrew.")
    return [item if isinstance(item, str) else item.model_dump() for item in items]


@app.post("/api/chats/{chat_id}/send")
def post_chat_message(chat_id: str, body: SendBody, request: Request) -> dict:
    given = tagged(body.files, request)
    return {"chat": chats.get_chat(once.once(body.key, lambda: agents.send_chat(chat_id, body.message, files=given, again=body.again, flow=body.flow, instead=body.instead, make=body.make)["id"]))}


@app.post("/api/chats/{chat_id}/stop")
def post_chat_stop(chat_id: str) -> dict:
    agents.stop_chat(chat_id)
    return {"ok": True}


@app.post("/api/chats/{chat_id}/agents/{alias}/{action}")
def post_chat_agent(chat_id: str, alias: str, action: Literal["stop", "resume", "give", "skip", "restart", "wait", "answer", "swap"], body: AgentBody, request: Request) -> dict:
    """Decide about one agent of the running request."""
    chats.get_chat(chat_id)
    if action == "give":
        return {"to": agents.give_job(chat_id, alias, body.to)}
    if action == "swap":
        agents.swap_provider(chat_id, alias, body.to)
        return {"ok": True}
    if action == "answer":
        given = tagged(body.files, request)
        once.once(body.key, lambda: agents.answer_job(chat_id, alias, body.text, body.asked, given) or "")
        return {"ok": True}
    {"stop": agents.stop_job, "resume": agents.resume_job, "skip": agents.skip_job, "restart": agents.restart_agent, "wait": agents.keep_waiting}[action](chat_id, alias)
    return {"ok": True}


@app.post("/api/chats/{chat_id}/read")
def post_chat_read(chat_id: str, body: ReadBody) -> dict:
    return {"chat": chats.mark_read(chat_id, body.upto)}


@app.post("/api/chats/{chat_id}/title")
def post_chat_title(chat_id: str, body: TitleBody) -> dict:
    return {"chat": chats.update_chat(chat_id, title=body.title.strip() or "Untitled")}


@app.post("/api/chats/{chat_id}/archive")
def post_chat_archive(chat_id: str, body: FlagBody) -> dict:
    if body.value:
        agents.stop_chat(chat_id)
    return {"chat": chats.update_chat(chat_id, archived=body.value)}


@app.post("/api/chats/{chat_id}/delete")
async def post_chat_delete(chat_id: str) -> dict:
    await asyncio.to_thread(agents.delete_chat, chat_id)
    if hasattr(app.state, "browser"):
        for space in [space for space in app.state.browser.spaces.values() if space.chat == chat_id]:
            await app.state.browser.close_space(space)
    return {"ok": True}


@app.get("/api/files")
def get_files(root: str, path: str = "") -> dict:
    return files.list_dir(root, path)


@app.get("/api/files/open")
def get_file(root: str, path: str, seen: float = 0, exact: bool = False, group: str | None = None) -> dict:
    return files.open_path(root, path, seen, exact, group)


class SaveBody(BaseModel):
    root: str
    path: str = Field(min_length=1)
    text: str
    version: str


class EditBody(BaseModel):
    root: str
    path: str = Field(min_length=1)
    text: str | None = Field(None, max_length=files.TEXT_LIMIT * 2)
    base: str = Field("", max_length=files.TEXT_LIMIT)
    version: str = ""


@app.post("/api/files/save")
def post_file(body: SaveBody) -> dict:
    return files.save(body.root, body.path, body.text, body.version)


@app.get("/api/files/edits")
def get_edits() -> dict:
    return {"edits": edits.listed()}


@app.post("/api/files/edits")
def post_edit(body: EditBody) -> dict:
    files.keep_edit(**body.model_dump())
    return {"ok": True}


class MissingBody(BaseModel):
    root: str
    paths: list[str]


@app.post("/api/files/missing")
def post_missing_files(body: MissingBody) -> dict:
    return {"missing": files.missing(body.root, body.paths)}


@app.get("/api/files/search")
def get_file_search(root: str, q: str) -> dict:
    return files.search(root, q)


# An SVG can carry scripts; the sandbox stops them if it is opened on its own.
SANDBOX = {"Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}


@app.get("/api/tags")
def get_tags(root: str, q: str = "", group: str = "") -> dict:
    return {"items": tags.search(files.folders_of(root, group), q)}


class TagsBody(BaseModel):
    root: str = ""  # A chat without a project can still have attached files.
    group: str = ""
    paths: list[str]


@app.post("/api/tags/missing")
def post_missing_tags(body: TagsBody) -> dict:
    return {"missing": tags.missing(files.folders_of(body.root, body.group) if body.root else [], body.paths)}


@app.post("/api/attachments")
async def post_attachment(request: Request, name: str) -> dict:
    """The body is the file itself, written to the disk as it arrives."""
    try:
        with attachments.receive(name) as upload:
            async for part in request.stream():
                await asyncio.to_thread(upload.write, part)
    except ClientDisconnect as exc:
        raise attachments.AttachError("The page was closed before the file arrived.") from exc
    return {"file": upload.tag}


@app.post("/api/attachments/{key}/discard")
def post_attachment_discard(key: str) -> dict:
    attachments.discard(key)
    return {"ok": True}


def attached_file(path: str | Path | None) -> FileResponse:
    if not path:
        raise attachments.AttachError("This file no longer exists.")
    kind = files.IMAGES.get(Path(path).suffix.lower())
    # Anything but a picture is only downloaded: an attached page must not run as a part of this one.
    return FileResponse(path, media_type=kind or "application/octet-stream", filename=Path(path).name, content_disposition_type="inline" if kind else "attachment", headers=SANDBOX)


@app.get("/api/attachments/{key}")
def get_attachment(key: str) -> FileResponse:
    return attached_file((attachments.waiting(key) or {}).get("path"))


@app.get("/api/chats/{chat_id}/attachments")
def get_chat_attachment(chat_id: str, name: str) -> FileResponse:
    return attached_file(attachments.find(chat_id, name))


@app.get("/api/files/image")
def get_file_image(root: str, path: str) -> FileResponse:
    full, kind = files.image(root, path)
    return FileResponse(full, media_type=kind, headers=SANDBOX)


@app.get("/api/files/document")
def get_document(root: str, path: str, v: float) -> FileResponse:
    try:
        full, kind = files.document(root, path, v)
    except files.TooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    return FileResponse(full, media_type=kind, headers=SANDBOX)


@app.get("/api/browser")
def get_browser() -> dict:
    """Whether the Browser pane can start here. Without Chrome or Edge, links open in the user's own browser instead."""
    try:
        browser.find_browser()
    except browser.BrowserError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "error": ""}


@app.get("/api/files/page")
def get_file_page(request: Request, root: str, path: str) -> dict:
    """The address where the Browser pane opens a web page from one of the user's folders."""
    return {"url": f"{str(request.base_url).rstrip('/')}/local/{files.page(root, path)}"}


# A page runs its scripts, but in a sandbox: its origin is its own, so it can't use this server's API, not even in a browser that is signed in.
PAGE_SANDBOX = {
    "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads",
    # Module scripts and fonts are fetched across origins, which the sandbox makes of the page's own files.
    "Access-Control-Allow-Origin": "*",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}


@app.api_route("/local/{key}/{path:path}", methods=["GET", "HEAD"])
def get_local_page(key: str, path: str) -> Response:
    try:
        full = files.served(key, path)
    except files.FileError as exc:
        return Response(str(exc), status_code=404, media_type="text/plain", headers=PAGE_SANDBOX)
    kind = files.IMAGES.get(full.suffix.lower()) or mimetypes.guess_type(full.name)[0] or "application/octet-stream"
    if (kind.startswith("text/") or kind in {"application/javascript", "application/json"}) and "charset" not in kind:
        kind += "; charset=utf-8"
    return FileResponse(full, media_type=kind, headers=PAGE_SANDBOX)


FORM_BYTES = 200_000_000


class DocumentBody(BaseModel):
    root: str
    path: str = Field(min_length=1)
    v: float  # the version the user was looking at


class CellBody(DocumentBody):
    sheet: str
    cell: str = Field(max_length=10)
    kind: Literal["number", "text", "bool", "formula", "empty"]
    value: bool | float | str = ""


class ParagraphBody(DocumentBody):
    n: int = Field(ge=0)  # which paragraph
    text: str
    was: str


class BackBody(DocumentBody):
    which: Literal["first", "last"]


@app.exception_handler(files.Changed)
def handle_changed(_request: Request, exc: files.Changed) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.post("/api/files/cell")
def post_cell(body: CellBody) -> dict:
    return files.change_cell(body.root, body.path, body.v, body.sheet, body.cell, body.kind, body.value)


@app.get("/api/files/paragraph")
def get_paragraph(root: str, path: str, v: float, n: int) -> dict:
    return files.paragraph(root, path, v, n)


@app.post("/api/files/paragraph")
def post_paragraph(body: ParagraphBody) -> dict:
    return files.change_paragraph(body.root, body.path, body.v, body.n, body.text, body.was)


@app.post("/api/files/form")
async def post_form(root: str, path: str, v: float, request: Request) -> dict:
    """The body is the PDF with the filled in form."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > FORM_BYTES:
            raise HTTPException(413, "This PDF is too large to be filled in here.")
    return await asyncio.to_thread(files.change_form, root, path, v, bytes(data))


@app.post("/api/files/back")
def post_back(body: BackBody) -> dict:
    return files.go_back(body.root, body.path, body.v, body.which)


class LaunchBody(BaseModel):
    root: str
    path: str = Field(min_length=1)


@app.post("/api/files/launch")
def post_launch(body: LaunchBody) -> dict:
    files.launch(body.root, body.path)
    return {"ok": True}


class PlaceBody(BaseModel):
    root: str
    path: str = ""  # empty: the project's folder itself


class NewFileBody(PlaceBody):
    name: str
    folder: bool = False


class RenameBody(PlaceBody):
    name: str


class PasteBody(PlaceBody):
    from_root: str
    from_path: str = Field(min_length=1)
    move: bool = False


@app.get("/api/files/machine")
def get_machine() -> dict:
    return programs.about()


@app.post("/api/files/new")
def post_new_file(body: NewFileBody) -> dict:
    return explorer.create(body.root, body.path, body.name, body.folder)


@app.post("/api/files/rename")
def post_rename(body: RenameBody) -> dict:
    return explorer.rename(body.root, body.path, body.name)


@app.post("/api/files/paste")
def post_paste(body: PasteBody) -> dict:
    return explorer.paste(body.root, body.path, body.from_root, body.from_path, body.move)


@app.post("/api/files/delete")
def post_delete_file(body: PlaceBody) -> dict:
    explorer.delete(body.root, body.path)
    return {"ok": True}


@app.post("/api/files/reveal")
def post_reveal(body: PlaceBody) -> dict:
    explorer.reveal(body.root, body.path)
    return {"ok": True}


@app.post("/api/files/browse")
def post_browse(body: PlaceBody) -> dict:
    explorer.browse(body.root, body.path)
    return {"ok": True}


@app.get("/api/catalog")
def get_catalog() -> dict:
    return {"skills": skills.catalog()}


@app.get("/api/catalog/{skill_id}")
def get_catalog_skill(skill_id: str) -> dict:
    return skills.detail(skill_id)


@app.get("/api/catalog/{skill_id}/file")
def get_catalog_file(skill_id: str, name: str) -> dict:
    return skills.read_file(skill_id, name)


@app.post("/api/catalog/{skill_id}")
def post_catalog_skill(skill_id: str, body: SkillBody) -> dict:
    return skills.save(skill_id, body.text, body.version)


@app.get("/api/catalog/{skill_id}/places")
def get_catalog_places(skill_id: str) -> dict:
    return {"places": skills.places(skill_id)}


@app.post("/api/catalog/{skill_id}/place")
def post_catalog_place(skill_id: str, body: SkillPlaceBody) -> dict:
    return skills.place(skill_id, body.to, body.keep)


@app.post("/api/catalog/{skill_id}/back")
def post_catalog_back(skill_id: str) -> dict:
    return skills.back(skill_id)


@app.get("/api/agent-files")
def get_agent_files() -> dict:
    return {"files": agent_files.catalog()}


@app.post("/api/agent-files/import")
def post_agent_files(body: ImportBody) -> dict:
    return agent_files.import_agents(body.ids)


@app.get("/api/mcp")
def get_mcp() -> dict:
    return {"servers": mcps.catalog()}


@app.post("/api/mcp")
def post_mcp(body: McpAddBody) -> dict:
    return mcps.add(body.name, body.runtimes, body.url, body.command, body.fields)


@app.post("/api/mcp/switch")
def post_mcp_switch(body: McpBody) -> dict:
    return {"server": mcps.set_on(body.id, body.on)}


@app.post("/api/mcp/remove")
def post_mcp_remove(body: McpBody) -> dict:
    mcps.remove(body.id)
    return {"ok": True}


@app.post("/api/mcp/check")
def post_mcp_check() -> dict:
    return mcps.check()


@app.post("/api/mcp/sign-in")
def post_mcp_sign_in(body: McpBody) -> dict:
    mcps.sign_in(body.id)
    return {"ok": True}


class PlacesBody(BaseModel):
    everywhere: bool = False
    places: list[Annotated[str, Field(max_length=4000)]] = Field(default=[], max_length=500)
    uses: list[Literal["agents", "terminals"]] = []
    hide: bool = True  # in chats and logs


class ValueBody(BaseModel):
    value: SecretStr  # shows as stars wherever it is printed


class VariableBody(PlacesBody, ValueBody):
    name: str = Field(max_length=200)


@app.get("/api/variables")
def get_variables() -> dict:
    return variables.status()


@app.post("/api/variables")
def post_variable(body: VariableBody) -> dict:
    return {"id": variables.add(body.name, body.value.get_secret_value(), body.everywhere, body.places, body.uses, body.hide)}


@app.post("/api/variables/file")
def post_variables_file() -> dict:
    """The user accepts a plain file, because this computer has no password store."""
    variables.accept_file()
    return variables.status()


class EnvFileBody(BaseModel):
    place: str = Field(max_length=4000)
    path: str = Field(max_length=4000)


class EnvNamesBody(EnvFileBody):
    names: list[Annotated[str, Field(max_length=200)]] = Field(max_length=2000)
    uses: list[Literal["agents", "terminals"]] = []


@app.get("/api/variables/env")
def get_env_files(place: str) -> dict:
    return {"files": envfile.listed(place)}


@app.post("/api/variables/env")
def post_env_file(body: EnvFileBody) -> dict:
    """The user picked this file. Its names, without the values."""
    return envfile.look(body.place, body.path)


@app.post("/api/variables/env/save")
def post_env_names(body: EnvNamesBody) -> dict:
    return envfile.bring(body.place, body.path, body.names, body.uses)


@app.post("/api/variables/{variable_id}")
def post_variable_change(variable_id: str, body: PlacesBody) -> dict:
    variables.change(variable_id, body.everywhere, body.places, body.uses, body.hide)
    return {"ok": True}


@app.post("/api/variables/{variable_id}/value")
def post_variable_value(variable_id: str, body: ValueBody) -> dict:
    variables.replace(variable_id, body.value.get_secret_value())
    return {"ok": True}


@app.delete("/api/variables/{variable_id}")
def delete_variable(variable_id: str) -> dict:
    variables.remove(variable_id)
    return {"ok": True}


@app.get("/api/providers")
def get_providers() -> dict:
    return {"providers": providers.check_all()}


@app.get("/api/providers/{provider}")
def get_provider(provider: str) -> dict:
    found = providers.check(provider)
    if found["state"] == "ready" and found["known"]:
        agents.go_on_signed_in({provider})  # the page looks often while the user signs in
    return {"provider": found}


@app.post("/api/providers/{provider}/sign-in")
def post_provider_sign_in(provider: str) -> dict:
    return providers.sign_in(provider)


@app.get("/api/presets")
def get_presets(request: Request) -> dict:
    if request.scope.get("outside"):  # Only what it takes to show the crew, and to give a task to another agent.
        return {"presets": [{**agents.preset_view(item), "instructions": ""} for item in agents.presets()], "removed": []}
    return {
        "presets": [agents.preset_view(item) for item in agents.presets()],
        "removed": [agents.preset_view(item) for item in agents.team_agents().values() if item["killed"]],
    }


@app.post("/api/presets/{name}")
def post_preset(name: str, body: PresetBody) -> dict:
    return {"preset": agents.save_preset(name, body.runtime, body.role, body.instructions, body.model, body.parallel, body.effort)}


@app.post("/api/presets/{name}/remove")
def post_preset_remove(name: str, body: FlagBody) -> dict:
    agents.remove_preset(name, body.value)
    return {"ok": True}


@app.get("/api/commands")
def get_commands() -> dict:
    try:
        return {
            "commands": agents.commands.load_commands(),
            "actions": sorted(agents.commands.ACTIONS),
        }
    except agents.commands.CommandError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/commands")
def post_commands(body: CommandsBody) -> dict:
    try:
        saved = agents.commands.save_commands([item.model_dump() for item in body.commands])
    except agents.commands.CommandError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"commands": saved, "actions": sorted(agents.commands.ACTIONS)}


@app.post("/api/commands/reset")
def reset_commands() -> dict:
    return {
        "commands": agents.commands.reset_commands(),
        "actions": sorted(agents.commands.ACTIONS),
    }


@app.get("/api/memory")
def get_memory(project: str | None = None, group: str = "") -> dict:
    where = agents.known_memory(project, group)
    return {"text": agents.team.whole_memory(*where), "path": str(agents.team.memory_path(*where))}


@app.post("/api/memory")
def post_memory(body: MemoryBody) -> dict:
    where = agents.known_memory(body.project, body.group)
    if body.before is not None and body.before != agents.team.whole_memory(*where):
        raise HTTPException(409, "An agent changed the memory while you were editing. Copy your text, then open this page again.")
    return {"text": agents.team.write_memory(body.text, *where), "path": str(agents.team.memory_path(*where))}


@app.get("/api/skills")
def get_skills(runtime: str | None = None, project: str = "", group: str = "") -> dict:
    known = project and any(item["path"] == project for item in agents.list_folders()["folders"])
    return {"skills": skills.offered(runtime, project, agents.other_folders({"project": project, "group": group})) if known else skills.offered(runtime)}


@app.post("/api/agents")
def post_agent(body: CreateAgentBody) -> dict:
    try:
        agent = agents.create_agent(
            body.name,
            body.runtime,
            body.role,
            body.instructions,
            model=body.model,
            effort=body.effort,
            parallel=body.parallel,
        )
    except agents.AgentError as exc:
        raise api_error(exc) from exc
    return {"agent": agent}


# --- terminals ---


class TerminalBody(BaseModel):
    root: str = ""
    path: str = ""  # a folder in it to start in
    group: str = ""  # the project it is opened in, if that has several folders


@app.get("/api/terminals")
async def get_terminals() -> dict:
    return {"terminals": app.state.terminals.listed(), **terminals.about()}


@app.post("/api/terminals")
async def post_terminal(body: TerminalBody) -> dict:
    return {"id": app.state.terminals.create(body.root, body.path, body.group).id}


@app.post("/api/terminals/{terminal_id}/{action}")
async def post_terminal_action(terminal_id: str, action: Literal["close", "keep"]) -> dict:
    getattr(app.state.terminals, action)(terminal_id)
    return {"ok": True}


@app.websocket("/api/terminals/{terminal_id}")
async def live_terminal(socket: WebSocket, terminal_id: str) -> None:
    """A terminal in the page: its output one way, the user's keys the other."""
    if not security.socket_allowed(socket):
        await socket.close(1008)
        return
    await socket.accept()
    try:
        terminal = app.state.terminals.get(terminal_id)
    except terminals.TerminalError:
        await socket.close(4404)
        return
    viewer = terminals.Viewer()
    terminal.viewers.append(viewer)

    async def show() -> None:
        while terminal_id in app.state.terminals.all:
            viewer.wake.clear()
            for message in terminal.take(viewer):
                await socket.send_json(message)
            await viewer.wake.wait()
        await socket.close(4404)

    async def listen() -> None:
        while True:
            data = await socket.receive_json()
            try:
                if "text" in data:
                    if terminal.accepts(str(data["text"]), viewer):
                        await asyncio.to_thread(terminal.write, str(data["text"]))
                elif "cols" in data:
                    terminal.size(data["cols"], data["rows"])
                    # Started with the right size. One that ended stays that way until the user starts it.
                    if data.get("start") or terminal.code is None:
                        await asyncio.to_thread(terminal.start)
                elif "seen" in data:
                    viewer.kept_up += int(data["seen"])
                    viewer.wake.set()
            except terminals.TerminalError as exc:
                await socket.send_json({"error": str(exc)})
            except (AttributeError, KeyError, TypeError, ValueError):
                pass  # Not something our page sends.

    jobs = [asyncio.create_task(job()) for job in (show, listen)]
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            if not isinstance(job.exception(), (WebSocketDisconnect, RuntimeError, type(None))):
                raise job.exception()
    finally:
        for job in jobs:
            job.cancel()
        terminal.viewers.remove(viewer)


# --- the browser ---


@app.post("/mcp/browser/{name}")
async def post_browser_mcp(name: str, request: Request) -> Response:
    """The browser tools of one agent, over MCP."""
    if not browser.allowed(name, request.headers.get("authorization")):
        return JSONResponse(status_code=401, content={"detail": "Wrong key."})
    agent = agents.agent_configs().get(name)
    if not agent or not agent.get("chat"):
        return JSONResponse(status_code=404, content={"detail": "This agent has no browser."})
    if request.headers.get("mcp-protocol-version", browser.VERSIONS[0]) not in browser.VERSIONS:
        return Response(status_code=400)  # Newer clients then fall back to a version listed here.
    try:
        message = await request.json()
        agents.sign_of_life(name)
    except ValueError:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Not valid JSON"}})
    reply = await browser.answer_mcp(app.state.browser, str(agent["chat"]), agent["alias"], message)
    return JSONResponse(reply) if reply else Response(status_code=202)


@app.post("/api/chats/{chat_id}/pages/hand")
async def post_pages_back(chat_id: str, body: NameBody) -> dict:
    """Give an agent the tabs back that it waits for."""
    shared: browser.Browser = app.state.browser
    space = shared.spaces.get((chat_id, body.who))
    for page in [page for page in space.pages if page.wanted] if space else []:
        shared.hand(page)
    return {"ok": True}


@app.post("/api/chats/{chat_id}/pages/close")
async def post_own_tab_closed(chat_id: str, body: OwnTabBody) -> dict:
    await app.state.browser.close_own(chat_id, body.tab)
    return {"ok": True}


@app.websocket("/api/chats/{chat_id}/browser")
async def live_browser(socket: WebSocket, chat_id: str, tab: Annotated[str, Query(pattern=OWN_TAB)] = "") -> None:
    """The Browser panel: pictures of the page one way, the user's mouse and keyboard the other. tab: for one the user opened beside it."""
    if not security.socket_allowed(socket):
        await socket.close(1008)
        return
    try:
        if chat_id != views.NEW_CHAT:
            chats.get_chat(chat_id)
    except chats.ChatError:
        await socket.close(1008)
        return
    await socket.accept()
    shared: browser.Browser = app.state.browser
    viewer = browser.Viewer(chat_id, tab)
    shared.viewers.add(viewer)
    shared.arrive(viewer)
    viewer.wake.set()

    async def show() -> None:
        state = frame = last = None
        while True:
            await viewer.wake.wait()
            viewer.wake.clear()
            await shared.update_casts()
            now, page = shared.state(viewer), shared.seen(viewer)
            if page is not last:
                last, frame = page, None
            if now != state:
                state = now
                await socket.send_json(state)
            if page and page.frame and page.frame is not frame:
                frame = page.frame
                await socket.send_bytes(frame)

    async def act(data: Any) -> None:
        try:
            await shared.user_action(viewer, data)
        except browser.BrowserError as exc:
            await socket.send_json({"error": str(exc)})
        except (AttributeError, KeyError, TypeError, ValueError):
            pass  # Not something our page sends.

    waiting: asyncio.Queue[Any] = asyncio.Queue()

    async def listen() -> None:
        while True:
            data = await socket.receive_json()
            # The click that made the page ask something only ends once that is answered, so an answer can't wait its turn.
            if isinstance(data, dict) and data.get("do") == "dialog":
                await act(data)
            else:
                waiting.put_nowait(data)

    async def work() -> None:
        while True:
            await act(await waiting.get())

    jobs = [asyncio.create_task(job()) for job in (show, listen, work)]
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            if not isinstance(job.exception(), (WebSocketDisconnect, RuntimeError, type(None))):
                raise job.exception()
    finally:
        for job in jobs:
            job.cancel()
        shared.viewers.discard(viewer)
        await shared.update_casts()
