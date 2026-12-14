from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import secrets
from zoneinfo import ZoneInfo
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, engine, get_db
from app.models import Ticket, TicketEvent

ALGORITHM = "HS256"
STATUSES = {"pending", "accepted", "processing", "waiting", "resolved", "closed"}
STATUS_LABELS = {"pending":"待受理","accepted":"已受理","processing":"处理中","waiting":"等待反馈","resolved":"已解决","closed":"已关闭"}

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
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
    ticket = Ticket(**payload.model_dump(), ticket_no=ticket_no, query_token_hash=token_hash(query_token))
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

@app.post("/api/v1/admin/tickets/{ticket_id}/comments",status_code=201)
def admin_comment(ticket_id: int,payload: AdminComment,
                  admin: dict = Depends(require_admin),db: Session = Depends(get_db)):
    ticket=db.get(Ticket,ticket_id)
    if not ticket: raise HTTPException(status_code=404,detail="工单不存在")
    db.add(TicketEvent(ticket_id=ticket.id,actor=admin["sub"],content=payload.content,is_internal=payload.is_internal))
    db.commit(); db.refresh(ticket)
    return ticket_view(ticket,True)
