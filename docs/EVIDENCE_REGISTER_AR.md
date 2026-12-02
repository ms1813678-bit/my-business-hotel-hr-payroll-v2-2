# سجل الأدلة الثابت، 28 نوفمبر 2026 20:45

القاعدة (قراءة الكاتب، ليست من كلام Mo، لرسالته الصوتية 28 نوف 20:26:36 "اظبط كده معايا عشان منقعدش نعيد في الشغل كل مرة"): البند الفرعي المسجل هنا بدرجة 1 لا يُعاد فتحه ولا يُعاد التحقق منه إلا إذا فشل أحد اختباراته المسماة في CI أو في تشغيل. درجة 0.5 تعني كودًا واختبارات ناجحة بلا سجل مراجعة أو بلا تجربة حقيقية. الدرجة حد أدنى متحقق منه، وليست قبولًا من Mo ولا تجربة جهاز الفندق.

تعريف الأدلة: R-sha = مراجعة مستقلة CLEAR مسجلة في نص الـcommit مع sha الفرق. "عنوان فقط" = كلمة "reviewed" في عنوان الـcommit قبل 27 نوفمبر 07:27 ولا يوجد sha فرق؛ ليست مراجعة مستقلة موثقة بالبايتات. "أكّد المراجع 1" = أعاد المراجع 1 تشغيل الاختبارات المسماة على 530f0ed ووافق (فحص 28 نوف 20:49، عبر Main)، وليس CLEAR على البايتات. التشغيل: 28 نوف 2026 على ui-overhaul عند 530f0ed، لينكس، بايثون 3.11، PostgreSQL 16، بيانات اختبار فقط. نتيجة CI على ويندوز: آخر تشغيل أخضر كامل 30e4401 (من فحص المراجع لواجهة Actions)؛ تشغيلات ما بعد d657b20 حمراء على اختبار واحد (test_golden_matrix_unchanged) أُصلح في b7729d8 وينتظر نتيجته.

الأرقام والحروف للبنود 1-8 و10 هي من السجل المركزي (26 نوفمبر)، وليست من Mo. حروف 4ج و8ث و9 و11 من الكاتب.

## قرار Mo: إلغاء الموبايل نهائيًا
- كلام Mo (رسالة واتساب 28 نوف 20:37:08، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVCRDMzMjI4RDNERjBERTM0MjZCQTNFRDZBNUQ4RUUA): "الغي الموبايل نهائيا".
- أثره (قراءة الكاتب): يُحذف البند 7 كله (7أ دخول الموبايل المشفّر، 7ب منع الدخول من خارج الشبكة، 7ت تجهيز نقاط الاتصال) من القائمة ومن النسبة العامة. لا كود لموبايل على ui-overhaul (ثبت في إعادة التحقق 20:19). لا شيء في خطط المزامنة يعتمد على الموبايل: SYNC_DESIGN.md وapp/sync_*.py لا يذكران جهاز موبايل (الأجهزة الثلاثة حواسيب). مراجع الموبايل المتبقية نصوص توثيق فقط: docs/PROJECT_SPEC.md (سطر 71 "لا حضور موبايل")، docs/PROJECT_HANDOFF.md (سطر 47 و58)، docs/WINDOWS_INSTALL.md (سطر 38)، وبنود الموبايل 4 في PROJECT_DECISIONS_NOTEBOOK_AR.md (C2 "موبايل من داخل شبكة الفندق" سطر 47، وسطر 174-175). تُنقل لاحقًا إلى فرع «مهملات» بلا حذف عند أمر Main؛ لم يُنقل شيء الآن. تجهيزات شهادة سطح المكتب المحلية في مهملات تخص سطح المكتب وليست الموبايل.
- ما سبق عن الشاشات الصغيرة (عرض الجدول على عرض الهاتف في الصفحات) ليس إلغاءً لتجاوب الصفحات؛ لم يقل Mo ذلك.

## قرارات مسجلة
- قفل الدخول: 3 محاولات فاشلة لكل حساب تقفل ساعة (Mo، رسالة صوتية 26 نوف 19:12:40، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVBNjVDRERBMTRGRUJEOERBMkI1NzBGNjVGOTk3MEUA). يحل محل "محاولتين وساعتين" في سطري 316 و387 من دفتر القرارات (أُضيف إليهما تنبيه الاستبدال).
- D8، قرار Mo (1 ديسمبر 2026، 19:48، «1»، نقله Main): عداد المرضي يجمع أيام S من سجل الشهر الشهري مع أيام الإجازة المرضية المدخلة عبر البرنامج (LeaveRecords)، بلا تكرار لنفس اليوم (خصم بالتاريخ). الكود الحالي مطابق (app/leave_sick_counter_view.py:9 و47-56) ولا تغيير مطلوب. النص القديم (قرار مفتوح) محفوظ في docs/مهملات/SUPERSEDED_RULES_AR.md.

- 3أ، قرار Mo (رسالة واتساب 28 نوف 20:43:53، ردّه "2"، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTU2N0MwMkRDQjI3MThDODQxNjA4QTNEQjE4NDM1NjgA، على سؤال المنسق؛ تفاصيل الخيارات من نقل المنسق): الخيار 2: يُعلَّم اليوم المطابق على الشاشة، بلا ساعات وبلا أثر على الرواتب، ويعتمده HR بنقرة واحدة. الخيار 3 مؤجل حتى عقد الورديات وتجربة بملفات حقيقية. لم يُنفَّذ بعد؛ البند 3أ يبقى 0.5.

## البند 2: الإجازات والأرصدة (10 من 10)
| الحرف | الدرجة | الـcommit | الاختبارات (نجحت 28 نوف) | المراجعة |
|---|---|---|---|---|
| 2أ الرصيد الافتتاحي | 1 | 3fdd47e | في تشغيل 182 المالي (انظر 2ب) | عنوان فقط |
| 2ب الرصيد المرحّل والصرف | 1 | 01975f7، 3b10403 | مجموعة carry/consumption المالية | عنوان فقط |
| 2ت قرار التصفير | 1 (أكّد المراجع 1) | e60b73f | 40 نجحت: test_leave_zero_decision، test_zero_decision_http_pg، test_zero_independent_review، test_annual_zero_retry_after_growth_independent، test_zero_ui_owner_adversarial، test_zero_expiry_downgrade_pg، test_zero_expiry_races_pg | عنوان فقط |
| 2ج الرصيد المنتهي | 1 | e60b73f | 27 نجحت: test_leave_carry_expiry (14)، test_carry_expiry_http_pg (6)، test_l8_expiry_adversarial (7) | عنوان فقط |
| 2د السنة الثانية | 1 | ad31673، b51ec0a وما بينهما | test_l8_year2_composition، test_l8_year2_below_half_composition | عنوان فقط |
| 2ح الصرف النقدي | 1 | d4ef3d8 | test_leave_cash_math، test_leave_cash_out، test_l8_cash_out_owner_rules، test_l8_cash_out_adversarial | R-sha |
| 2خ القفل والتصحيح وإعادة الفتح والشرائح | 0.5 (صُحّح بعد فحص المراجع 1: تغيير الشرائح معاينة فقط ولا شيء يطبقه على الأرصدة؛ قاعدة Mo 28 نوف 18:32:42 "تسري من العام 2027 و2026 كما هي" غير منفّذة) | 5083b8e، a124945، 096f2e5، 37bcd90، 948e70e | 44 نجحت: test_l8_month_correction_pg، test_l8_month_correction_boundary_pg، test_reopen_removed، test_leave_policy_impact، test_leave_recalculation_preview، test_leave_tier_preview، test_leave_policy_impact_recalculation | R-sha |
| 2ذ الربط بالراتب دون تكرار | 1 | a4453e5 | test_l8_leave_cash_payslip_line_pg وسلسلة a4453e5 | R-sha |
| 2ر إعادة ربط الإثباتات بعد الاسترجاع | 1 (أكّد المراجع 1) | e60b73f | 28 نجحت: test_opening_rebind_http_pg، test_rebind_owner_adversarial، test_rebind_replay_fix_owner، test_restore_epoch_rebind، test_restore_rebind_0080_downgrade_pg | عنوان فقط |
| 2ز سنة المرضي والعداد | 1 | 3f74000 | test_leave_sick_counter_column؛ مصدر السنة: رسالة Mo الصوتية 26 نوف 10:36:04 (سنة ميلادية 1 يناير إلى 31 ديسمبر) ثم 10:36:22 | R-sha |

## قرار Mo: سلوك إغلاق نافذة البرنامج
- كلام Mo (واتساب 28 نوف 20:49:56، "موافق"، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTU1QzQ3MjM3RjgxNDU1QkE1NUQ3NzUzMzUzREM2RDEA. هو ردّ مقتبس (reply_to) على رسالة Main 20:49:11 التي أوصت بالخيار 2 بعد ملاحظة Mo عن الذاكرة (RAM) على لابتوب الفندق الواحد حاليًا، فهو جواب واضح على الخيار 2 (تحقق المراجع 1 من هدف الاقتباس). "موافق" أخرى لـMo في 20:50:31 رد منفصل على رسالة "4 زملاء لكل نوع" وليست هذا القرار): الخيار 2: إغلاق نافذة البرنامج يوقف البرنامج كليًا. التحويل إلى "يستمر في الخلفية" مخطط عند وصول الأجهزة الأخرى (بعد 1 إلى 4 أشهر). يبقى الكود سهل التبديل. هذا قرار Mo (قرار 2 من 10). يخص 1أ. حالة الكود عند 530f0ed (قراءة app/launcher.py): غير مطابق بعد. المشغّل يشغّل الخادم (uvicorn) في الخلفية تحت pythonw بلا نافذة ويفتح المتصفح، وإغلاق نافذة المتصفح لا يوقف الخادم؛ لا يتوقف إلا بزر/سكربت الإيقاف (stop.ps1) أو إنهاء العملية. تعديل الإغلاق = إيقاف عند وكيل البند 1 (diff v2) وغير مدفوع؛ يُسجَّل في السجل مطبّقًا فقط بعد دفعه بمراجعة CLEAR وتجربة.

## البند 1: المشغّل والمثبّت (إضافة 20:46)
- 1أ يبقى 0.5. دليل جديد (طلب Main 20:44): فحص المشغّل على ويندوز، workflow windows-launcher-probe.yml، آخر تشغيل ناجح run 45889838147 على b8d3daf (26 نوف 20:16 UTC)، مشغّل windows-2025 متخلص منه وليس جهاز الفندق. بنوده الناجحة (CORE): pythonw.exe موجود؛ لا شيء يستمع بعد رفض المجلد الخطأ؛ /health يعيد 200 مع قاعدة مؤقتة؛ المشغّل يخدم على 127.0.0.1:8000؛ سجل مكتوب تحت var؛ stop.ps1 أنهى العملية؛ المنفذ أُغلق بعد الإيقاف. ملاحظة OBSERVE: رفض المجلد الخطأ لم يخرج خلال 20 ثانية (نافذة رسالة تنتظر) فقُتل. لم تتغير app/launcher.py ولا stop.ps1 ولا الفحص بعد b8d3daf (تغيّر المثبّت فقط في bdd8bce). التشغيل السابق d2b53e9 فشل (run 45886513488) وأصلحه b8d3daf. لا سجل مراجعة مستقلة للـcommits d2b53e9 وb8d3daf، ولم تُفحص الأيقونة بصريًا ولا المثبّت (1ت). لذلك 0.5؛ يصير 1 بمراجعة مستقلة لهذه البايتات. سطر "1ب لا اختبار إيقاف" القديم في إعادة التحقق 20:19 كان خطأ في الحرف: الإيقاف جزء من 1أ لا 1ب (1ب هو عزل قراءة ملف البصمة).

## البند 3: الحضور
- 3أ 0.5 مقارنة ملف القسم مع البصمة للمراجعة فقط (30e4401 R-sha).
- 3ب 0.5 ربط الموظف/القسم ومنع تكرار الرفع: 363389f؛ 101 نجحت مع 3ت (test_department_fingerprint_review، test_department_workbook، test_department_workbook_tiers، test_department_manifest، test_attendance_upload_race_pg). لا سجل مراجعة وجد.
- 3ت 0.5 الورديات 8/12: test_shift_8_12_extra، test_shift_matching، test_shift_day_http، test_shift_evidence_preview. لا سجل مراجعة وجد.
- 3ج 1 (أكّد المراجع 1؛ المراجعة عنوان فقط) الإضافي ومقارنته بالحضور: 47a96c9 (عنوان فقط)، d9140fb، 72d1d59؛ 128 نجحت: test_overtime_day_award، test_overtime_day_concurrency، test_overtime_day_routes، test_overtime_day_source، test_overtime_policy_preview، test_overtime_production_basis، test_overtime_review_routes، test_overtime_vs_attendance_extra، test_g3_overtime_duplicate_attendance_pg.
- 3د 0 يحتاج ملفات Mo الحقيقية.

## البند 4: الرواتب
- 4أ 1 و4ب 1 و4ت 0.5 (071ab49 R-sha؛ ملفات test_g4_item4_*؛ تقسيم 4ت من Main) و4ج 0 (استثناء فترة 15-22، لم يبدأ).

## البند 5: الأمان والنسخ
- 5أ 0.5 الصلاحيات (صُحّح بعد فحص المراجع 1: أرقام 181+27 تخص 5ب): test_role_matrix_static (11)، test_roles، test_sessions، test_leave_operator_permissions؛ cd7088c، b7729d8 (R-sha). 
- 5ب 1 (CI ويندوز فقط، ليس جاهزًا للفندق؛ أكّد المراجع 1) النسخ المشفّرة والاسترجاع: 181 نجحت في 19 ملفًا (test_backup_*، test_restore_*، test_recovery_restore_gate، test_backup_tasks_run_with_limited_rights) + 27 (test_csrf، test_login_concurrency_pg، test_account_roles_downgrade_guard_pg، test_g5t_restore_security_real_pg، test_restore_rebind_0080_downgrade_pg)؛ 4ade1b7، d712c92، bc74a88 (مراجعة مستقلة في نص الـcommit)، 50b91d9 وa969052 (مهام النسخ على ويندوز).
- 5ت 0.5 (سياسة موافقة حسابات الأرشيف غير محسومة).
- 5ج 1 (صُحّح 28 نوف 23:35) تنبيهات تليجرام: test_telegram_alerts، test_telegram_reauth. البوت الحقيقي موجود، وقال Mo (واتساب 23:34:45، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVFMjFGMzc5RDQ3OTk5QTg1MUJDNjQ5M0Q4Njc2RDUA) إنه يسجل كل محاولات الدخول وإنه وصلته عليه تجربة منا. لا يزال غير متحقق: إرسال التطبيق إلى البوت على لابتوب الفندق ببيانات حقيقية (بعد تجربة الفندق، خارج النسبة). كانت 0.5 بصيغة "لم يُجرَّب بوت حقيقي" وهي خاطئة.

## البند 6: المزامنة (المراحل 2-4 موقوفة مؤقتًا بحسب فهم Main لرسالة Mo 19:36:52، وهي سؤال لا أمر)
- كلام Mo 28 نوف 19:36:52 (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVFRDA0RTYzRjVCMDQ1OTdEOUEyOEJGRTZDNkRCN0MA): "ادام مفيش قرار راي نوقف اي شغل ونققل بند 2 بالكامل لانه تقري للانهاء شوف ده هينفع ولا لاء". هو سؤال: هل يُوقف الشغل الآخر ويُنقل الجهد إلى البند 2 لأنه قريب الإنهاء. اعتبر Main ذلك إيقافًا مؤقتًا لمراحل المزامنة 2-4. لا أمر صريح بالإيقاف من Mo.
- كل حرف 0.5 لقطع نقية غير موصولة، اختباراتها (800 نجحت في 16 ملفًا sync): 6أ test_sync_conflict_decisions(_pg) (0939ef3 R-sha)؛ 6ب test_sync_change_log، test_sync_stage1_status (c8416ba، d657b20 R-sha)؛ 6ت test_sync_executor_pg، test_sync_executor_state_pg (243555d، d144475 R-sha)؛ 6ج test_sync_device_export، test_sync_apply، test_sync_visibility (833597d، a0535e4، ce47563)؛ 6د test_sync_randomized، harness dddc7d6 وCI sync-multi-instance.

## البند 8: التقارير
- 8أ 0.5: 212 نجحت (test_monthly_report، test_monthly_date_bounds، test_monthly_leave_choices، test_report_builder، test_reports، test_report_period_department، test_g8a_monthly_boundary_oracle)؛ 412e0f4، ebb3b76، 7c1996c (R-sha). مفتوح لدى Mo: ثلاثة أسس.
- 8ب 0.5: 68 نجحت (test_ai_local_config، test_ai_local_only، test_g8b_ai_local_only_proof، test_ai_gateway، test_ai_assistant)؛ لا نموذج محلي فعلي.
- 8ت 0.5: 106 نجحت (test_i18n، test_i18n_template_language_purity، test_language_routes، test_terminology_batch2، test_settings_hub، test_report_language_purity_separator)؛ 98b8d38، cb4a5eb (R-sha).
- 8ج 0. 8ث 0 (لم يبدأ).

## البند 10
- 10ذ 1 (أكّد المراجع 1) خطوات الإدخال بأثر رجعي: 1166179، 37bcd90، 2a0e320، 948e70e، c068ab7 (R-sha)؛ 99 نجحت (test_salary_change_closed_month، test_g4_payroll_block_later_month، test_l8_month_correction_boundary_pg، test_g8a_monthly_boundary_oracle، test_leave_late_year_*، test_synthetic_month_cycle).
- 10ح 0.5 (c624553 نقل مجسّات ويندوز إلى «مهملات» بلا حذف).
- 10أ 0.5 و10ب 0.5 و10ت 0.5 (test_backup_interruption وtest_restore_interruption ناجحان، انقطاع العمليات غير مغطى) و10د 0.5 و10ج 0 و10خ 0.
- اختبارات test_leave_synthetic_transition وtest_synthetic_month_cycle محكومة بمتغير وقاعدة بيانات اسمها synthetic_leave_*؛ تعمل في CI عبر scripts/run_ci_suite.py ولا تُحسب إخفاقًا عند تشغيلها خارجه.

## الحصيلة (v3c، بعد تصحيحات المراجع 1)
بعد حذف البند 7: 51 بندًا فرعيًا (البند 11 بوزن واحد). الدرجات: 1 → 0.5، 2 → 9.5، 3 → 2.5، 4 → 2.5، 5 → 3.0، 6 → 2.5، 8 → 1.5، 9 → 0، 10 → 3.5، 11 → 0. المجموع 25.5 من 51 = 50% (بعد تصحيح 5ج؛ كان 25.0 = 49%). حد أدنى ومقترح؛ الرسمي المعلن لـMo يبقى حتى يعلنه Main، ومرهون بنتيجة CI الحالية. إن صارت 1أ = 1 بمراجعة المشغّل: 26.0 من 51 = 51%.
لم يتحقق منها المراجع 1 في الفحص الأولي (تبقى بدرجاتها أعلاه دون تأكيده): 2أ و2ب (استهلاك الرصيد المرحّل)، وتخطيط أسطر 4أ و4ب، و6د (harness المحاكاة متعددة النسخ). 8ب: يوجد فرق مراجَع CLEAR من المراجع 4 (22 اختبارًا) لكنه غير مدفوع بعد، فتبقى 8ب 0.5 حتى يُدفع.

## قرار Mo: شكل طباعة نماذج البند 9
- كلام Mo (واتساب 28 نوف 20:55:25، wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVERDJCNDAzNDMzNDI3NTFERUY1MzY4Mjc1QUQzQTYA، ردًا على نموذج الخيار 1 الذي عرضه المنسق 20:53:47): "هي دي بس ده مش اخلاء الطرف الل انا بعته" أي أن الشكل المعروض هو المطلوب لكنه ليس نموذج إخلاء الطرف الذي أرسله. ثم 20:59:06 (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTU2NENCMDVBMjY0RDY3NzhFMEZBRUFEMkJDMTgwMjQA): "وفي وش تاني للورقه هتلاقيه في الملف اللي بعته هو صيني" أي: للورقة وجه آخر صيني في ملفه.
- قراءة Main (نقل منه، ليست من كلام Mo): ورقة واحدة مزدوجة الوجهين، العربية في الأمام والصينية في الخلف كما في عينته. القرار مسجل لتخطيط الطباعة فقط؛ لا يغيّر أن البند 9 لم يُفتح رسميًا ولا يُنسب إليه إقرار أوسع. ملف التنفيذ (item 9 forms engine v3) حاز CLEAR من المراجع 4 ولم يُدفع بعد.
