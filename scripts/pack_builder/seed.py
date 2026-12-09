import sys; sys.path.insert(0,'/tmp/repo')
from datetime import date
from decimal import Decimal
from app.db import SessionLocal
from app.models import *
from app.security import hash_password
import os
PW = os.environ.get("PACK_DEMO_PASSWORD")
if not PW:
    raise SystemExit("Set PACK_DEMO_PASSWORD to the demo-only password for the synthetic pack accounts; "
                     "it is never stored in this repository.")
with SessionLocal() as db:
    db.add(AdminAccount(username="pack-admin", password_hash=hash_password(PW), active=True, role="system_admin", display_name="Demo Admin"))
    db.add(AdminAccount(username="pack-finance", password_hash=hash_password(PW), active=True, role="finance", display_name="Demo Finance"))
    deps=[("Reception","Reception","前台"),("Housekeeping","Housekeeping","客房部"),("Security","Security","安保部"),("الصيانة","Maintenance","工程部")]
    for a,e,z in deps: db.add(Department(name=a,name_en=e,name_zh=z,active=True))
    db.flush()
    d={x.name_en:x.id for x in db.query(Department)}
    emps=[("أحمد محمد علي","Ahmed Mohamed Ali","موظف استقبال","Receptionist","前台接待员","Reception","28801010100011",6000),
      ("منى حسن إبراهيم","Mona Hassan Ibrahim","مشرفة خدمة الغرف","Housekeeping Supervisor","客房主管","Housekeeping","29001010100022",7000),
      ("خالد سعيد عمر","Khaled Saeed Omar","حارس أمن","Security Guard","保安员","Security","28501010100033",5500),
      ("سارة يوسف محمود","Sara Youssef Mahmoud","فني صيانة","Maintenance Technician","维修技术员","Maintenance","29201010100044",6500),
      ("عمر فاروق حسين","Omar Farouk Hussein","حارس أمن","Security Guard","保安员","Security","28701010100055",5500),
      ("ليلى كمال صالح","Laila Kamal Saleh","موظفة استقبال","Receptionist","前台接待员","Reception","29301010100066",6000)]
    for i,(n,l,p,pe,pz,dep,nid,sal) in enumerate(emps,1):
        e=Employee(code=f"MY-DEMO-{i:04d}",full_name=n,full_name_latin=l,national_id=nid,department_id=d[dep],position=p,position_en=pe,position_zh=pz,
                   hire_date=date(2024,3,1) if i%2 else date(2025,1,15),birth_date=date(1990,5,5),status="active",basic_salary=Decimal(sal),daily_hours=Decimal("8"),phone="01000000000")
        db.add(e); db.flush()
        db.add(EmployeeServicePeriod(employee_id=e.id,start_date=e.hire_date,end_date=None,start_reason="Synthetic service period"))
    db.query(EmployeeCodeCounter).filter_by(id=1).update({"last_number":6})
    db.commit()
