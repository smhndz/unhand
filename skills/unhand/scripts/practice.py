"""What a handwriting still lacks, and a short page to copy by hand that has it."""
from __future__ import annotations

import unicodedata

import formula
import script as S
import writer

GROUPS = {
    "arabic": "ء آ أ إ ؤ ئ ا ب ت ث ج ح خ د ذ ر ز س ش ص ض ط ظ ع غ ف ق ك ل م ن ه ة و ى ي لا لأ لإ",
    "small": "a b c d e f g h i j k l m n o p q r s t u v w x y z",
    "capital": "A B C D E F G H I J K L M N O P Q R S T U V W X Y Z",
    "digits": "0 1 2 3 4 5 6 7 8 9",
    "signs": ". , ، ; ؛ : ! ? ؟ ' \" ( ) - / % & @ # * + =",
    "math": "+ - × ÷ = < > ≤ ≥ ≠ ± ≈ ∞ Σ Π ∫ ∂ ∇ → ∈ ∪ ∩ ⊂ ∅ ∀ ∃ °",
    "greek": "α β γ δ ε θ λ μ π ρ σ τ φ ψ ω Δ Ω",
    "indic": "٠ ١ ٢ ٣ ٤ ٥ ٦ ٧ ٨ ٩",
    "diacritics": " ".join(S.DIACRITICS),
}
# short words that together have every form of every Arabic letter
WORDS = """باب بيت شباب كتاب تفاح ستة بنات ثلج مثل ثالث حارث جبل شجر خليج دجاج حبر بحر ملح صباح خبز نخلة مطبخ خوخ درس مدرسة
ولد ذهب لذيذ أستاذ رسم قرأ سرير نار زيت غزال موز سمك مسجد شمس رأس شكرا مشى ريش عطش صبر قصة لص خاص ضوء فضة أبيض أرض طفل
مطر خط شرط ظهر نظر حفظ محفوظ عين لعب ربيع شارع غرفة صغير صمغ فراغ فيل سفر صيف خروف قلم بقرة صديق ورق كلب مكتب سمك ملك لحم
ماء نمل نهر عنب تين أمان هدف نهار وجه مياه ورد دور دلو فتى إلى هدى يد طير كرسي أبي سؤال رؤية لؤلؤ مئة ذئب شاطئ دافئ جزء شيء
سماء آخر الآن أحمد سأل إذا بإذن لا بلا سلام طلاب لأن الأول لإن الإبل قناة حياة وردة جميلة مدرسة هذه ثوب حديث بحث جرح ثلاث
حج خرج ضحك مرض ظل غيظ حظ غني بلاغ كوخ صوف ملف حق فوق شوك فول نوم علم فن قرآن مرآة آب ساق عصا قميص مخلص رخيص بيض ضفدع
مضى طاولة بطل خطر قط نقط ظرف مظلة لفظ عظم عمل معلم سمع جمع مصنع يسمع غاب شغل مبلغ صبغ كأس سماء هواء هادئ وادي فراش مكافآت فلأنه""".split()


def forms(word):
    """The letters of a word with their forms: {(letter, joined before, joined after)}."""
    out = set()
    for part in S.pieces_of(word):
        out |= set(S.keys(dict(toks=part[::-1])))
    return out


BANK = {w: forms(w) for w in WORDS}
KNOWN = set().union(*BANK.values())


def lacks(hand, groups=GROUPS):
    """{group: what has no sample}. Arabic letters are checked in every form that a common word can give them."""
    have = {(t, i, o) for t, spots in hand.where.items() for _, _, i, o in spots}
    dots = {S.MARKS[t][2] for t in hand.where if t in S.MARKS}
    # a letter with other dots on the same body will do
    bodies = {(S.body(t, o), i, o) for t, i, o in have if S.is_arabic(t)}

    def fine(f):
        t, i, o = f
        return f in have or ((S.body(t, o), i, o) in bodies and (t not in S.MARKS or S.MARKS[t][2] in dots))
    out = {}
    for g in groups:
        if g == "arabic":
            miss = sorted(f for f in KNOWN if not fine(f))
        elif g == "diacritics":
            has_arabic = any(S.is_arabic(t) for t in hand.where)
            has_diacritics = any(d in hand.where for d in S.DIACRITICS)
            miss = list(S.DIACRITICS) if has_arabic and not has_diacritics else []
        else:
            miss = [c for c in GROUPS[g].split() if c not in hand.where]
        if miss:
            out[g] = miss
    return out


def letters(hand):
    """Which alphabets the photos really had: at least half of the letters, not a stray x from an equation."""
    return [g for g in ("arabic", "small") if sum(c in hand.where for c in GROUPS[g].split()) >= len(GROUPS[g].split()) / 2]


def label(item):
    if isinstance(item, str):
        return item
    t, i, o = item
    return ("ـ" if i else "") + t + ("ـ" if o else "")


def page(items):
    """Lines to copy by hand that have all these letters and signs, few signs twice.
    A line of signs goes from left to right, even with Arabic ones."""
    need = {i for i in items if not isinstance(i, str)}
    signs = []
    for i in items:
        if isinstance(i, str) and S.is_arabic(i):  # known only by its name: take every form
            need |= {f for f in KNOWN if f[0] == i} or {(i, False, False)}
        elif isinstance(i, str) and i not in signs:
            signs.append(i)
    words, left = [], set(need & KNOWN)
    while left:
        best = max(BANK, key=lambda w: (len(BANK[w] & left), -len(w)))
        words.append(best)
        left -= BANK[best]
    lines = [" ".join(words[i:i + 6]) for i in range(0, len(words), 6)]
    diac = [c for c in signs if c in S.DIACRITICS]
    signs = [c for c in signs if c not in S.DIACRITICS]
    row = signs * 2 if len(signs) <= 20 else signs
    digit = "2580"
    for i in range(0, len(row), 7):
        some = row[i:i + 7]
        if all(c.isdigit() for c in some) and len(some) > 2:
            lines.append(" ".join(some))
            continue
        # digits show the size of the writing and where the line is
        mixed = [digit[0]]
        for n, c in enumerate(some):
            mixed.append(c)
            if n % 2:
                mixed.append(digit[(n // 2 + 1) % 4])
        if mixed[-1] not in digit:
            mixed.append(digit[(len(some) // 2 + 1) % 4])
        lines.append(" ".join(mixed))
    if diac:
        lines.append(" ".join(diac))
    return lines


# what people write when they do not use a sign, the closest first
ALIKE = {"،": ",", ",": "،", "؛": "،;,", ";": "،,", ":": "-", "؟": "?", "?": "؟", '"': "'", "'": '"', "«": '"(', "»": '")',
         "-": "_", "_": "-", "(": "[", ")": "]", "[": "(", "]": ")", "{": "([", "}": ")]", "|": "/", "/": "-", "×": "xX", "÷": "/",
         "*": "×", "·": ".", "•": "-.", "!": ".", "%": "٪", "٪": "%", "&": "+و", "~": "-", "≈": "~=",
         "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ؤ": "و", "ئ": "ي", "ة": "ه", "ى": "ي", "ي": "ى", "پ": "ب", "چ": "ج", "ڤ": "ف",
         "گ": "ك", "ک": "ك", "ی": "ي", "ژ": "ز", "μ": "u", "ν": "v", "ω": "w", "ρ": "p", "χ": "x", "κ": "k", "ε": "e", "τ": "t",
         "γ": "y", "α": "a", "β": "B", "Σ": "E"}
JOINED = {"لأ": "لا", "لإ": "لا", "لآ": "لا"}
INDIC = "٠١٢٣٤٥٦٧٨٩"


def alike(hand, sign):
    """What could be written instead of a sign without a sample."""
    out = [JOINED[sign]] if sign in JOINED else list(ALIKE.get(sign, ""))
    if sign in INDIC:
        out.append(str(INDIC.index(sign)))
    elif sign in "0123456789":
        out.append(INDIC[int(sign)])
    plain = unicodedata.normalize("NFD", sign)[0]
    out += [c for c in (plain, sign.swapcase()) if len(c) == 1 and c != sign and not S.is_arabic(sign)]
    seen = [c for c in dict.fromkeys(out) if c in hand.where and not hand.missing(c)]
    return seen + ([writer.DRAW] if sign in formula.SKETCH else [])
