"""Vendor-neutral machine registry and telemetry API.

No PLC driver is assumed. Connection status remains NOT_CONFIGURED until a
protocol adapter is installed and real communication is verified.
"""
from datetime import datetime, timedelta
from typing import Any
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc

from ..core.time_utils import utc_now
from ..database.models import Machine, MachineTelemetry, MachineConnectionLog
from ..database.session import session_scope
from .auth import get_current_user, require_roles

router = APIRouter(prefix="/api/machines", tags=["machines"], dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
PROTOCOLS = {"OPC_UA", "MODBUS_TCP", "MQTT", "HTTP_API", "NOT_CONFIGURED"}

class MachineInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = ""
    controller_make: str = ""
    controller_model: str = ""
    protocol: str = "NOT_CONFIGURED"
    endpoint: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

class TelemetryInput(BaseModel):
    parameter: str = Field(min_length=1, max_length=100)
    value: float
    unit: str = ""
    quality: str = "GOOD"
    source_timestamp: datetime | None = None

def machine_dict(m):
    status = m.status
    if status == "ONLINE" and (not m.last_communication_at or
       utc_now() - m.last_communication_at > timedelta(seconds=60)):
        status = "DISCONNECTED"

    endpoint = m.endpoint
    if endpoint:
        endpoint = re.sub(r"(://)[^/@\s]+@", r"\1[REDACTED]@", endpoint)

    return {"id":m.id,"name":m.name,"location":m.location,"controller_make":m.controller_make,
      "controller_model":m.controller_model,"protocol":m.protocol,"endpoint":endpoint,
      "config":{},"status":status,"last_communication_at":m.last_communication_at,
      "last_error":m.last_error,"is_active":m.is_active}

@router.get("")
def list_machines():
    with session_scope() as s:
        return [machine_dict(m) for m in s.query(Machine).order_by(Machine.id).all()]

@router.put("/{machine_id}", dependencies=[Depends(require_roles("ADMIN","SUPER_ADMIN"))])
def upsert_machine(machine_id: str, body: MachineInput, current=Depends(get_current_user)):
    if not machine_id.strip() or len(machine_id)>40: raise HTTPException(422,"Invalid Machine ID")
    if body.protocol not in PROTOCOLS: raise HTTPException(422,"Unsupported protocol")
    with session_scope() as s:
        m=s.get(Machine,machine_id)
        if not m:
            m=Machine(id=machine_id,name=body.name)
            s.add(m)
        for k,v in body.model_dump().items():
            if k == "config" and not v:
                continue
            if k == "endpoint" and v and "[REDACTED]" in v:
                continue
            setattr(m,k,v)
        m.status = "NOT_CONFIGURED" if body.protocol=="NOT_CONFIGURED" or not body.endpoint else "DISCONNECTED"
        m.last_error = "Protocol adapter and real controller details are not yet verified."
        s.add(MachineConnectionLog(machine_id=machine_id,level="INFO",event="CONFIG_SAVED",message="Machine profile saved; no connection was simulated."))
        s.flush()
        return machine_dict(m)

@router.post("/{machine_id}/test", dependencies=[Depends(require_roles("ADMIN","SUPER_ADMIN"))])
def test_machine(machine_id: str):
    with session_scope() as s:
        m=s.get(Machine,machine_id)
        if not m: raise HTTPException(404,"Machine not found")
        if not m.endpoint or m.protocol=="NOT_CONFIGURED":
            m.status="NOT_CONFIGURED"; m.last_error="Controller protocol and endpoint are required."
            s.add(MachineConnectionLog(machine_id=machine_id,level="WARNING",event="TEST_BLOCKED",message=m.last_error))
            return {"ok":False,"status":m.status,"message":m.last_error}
        m.status="DISCONNECTED"
        m.last_error=f"No {m.protocol} adapter is installed/configured yet. No connection was attempted."
        s.add(MachineConnectionLog(machine_id=machine_id,level="WARNING",event="ADAPTER_MISSING",message=m.last_error))
        return {"ok":False,"status":m.status,"message":m.last_error}

@router.get("/{machine_id}/telemetry")
def telemetry(machine_id: str, limit: int=100):
    with session_scope() as s:
        if not s.get(Machine,machine_id): raise HTTPException(404,"Machine not found")
        rows=s.query(MachineTelemetry).filter_by(machine_id=machine_id).order_by(desc(MachineTelemetry.received_at)).limit(min(max(limit,1),1000)).all()
        return [{"parameter":r.parameter,"value":r.value,"unit":r.unit,"quality":r.quality,"source_timestamp":r.source_timestamp,"received_at":r.received_at} for r in rows]

@router.post("/{machine_id}/telemetry", dependencies=[Depends(require_roles("ADMIN","SUPER_ADMIN"))])
def record_telemetry(machine_id: str, body: TelemetryInput):
    with session_scope() as s:
        m=s.get(Machine,machine_id)
        if not m: raise HTTPException(404,"Machine not found")
        telemetry_data = body.model_dump()
        telemetry_data["quality"] = "MANUAL"
        row=MachineTelemetry(machine_id=machine_id,**telemetry_data)
        s.add(row)
        s.add(MachineConnectionLog(machine_id=machine_id,level="INFO",event="MANUAL_TELEMETRY_RECORDED",message=f"{body.parameter} manually recorded; this does not verify PLC communication."))
        s.flush()
        return {"ok":True,"id":row.id,"received_at":row.received_at}

@router.get("/{machine_id}/logs")
def machine_logs(machine_id: str, limit: int=100):
    with session_scope() as s:
        if not s.get(Machine,machine_id): raise HTTPException(404,"Machine not found")
        rows=s.query(MachineConnectionLog).filter_by(machine_id=machine_id).order_by(desc(MachineConnectionLog.created_at)).limit(min(max(limit,1),500)).all()
        return [{"level":r.level,"event":r.event,"message":r.message,"created_at":r.created_at} for r in rows]

@router.get("/dashboard/summary")
def machine_summary():
    with session_scope() as s:
        machines=s.query(Machine).filter_by(is_active=True).all()
        items=[machine_dict(m) for m in machines]
        return {"total":len(items),"online":sum(m["status"]=="ONLINE" for m in items),
          "offline":sum(m["status"]=="DISCONNECTED" for m in items),
          "not_configured":sum(m["status"]=="NOT_CONFIGURED" for m in items),
          "machines":items}
