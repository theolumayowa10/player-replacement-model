"""HTTP API and web app: uvicorn scout.api:app"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __doc__ as about
from . import agent
from . import config as C
from .engine import Brief, Engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.engine = Engine.load()
    yield


app = FastAPI(title="Player replacement model", description=about, lifespan=lifespan)


class Ask(BaseModel):
    text: str = Field(min_length=3, max_length=1000)


@app.get("/api/health")
def health(req: Request) -> dict:
    return {"ok": True, "players": len(req.app.state.engine.players), "claude": agent.has_credentials()}


@app.post("/api/scout")
def scout(ask: Ask, req: Request) -> dict:
    return agent.scout(ask.text, req.app.state.engine)


@app.post("/api/report")
def report(brief: Brief, req: Request) -> dict:
    try:
        return agent.write_up(brief, req.app.state.engine)
    except KeyError as e:
        raise HTTPException(404, e.args[0]) from e


@app.post("/api/search")
def search(brief: Brief, req: Request) -> dict:
    try:
        return req.app.state.engine.search(brief)
    except KeyError as e:
        raise HTTPException(404, e.args[0]) from e


@app.get("/api/players")
def find(q: str, req: Request) -> list[dict]:
    return req.app.state.engine.find(q)


@app.get("/api/players/{player_id}")
def profile(player_id: int, req: Request) -> dict:
    try:
        return req.app.state.engine.profile(player_id)
    except KeyError as e:
        raise HTTPException(404, e.args[0]) from e


app.mount("/", StaticFiles(directory=C.WEB, html=True), name="web")
