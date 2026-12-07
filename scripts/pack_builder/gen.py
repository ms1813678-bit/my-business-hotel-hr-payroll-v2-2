import sys; sys.path.insert(0,'/tmp')
from lib import *
import shutil, traceback
F=OUT/'files'; shutil.rmtree(F,ignore_errors=True); F.mkdir()
R=OUT/'review'; shutil.rmtree(R,ignore_errors=True); R.mkdir()
LN={"ar":"Arabic UI","en":"English UI","zh":"Chinese UI"}
cl={l:mk(l) for l in LN}
from sqlalchemy import select as _sel
from app.db import SessionLocal as _S
from app.models import AdvanceRequest as _AR
with _S() as _db: ADVANCE_ID=_db.execute(_sel(_AR.id).where(_AR.status=="approved").order_by(_AR.id)).scalars().first()
items=[]; fails=[]
def add(slug,title,ext,data):
    items.append(dict(slug=slug,title=title,ext=ext)); p=F/f"{slug}.{ext}"
    if isinstance(data,str): html2pdf(data,p); (F/f"{slug}.{ext}.html").rename(R/f"{slug}.html")
    else: p.write_bytes(data)
def tryit(slug,title,ext,fn):
    try:
        d=fn()
        if d is None: return
        add(slug,title,ext,d)
    except Exception as e:
        fails.append((slug,title,repr(e)[:300])); traceback.print_exc()
def get(c,u):
    r=c.get(u); assert r.status_code==200,(u,r.status_code,r.text[:200]); return r
def getb(c,u): return get(c,u).content
def gett(c,u): return get(c,u).text
def post(c,u,data,page):
    t=csrf(c.get(page)); r=c.post(u,data={"csrf_token":t,**data},follow_redirects=False); assert r.status_code==200,(u,r.status_code,r.text[:300]); return r
for l,n in LN.items():
    c=cl[l]
    for k,nm in (("leave","Leave request form"),("permission","Late arrival / early leave permission request form"),("overtime","Overtime request form")):
        tryit(f"{k}-blank-{l}",f"{nm}, blank, {n}","pdf",lambda:gett(c,f"/forms/{k}"))
        tryit(f"{k}-filled-{l}",f"{nm}, filled with demo data, {n}","pdf",lambda:gett(c,f"/forms/{k}?employee_id=1"))
    tryit(f"leave-fromdraft-{l}",f"Leave request form, filled from a draft leave record (balance before/after), {n}","pdf",lambda:gett(c,"/forms/leave?employee_id=1&leave_id=1"))
    tryit(f"advance-blank-{l}",f"Advance request form, blank, {n}","pdf",lambda:getb(c,"/advances/form.pdf"))
    tryit(f"advance-filled-{l}",f"Advance request form, filled with demo data, {n}","pdf",lambda:getb(c,f"/advances/{ADVANCE_ID}/form.pdf"))
    tryit(f"clearance-blank-{l}",f"Clearance form, blank, {n}","pdf",lambda:gett(c,"/forms/clearance/blank"))
    G=dict(date="2026-12-05",employee_name="Synthetic Employee",employee_name_latin="Synthetic Employee",job_title="Test Job",job_title_zh="",national_id="00000000000000",reason="resignation",reason_other="",advance_deduction="100",basic_salary="5000",amount_received="4900.50")
    tryit(f"clearance-filled-{l}",f"Clearance form, filled with demo data, {n}","pdf",lambda:post(c,"/forms/clearance/print",G,"/forms/clearance").text)
    tryit(f"receipt-print-{l}",f"Work-start receipt form, filled with demo data (print page), {n}","pdf",lambda:post(c,"/forms/receipt/print",dict(date="2026-12-05",employee_name="Synthetic Employee",job_title="Test Job",national_id="00000000000000",start_date="2026-12-10"),"/forms/receipt").text)
    tryit(f"experience-cert-{l}",f"Experience certificate, demo employee, {n}","pdf",lambda:post(c,"/forms/experience-certificate/issue",dict(employee_id="1",confirmed="yes"),"/forms/experience-certificate?employee_id=1").text)
    tryit(f"card-pdf-{l}",f"Employee card, PDF, {n}","pdf",lambda:getb(c,"/employees/1/card.pdf"))
    tryit(f"card-xlsx-{l}",f"Employee card, Excel, {n}","xlsx",lambda:getb(c,"/employees/1/card.xlsx"))
    tryit(f"job-application-{l}",f"Job application form, blank Word file, {n}","docx",lambda:getb(c,"/applications/blank.docx"))
    tryit(f"security-month-{l}",f"Security monthly schedule, Excel, {n}","xlsx",lambda:post(c,"/schedules/security-export",dict(month="2026-12"),"/schedules").content)
    for dn,did in (("Housekeeping",2),("Reception",1)):
        tryit(f"week-{dn.lower()}-{l}",f"Weekly schedule {dn}, Excel, {n}","xlsx",lambda:post(c,"/schedules/export",dict(month="2026-12",department_id=str(did),week_start="2026-12-05"),"/schedules").content)
    q="&".join(f"opt={i}" for i in range(1,12))
    tryit(f"monthly-pdf-{l}",f"Monthly report, all 11 options, PDF, {n}","pdf",lambda:getb(c,f"/reports/monthly.pdf?month=2026-10&{q}"))
    tryit(f"monthly-xlsx-{l}",f"Monthly report, all 11 options, Excel, {n}","xlsx",lambda:getb(c,f"/reports/monthly.xlsx?month=2026-10&{q}"))
    for t in ("comprehensive","payroll","attendance","advances","leave","staff_actions"):
        b=f"/reports/export.%s?start_date=2026-10-01&end_date=2026-10-31&report_type={t}"
        tryit(f"custom-{t}-pdf-{l}",f"Custom report ({t}), PDF, {n}","pdf",lambda:getb(c,b%"pdf"))
        tryit(f"custom-{t}-xlsx-{l}",f"Custom report ({t}), Excel, {n}","xlsx",lambda:getb(c,b%"xlsx"))
    tryit(f"salary-cert-blank-{l}",f"Salary breakdown certificate, blank, {n}","pdf",lambda:gett(c,"/forms/salary-certificate/blank"))
    tryit(f"payslip-pdf-{l}",f"Payslip, PDF, {n}","pdf",lambda:getb(c,"/payroll/runs/1/items/1/payslip.pdf"))
    tryit(f"payslip-xlsx-{l}",f"Payslip, Excel, {n}","xlsx",lambda:getb(c,"/payroll/runs/1/items/1/payslip.xlsx"))
    tryit(f"register-pdf-{l}",f"Payroll register, PDF, {n}","pdf",lambda:getb(c,"/payroll/runs/1/register.pdf"))
    tryit(f"register-xlsx-{l}",f"Payroll register, Excel, {n}","xlsx",lambda:getb(c,"/payroll/runs/1/register.xlsx"))
    tryit(f"receipt-docx-{l}",f"Work-start receipt, Word file from employee record, {n}","docx",lambda:getb(c,"/employees/1/work-start-receipt.docx"))
    tryit(f"clearance-docx-{l}",f"Clearance form, Word file, {n}","docx",lambda:post(c,"/forms/clearance/docx",G,"/forms/clearance").content)
json.dump(dict(items=items,fails=fails),open(OUT/'manifest.json','w'),ensure_ascii=False,indent=1)
print(len(items),"items;",len(fails),"fails")
for f in fails: print(f)
