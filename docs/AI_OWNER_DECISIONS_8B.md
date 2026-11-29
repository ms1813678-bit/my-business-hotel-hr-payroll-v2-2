# Item 8ب: owner decisions applied to the local assistant

Both decisions were given by the owner (Mo Husny) as WhatsApp replies on 29 Nov 2026 to numbered questions sent to him (question 8 and question 9 of that list; the replies are in the user channel at 09:09:10 and 09:09:46).

## Chinese commands need an extra confirmation (reply "3" to question 8, 09:09:10)
Question was how to treat Chinese phrases such as "批准前请审核工资单" that the assistant could read as an approval.
Question 8 option 3 was "نطلب تأكيد إضافي لأي أمر بالصيني" (ask for an extra confirmation for any Chinese command). Owner chose option 3: "ask for an extra confirmation for ANY approval-type command in Chinese" (not a
phrase-specific rule).

Implemented in `app/ai_gateway.py` (`zh_confirmation_required`, `approve_command(..., zh_confirmed=)`):
- "In Chinese" means the UI language is Chinese, or the stored question contains Chinese characters.
- Approval is refused, the request stays pending, nothing runs, until the final-confirmation form is sent with an
  extra checkbox (`zh_confirmed=confirmed`). The review screen shows that checkbox only for Chinese commands.
- Arabic and English commands behave as before (review receipt, snapshot and the other gates are unchanged).
- The gate is in the gateway, so it applies to every approval route, not only the page.
- Tests: tests/test_g8b_zh_confirmation_pg.py. Two older zh tests (test_ai_dispatch_http_pg,
  test_ai_error_http_pg) now send the extra confirmation.

## Short English/Chinese lookups (reply "1" to question 9, 09:09:46)
Owner chose to add the short phrasings, for example "employee MY-0001" and "查看员工 MY-0001", as a small safe addition.

Implemented in `app/ai_hr_queries.py` (`_is_short_employee_lookup`): needs a concrete employee code and an employee
word, and no other subject in the sentence (payroll, advance, attendance, leave, bonus, approve, add, delete and
similar words keep their old routing). Role gate, hidden incomplete employees and language purity are tested in
tests/test_g8b_short_phrasings_pg.py.
