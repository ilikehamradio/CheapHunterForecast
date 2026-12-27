"""Routes of the remembered objects (statics.py): a stump or a salt block the owner said is no animal. Admin token only:
share keys get 403 on every route.

    GET    /api/v1/objects                       the remembered objects, by camera
    POST   /api/v1/objects/offer                 {correction_id} or {object_id}: photos that may show the same thing
    GET    /api/v1/objects/offers/{same_id}      the same after a fix, looked for in the background: {state, same?}
    POST   /api/v1/objects/{id}/clear            {det_ids}: the owner looked, these are it; 201 with the batch
    DELETE /api/v1/objects/cleared/{batch}       Undo
    DELETE /api/v1/objects/{id}                  Remove: its photos count again
    POST   /api/v1/objects/camera/{camera}/moved the camera was moved or turned: forget what it saw for new photos

Every one answers once its own small change is saved; the photos are counted again in the background
(service.objects_soon).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator

from . import statics
from .body import Body

MAX_ID = 2 ** 63 - 1


class OfferIn(Body):
    correction_id: Optional[int] = Field(None, ge=1, le=MAX_ID)
    object_id: Optional[int] = Field(None, ge=1, le=MAX_ID)

    @model_validator(mode="after")
    def one(self):
        if (self.correction_id is None) == (self.object_id is None):
            raise ValueError("say one of correction_id or object_id")
        return self


class ClearIn(Body):
    det_ids: list[int] = Field(..., min_length=1, max_length=statics.MAX_CLEAR)


def router(service, admin) -> APIRouter:
    s = service.settings
    r = APIRouter(prefix="/api/v1/objects", tags=["remembered objects"], dependencies=[Depends(admin)])

    def do(fn, *args):
        try:
            return fn(*args)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except (ValueError, OverflowError) as e:
            raise HTTPException(422, str(e))

    @r.get("")
    def get_list():
        return {"cameras": statics.listing(service.reader(), s)}

    @r.post("/offer")
    def offer(body: OfferIn):
        con = service.reader()
        if body.correction_id is not None:
            statics.remember(con, s)
            ids = statics.objects_of(con, body.correction_id)
        else:
            ids = [body.object_id]
        return statics.offer(con, s, ids)

    @r.get("/offers/{same_id}")
    def offers(same_id: int):
        """same_id: from the answer of the fix (POST /api/v1/corrections). Answers at once, whatever the state."""
        return service.offers.get(same_id)

    @r.post("/{object_id}/clear", status_code=201)
    def clear(object_id: int, body: ClearIn):
        out = do(statics.clear, service.reader(), s, object_id, body.det_ids)
        service.objects_soon()
        return out

    @r.delete("/cleared/{batch}", status_code=204)
    def undo(batch: int):
        do(statics.undo, service.reader(), batch)
        service.objects_soon()
        return Response(status_code=204)

    @r.delete("/{object_id}", status_code=204)
    def remove(object_id: int):
        do(statics.remove, service.reader(), s, object_id)
        service.objects_soon()
        return Response(status_code=204)

    @r.post("/camera/{camera}/moved")
    def moved(camera: str):
        con = service.reader()
        if not con.execute("SELECT 1 FROM cameras WHERE camera = ?", (camera,)).fetchone():
            raise HTTPException(404, "no such camera")
        return {"ended": statics.end_camera(con, s, camera)}

    return r
