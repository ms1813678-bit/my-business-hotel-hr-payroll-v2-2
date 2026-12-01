"""Approved Arabic / English / Chinese terms (list approved by Mo, 1 Dec 2026).

Shared by the one-time backfill script and by the form suggestion service, so both agree.
Each value is (English, Chinese).
"""
from __future__ import annotations

DEPARTMENTS = {
    "الاستقبال": ("Reception", "前台"),
    "الحسابات": ("Accounts", "财务"),
    "الموارد البشرية": ("Human Resources", "人力资源"),
    "الإشراف الداخلي (الهاوس كيبينج)": ("Housekeeping", "客房部"),
    "المطعم": ("Restaurant", "餐厅"),
    "المطبخ": ("Kitchen", "厨房"),
    "الصيانة": ("Maintenance", "工程维修"),
    "الأمن": ("Security", "安保"),
    "المشتريات": ("Purchasing", "采购"),
}
TITLES = {
    "موظف استقبال": ("Receptionist", "前台接待员"),
    "محاسبة": ("Accountant", "会计"),
    "محاسب": ("Accountant", "会计"),
    "مشرف وردية": ("Shift Supervisor", "班次主管"),
    "مدير الموارد البشرية": ("HR Manager", "人力资源经理"),
    "مدير مالي": ("Finance Manager", "财务经理"),
    "مدير عام": ("General Manager", "总经理"),
    "عامل نظافة": ("Cleaner", "清洁员"),
    "عامل صيانة": ("Maintenance Technician", "维修技工"),
    "فرد أمن": ("Security Guard", "保安"),
    "طاهٍ": ("Cook", "厨师"),
    "ويتر": ("Waiter", "服务员"),
    "نادل": ("Waiter", "服务员"),
}

# When several Arabic titles share one English/Chinese text, the reverse lookup (EN/ZH -> AR) suggests
# the standard masculine / formal Arabic title. The forward lookup (AR -> EN/ZH) still knows every variant.
PREFERRED_AR = ("محاسب", "نادل")
