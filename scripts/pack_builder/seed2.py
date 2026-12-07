import sys; sys.path.insert(0,'/tmp'); sys.path.insert(0,'/tmp/repo/tests')
from lib import *
from datetime import date, datetime
from decimal import Decimal
from app.db import SessionLocal
from app.models import *
from helpers.month_fixture import seed_month_batches
from sqlalchemy import select
import conftest
with SessionLocal() as db:
    emps=db.scalars(select(Employee).order_by(Employee.id)).all()
    punches=[]
    for e in emps:
        for day in range(1,32):
            d=date(2026,10,day)
            if d.weekday()==4: continue
            if e.id==2 and day in (7,8): continue
            late = 20 if (e.id==1 and day in (5,12)) else 0
            punches.append((e.id,e.code,e.full_name,datetime(2026,10,day,8,late)))
    prog,fp=seed_month_batches(db,period_start=date(2026,10,1),period_end=date(2026,10,31),punches=punches,actor="pack-admin")
    for b in (prog,fp): b.status="approved"
    m=db.scalar(select(AttendanceMonth).where(AttendanceMonth.period_start==date(2026,10,1)))
    m.status='approved'; m.approved_by='pack-admin'; m.approved_at=datetime.utcnow(); m.approval_reason='Synthetic approved attendance'
    lt=db.scalar(select(LeaveType).where(LeaveType.code=="annual"))
    db.add(LeaveRecord(employee_id=1,leave_type_id=lt.id,start_date=date(2026,12,20),end_date=date(2026,12,22),calendar_days=3,charged_days=Decimal("3"),reason="Synthetic leave",status="draft",created_by="pack-admin"))
    db.add(AdvanceRequest(employee_id=1,request_date=date(2026,12,1),payroll_month=date(2026,12,1),amount=Decimal("1500"),advance_type="regular",salary_basis=Decimal("6000"),reason="Synthetic advance",status="approved",created_by="pack-admin",approved_by="pack-admin",approved_at=datetime.utcnow(),ordinary_percent_snapshot=Decimal("50"),exceptional_percent_snapshot=Decimal("100"),cap_exception=False,window_exception=False))
    db.commit()
    conftest.seed_department_files_for_month(db, date(2026,10,1), date(2026,10,31)); db.commit()
c=mk("ar")
tok=csrf(c.get("/payroll"))
r=c.post("/payroll",data={"csrf_token":tok,"year":2026,"month":10},follow_redirects=False); print(r.status_code,r.headers.get('location'))
def post(c,path):
    t=csrf(c.get('/payroll/runs/1')); r=c.post(path,data={'csrf_token':t},follow_redirects=False); print(path,r.status_code,r.headers.get('location'))
post(c,'/payroll/runs/1/approve'); post(c,'/payroll/runs/1/send-to-finance')
f=mk('ar',user='pack-finance'); post(f,'/payroll/runs/1/register-approve')
