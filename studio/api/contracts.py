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
    text: str = Field(max_length=6000)


class LockParts(Action):
    keys: list[str] = Field(default_factory=list, max_length=200)


class EngineSelect(BaseModel):
    engine: Literal["agy", "codex", "gemini"]


class IssueRef(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    a: str
    b: str


class Design(Action):
    issue: IssueRef | None = None
    task: str | None = None
    reference: str | None = Field(default=None, max_length=4_000_000)
    view: View | None = None
    text: str = Field(min_length=1, max_length=12000)
    picks: list[Pick] = Field(default_factory=list)
    hidden: list[str] = Field(default_factory=list)
    image: str | None = Field(default=None, max_length=4_000_000)


class MeasureRequest(Action):
    operation: Literal["distance", "enclosed", "axis_distance", "angle"] = "distance"
    picks: list[Pick] = Field(min_length=1, max_length=500)


class Drive(Action):
    index: int = Field(ge=0)
    value: FiniteFloat
