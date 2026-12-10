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
            # ألف and مليون are counted nouns too, so the numeral before them takes the construct form: 200,003 is
            # «مائتا ألف وثلاثة», not «مائتان ألف وثلاثة» (Main, 10 Dec 2026, measured on a real bank certificate).
            group = singular if count == 1 else dual if count == 2 else _ar_construct(count) + ' ' + (plural if count <= 10 else singular)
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


_DUAL_TO_CONSTRUCT = {'مائتان': 'مائتا', 'ألفان': 'ألفا', 'مليونان': 'مليونا', 'ملياران': 'مليارا'}


_AR_COUNTED_NOUNS = frozenset({'ألف', 'مليون', 'مليار', 'آلاف', 'ملايين', 'مليارات'})


def _ar_construct(n):
    """The numeral as it stands before a counted singular: مائتان -> مائتا, ألفان -> ألفا, مليونان -> مليونا.

    Only a dual that is itself followed by what it counts takes the construct form: the final component, which the
    currency noun follows, or a component standing before ألف or مليون. A dual followed by another numeral keeps its
    -ان ending, because nothing there is annexed to it: 2,100 is ألفان ومائة جنيه, 2,200 is ألفان ومائتا جنيه, 2,500 is
    ألفان وخمسمائة جنيه, and 2,000,500 is مليونان وخمسمائة جنيه, while 1,200 is ألف ومائتا جنيه, 2,000 is ألفا جنيه,
    200,000 is مائتا ألف جنيه and 1,200,000 is مليون ومائتا ألف جنيه (review of 9 Dec 2026: the substitution used to
    run over the whole string, so it also reshaped duals that nothing was annexed to).
    """
    words = _ar(n).split(' ')
    for index, word in enumerate(words):
        prefix = 'و' if word.startswith('و') else ''
        bare = word[len(prefix):]
        if bare not in _DUAL_TO_CONSTRUCT:
            continue
        following = words[index + 1] if index + 1 < len(words) else None
        if following is None or following.lstrip('و') in _AR_COUNTED_NOUNS:
            words[index] = prefix + _DUAL_TO_CONSTRUCT[bare]
    return ' '.join(words)


def _ar_counted(n, singular, dual, plural, accusative, unit=True):
    """A number with the counted noun in the case Arabic gives it (source: none - inherited from b66f2123).

    1 -> جنيه واحد, 2 -> جنيهان, 3..10 -> ثلاثة جنيهات, 11..99 -> خمسة وأربعون جنيهًا, and a number that ends in a
    hundred, thousand or million takes the construct numeral with a singular noun: مائتا جنيه, ألفا جنيه, مليونا جنيه.
    A number whose last two digits are 01 counts as one number, not as a head plus a one-pound tail: 401 is
    أربعمائة وواحد جنيهًا, the same shape as 445, and 7,401 is سبعة آلاف وأربعمائة وواحد جنيهًا (the
    split form «أربعمائة جنيه وجنيه واحد» is correct Arabic but reads as a legal clause, and the same function printed
    6,391 as «وواحد وتسعون جنيهًا», so the two numbers disagreed in style).

    A two-pound tail is its own counted amount, so the head keeps its own number form and nothing is annexed to it:
    202 is مائتان وجنيهان, not «مائتا وجنيهان», and 1,202 is ألف ومائتان وجنيهان. «مائتا» is correct only where the
    noun it counts comes straight after it, which is the round case below (200 is مائتا جنيه) and never this one
    (Main, 10 Dec 2026).

    With unit=False the words are the number and nothing else. This function used to take the currency name out of
    the head and leave it in the two-pound tail, so a sentence that already names the currency printed
    «مائة وجنيهان» for 102 and «خمسة آلاف وجنيهان» for 5,002: a certificate stating a correct figure in digits beside
    words naming a different one, on its way to a bank (Main, 10 Dec 2026).
    """
    # unit=False leaves the currency name out where it stands beside the number, for a sentence that already names the
    # currency around the words: 5,001 prints «خمسة آلاف وجنيه واحد», not «خمسة آلاف جنيه وجنيه واحد» inside a
    # parenthesis that follows «5,001 جنيه مصري فقط» (source: none - inherited from f852b4d5). The one-pound tail keeps its noun,
    # because there it is the amount, not the unit of the sentence.
    if n <= 0:
        return ''
    if not unit:
        # No counted noun in the words at all: the sentence around them already names the currency.
        return _ar(n)
    if n == 1:
        return f'{singular} واحد'
    if n == 2:
        return dual
    last2 = n % 100
    if 3 <= last2 <= 10:
        return f'{_ar(n)} {plural}'
    if 11 <= last2 <= 99:
        return f'{_ar(n)} {accusative}'
    if last2 == 1:                           # 101, 401, 1,001: one number, so the noun is the accusative singular
        return f'{_ar(n)} {accusative}'
    if last2 == 2:                           # 102, 202, 1,002: a two-pound tail is its own counted amount, the dual
        return f'{_ar(n - last2)} و{dual}'
    return f'{_ar_construct(n)} {singular}'


def currency_words(amount, unit=True):
    """The amount in words, naming the currency unless the caller says the sentence around them already does.

    The default is the complete form: a caller that forgets the flag prints a full sentence, never words that leave out
    «جنيه» on a paper an employee hands to a bank. A document whose own sentence names the currency («جنيه مصري فقط» /
    «埃及镑» / "Egyptian Pounds") passes `unit=False` by name, with the reason written beside it (Main, 10 Dec 2026).
    """
    amount = Decimal(amount)
    if not amount.is_finite() or amount < 0 or amount > Decimal('9999999999.99') or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Exact nonnegative currency amount required.')
    pounds, cents = divmod(int(amount * 100), 100)
    # A piastre amount keeps the currency names even when the sentence carries them, because the two names are what
    # tells pounds from piastres in the same parenthesis.
    named = unit or bool(cents)
    ar = _ar_counted(pounds, 'جنيه', 'جنيهان', 'جنيهات', 'جنيهًا', named) or ('صفر جنيه' if named else 'صفر')
    if cents:
        ar += ' و' + _ar_counted(cents, 'قرش', 'قرشان', 'قروش', 'قرشًا', named)
    ar += ' لا غير'
    zh = _zh(pounds) + ('埃及镑' if named else '')
    if cents:
        zh += _zh(cents) + ('皮阿斯特' if named else '')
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
    # British construction, the one the hotel writes on a cheque: One Hundred and One (Main, 10 Dec 2026).
    return _EN_ONES[n // 100] + ' Hundred' + (' and ' + _en_small(n % 100) if n % 100 else '')


def _en(n):
    if n < 1000:
        return _en_small(n)
    for unit, name in ((10**9, 'Billion'), (10**6, 'Million'), (1000, 'Thousand')):
        if n >= unit:
            count, rest = divmod(n, unit)
            tail = ((' and ' if rest < 100 else ' ') + _en(rest)) if rest else ''
            return _en_small(count) + ' ' + name + tail


def currency_words_en(amount, unit=True):
    """The amount in English words, for the payslip line 'Only <words>' (source: none - inherited from f852b4d5).

    unit=False leaves "Egyptian Pounds" out, for a sentence that already names the currency beside the words.
    """
    amount = Decimal(amount)
    if not amount.is_finite() or amount < 0 or amount > Decimal('9999999999.99') or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Exact nonnegative currency amount required.')
    pounds, cents = divmod(int(amount * 100), 100)
    named = unit or bool(cents)
    # One pound is a pound, two are pounds: the words follow the figure that is printed (review of 8 Dec 2026).
    words = _en(pounds) + ((' Egyptian Pound' if pounds == 1 else ' Egyptian Pounds') if named else '')
    if cents:
        words += ' and ' + _en(cents) + ((' Piastre' if cents == 1 else ' Piastres') if named else '')
    return words
