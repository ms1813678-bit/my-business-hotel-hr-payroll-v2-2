import sys; sys.path.insert(0,'/tmp')
from datetime import date, datetime, timedelta
from decimal import Decimal
from app.db import SessionLocal
from app.models import AdvanceRequest, AdvanceInstallment, Employee, EmployeeServicePeriod
def last_day(d): return (d.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
with SessionLocal() as db:
    a=db.query(AdvanceRequest).filter_by(reason="Synthetic installment advance").first()
    if a is None:
        a=AdvanceRequest(employee_id=2,request_date=date(2026,12,2),payroll_month=date(2026,12,1),amount=Decimal("1000"),advance_type="installment",salary_basis=Decimal("7000"),reason="Synthetic installment advance",status="approved",created_by="pack-admin",approved_by="pack-admin",approved_at=datetime.utcnow(),ordinary_percent_snapshot=Decimal("50"),exceptional_percent_snapshot=Decimal("100"),cap_exception=False,window_exception=False)
        db.add(a); db.commit(); print("advance",a.id)
    for i,(m,amt) in enumerate([(date(2026,12,1),"333.34"),(date(2027,1,1),"333.33"),(date(2027,2,1),"333.33")],1):
        if db.query(AdvanceInstallment).filter_by(advance_request_id=a.id,installment_number=i).first(): continue
        db.add(AdvanceInstallment(advance_request_id=a.id,installment_number=i,amount=Decimal(amt),payroll_month=m,scheduled_payment_date=last_day(m),status="scheduled",created_at=datetime.utcnow()))
    db.commit(); print("installments",db.query(AdvanceInstallment).filter_by(advance_request_id=a.id).count())
with SessionLocal() as db:
    if not db.query(Employee).filter_by(code="MY-DEMO-0007").first():
        e=Employee(code="MY-DEMO-0007",full_name="ياسمين عادل فؤاد",full_name_latin="Yasmin Adel Fouad",national_id="29401010100077",department_id=2,position="عاملة خدمة غرف",position_en="Room Attendant",position_zh="客房服务员",hire_date=date(2025,6,1),birth_date=date(1994,9,9),status="active",basic_salary=Decimal("5800"),daily_hours=Decimal("8"),phone="01000000001")
        db.add(e); db.commit(); print("employee",e.id)
        db.add(EmployeeServicePeriod(employee_id=e.id,start_date=date(2025,6,1),end_date=date(2026,12,4),start_reason="Synthetic service period",end_reason="resignation")); db.commit()
