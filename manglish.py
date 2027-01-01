"""Offline Romanized Manglish helpers: common vocabulary, prompt, and Malayalam->Latin transliterator."""

from __future__ import annotations

import re

# Frequently used everyday Malayalam / Manglish words for Whisper prompt bias
COMMON_MANGLISH_WORDS: list[str] = [
    # Greetings, address & slang
    "machane", "machan", "aliyan", "aliya", "chetta", "chechi", "mone", "mol", "mwon", "mwone",
    "da", "di", "eda", "edi", "amma", "acha", "appachan", "ammachi", "namaskaram", "sugham", "sughamano",
    "adipoli", "pwoli", "poli", "kidu", "mass", "scene", "chumma", "kollam", "nannayi", "settaayi",
    "sherikkum", "sheri", "alle", "aano", "aayirunnu", "kuzhappam", "kuzhappamilla", "sathyam",
    "ayyo", "shokam", "santhosham", "veshamam", "pedi", "kashtam", "bhayankaram", "madi", "maduthu",
    "ishttam", "ishttamilla", "thettilla", "nalla", "valiya", "cheriya", "puthiya", "pazhaya",
    "kure", "ottum", "kooduthal", "kuravu", "veendum", "pinneyum", "aadyam", "avasanam",
    # Question words & pronouns
    "entha", "enthanu", "enthina", "engane", "evide", "evde", "eppo", "eppozha", "aara", "aaranu",
    "ethra", "etho", "entho", "njan", "nee", "nammal", "njammal", "ningal", "avar", "avan", "aval",
    "ente", "ninte", "avante", "avalude", "nammude", "ningalude", "ivide", "avide", "ithu", "athu",
    # Time & connectors
    "ippo", "ippozha", "innu", "innale", "naale", "mattannal", "pinne", "pakshe", "ennitu", "ennittu",
    "athanu", "athukondu", "koode", "kurachu", "korachu", "valare", "ellam", "onnum", "mathi", "mathiyo",
    "raavile", "ucha", "vaikuneram", "raathri", "aazhcha", "maasam", "varsham", "samayam", "thamasichu",
    # Numbers
    "onnu", "oru", "rendu", "moonnu", "naalu", "anju", "aaru", "ezhu", "ettu", "onpathu", "pathu",
    # Common verbs & states
    "und", "undu", "illa", "alla", "venam", "venda", "aavam", "aavum", "aayi", "aakum",
    "varunnu", "varam", "vannu", "varatte", "varunnille", "povam", "povanam", "pokam", "poyi", "povatte",
    "poda", "podi", "cheyyam", "cheyyunnu", "cheythu", "cheytho", "cheyyatte", "cheyyunnille",
    "parayam", "paranju", "parayu", "parayunnille", "ariyaam", "ariyilla", "nokkam", "nokku", "kaanaam",
    "kandu", "kazhinju", "kazhichu", "theernnu", "thannu", "eduthu", "kitti", "kittilla", "kittumo",
    "vilikkam", "ayakkam", "irikkam", "irikkunnu", "thudangi", "thudangam", "nirthu", "nirtham",
    "marannu", "marakkalle", "orthu", "sradhikku", "kaathirikku", "kelkkam", "kettilla", "urangaan",
    "urangu", "kulichu", "nadakkam", "ezhutham", "ezhuthu", "vaayikku", "padikku", "padikkam",
    # Everyday nouns, food & places
    "veedu", "veettil", "kada", "joli", "pani", "kaaryam", "paisa", "vandi", "mazha", "veyil",
    "kadal", "puzha", "kalyanam", "cinema", "paattu", "thala", "kannu", "kai",
    "chaya", "vellam", "bhakshanam", "choru", "porotta", "biriyani", "dosa", "idli", "appam", "puttu", "payasam",
]

# Compact prompt biasing Whisper toward Latin/English letters for code-switched Manglish
MANGLISH_PROMPT = (
    "Hey machane, naale meeting und, entha scene? "
    "Njan ippo veettil aanu, pinne vilikkam. Sheri, kuzhappamilla, adipoli! "
    "Always write Malayalam words in English letters (Manglish), never Malayalam script. "
    f"Common Manglish words: {', '.join(COMMON_MANGLISH_WORDS[:45])}."
)

# Exact natural-spelling overrides for high-frequency Malayalam words
_WORD_OVERRIDES: dict[str, str] = {
    "നാളെ": "naale",
    "ഇന്ന്": "innu",
    "ഇന്നലെ": "innale",
    "ഇപ്പോൾ": "ippo",
    "ഇപ്പോ": "ippo",
    "എന്താ": "entha",
    "എന്താണ്": "enthanu",
    "എന്തിനാ": "enthina",
    "എങ്ങനെ": "engane",
    "എവിടെ": "evide",
    "എപ്പോൾ": "eppo",
    "ആരാ": "aara",
    "ആരാണ്": "aaranu",
    "ഞാൻ": "njan",
    "നീ": "nee",
    "നമ്മൾ": "nammal",
    "നിങ്ങൾ": "ningal",
    "അവൻ": "avan",
    "അവൾ": "aval",
    "അവർ": "avar",
    "എന്റെ": "ente",
    "നിന്റെ": "ninte",
    "ഉണ്ട്": "und",
    "ഇല്ല": "illa",
    "അല്ല": "alla",
    "ആണ്": "aanu",
    "ആണോ": "aano",
    "ആയിരുന്നു": "aayirunnu",
    "അല്ലേ": "alle",
    "വേണം": "venam",
    "വേണ്ട": "venda",
    "ശരി": "sheri",
    "ശരിക്കും": "sherikkum",
    "പിന്നെ": "pinne",
    "പക്ഷേ": "pakshe",
    "അടിപൊളി": "adipoli",
    "പൊളി": "poli",
    "മച്ചാനേ": "machane",
    "മച്ചാൻ": "machan",
    "അളിയാ": "aliya",
    "ചേട്ടാ": "chetta",
    "ചേച്ചി": "chechi",
    "ചുമ്മാ": "chumma",
    "കുഴപ്പം": "kuzhappam",
    "കുഴപ്പമില്ല": "kuzhappamilla",
    "കൊള്ളാം": "kollam",
    "നന്നായി": "nannayi",
    "കഴിഞ്ഞു": "kazhinju",
    "കഴിച്ചു": "kazhichu",
    "തീർന്നു": "theernnu",
    "വരാം": "varam",
    "വന്നു": "vannu",
    "പോകാം": "pokam",
    "പോയി": "poyi",
    "പോകണം": "pokanam",
    "ചെയ്യാം": "cheyyam",
    "ചെയ്തു": "cheythu",
    "പറയാം": "parayam",
    "പറഞ്ഞു": "paranju",
    "അറിയാം": "ariyaam",
    "അറിയില്ല": "ariyilla",
    "നോക്കാം": "nokkam",
    "കാണാം": "kaanaam",
    "കണ്ടു": "kandu",
    "കിട്ടി": "kitti",
    "കിട്ടില്ല": "kittilla",
    "വിളിക്കാം": "vilikkam",
    "അയക്കാം": "ayakkam",
    "വീട്": "veedu",
    "സമയം": "samayam",
    "ചായ": "chaya",
    "വെള്ളം": "vellam",
    "പണി": "pani",
    "പൈസ": "paisa",
    "വണ്ടി": "vandi",
    "ഒരു": "oru",
    "രണ്ട്": "rendu",
    "മതി": "mathi",
    "എല്ലാം": "ellam",
    "ഒന്നും": "onnum",
    "കുറച്ച്": "kurachu",
    "വളരെ": "valare",
    "സുഖം": "sugham",
    "സുഖമാണോ": "sughamano",
    "നമസ്കാരം": "namaskaram",
    "സത്യം": "sathyam",
    "അയ്യോ": "ayyo",
    "ശോകം": "shokam",
    "സന്തോഷം": "santhosham",
    "വിഷമം": "veshamam",
    "പേടി": "pedi",
    "കഷ്ടം": "kashtam",
    "ഭയങ്കരം": "bhayankaram",
    "ഇഷ്ടം": "ishttam",
    "ഇഷ്ടമില്ല": "ishttamilla",
    "മടി": "madi",
    "മടുത്തു": "maduthu",
    "നല്ല": "nalla",
    "വലിയ": "valiya",
    "ചെറിയ": "cheriya",
    "പുതിയ": "puthiya",
    "പഴയ": "pazhaya",
    "കുറെ": "kure",
    "ഒട്ടും": "ottum",
    "കൂടുതൽ": "kooduthal",
    "കുറവ്": "kuravu",
    "വീണ്ടും": "veendum",
    "ആദ്യം": "aadyam",
    "അവസാനം": "avasanam",
    "എത്ര": "ethra",
    "ഇവിടെ": "ivide",
    "അവിടെ": "avide",
    "ഇത്": "ithu",
    "അത്": "athu",
    "നമ്മുടെ": "nammude",
    "നിങ്ങളുടെ": "ningalude",
    "രാവിലെ": "raavile",
    "ഉച്ചയ്ക്ക്": "uchakku",
    "വൈകുന്നേരം": "vaikuneram",
    "രാത്രി": "raathri",
    "ആഴ്ച": "aazhcha",
    "മാസം": "maasam",
    "വർഷം": "varsham",
    "താമസിച്ചു": "thamasichu",
    "മറ്റന്നാൾ": "mattannal",
    "തുടങ്ങി": "thudangi",
    "തുടങ്ങാം": "thudangam",
    "നിർത്തു": "nirthu",
    "നിർത്താം": "nirtham",
    "മറന്നു": "marannu",
    "മറക്കല്ലേ": "marakkalle",
    "കേൾക്കാം": "kelkkam",
    "കേട്ടില്ല": "kettilla",
    "ഉറങ്ങാം": "urangaan",
    "ഉറങ്ങു": "urangu",
    "കുളിച്ചു": "kulichu",
    "നടക്കാം": "nadakkam",
    "എഴുതാം": "ezhutham",
    "പഠിക്കാം": "padikkam",
    "കാത്തിരിക്കു": "kaathirikku",
    "ശ്രദ്ധിക്കു": "sradhikku",
    "വീട്ടിൽ": "veettil",
    "കട": "kada",
    "ജോലി": "joli",
    "കാര്യം": "kaaryam",
    "മഴ": "mazha",
    "വെയിൽ": "veyil",
    "കടൽ": "kadal",
    "പുഴ": "puzha",
    "കല്യാണം": "kalyanam",
    "സിനിമ": "cinema",
    "പാട്ട്": "paattu",
    "ഭക്ഷണം": "bhakshanam",
    "ചോറ്": "choru",
    "പൊറോട്ട": "porotta",
    "ബിരിയാണി": "biriyani",
    "ദോശ": "dosa",
    "ഇഡലി": "idli",
    "അപ്പം": "appam",
    "പുട്ട്": "puttu",
    "പായസം": "payasam",
    "ഒന്ന്": "onnu",
    "മൂന്ന്": "moonnu",
    "നാല്": "naalu",
    "അഞ്ച്": "anju",
    "ആറ്": "aaru",
    "ഏഴ്": "ezhu",
    "എട്ട്": "ettu",
    "ഒൻപത്": "onpathu",
    "പത്ത്": "pathu",
    "മതിയോ": "mathiyo",
    "കിട്ടുമോ": "kittumo",
    "കിട്ടിയില്ല": "kittiyilla",
    "അമ്മ": "amma",
    "അച്ഛൻ": "achan",
    "മോനെ": "mone",
    "മോൾ": "mol",
}

_VOWELS: dict[str, str] = {
    "അ": "a", "ആ": "aa", "ഇ": "i", "ഈ": "ee", "ഉ": "u", "ഊ": "oo",
    "ഋ": "ri", "എ": "e", "ഏ": "e", "ഐ": "ai", "ഒ": "o", "ഓ": "o", "ഔ": "au",
}

_CONSONANTS: dict[str, str] = {
    "ക": "k", "ഖ": "kh", "ഗ": "g", "ഘ": "gh", "ങ": "ng",
    "ച": "ch", "ഛ": "chh", "ജ": "j", "ഝ": "jh", "ഞ": "nj",
    "ട": "t", "ഠ": "th", "ഡ": "d", "ഢ": "dh", "ണ": "n",
    "ത": "th", "ഥ": "th", "ദ": "d", "ധ": "dh", "ന": "n",
    "പ": "p", "ഫ": "ph", "ബ": "b", "ഭ": "bh", "മ": "m",
    "യ": "y", "ര": "r", "റ": "r", "ല": "l", "ള": "l",
    "ഴ": "zh", "വ": "v", "ശ": "sh", "ഷ": "sh", "സ": "s", "ഹ": "h",
    "ഩ": "n", "ഺ": "t",
}

_MATRAS: dict[str, str] = {
    "ാ": "aa", "ി": "i", "ീ": "ee", "ു": "u", "ൂ": "oo", "ൃ": "ri",
    "െ": "e", "േ": "e", "ൈ": "ai", "ൊ": "o", "ോ": "o", "ൗ": "au", "ൌ": "au",
}

_CHILLU: dict[str, str] = {
    "ൺ": "n", "ൻ": "n", "ർ": "r", "ൽ": "l", "ൾ": "l", "ൿ": "k",
}

_VIRAMA = "്"
_MALAYALAM_WORD_RE = re.compile(r"[\u0D00-\u0D7F\u200C\u200D]+")


def _transliterate_word(word: str) -> str:
    clean = word.replace("\u200c", "").replace("\u200d", "")
    if clean in _WORD_OVERRIDES:
        return _WORD_OVERRIDES[clean]

    out: list[str] = []
    i = 0
    n = len(clean)
    while i < n:
        ch = clean[i]
        if ch in _CONSONANTS:
            base = _CONSONANTS[ch]
            nxt = clean[i + 1] if i + 1 < n else ""
            if nxt == _VIRAMA:
                out.append(base)
                i += 2
                continue
            if nxt in _MATRAS:
                out.append(base + _MATRAS[nxt])
                i += 2
                continue
            # Drop trailing inherent 'a' only if followed by nothing? Keep 'a' for natural Malayalam
            out.append(base + "a")
            i += 1
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
            i += 1
        elif ch in _CHILLU:
            out.append(_CHILLU[ch])
            i += 1
        elif ch == "ം":
            out.append("m")
            i += 1
        elif ch == "ഃ":
            out.append("h")
            i += 1
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
            i += 1
        elif ch == _VIRAMA:
            # Handle word-final chandrakkala as soft 'u' in conversational Malayalam
            if i == n - 1:
                out.append("u")
            i += 1
        else:
            out.append(ch)
            i += 1

    return "".join(out)


def has_malayalam_script(text: str) -> bool:
    return bool(_MALAYALAM_WORD_RE.search(text))


def transliterate_malayalam(text: str) -> str:
    """Convert any Malayalam Unicode words in text into readable Romanized Manglish."""
    if not text or not has_malayalam_script(text):
        return text
    return _MALAYALAM_WORD_RE.sub(lambda m: _transliterate_word(m.group(0)), text)
