"""Routes of "Wrong animal?" (corrections.py): the web app and the CheapHunter app fix what a photo, a visit or a day
card shows. Admin token only: share keys get 403 on every route (they can't correct, list or undo).

    GET    /api/v1/corrections/choices   the picker (and whether the server can learn: has a species model)
    POST   /api/v1/corrections/look      what one would change: {target}; changes nothing
    POST   /api/v1/corrections           make one: {target, label, count?}; 201 with the correction, and for
                                         "none" the older photos that may show the same thing (same)
    GET    /api/v1/corrections           the newest ones (?limit=)
    DELETE /api/v1/corrections/{id}      Undo
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, model_validator

from .body import Body
from . import corrections, recheck, statics, teach

log = logging.getLogger(__name__)
GROUP_MAX = 1000        # a Season log group is a species label, and a species list may hold long ones
TS = r"^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?$"


class Card(Body):
    group: str = Field(..., max_length=GROUP_MAX)
    start: str = Field(..., pattern=TS)
    end: Optional[str] = Field(None, pattern=TS)
    cameras: list[str] = Field(default_factory=list, max_length=50)


class Target(Body):
    photo_id: Optional[int] = None
    det_ids: Optional[list[int]] = Field(None, max_length=200)
    visit_id: Optional[int] = None
    card: Optional[Card] = None
    correction_id: Optional[int] = None
    from_: Optional[str] = Field(None, alias="from", max_length=GROUP_MAX)

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def one(self):
        if sum(x is not None for x in (self.photo_id, self.visit_id, self.card, self.correction_id)) != 1:
            raise ValueError("say one of photo_id, visit_id, card or correction_id")
        return self


class LookIn(Body):
    target: Target


class CorrectionIn(Body):
    target: Target
    label: str = Field(..., max_length=32)
    count: Optional[int] = Field(None, ge=1, le=corrections.MAX_COUNT)


def as_target(t: Target) -> dict:
    out = t.model_dump(by_alias=True, exclude_none=True)
    if "card" in out:
        out["card"] = {k: v for k, v in out["card"].items() if v is not None}
    return out


def router(service, admin) -> APIRouter:
    s = service.settings
    r = APIRouter(prefix="/api/v1/corrections", tags=["corrections"])

    def learning() -> dict:
        clf = service.classifier
        return {"learns": teach.has_embedder(clf), "recheck": recheck.state(service.reader()),
                "last": getattr(service, "last_learn", None)}

    def same(out: dict) -> dict:
        """After "Not an animal": the older photos that may show the same thing, to offer (statics.offer). The fix is
        saved, so whatever goes wrong here never makes it look as if it weren't."""
        if out["label"] != corrections.NOT_ANIMAL:
            return {}
        try:
            con = service.reader()
            return {"same": statics.offer(con, s, statics.objects_of(con, out["correction_id"]))}
        except Exception:
            log.exception("looking for more photos of the same thing")
            return {}

    @r.get("/choices")
    def get_choices(p=Depends(admin)):
        return {"choices": corrections.choices(service.classifier), "max_count": corrections.MAX_COUNT,
                **learning()}

    @r.get("")
    def get_list(limit: int = 50, p=Depends(admin)):
        return {"corrections": corrections.listing(service.reader(), limit), **learning()}

    @r.post("/look")
    def look(body: LookIn, p=Depends(admin)):
        """What a fix of this target would change, shown in the picker. Changes nothing (a POST only for its body)."""
        try:
            return corrections.look(service.reader(), s, as_target(body.target))
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))

    @r.post("", status_code=201)
    def post(body: CorrectionIn, request: Request, p=Depends(admin)):
        try:
            out = corrections.apply(service.reader(), s, service.classifier, as_target(body.target), body.label, body.count,
                                    by="app" if getattr(p, "app", False) or request.headers.get("authorization")
                                    else "web")
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        request_learning(service)
        return {**out, **same(out), **learning()}

    @r.delete("/{cid}")
    def delete(cid: int, p=Depends(admin)):
        try:
            out = corrections.undo(service.reader(), s, cid)
        except LookupError as e:
            raise HTTPException(404, str(e))
        request_learning(service)
        return {**out, **learning()}

    return r


def request_learning(service) -> None:
    fn = getattr(service, "request_learning", None)
    if fn is not None:
        fn()
