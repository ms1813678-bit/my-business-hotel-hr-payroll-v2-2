import sys; sys.path.insert(0,'/tmp')
from lib import *
M=json.load(open(OUT/'manifest.json')); F=OUT/'files'; R=OUT/'review'
LN={"ar":"Arabic UI","en":"English UI","zh":"Chinese UI"}
for l,n in LN.items():
    c=mk(l)
    t=c.get("/forms/salary-certificate?employee_id=1").text
    form=t[t.index('action="/forms/salary-certificate/issue"'):]
    d={m[0]:m[1] for m in re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"',form)}
    d.update(latin_name="Synthetic Employee",bank_ar="بنك تجريبي",bank_zh="示例银行 Demo Bank",confirmed="yes"); d.pop("csrf_token",None)
    for out,ext,title in (("print","pdf","print page"),("docx","docx","Word file")):
        r=c.post("/forms/salary-certificate/issue",data={"csrf_token":csrf(c.get("/forms/salary-certificate?employee_id=1")),**d,"output":out},follow_redirects=False)
        print(l,out,r.status_code)
        if r.status_code!=200: continue
        slug=f"salary-cert-filled-{out}-{l}"
        if out=="print": html2pdf(r.text,F/f"{slug}.pdf"); (F/f"{slug}.pdf.html").rename(R/f"{slug}.html")
        else: (F/f"{slug}.docx").write_bytes(r.content)
        M['items'].append(dict(slug=slug,title=f"Salary breakdown certificate, filled with demo data ({title}), {n}",ext=ext))
json.dump(M,open(OUT/'manifest.json','w'),ensure_ascii=False,indent=1)
