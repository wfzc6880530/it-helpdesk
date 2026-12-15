from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import secrets
from zoneinfo import ZoneInfo
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, engine, get_db
from app.models import Ticket, TicketEvent
from app.security import encrypt_secret, decrypt_secret

ALGORITHM = "HS256"
STATUSES = {"pending", "accepted", "processing", "waiting", "resolved", "closed"}
STATUS_LABELS = {"pending":"待受理","accepted":"已受理","processing":"处理中","waiting":"等待反馈","resolved":"已解决","closed":"已关闭"}

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    # Idempotent migration for fresh installs and existing PostgreSQL volumes.
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_password_encrypted TEXT"))
        conn.execute(text("ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_launch_token_hash VARCHAR(64)"))
        conn.execute(text("ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_launch_token_expires_at TIMESTAMPTZ"))
    yield

app = FastAPI(title="IT Helpdesk API", version="0.2.0", lifespan=lifespan)

class TicketCreate(BaseModel):
    reporter_name: str = Field(min_length=1, max_length=100)
    department_name: str | None = Field(default=None, max_length=100)
    contact: str | None = Field(default=None, max_length=100)
    category: Literal["电脑故障","网络问题","打印机","软件与账号","其他"]
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=5000)
    device_name: str | None = Field(default=None, max_length=120)
    device_ip: str | None = Field(default=None, max_length=45)
    device_username: str | None = Field(default=None, max_length=120)
    device_domain: str | None = Field(default=None, max_length=120)
    remote_access_consent: bool = False
    device_password: SecretStr | None = Field(default=None, min_length=1, max_length=256)
    operating_system: str | None = Field(default=None, max_length=80)
    priority: Literal["low","normal","high"] = "normal"

class TicketLookup(BaseModel):
    ticket_no: str = Field(min_length=5, max_length=32)
    query_token: str = Field(min_length=20, max_length=200)

class AdminLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)

class TicketUpdate(BaseModel):
    status: Literal["pending","accepted","processing","waiting","resolved","closed"]
    note: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False

class AdminComment(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    is_internal: bool = False

def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def ticket_view(ticket: Ticket, include_internal: bool = False) -> dict:
    events = [{"actor":e.actor,"content":e.content,"old_status":e.old_status,"new_status":e.new_status,
               "is_internal":e.is_internal,"created_at":e.created_at}
              for e in ticket.events if include_internal or not e.is_internal]
    return {"id":ticket.id,"ticket_no":ticket.ticket_no,"reporter_name":ticket.reporter_name,
            "department_name":ticket.department_name,"contact":ticket.contact,"category":ticket.category,
            "title":ticket.title,"description":ticket.description,"device_name":ticket.device_name,
            "device_ip":ticket.device_ip,"device_username":ticket.device_username,
            "device_domain":ticket.device_domain,"remote_access_consent":ticket.remote_access_consent,
            "remote_password_saved":bool(ticket.remote_password_encrypted),
            "operating_system":ticket.operating_system,"priority":ticket.priority,
            "status":ticket.status,"status_label":STATUS_LABELS.get(ticket.status,ticket.status),
            "created_at":ticket.created_at,"updated_at":ticket.updated_at,"events":events}

def require_admin(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="请先登录管理员账号")
    try:
        payload = jwt.decode(authorization[7:], settings.app_secret_key, algorithms=[ALGORITHM])
        if payload.get("role") != "admin": raise ValueError("role")
        return payload
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")

@app.get("/api/v1/health")
def health():
    try:
        with engine.connect() as conn: conn.execute(text("SELECT 1"))
        return {"status":"ok","database":"ok"}
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")

@app.post("/api/v1/tickets", status_code=201)
def create_ticket(payload: TicketCreate, request: Request, db: Session = Depends(get_db)):
    if payload.remote_access_consent:
        if not payload.device_ip or not payload.device_username or not payload.device_password:
            raise HTTPException(status_code=400, detail="申请远程协助必须填写设备 IP、Windows 用户名和密码")
        try:
            ipaddress.ip_address(payload.device_ip.strip())
        except ValueError:
            raise HTTPException(status_code=400, detail="设备 IP 地址格式不正确")
    elif payload.device_password:
        raise HTTPException(status_code=400, detail="未授权远程协助时不能提交 Windows 密码")
    query_token = secrets.token_urlsafe(32)

    # Nginx 覆盖 X-Real-IP 为真实访问端地址；后端不直接信任客户端传入的 X-Forwarded-For。
    raw_ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
    try:
        client_ip = str(ipaddress.ip_address(raw_ip.strip()))
    except ValueError:
        client_ip = "unknown"

    # 工单号格式：月日-上午/下午-提交端IP-三位序号。
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    period = "上午" if now.hour < 12 else "下午"
    ip_part = client_ip.replace(":", "_")
    prefix = f"{now:%m%d}-{period}-{ip_part}"

    # PostgreSQL 事务级 advisory lock，避免同一日期/时段/IP 并发提交产生重复序号。
    lock_key = int.from_bytes(hashlib.sha256(prefix.encode("utf-8")).digest()[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": lock_key})
    previous = db.query(Ticket.ticket_no).filter(Ticket.ticket_no.like(prefix + "-%")).all()
    sequence = max(
        (int(row[0].rsplit("-", 1)[-1]) for row in previous
         if row[0].rsplit("-", 1)[-1].isdigit()),
        default=0,
    ) + 1
    ticket_no = f"{prefix}-{sequence:03d}"
    if len(ticket_no) > 32:
        raise HTTPException(status_code=400, detail="当前访问端 IP 格式过长，暂不支持生成工单编号，请使用 IPv4 网络访问。")
    ticket_data = payload.model_dump(exclude={"device_password"})
    if payload.device_password:
        ticket_data["remote_password_encrypted"] = encrypt_secret(payload.device_password.get_secret_value())
    ticket = Ticket(**ticket_data, ticket_no=ticket_no, query_token_hash=token_hash(query_token))
    db.add(ticket); db.flush()
    db.add(TicketEvent(ticket_id=ticket.id, actor="系统", content="工单已提交，等待 IT 管理员受理。", new_status="pending"))
    db.commit(); db.refresh(ticket)
    return {"ticket_no":ticket.ticket_no,"query_token":query_token,"status":ticket.status,
            "status_label":STATUS_LABELS[ticket.status],"created_at":ticket.created_at}

@app.post("/api/v1/tickets/lookup")
def lookup_ticket(payload: TicketLookup, db: Session = Depends(get_db)):
    ticket = db.query(Ticket).filter(Ticket.ticket_no == payload.ticket_no.strip().upper()).first()
    if not ticket or not hmac.compare_digest(ticket.query_token_hash, token_hash(payload.query_token)):
        raise HTTPException(status_code=404, detail="工单编号或查询凭证不正确")
    return ticket_view(ticket)

@app.post("/api/v1/admin/login")
def admin_login(payload: AdminLogin):
    user_ok = hmac.compare_digest(payload.username.encode(), settings.admin_username.encode())
    pass_ok = hmac.compare_digest(payload.password.encode(), settings.admin_password.encode())
    if not (user_ok and pass_ok): raise HTTPException(status_code=401, detail="用户名或密码错误")
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub":settings.admin_username,"role":"admin","iat":now,
                        "exp":now+timedelta(hours=settings.token_expire_hours)},
                       settings.app_secret_key, algorithm=ALGORITHM)
    return {"access_token":token,"token_type":"bearer","username":settings.admin_username,
            "expires_in":settings.token_expire_hours*3600}

@app.get("/api/v1/admin/tickets")
def admin_list_tickets(status: str | None = Query(default=None), q: str | None = Query(default=None),
                       limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0),
                       admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    query = db.query(Ticket)
    if status and status in STATUSES: query = query.filter(Ticket.status == status)
    if q:
        term=f"%{q.strip()}%"
        query=query.filter(Ticket.ticket_no.ilike(term)|Ticket.title.ilike(term)|Ticket.reporter_name.ilike(term)|Ticket.device_ip.ilike(term)|Ticket.device_username.ilike(term))
    total=query.count(); rows=query.order_by(desc(Ticket.created_at)).offset(offset).limit(limit).all()
    return {"total":total,"items":[ticket_view(t,True) for t in rows]}

@app.get("/api/v1/admin/tickets/{ticket_id}")
def admin_ticket_detail(ticket_id: int, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    ticket=db.get(Ticket,ticket_id)
    if not ticket: raise HTTPException(status_code=404,detail="工单不存在")
    return ticket_view(ticket,True)

@app.patch("/api/v1/admin/tickets/{ticket_id}")
def admin_update_ticket(ticket_id: int, payload: TicketUpdate,
                        admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    ticket=db.get(Ticket,ticket_id)
    if not ticket: raise HTTPException(status_code=404,detail="工单不存在")
    old=ticket.status; ticket.status=payload.status
    db.add(TicketEvent(ticket_id=ticket.id,actor=admin["sub"],content=payload.note,
                       old_status=old,new_status=payload.status,is_internal=payload.is_internal))
    db.commit(); db.refresh(ticket)
    return ticket_view(ticket,True)


@app.post("/api/v1/admin/tickets/{ticket_id}/accept")
def accept_ticket(ticket_id: int, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.get(Ticket, ticket_id)
    if not ticket: raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.status != "pending":
        raise HTTPException(status_code=409, detail="只有待受理工单可以受理")
    ticket.status = "accepted"
    db.add(TicketEvent(ticket_id=ticket.id, actor=admin["sub"], content="管理员已受理工单。", old_status="pending", new_status="accepted", is_internal=False))
    db.commit(); db.refresh(ticket)
    return ticket_view(ticket, True)

@app.post("/api/v1/admin/tickets/{ticket_id}/remote-launch")
def create_remote_launch(ticket_id: int, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.get(Ticket, ticket_id)
    if not ticket: raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.status not in {"accepted", "processing"}:
        raise HTTPException(status_code=409, detail="请先受理工单，再启动远程桌面")
    if not ticket.remote_access_consent:
        raise HTTPException(status_code=403, detail="员工未授权远程协助")
    if not ticket.remote_password_encrypted or not ticket.device_ip or not ticket.device_username:
        raise HTTPException(status_code=409, detail="工单缺少远程连接凭据")
    launch_token = secrets.token_urlsafe(32)
    ticket.remote_launch_token_hash = token_hash(launch_token)
    ticket.remote_launch_token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=90)
    db.add(TicketEvent(ticket_id=ticket.id, actor=admin["sub"], content="管理员生成一次性远程桌面启动授权（90 秒有效）。", is_internal=True))
    db.commit()
    return {"ticket_id": ticket.id, "launch_token": launch_token, "expires_in": 90}

class RemoteLaunchExchange(BaseModel):
    launch_token: str = Field(min_length=30, max_length=200)

@app.post("/api/v1/remote/connect/{ticket_id}")
def exchange_remote_launch(ticket_id: int, payload: RemoteLaunchExchange, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).with_for_update().first()
    if not ticket: raise HTTPException(status_code=404, detail="工单不存在")
    now = datetime.now(timezone.utc)
    if not ticket.remote_launch_token_hash or not ticket.remote_launch_token_expires_at:
        raise HTTPException(status_code=401, detail="远程启动授权不存在或已使用")
    if ticket.remote_launch_token_expires_at < now or not hmac.compare_digest(ticket.remote_launch_token_hash, token_hash(payload.launch_token)):
        raise HTTPException(status_code=401, detail="远程启动授权无效或已过期")
    if ticket.status not in {"accepted", "processing"} or not ticket.remote_access_consent or not ticket.remote_password_encrypted:
        raise HTTPException(status_code=403, detail="工单状态、员工授权或密码状态不允许远程连接")
    ticket.remote_launch_token_hash = None
    ticket.remote_launch_token_expires_at = None
    result = {"device_ip": ticket.device_ip, "device_username": ticket.device_username,
              "device_domain": ticket.device_domain, "device_password": decrypt_secret(ticket.remote_password_encrypted)}
    db.add(TicketEvent(ticket_id=ticket.id, actor="远程桌面辅助程序", content="一次性凭据已兑换；管理员启动远程桌面。", is_internal=True))
    db.commit()
    return result

@app.delete("/api/v1/admin/tickets/{ticket_id}/remote-credential")
def delete_remote_credential(ticket_id: int, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.get(Ticket, ticket_id)
    if not ticket: raise HTTPException(status_code=404, detail="工单不存在")
    ticket.remote_password_encrypted = None
    ticket.remote_launch_token_hash = None
    ticket.remote_launch_token_expires_at = None
    db.add(TicketEvent(ticket_id=ticket.id, actor=admin["sub"], content="管理员手动删除了已保存的 Windows 登录密码。", is_internal=True))
    db.commit()
    return {"success": True, "password_saved": False}

@app.post("/api/v1/admin/tickets/{ticket_id}/comments",status_code=201)
def admin_comment(ticket_id: int,payload: AdminComment,
                  admin: dict = Depends(require_admin),db: Session = Depends(get_db)):
    ticket=db.get(Ticket,ticket_id)
    if not ticket: raise HTTPException(status_code=404,detail="工单不存在")
    db.add(TicketEvent(ticket_id=ticket.id,actor=admin["sub"],content=payload.content,is_internal=payload.is_internal))
    db.commit(); db.refresh(ticket)
    return ticket_view(ticket,True)
