from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import joinedload

from ..db import get_session, init_db
from ..models import Device, DeviceType, TriggerRule

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="ha-analyzer viewer")


@app.on_event("startup")
def _startup() -> None:
    init_db()


# Read-only перегляд бази. Усе додавання/редагування (типи пристроїв, ролі, знання,
# trigger rules, пристрої, прив'язки) відбувається виключно через розмову з
# ha-analyzer-config MCP-клієнтом (окремий проєкт ha-analyzer-mcp/), що ходить у
# Control API (api/app.py) — див. service.py для самої бізнес-логіки.


@app.get("/")
def index():
    return RedirectResponse("/device-types")


@app.get("/device-types")
def list_device_types(request: Request):
    session = get_session()
    try:
        types = session.query(DeviceType).options(joinedload(DeviceType.roles)).all()
        return templates.TemplateResponse(request, "device_types/list.html", {"device_types": types})
    finally:
        session.close()


@app.get("/device-types/{type_id}")
def show_device_type(request: Request, type_id: int):
    session = get_session()
    try:
        dtype = (
            session.query(DeviceType)
            .options(joinedload(DeviceType.roles), joinedload(DeviceType.knowledge_notes))
            .get(type_id)
        )
        rules = session.query(TriggerRule).filter_by(device_type_id=type_id).all()
        return templates.TemplateResponse(request, "device_types/detail.html", {"dtype": dtype, "rules": rules})
    finally:
        session.close()


@app.get("/devices")
def list_devices(request: Request):
    session = get_session()
    try:
        devices = session.query(Device).options(joinedload(Device.device_type)).all()
        return templates.TemplateResponse(request, "devices/list.html", {"devices": devices})
    finally:
        session.close()


@app.get("/devices/{device_id}")
def show_device(request: Request, device_id: int):
    session = get_session()
    try:
        device = (
            session.query(Device)
            .options(joinedload(Device.device_type).joinedload(DeviceType.roles), joinedload(Device.role_bindings))
            .filter(Device.id == device_id)
            .one()
        )
        bindings_by_role = {b.device_type_role_id: b for b in device.role_bindings}
        return templates.TemplateResponse(
            request, "devices/detail.html", {"device": device, "bindings_by_role": bindings_by_role}
        )
    finally:
        session.close()
