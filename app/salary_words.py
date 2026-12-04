"""Suggested currency words, always reviewable before certificate issue."""
from decimal import Decimal

_ONES = ('صفر','واحد','اثنان','ثلاثة','أربعة','خمسة','ستة','سبعة','ثمانية','تسعة','عشرة','أحد عشر','اثنا عشر','ثلاثة عشر','أربعة عشر','خمسة عشر','ستة عشر','سبعة عشر','ثمانية عشر','تسعة عشر')
_TENS = ('','','عشرون','ثلاثون','أربعون','خمسون','ستون','سبعون','ثمانون','تسعون')
_HUNDREDS = ('','مائة','مائتان','ثلاثمائة','أربعمائة','خمسمائة','ستمائة','سبعمائة','ثمانمائة','تسعمائة')


def _ar_small(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return (_ONES[n % 10] + ' و' if n % 10 else '') + _TENS[n // 10]
    return _HUNDREDS[n // 100] + (' و' + _ar_small(n % 100) if n % 100 else '')


def _ar(n):
    if n < 1000:
        return _ar_small(n)
    for unit, singular, dual, plural in ((10**9,'مليار','ملياران','مليارات'), (10**6,'مليون','مليونان','ملايين'), (1000,'ألف','ألفان','آلاف')):
        if n >= unit:
            count, rest = divmod(n, unit)
            group = singular if count == 1 else dual if count == 2 else _ar_small(count) + ' ' + (plural if count <= 10 else singular)
            return group + (' و' + _ar(rest) if rest else '')


_CN = '零壹贰叁肆伍陆柒捌玖'


def _zh_small(n):
    result, zero = '', False
    for divisor, unit in ((1000,'仟'),(100,'佰'),(10,'拾'),(1,'')):
        digit, n = divmod(n, divisor)
        if digit:
            result += ('零' if zero else '') + _CN[digit] + unit
            zero = False
        elif result and n:
            zero = True
    return result


def _zh(n):
    if not n:
        return '零'
    result = ''
    for divisor, unit in ((10**8,'亿'),(10**4,'万'),(1,'')):
        group, n = divmod(n, divisor)
        if group:
            if result and group < 1000 and not result.endswith('零'):
                result += '零'
            result += _zh_small(group) + unit
        elif result and n and not result.endswith('零'):
            result += '零'
    return result


def currency_words(amount):
    amount = Decimal(amount)
    if not amount.is_finite() or amount < 0 or amount > Decimal('9999999999.99') or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Exact nonnegative currency amount required.')
    pounds, cents = divmod(int(amount * 100), 100)
    ar = _ar(pounds) + ' جنيه مصري'
    if cents:
        ar += ' و' + _ar(cents) + ' قرش'
    ar += ' لا غير'
    zh = _zh(pounds) + '埃及镑'
    if cents:
        zh += _zh(cents) + '皮阿斯特'
    else:
        zh += '整'
    return ar, zh


_EN_ONES = ('Zero','One','Two','Three','Four','Five','Six','Seven','Eight','Nine','Ten','Eleven','Twelve',
            'Thirteen','Fourteen','Fifteen','Sixteen','Seventeen','Eighteen','Nineteen')
_EN_TENS = ('', '', 'Twenty','Thirty','Forty','Fifty','Sixty','Seventy','Eighty','Ninety')


def _en_small(n):
    if n < 20:
        return _EN_ONES[n]
    if n < 100:
        return _EN_TENS[n // 10] + (' ' + _EN_ONES[n % 10] if n % 10 else '')
    return _EN_ONES[n // 100] + ' Hundred' + (' ' + _en_small(n % 100) if n % 100 else '')


def _en(n):
    if n < 1000:
        return _en_small(n)
    for unit, name in ((10**9, 'Billion'), (10**6, 'Million'), (1000, 'Thousand')):
        if n >= unit:
            count, rest = divmod(n, unit)
            return _en_small(count) + ' ' + name + (' ' + _en(rest) if rest else '')


def currency_words_en(amount):
    """The amount in English words, for the payslip line 'Only <words>' (Mo through Main, 5 Dec 2026)."""
    amount = Decimal(amount)
    if not amount.is_finite() or amount < 0 or amount > Decimal('9999999999.99') or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Exact nonnegative currency amount required.')
    pounds, cents = divmod(int(amount * 100), 100)
    words = _en(pounds) + ' Egyptian Pounds'
    if cents:
        words += ' and ' + _en(cents) + ' Piastres'
    return words
