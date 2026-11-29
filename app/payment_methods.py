"""The four payment and receipt methods of the whole system (item 4).

Mo, 29 Nov 2026: 2:05:55 AM "WeChat", 2:06:05 AM "محفظه", 2:07:04 AM "ده عموما للصرف والاستقبال لكامل النظام", 2:07:22 AM "كدا اربع طرق" (four methods
for payment and receipt across the system); 2:24:16 AM "نعم" (wallet = mobile wallet only, the receipt side uses the same four); 2:09:26 AM "زي ما هو ما مراعاه ده
في اي مصطلحات" and 2:13:20 AM "تمام" (the WeChat label stays "WeChat" in Arabic; relayed by Main); 5:25:31 AM "1" (the mockup-payment-methods-four picture is approved).
The stored values and the English/Chinese names are WRITER DEFAULTS."""
PAYMENT_METHODS = ("cash", "bank_transfer", "wallet", "wechat")
PAYMENT_METHODS_SQL = ", ".join(f"'{m}'" for m in PAYMENT_METHODS)
METHOD_CHECK_SQL = f"method IN ({PAYMENT_METHODS_SQL})"
# Arabic UI text; the EN and ZH names come from the i18n catalog keyed by this text.
METHOD_LABELS_AR = {"cash": "نقدي", "bank_transfer": "تحويل بنكي", "wallet": "محفظة", "wechat": "WeChat"}


def method_label(method: str) -> str:
    return METHOD_LABELS_AR.get(method, method)
