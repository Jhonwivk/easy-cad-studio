"""Versioned user actions and viewport references."""

from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat


class Pick(BaseModel):
    key: str = Field(pattern=r"^@?[A-Za-z][A-Za-z0-9_-]{0,255}$")
    vertex: int | None = Field(default=None, ge=0)
    edge: int | None = Field(default=None, ge=0)
    solid: int | None = Field(default=None, ge=0)
    face: int | None = Field(default=None, ge=0)
    point: tuple[FiniteFloat, FiniteFloat, FiniteFloat] | None = None


class Action(BaseModel):
    project: str
    version: str | None = None
    title: str = Field(default="", max_length=70)


class Section(BaseModel):
    axis: Literal["X", "Y", "Z"]
    offset: FiniteFloat
    flip: bool


class View(BaseModel):
    projection: Literal["orthographic", "perspective"]
    style: Literal["shaded", "edges", "wire"]
    eye: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    target: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    section: Section | None = None
    transparent: bool
    explode: float = Field(0, ge=0, le=1)
    scope: str | None = None
    relation: str | None = Field(None, pattern=r"^[jc][0-9]{1,6}$")
    drive_value: FiniteFloat = 0
    zoom: FiniteFloat = 1
    scale: FiniteFloat = 1


class Brief(Action):
    text: str = Field(max_length=32000)


class LockParts(Action):
    keys: list[str] = Field(default_factory=list, max_length=2000)


class EngineSelect(BaseModel):
    engine: Literal["agy", "codex", "gemini"]


class IssueRef(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    a: str
    b: str


class CheckExemption(Action):
    mode: Literal["pair", "flexible_part"]
    action: Literal["add", "remove"] = "add"
    a: str | None = None
    b: str | None = None
    key: str | None = None
    kind: Literal["flexible", "press_fit", "thread", "accepted"] = "accepted"
    reason: str = Field(default="", max_length=200)


class Design(Action):
    issue: IssueRef | None = None
    issues: list[dict] = Field(default_factory=list, max_length=200)
    task: str | None = None
    reference: str | None = Field(default=None, max_length=4_000_000)
    view: View | None = None
    text: str = Field(min_length=1, max_length=64000)
    picks: list[Pick] = Field(default_factory=list)
    hidden: list[str] = Field(default_factory=list)
    image: str | None = Field(default=None, max_length=4_000_000)
    instance_scope: Literal["shared", "fork"] | None = None
    dmu_context: dict | None = None


class MeasureRequest(Action):
    operation: Literal["distance", "enclosed", "axis_distance", "angle"] = "distance"
    picks: list[Pick] = Field(min_length=1, max_length=2000)


class Drive(Action):
    index: int = Field(ge=0)
    value: FiniteFloat


class DriveMulti(Action):
    drivers: dict[int, FiniteFloat] = Field(min_length=1, max_length=256)


class MemoryConfirm(BaseModel):
    project: str
    message_index: int = Field(ge=0)
    proposal_id: str = Field(min_length=1)
    title: str | None = None
    problem: str | None = None
    solution: str | None = None
    tags: list[str] | None = None


class MemoryDismiss(BaseModel):
    project: str
    message_index: int = Field(ge=0)
    proposal_id: str = Field(min_length=1)


class MemoryDelete(BaseModel):
    id: str = Field(min_length=1)


class AppearanceUpdate(BaseModel):
    project: str
    version: str
    key: str
    material: str | None = None
    color: str | None = None


class VideoExportRequest(BaseModel):
    project: str
    format: Literal["mp4", "webm"] = "mp4"
    fps: int = Field(default=24, ge=1, le=60)
    hold_sec: float = Field(default=1.0, ge=0.2, le=5.0)
    width: int = Field(default=1280, ge=320, le=1920)
    height: int = Field(default=720, ge=240, le=1080)
    frames: list[str] | None = None
    step_titles: list[str] | None = None
