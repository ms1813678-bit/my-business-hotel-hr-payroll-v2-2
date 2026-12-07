import json,fitz,os,subprocess
# The cover names the head the pack was built from, read from the repo: a literal goes stale
# the moment the head moves and would be a false claim on a page (Main, 7 Dec 2026).
HEAD=subprocess.run(['git','-C','/tmp/repo','rev-parse','--short','HEAD'],capture_output=True,text=True,check=True).stdout.strip()
M=json.load(open('/tmp/out/manifest.json'))['items']
by={m['slug']:m for m in M}
def path(m):
    s,e=m['slug'],m['ext']
    return f'/tmp/out/files/{s}.pdf' if e=='pdf' else f'/tmp/out/lo/{s}.pdf'
order=['leave-blank','leave-filled','leave-fromdraft','permission-blank','permission-filled','overtime-blank','overtime-filled','advance-blank','advance-filled','advance-installments','clearance-blank','clearance-filled','clearance-docx','receipt-print','receipt-docx','job-application','experience-cert','salary-cert-blank','salary-cert-filled-print','salary-cert-filled-docx','payslip-pdf','payslip-xlsx','card-pdf','card-xlsx','register-pdf','register-xlsx','monthly-pdf','monthly-xlsx']
for r in ('comprehensive','payroll','attendance','advances','leave','staff_actions'): order+= [f'custom-{r}-pdf',f'custom-{r}-xlsx']
order+=['security-month','week-reception','week-housekeeping']
doc=fitz.open(); toc=[]; seen=set(); rows=[]
for g in order:
    for l in ('ar','en','zh'):
        s=f'{g}-{l}'
        if s not in by: continue
        seen.add(s); m=by[s]; src=fitz.open(path(m)); start=len(doc)
        doc.insert_pdf(src); rows.append((m['title'],start+1,len(src)))
        toc.append([1,m['title'],start+1])
miss=[s for s in by if s not in seen]; print('not included',miss)
# cover page
cover=fitz.open(); 
n=len(rows); per=44; 
pages=[rows[i:i+per] for i in range(0,n,per)]
for pi,ch in enumerate(pages):
    p=cover.new_page(width=595,height=842)
    p.insert_text((40,50),"M.Y. Business Hotel - forms and reports pack",fontsize=15)
    if pi==0: p.insert_text((40,70),f"Head {HEAD}. Synthetic data. Page numbers include this index.",fontsize=9)
    y=95
    for t,pg,cnt in ch:
        p.insert_text((40,y),f"{t[:95]}",fontsize=8); p.insert_text((520,y),f"p.{pg+len(pages)}",fontsize=8); y+=17
off=len(cover)
final=fitz.open(); final.insert_pdf(cover); final.insert_pdf(doc)
final.set_toc([[l,t,p+off] for l,t,p in toc])
final.save('/tmp/out/pack.pdf',garbage=3,deflate=True)
print('pages',len(final),'docs',len(rows),round(os.path.getsize('/tmp/out/pack.pdf')/1048576,1),'MB')
json.dump(rows,open('/tmp/out/rows.json','w'))
