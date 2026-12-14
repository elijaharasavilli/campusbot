"""Messages students see, in English, Tamil, Telugu and Hindi. No language setting: each message's script
decides the reply language (Tamil/Telugu/Hindi letters -> that language; English letters -> English).
Admin-only messages stay in English."""

from __future__ import annotations

import re

LANGS = ("en", "ta", "te", "hi")

_SCRIPTS = {
    "ta": re.compile(r"[஀-௿]"),
    "te": re.compile(r"[ఀ-౿]"),
    "hi": re.compile(r"[ऀ-ॿ]"),
}


LANG_NAMES = {"en": "English", "ta": "Tamil", "te": "Telugu", "hi": "Hindi",
              "tel": "Tenglish", "tal": "Tanglish", "hil": "Hinglish"}

# How most students really type: Telugu / Tamil / Hindi mixed with English, in ENGLISH letters.
# tel = Tenglish, tal = Tanglish, hil = Hinglish. Replies to them stay in English letters too.
MIXED = ("tel", "tal", "hil")
_ROMAN_WORDS = {
    "tel": {"ante", "enti", "emiti", "emi", "cheppu", "cheppandi", "cheppara", "chepu", "ela", "elaa", "ekkada",
            "ivvu", "ivvandi", "kavali", "kaavali", "kaavaali", "undi", "unnayi", "ledu", "levu", "enduku", "eppudu",
            "evaru", "chesi", "cheyali", "cheyyali", "cheyandi", "nenu", "naaku", "naku", "meeru", "garu", "pampu",
            "pampandi", "pampinchu", "telusu", "teliyadu", "avunu", "kaadu", "entha", "inka", "inkaa", "ippudu",
            "kosam", "gurinchi", "vundi", "chudu", "chudandi", "raadu", "raledu", "ayindi", "aindi", "matrame",
            "bagundi", "chala", "chaala", "emaina", "emanna", "dorikindi", "dorakaledu", "ninna", "repu", "vivaramga",
            "nundi", "lekapothe", "cheppagalava", "kada", "andi"},
    "tal": {"enna", "ennaa", "epdi", "eppadi", "enga", "enge", "venum", "venam", "vendum", "venumaa", "iruka",
            "irukka", "irukku", "iruku", "illa", "illai", "sollu", "sollunga", "solu", "kudu", "kudunga", "anupu",
            "anuppu", "anupunga", "pannu", "pannunga", "theriyum", "theriyala", "theriyadhu", "yaaru", "edhu",
            "idhu", "adhu", "ennachu", "romba", "konjam", "machi", "macha", "naan", "unga", "enaku", "enakku",
            "ungaluku", "eppo", "kitta", "pathi", "patthi", "paaru", "paarunga", "panna", "pannalam", "mudiyum",
            "mudiyala", "seri", "ennoda", "namma", "kelunga", "kelu", "innum", "vilakkam", "yen"},
    "hil": {"kya", "kyaa", "hai", "hain", "kaise", "kaisa", "kaisi", "kyu", "kyun", "kyon", "kab", "kahan", "kaha",
            "kaun", "batao", "bataiye", "bata", "chahiye", "chaiye", "bhejo", "bhej", "bhai", "yaar", "mujhe",
            "mera", "mere", "meri", "aap", "aapka", "nahi", "nahin", "kuch", "karo", "karna", "karte", "matlab",
            "samjhao", "samjha", "wala", "wali", "abhi", "accha", "acha", "thoda", "jaldi", "dedo", "dena",
            "milega", "sakte", "sakta", "hoga", "hota", "raha", "rahi", "aur", "kaunsa", "konsa", "bolo"},
}


def detect(text: str) -> str | None:
    """'ta' / 'te' / 'hi' for that script, 'tal' / 'tel' / 'hil' for Tanglish / Tenglish / Hinglish in English
    letters, 'en' for plain English, None when unsure."""
    if not text:
        return None
    counts = {lang: len(rx.findall(text)) for lang, rx in _SCRIPTS.items()}
    best = max(counts, key=counts.get)
    if counts[best] >= 2:
        return best
    words = re.findall(r"[a-z]+", text.lower())
    hits = {lang: sum(1 for w in words if w in vocab) for lang, vocab in _ROMAN_WORDS.items()}
    mixed = max(hits, key=hits.get)
    if hits[mixed] >= 1 and sorted(hits.values())[-2] < hits[mixed]:
        return mixed
    letters = re.findall(r"[A-Za-z]", text)
    return "en" if len(letters) >= 2 else None


def ai_language(lang: str) -> str:
    """How to tell the AI which language to write in. Mixed = the way students chat every day: technical terms in
    English, everything around them in Telugu / Tamil / Hindi words, all in English letters."""
    style = ("written ONLY in English letters, exactly the way college students chat every day: keep technical terms "
             "and subject words in English, and write all the other words (the connecting words, verbs, explanations) "
             "in {lang}. Every sentence and every bullet must read like a daily chat, never a plain English sentence. "
             "Never use {script} script. Use only {lang} words for the non-technical part, even when the question was "
             "written with words from another Indian language ({avoid}). Example: '{example}'")
    return {
        "ta": "Tamil", "te": "Telugu", "hi": "Hindi",
        "tel": "Tenglish (Telugu mixed with English), " + style.format(
            lang="Telugu", script="Telugu", avoid="no Tamil words like 'na', 'enna', 'panna'; no Hindi words like "
            "'matlab', 'hai'",
            example="IR ante information retrieval. Pedda document collections lo nundi manaki kavalsina information "
                    "ni vethiki istundi. Data retrieval lo exact match untundi, kani IR lo relevance batti ranking "
                    "chestaru."),
        "tal": "Tanglish (Tamil mixed with English), " + style.format(
            lang="Tamil", script="Tamil", avoid="say 'na' or 'enna na' for 'means', never Telugu words like 'ante', "
            "'cheyyadam', 'undi', 'enti'; no Hindi words like 'matlab', 'hai'",
            example="IR na information retrieval. Periya document collections la irundhu namakku venumna information "
                    "ah thedi kudukum. Data retrieval la exact match irukkum, aana IR la relevance vechu ranking "
                    "pannuvanga."),
        "hil": "Hinglish (Hindi mixed with English), " + style.format(
            lang="Hindi", script="Devanagari", avoid="say 'matlab' or 'yaani' for 'means', never Telugu words like "
            "'ante', 'undi' or Tamil words like 'na', 'enna'",
            example="IR matlab information retrieval. Bade document collections mein se jo information chahiye woh "
                    "dhundh ke deta hai. Data retrieval mein exact match hota hai, lekin IR mein relevance ke hisaab "
                    "se ranking hoti hai."),
    }.get(lang, "English")


T: dict[str, dict[str, str]] = {
    "welcome": {
        "en": "👋 Welcome to <b>{college} CampusBot</b>!\n\nEvery college file in one place ({n} so far).\n\n"
              "🔎 <b>Type anything</b>, in English or mixed like Tenglish, Tanglish or Hinglish, e.g.\n<code>cn qb</code> · "
              "<code>dbms unit 3 kavali</code> · <code>cia 1 timetable</code>\n🪑 Type your <b>ID number</b> to find your exam seat."
              "\n🤖 /ask a question about your notes, or send a 🎤 <b>voice note</b>.",
        "ta": "👋 <b>{college} CampusBot</b>-க்கு வரவேற்கிறோம்!\n\nகல்லூரியின் எல்லா கோப்புகளும் ஒரே இடத்தில் ({n}).\n\n"
              "🔎 <b>எதையும் தட்டச்சு செய்யுங்கள்</b> (தமிழ், English…), உதா.\n<code>cn qb</code> · <code>dbms unit 3</code> · "
              "<code>cia 1 timetable</code>\n🪑 தேர்வு இருக்கை அறிய உங்கள் <b>ID எண்ணை</b> அனுப்புங்கள்.\n🤖 /ask குறிப்புகளைப் பற்றி கேள்வி கேளுங்கள்.",
        "te": "👋 <b>{college} CampusBot</b>కి స్వాగతం!\n\nకాలేజీ ఫైళ్లన్నీ ఒకే చోట ({n}).\n\n"
              "🔎 <b>ఏదైనా టైప్ చేయండి</b> (తెలుగు, English…), ఉదా.\n<code>cn qb</code> · <code>dbms unit 3</code> · "
              "<code>cia 1 timetable</code>\n🪑 పరీక్ష సీటు కోసం మీ <b>ID నంబర్</b> పంపండి.\n🤖 /ask నోట్స్ గురించి ప్రశ్న అడగండి.",
        "hi": "👋 <b>{college} CampusBot</b> में आपका स्वागत है!\n\nकॉलेज की सारी फ़ाइलें एक जगह ({n})।\n\n"
              "🔎 <b>कुछ भी टाइप करें</b> (हिन्दी, English…), जैसे\n<code>cn qb</code> · <code>dbms unit 3</code> · "
              "<code>cia 1 timetable</code>\n🪑 परीक्षा सीट जानने के लिए अपना <b>ID नंबर</b> भेजें।\n🤖 /ask नोट्स के बारे में सवाल पूछें।",
    },
    "ask_id": {
        "en": "🪪 One-time setup: send your <b>ID number</b> (like <code>24JUCS224</code>). I'll use it for your class alerts and exam seat.",
        "ta": "🪪 ஒருமுறை அமைப்பு: உங்கள் <b>ID எண்ணை</b> அனுப்புங்கள் (உதா. <code>24JUCS224</code>). வகுப்பு அறிவிப்புகள் மற்றும் தேர்வு இருக்கைக்கு இது பயன்படும்.",
        "te": "🪪 ఒక్కసారి సెటప్: మీ <b>ID నంబర్</b> పంపండి (ఉదా. <code>24JUCS224</code>). క్లాస్ అలర్ట్‌లు, పరీక్ష సీటు కోసం వాడతాను.",
        "hi": "🪪 एक बार की सेटिंग: अपना <b>ID नंबर</b> भेजें (जैसे <code>24JUCS224</code>)। इससे क्लास अलर्ट और परीक्षा सीट मिलेंगी।",
    },
    "id_saved": {
        "en": "✅ Saved your ID <b>{sid}</b>{cls}.",
        "ta": "✅ உங்கள் ID <b>{sid}</b> சேமிக்கப்பட்டது{cls}.",
        "te": "✅ మీ ID <b>{sid}</b> సేవ్ అయింది{cls}.",
        "hi": "✅ आपका ID <b>{sid}</b> सेव हो गया{cls}।",
    },
    "section_q": {
        "en": "Which section are you in? (for class alerts)",
        "ta": "நீங்கள் எந்த பிரிவு (section)? (வகுப்பு அறிவிப்புகளுக்கு)",
        "te": "మీరు ఏ సెక్షన్? (క్లాస్ అలర్ట్‌ల కోసం)",
        "hi": "आप किस सेक्शन में हैं? (क्लास अलर्ट के लिए)",
    },
    "skip": {"en": "Skip", "ta": "தவிர்", "te": "వదిలేయి", "hi": "छोड़ें"},
    "class_saved": {
        "en": "✅ You're in <b>{cls}</b>. You'll get your class's files and notices here.",
        "ta": "✅ நீங்கள் <b>{cls}</b>. உங்கள் வகுப்பின் கோப்புகளும் அறிவிப்புகளும் இங்கே வரும்.",
        "te": "✅ మీరు <b>{cls}</b>. మీ క్లాస్ ఫైళ్లు, నోటీసులు ఇక్కడ వస్తాయి.",
        "hi": "✅ आप <b>{cls}</b> में हैं। आपकी क्लास की फ़ाइलें और सूचनाएँ यहाँ मिलेंगी।",
    },
    "results": {
        "en": "🔎 <b>{n}</b> file(s) for “{q}”", "ta": "🔎 “{q}” க்கு <b>{n}</b> கோப்பு(கள்)",
        "te": "🔎 “{q}” కోసం <b>{n}</b> ఫైల్(లు)", "hi": "🔎 “{q}” के लिए <b>{n}</b> फ़ाइल(ें)",
    },
    "page": {"en": "page {p}/{t}", "ta": "பக்கம் {p}/{t}", "te": "పేజీ {p}/{t}", "hi": "पेज {p}/{t}"},
    "tap_file": {"en": "Tap a file to get it:", "ta": "கோப்பைப் பெற தட்டவும்:", "te": "ఫైల్ కోసం నొక్కండి:",
                 "hi": "फ़ाइल पाने के लिए टैप करें:"},
    "did_you_mean": {"en": "🤔 <b>Did you mean…</b>", "ta": "🤔 <b>இதையா கேட்டீர்கள்…</b>",
                     "te": "🤔 <b>మీరు అడిగింది ఇదేనా…</b>", "hi": "🤔 <b>क्या आपका मतलब…</b>"},
    "none_of_these": {"en": "❌ None of these", "ta": "❌ இவை இல்லை", "te": "❌ ఇవేవీ కావు", "hi": "❌ इनमें से कोई नहीं"},
    "not_found": {
        "en": "😕 “{q}” isn't uploaded yet.\n\nI've noted it for the admins. Try a shorter word (e.g. <code>dbms</code>) or browse a category.",
        "ta": "😕 “{q}” இன்னும் பதிவேற்றப்படவில்லை.\n\nநிர்வாகிகளுக்கு தெரிவித்துவிட்டேன். சிறிய சொல்லை முயற்சிக்கவும் (உதா. <code>dbms</code>).",
        "te": "😕 “{q}” ఇంకా అప్‌లోడ్ కాలేదు.\n\nఅడ్మిన్‌లకు తెలియజేశాను. చిన్న పదం ప్రయత్నించండి (ఉదా. <code>dbms</code>).",
        "hi": "😕 “{q}” अभी अपलोड नहीं हुआ है।\n\nमैंने एडमिन को बता दिया है। छोटा शब्द आज़माएँ (जैसे <code>dbms</code>)।",
    },
    "too_many": {"en": "⏳ Too many searches in a minute. Please wait a little.",
                 "ta": "⏳ ஒரு நிமிடத்தில் அதிக தேடல்கள். சிறிது நேரம் காத்திருங்கள்.",
                 "te": "⏳ ఒక నిమిషంలో చాలా సెర్చ్‌లు. కొంచెం ఆగండి.",
                 "hi": "⏳ एक मिनट में बहुत ज़्यादा खोज। थोड़ा रुकें।"},
    "type_more": {"en": "Type at least 2 letters, e.g. <code>cn</code>.", "ta": "குறைந்தது 2 எழுத்துகள் தட்டச்சு செய்யுங்கள், உதா. <code>cn</code>.",
                  "te": "కనీసం 2 అక్షరాలు టైప్ చేయండి, ఉదా. <code>cn</code>.", "hi": "कम से कम 2 अक्षर लिखें, जैसे <code>cn</code>।"},
    "seat_none": {
        "en": "🪑 I couldn't find <b>{roll}</b> in any seating plan yet. Seating plans usually come a day before exams; you'll get yours here automatically.",
        "ta": "🪑 <b>{roll}</b> எந்த இருக்கை பட்டியலிலும் இன்னும் இல்லை. தேர்வுக்கு ஒரு நாள் முன் வரும்; உங்களுக்கு இங்கே தானாக அனுப்பப்படும்.",
        "te": "🪑 <b>{roll}</b> ఇంకా ఏ సీటింగ్ ప్లాన్‌లోనూ లేదు. పరీక్షకు ఒక రోజు ముందు వస్తుంది; మీకు ఇక్కడే ఆటోమేటిక్‌గా వస్తుంది.",
        "hi": "🪑 <b>{roll}</b> अभी किसी सीटिंग प्लान में नहीं मिला। यह परीक्षा से एक दिन पहले आता है; आपको यहीं अपने-आप मिल जाएगा।",
    },
    "seat_past": {
        "en": "🪑 Your last seating plan (<b>{day}</b>) for <b>{roll}</b> is over. The plan for your next exam isn't uploaded yet; you'll get it here as soon as it is.",
        "ta": "🪑 <b>{roll}</b> உங்கள் கடைசி இருக்கை பட்டியல் (<b>{day}</b>) முடிந்துவிட்டது. அடுத்த தேர்வுக்கான பட்டியல் இன்னும் வரவில்லை; வந்தவுடன் இங்கே அனுப்பப்படும்.",
        "te": "🪑 <b>{roll}</b> మీ చివరి సీటింగ్ ప్లాన్ (<b>{day}</b>) అయిపోయింది. తర్వాతి పరీక్ష ప్లాన్ ఇంకా రాలేదు; రాగానే ఇక్కడ పంపుతాను.",
        "hi": "🪑 <b>{roll}</b> आपका पिछला सीटिंग प्लान (<b>{day}</b>) खत्म हो चुका है। अगली परीक्षा का प्लान अभी नहीं आया; आते ही यहाँ भेज दूँगा।",
    },
    "reminder": {
        "en": "⏰ <b>Tomorrow, {day}</b>\n{lines}\n\nAll the best! 🍀",
        "ta": "⏰ <b>நாளை, {day}</b>\n{lines}\n\nவாழ்த்துகள்! 🍀",
        "te": "⏰ <b>రేపు, {day}</b>\n{lines}\n\nఆల్ ది బెస్ట్! 🍀",
        "hi": "⏰ <b>कल, {day}</b>\n{lines}\n\nशुभकामनाएँ! 🍀",
    },
    "myexams_head": {"en": "📅 <b>Your coming exams</b>", "ta": "📅 <b>உங்கள் வரும் தேர்வுகள்</b>",
                     "te": "📅 <b>మీ రాబోయే పరీక్షలు</b>", "hi": "📅 <b>आपकी आने वाली परीक्षाएँ</b>"},
    "myexams_none": {
        "en": "📅 No coming exams found yet. When staff upload an exam timetable, your exams show here and you get a reminder the evening before.",
        "ta": "📅 வரும் தேர்வுகள் இன்னும் இல்லை. தேர்வு அட்டவணை பதிவேற்றப்பட்டதும் இங்கே காட்டப்படும், முந்தைய மாலை நினைவூட்டல் வரும்.",
        "te": "📅 రాబోయే పరీక్షలు ఇంకా లేవు. పరీక్షల టైమ్‌టేబుల్ అప్‌లోడ్ అయ్యాక ఇక్కడ కనిపిస్తాయి, ముందు రోజు సాయంత్రం గుర్తుచేస్తాను.",
        "hi": "📅 अभी कोई आने वाली परीक्षा नहीं मिली। परीक्षा टाइमटेबल अपलोड होते ही यहाँ दिखेंगी और एक दिन पहले शाम को याद दिलाऊँगा।",
    },
    "bus_ask": {
        "en": "🚌 Do you take the college bus? Type the stop where you get down (like <code>Porur</code>). You can add more than one stop.",
        "ta": "🚌 கல்லூரி பஸ்ஸில் செல்கிறீர்களா? நீங்கள் இறங்கும் நிறுத்தத்தை தட்டச்சு செய்யுங்கள் (எ.கா. <code>Porur</code>). ஒன்றுக்கு மேற்பட்டவை சேர்க்கலாம்.",
        "te": "🚌 కాలేజీ బస్సులో వెళ్తారా? మీరు దిగే స్టాప్ టైప్ చేయండి (ఉదా. <code>Porur</code>). ఒకటి కంటే ఎక్కువ స్టాప్‌లు జోడించవచ్చు.",
        "hi": "🚌 क्या आप कॉलेज बस से जाते हैं? जिस स्टॉप पर उतरते हैं वह लिखें (जैसे <code>Porur</code>)। एक से ज़्यादा स्टॉप जोड़ सकते हैं।",
    },
    "bus_pick": {"en": "🚌 Which one is your stop?", "ta": "🚌 உங்கள் நிறுத்தம் எது?", "te": "🚌 మీ స్టాప్ ఏది?",
                 "hi": "🚌 आपका स्टॉप कौन-सा है?"},
    "bus_saved": {
        "en": "✅ Your stops: <b>{stops}</b>\nEvery day when the bus sheet is posted, I'll send you your bus. Type another stop to add it.",
        "ta": "✅ உங்கள் நிறுத்தங்கள்: <b>{stops}</b>\nதினமும் பஸ் பட்டியல் வந்ததும் உங்கள் பஸ்ஸை அனுப்புவேன். மேலும் சேர்க்க இன்னொரு நிறுத்தத்தை தட்டச்சு செய்யுங்கள்.",
        "te": "✅ మీ స్టాప్‌లు: <b>{stops}</b>\nప్రతిరోజూ బస్ లిస్ట్ రాగానే మీ బస్ పంపుతాను. ఇంకో స్టాప్ జోడించడానికి టైప్ చేయండి.",
        "hi": "✅ आपके स्टॉप: <b>{stops}</b>\nरोज़ बस लिस्ट आते ही आपकी बस भेज दूँगा। और स्टॉप जोड़ने के लिए उसका नाम लिखें।",
    },
    "bus_not_rider": {
        "en": "🚶 OK, no college bus for you. Changed your mind? /mybus",
        "ta": "🚶 சரி, உங்களுக்கு கல்லூரி பஸ் இல்லை. மாற்ற வேண்டுமா? /mybus",
        "te": "🚶 సరే, మీకు కాలేజీ బస్ లేదు. మార్చాలా? /mybus",
        "hi": "🚶 ठीक है, आप कॉलेज बस नहीं लेते। बदलना है? /mybus",
    },
    "bus_head": {"en": "🚌 <b>Your bus · {day}</b>{drop}", "ta": "🚌 <b>உங்கள் பஸ் · {day}</b>{drop}",
                 "te": "🚌 <b>మీ బస్ · {day}</b>{drop}", "hi": "🚌 <b>आपकी बस · {day}</b>{drop}"},
    "bus_correction": {"en": "🔁 <b>Correction!</b>", "ta": "🔁 <b>திருத்தம்!</b>", "te": "🔁 <b>సవరణ!</b>",
                       "hi": "🔁 <b>सुधार!</b>"},
    "bus_line": {"en": "📍 {stop} → <b>Bus {bus}</b> ({route} route)", "ta": "📍 {stop} → <b>பஸ் {bus}</b> ({route} வழி)",
                 "te": "📍 {stop} → <b>బస్ {bus}</b> ({route} రూట్)", "hi": "📍 {stop} → <b>बस {bus}</b> ({route} रूट)"},
    "bus_also": {"en": " · also Bus {buses}", "ta": " · பஸ் {buses} கூட", "te": " · బస్ {buses} కూడా",
                 "hi": " · बस {buses} भी"},
    "bus_missing": {"en": "📍 {stop}: not on today's sheet.", "ta": "📍 {stop}: இன்றைய பட்டியலில் இல்லை.",
                    "te": "📍 {stop}: ఈరోజు లిస్ట్‌లో లేదు.", "hi": "📍 {stop}: आज की लिस्ट में नहीं है।"},
    "bus_near": {"en": " Nearest: Bus {buses}", "ta": " அருகில்: பஸ் {buses}", "te": " దగ్గరలో: బస్ {buses}",
                 "hi": " पास में: बस {buses}"},
    "bus_changed": {"en": "⚠️ <b>Changed!</b> Yesterday: Bus {old}", "ta": "⚠️ <b>மாறியுள்ளது!</b> நேற்று: பஸ் {old}",
                    "te": "⚠️ <b>మారింది!</b> నిన్న: బస్ {old}", "hi": "⚠️ <b>बदल गई!</b> कल: बस {old}"},
    "bus_holiday": {
        "en": "🏖 No college bus today. Back on <b>{back}</b>.",
        "ta": "🏖 இன்று கல்லூரி பஸ் இல்லை. மீண்டும் <b>{back}</b> அன்று.",
        "te": "🏖 ఈరోజు కాలేజీ బస్ లేదు. మళ్ళీ <b>{back}</b> నుండి.",
        "hi": "🏖 आज कॉलेज बस नहीं है। फिर <b>{back}</b> से।",
    },
    "bus_not_yet": {
        "en": "🚌 Today's bus sheet isn't posted yet. I'll send your bus ({stops}) as soon as it is.",
        "ta": "🚌 இன்றைய பஸ் பட்டியல் இன்னும் வரவில்லை. வந்தவுடன் உங்கள் பஸ்ஸை ({stops}) அனுப்புவேன்.",
        "te": "🚌 ఈరోజు బస్ లిస్ట్ ఇంకా రాలేదు. రాగానే మీ బస్ ({stops}) పంపుతాను.",
        "hi": "🚌 आज की बस लिस्ट अभी नहीं आई। आते ही आपकी बस ({stops}) भेज दूँगा।",
    },
    "seat_check": {"en": "Always double-check with the notice board.", "ta": "நோட்டீஸ் போர்டிலும் சரிபார்க்கவும்.",
                   "te": "నోటీస్ బోర్డ్‌లో కూడా చెక్ చేయండి.", "hi": "नोटिस बोर्ड पर भी ज़रूर देखें।"},
    "seat_alert": {
        "tel": "🪑 <b>Mee seat</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "tal": "🪑 <b>Unga seat</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "hil": "🪑 <b>Aapki seat</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "en": "🪑 <b>Your seat</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "ta": "🪑 <b>உங்கள் இருக்கை</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "te": "🪑 <b>మీ సీటు</b> ({title})\n<b>{where}</b>\nID: {roll}",
        "hi": "🪑 <b>आपकी सीट</b> ({title})\n<b>{where}</b>\nID: {roll}",
    },
    "newest": {"en": "🆕 <b>Newest files</b>", "ta": "🆕 <b>புதிய கோப்புகள்</b>", "te": "🆕 <b>కొత్త ఫైళ్లు</b>",
               "hi": "🆕 <b>नई फ़ाइलें</b>"},
    "empty_cat": {"en": "{cat}: nothing here yet.", "ta": "{cat}: இன்னும் எதுவும் இல்லை.", "te": "{cat}: ఇంకా ఏమీ లేదు.",
                  "hi": "{cat}: अभी कुछ नहीं है।"},
    "no_files": {"en": "No files yet.", "ta": "இன்னும் கோப்புகள் இல்லை.", "te": "ఇంకా ఫైళ్లు లేవు.", "hi": "अभी कोई फ़ाइल नहीं।"},
    "file_gone": {"en": "Sorry, that file was removed. Try searching for it.", "ta": "மன்னிக்கவும், அந்த கோப்பு நீக்கப்பட்டது. தேடிப் பாருங்கள்.",
                  "te": "క్షమించండి, ఆ ఫైల్ తీసేశారు. సెర్చ్ చేసి చూడండి.", "hi": "माफ़ कीजिए, वह फ़ाइल हटा दी गई। खोजकर देखें।"},
    "newest_version": {"en": "🔁 <i>This is the newest version.</i>", "ta": "🔁 <i>இது புதிய பதிப்பு.</i>",
                       "te": "🔁 <i>ఇది కొత్త వెర్షన్.</i>", "hi": "🔁 <i>यह नया संस्करण है।</i>"},
    "not_this": {"en": "🔎 Not this? See {n} more", "ta": "🔎 இது இல்லையா? மேலும் {n}", "te": "🔎 ఇది కాదా? ఇంకా {n}",
                 "hi": "🔎 यह नहीं? {n} और देखें"},
    "wrong_file": {"en": "❌ Wrong file?", "ta": "❌ தவறான கோப்பா?", "te": "❌ తప్పు ఫైలా?", "hi": "❌ ग़लत फ़ाइल?"},
    "wrong_thanks": {"en": "Thanks! I told the admins.", "ta": "நன்றி! நிர்வாகிகளுக்கு தெரிவித்தேன்.",
                     "te": "ధన్యవాదాలు! అడ్మిన్‌లకు చెప్పాను.", "hi": "धन्यवाद! मैंने एडमिन को बता दिया।"},
    "share": {"en": "🔗 Share", "ta": "🔗 பகிர்", "te": "🔗 షేర్", "hi": "🔗 शेयर"},
    "only_admins": {
        "en": "📥 Only class reps, teachers, HODs and the dean can add files. To find a file, just type a word like <code>cn qb</code>.",
        "ta": "📥 CR, ஆசிரியர்கள், HOD மற்றும் டீன் மட்டுமே கோப்புகளைச் சேர்க்க முடியும். கோப்பைக் கண்டுபிடிக்க <code>cn qb</code> போன்ற சொல்லைத் தட்டச்சு செய்யுங்கள்.",
        "te": "📥 CR, టీచర్లు, HOD, డీన్ మాత్రమే ఫైళ్లు జోడించగలరు. ఫైల్ కోసం <code>cn qb</code> లాంటి పదం టైప్ చేయండి.",
        "hi": "📥 सिर्फ़ CR, टीचर, HOD और डीन फ़ाइलें जोड़ सकते हैं। फ़ाइल ढूँढने के लिए <code>cn qb</code> जैसा शब्द लिखें।",
    },
    "ask_intro": {
        "en": "🤖 Ask about your notes, e.g. <code>/ask topics in cn unit 3</code>",
        "ta": "🤖 உங்கள் குறிப்புகளைப் பற்றி கேளுங்கள், உதா. <code>/ask cn unit 3 topics</code>",
        "te": "🤖 మీ నోట్స్ గురించి అడగండి, ఉదా. <code>/ask cn unit 3 topics</code>",
        "hi": "🤖 अपने नोट्स के बारे में पूछें, जैसे <code>/ask cn unit 3 topics</code>",
    },
    "ask_off": {"en": "🤖 Ask mode isn't switched on yet. You can still search files by typing a word.",
                "ta": "🤖 கேள்வி முறை இன்னும் இயக்கப்படவில்லை. சொல்லைத் தட்டச்சு செய்து கோப்புகளைத் தேடலாம்.",
                "te": "🤖 Ask మోడ్ ఇంకా ఆన్ కాలేదు. పదం టైప్ చేసి ఫైళ్లు వెతకవచ్చు.",
                "hi": "🤖 Ask मोड अभी चालू नहीं है। शब्द लिखकर फ़ाइलें खोज सकते हैं।"},
    "ask_busy": {"en": "🤖 The AI is busy right now. Please try again in a minute.",
                 "ta": "🤖 AI இப்போது பிஸியாக உள்ளது. ஒரு நிமிடம் கழித்து முயற்சிக்கவும்.",
                 "te": "🤖 AI ఇప్పుడు బిజీగా ఉంది. ఒక నిమిషం తర్వాత ప్రయత్నించండి.",
                 "hi": "🤖 AI अभी व्यस्त है। एक मिनट बाद फिर कोशिश करें।"},
    "ask_none": {"en": "🤖 I couldn't find the answer in the uploaded files. Try searching for the file, or ask your teacher.",
                 "ta": "🤖 பதிவேற்றிய கோப்புகளில் பதில் கிடைக்கவில்லை. கோப்பைத் தேடுங்கள் அல்லது ஆசிரியரிடம் கேளுங்கள்.",
                 "te": "🤖 అప్‌లోడ్ చేసిన ఫైళ్లలో సమాధానం దొరకలేదు. ఫైల్ వెతకండి లేదా టీచర్‌ని అడగండి.",
                 "hi": "🤖 अपलोड की गई फ़ाइलों में जवाब नहीं मिला। फ़ाइल खोजें या टीचर से पूछें।"},
    "ask_head": {"en": "🤖 <b>From your college files:</b>", "ta": "🤖 <b>உங்கள் கல்லூரி கோப்புகளிலிருந்து:</b>",
                 "te": "🤖 <b>మీ కాలేజీ ఫైళ్ల నుంచి:</b>", "hi": "🤖 <b>आपकी कॉलेज फ़ाइलों से:</b>"},
    "ask_note": {"en": "<i>AI answer based only on the files below. Please check them.</i>",
                 "ta": "<i>கீழே உள்ள கோப்புகளை மட்டும் வைத்து AI பதில். சரிபார்க்கவும்.</i>",
                 "te": "<i>కింది ఫైళ్ల ఆధారంగా మాత్రమే AI సమాధానం. ఒకసారి చెక్ చేయండి.</i>",
                 "hi": "<i>सिर्फ़ नीचे की फ़ाइलों पर आधारित AI जवाब। कृपया जाँच लें।</i>"},
    "new_in": {"en": "🔔 New for {who}", "ta": "🔔 {who}-க்கு புதியது", "te": "🔔 {who} కోసం కొత్తది", "hi": "🔔 {who} के लिए नया"},
    "updated_in": {"en": "🔁 Updated for {who}", "ta": "🔁 {who}-க்கு புதுப்பிக்கப்பட்டது", "te": "🔁 {who} కోసం అప్‌డేట్",
                   "hi": "🔁 {who} के लिए अपडेट"},
    "notice": {"en": "📣 <b>Notice</b> from {who}", "ta": "📣 {who} இடமிருந்து <b>அறிவிப்பு</b>",
               "te": "📣 {who} నుంచి <b>నోటీసు</b>", "hi": "📣 {who} की ओर से <b>सूचना</b>"},
    "muted": {"en": "🔕 Class alerts are off. Send /alerts to turn them on.", "ta": "🔕 வகுப்பு அறிவிப்புகள் நிறுத்தப்பட்டன. இயக்க /alerts அனுப்பவும்.",
              "te": "🔕 క్లాస్ అలర్ట్‌లు ఆఫ్. ఆన్ చేయడానికి /alerts పంపండి.", "hi": "🔕 क्लास अलर्ट बंद। चालू करने के लिए /alerts भेजें।"},
    "unmuted": {"en": "🔔 Class alerts are on.", "ta": "🔔 வகுப்பு அறிவிப்புகள் இயங்குகின்றன.", "te": "🔔 క్లాస్ అలర్ట్‌లు ఆన్.",
                "hi": "🔔 क्लास अलर्ट चालू हैं।"},
    "help": {
        "en": "<b>How to use</b>\n🔎 Type what you need: <code>cn qb</code>, <code>dbms unit 3</code>, <code>cia 1 seating</code>. "
              "Any language is fine.\n🪑 Type your ID to find your exam seat (/myseat).\n📅 /myexams your coming exams.\n🚌 /mybus today's bus (type <code>bus</code>).\n🤖 /ask a question about the notes.\n"
              "🆕 /latest newest files · 🔔 /alerts class alerts on/off · 🪪 /myid change your ID\n"
              "⭐ /myfiles your saved files (tap ⭐ Save under any file) · 🔁 type <code>cn repeated questions</code> "
              "for questions that came again and again in previous papers\n"
              "📚 <code>today</code> / <code>tomorrow</code> your classes (/timetable your class timetable) · "
              "🌅 /brief a 7:30 morning message with your day\n"
              "📅 <code>is tomorrow holiday</code> · <code>cia eppudu</code> · /holidays · /schedule the college calendar"
              "\n💰 /fee your fee status",
        "ta": "<b>பயன்படுத்தும் முறை</b>\n🔎 தேவையானதைத் தட்டச்சு செய்யுங்கள்: <code>cn qb</code>, <code>dbms unit 3</code>, <code>cia 1 seating</code>. "
              "எந்த மொழியும் பரவாயில்லை.\n🪑 தேர்வு இருக்கைக்கு உங்கள் ID-ஐ அனுப்புங்கள் (/myseat).\n📅 /myexams உங்கள் வரும் தேர்வுகள்.\n🚌 /mybus இன்றைய பஸ் (<code>bus</code> என தட்டச்சு).\n🤖 /ask குறிப்புகளைப் பற்றி கேளுங்கள்.\n"
              "🆕 /latest புதிய கோப்புகள் · 🔔 /alerts அறிவிப்புகள் · 🪪 /myid ID மாற்ற · 📚 /today · /tomorrow · 📅 /schedule · /holidays · 💰 /fee · 🌅 /brief",
        "te": "<b>ఎలా వాడాలి</b>\n🔎 కావలసింది టైప్ చేయండి: <code>cn qb</code>, <code>dbms unit 3</code>, <code>cia 1 seating</code>. "
              "ఏ భాష అయినా పర్వాలేదు.\n🪑 పరీక్ష సీటు కోసం మీ ID పంపండి (/myseat).\n📅 /myexams మీ రాబోయే పరీక్షలు.\n🚌 /mybus ఈరోజు బస్ (<code>bus</code> అని టైప్).\n🤖 /ask నోట్స్ గురించి అడగండి.\n"
              "🆕 /latest కొత్త ఫైళ్లు · 🔔 /alerts అలర్ట్‌లు · 🪪 /myid ID మార్చండి · 📚 /today · /tomorrow · 📅 /schedule · /holidays · 💰 /fee · 🌅 /brief",
        "hi": "<b>कैसे इस्तेमाल करें</b>\n🔎 जो चाहिए लिखें: <code>cn qb</code>, <code>dbms unit 3</code>, <code>cia 1 seating</code>। "
              "कोई भी भाषा चलेगी।\n🪑 परीक्षा सीट के लिए अपना ID भेजें (/myseat)।\n📅 /myexams आपकी आने वाली परीक्षाएँ।\n🚌 /mybus आज की बस (<code>bus</code> लिखें)।\n🤖 /ask नोट्स के बारे में पूछें।\n"
              "🆕 /latest नई फ़ाइलें · 🔔 /alerts अलर्ट · 🪪 /myid ID बदलें · 📚 /today · /tomorrow · 📅 /schedule · /holidays · 💰 /fee · 🌅 /brief",
    },
    "expired": {"en": "That button is out of date.", "ta": "அந்த பொத்தான் பழையது.", "te": "ఆ బటన్ పాతది.", "hi": "यह बटन पुराना है।"},
    # ---- v3.5
    "ask_now": {"en": "🤖 Type your question now, e.g. <code>what is a lexical analyzer?</code>\nSend <code>cancel</code> to stop.",
                "ta": "🤖 உங்கள் கேள்வியை இப்போது தட்டச்சு செய்யுங்கள், உதா. <code>lexical analyzer என்றால் என்ன?</code>\nநிறுத்த <code>cancel</code> அனுப்பவும்.",
                "te": "🤖 మీ ప్రశ్న ఇప్పుడు టైప్ చేయండి, ఉదా. <code>lexical analyzer అంటే ఏమిటి?</code>\nఆపడానికి <code>cancel</code> పంపండి.",
                "hi": "🤖 अपना सवाल अभी लिखें, जैसे <code>lexical analyzer क्या है?</code>\nरोकने के लिए <code>cancel</code> भेजें।"},
    "ask_file": {"en": "🤖 Ask anything about <b>{title}</b>. Type your question now (or <code>cancel</code>).",
                 "ta": "🤖 <b>{title}</b> பற்றி எதையும் கேளுங்கள். கேள்வியை இப்போது தட்டச்சு செய்யுங்கள் (அல்லது <code>cancel</code>).",
                 "te": "🤖 <b>{title}</b> గురించి ఏదైనా అడగండి. ప్రశ్న ఇప్పుడు టైప్ చేయండి (లేదా <code>cancel</code>).",
                 "hi": "🤖 <b>{title}</b> के बारे में कुछ भी पूछें। सवाल अभी लिखें (या <code>cancel</code>)।"},
    "ask_maybe": {"en": "📎 These files may have it:", "ta": "📎 இந்தக் கோப்புகளில் இருக்கலாம்:",
                  "te": "📎 ఈ ఫైళ్లలో ఉండవచ్చు:", "hi": "📎 इन फ़ाइलों में हो सकता है:"},
    "ask_no_text": {"en": "🤖 I can't read any text in this file, so I can't answer questions about it yet.",
                    "ta": "🤖 இந்தக் கோப்பில் உள்ள உரையைப் படிக்க முடியவில்லை, அதனால் இதைப் பற்றி பதில் சொல்ல முடியாது.",
                    "te": "🤖 ఈ ఫైల్‌లో టెక్స్ట్ చదవలేకపోయాను, అందుకే దీని గురించి సమాధానం చెప్పలేను.",
                    "hi": "🤖 इस फ़ाइल का टेक्स्ट नहीं पढ़ पाया, इसलिए इसके बारे में जवाब नहीं दे सकता।"},
    "cancelled": {"en": "OK, cancelled.", "ta": "சரி, ரத்து செய்யப்பட்டது.", "te": "సరే, రద్దు చేశాను.", "hi": "ठीक है, रद्द किया।"},
    "btn_askfile": {"en": "🤖 Ask this file", "ta": "🤖 இதில் கேள்", "te": "🤖 దీన్ని అడుగు", "hi": "🤖 इससे पूछें"},
    "btn_kp": {"en": "📝 Key points", "ta": "📝 முக்கிய குறிப்புகள்", "te": "📝 ముఖ్యాంశాలు", "hi": "📝 मुख्य बातें"},
    "kp_head": {"en": "📝 <b>Key points: {title}</b>", "ta": "📝 <b>முக்கிய குறிப்புகள்: {title}</b>",
                "te": "📝 <b>ముఖ్యాంశాలు: {title}</b>", "hi": "📝 <b>मुख्य बातें: {title}</b>"},
    "kp_qs": {"en": "❓ <b>Likely exam questions</b>", "ta": "❓ <b>வரக்கூடிய தேர்வு கேள்விகள்</b>",
              "te": "❓ <b>రావచ్చే పరీక్ష ప్రశ్నలు</b>", "hi": "❓ <b>आ सकने वाले परीक्षा प्रश्न</b>"},
    "kp_note": {"en": "<i>Made by AI from this file only. Check the file for the full details.</i>",
                "ta": "<i>இந்தக் கோப்பிலிருந்து மட்டும் AI உருவாக்கியது. முழு விவரங்களுக்கு கோப்பைப் பாருங்கள்.</i>",
                "te": "<i>ఈ ఫైల్ నుంచి మాత్రమే AI తయారు చేసింది. పూర్తి వివరాలకు ఫైల్ చూడండి.</i>",
                "hi": "<i>सिर्फ़ इस फ़ाइल से AI ने बनाया। पूरी जानकारी के लिए फ़ाइल देखें।</i>"},
    "kp_wait": {"en": "📝 Reading the file… (a few seconds)", "ta": "📝 கோப்பைப் படிக்கிறேன்… (சில வினாடிகள்)",
                "te": "📝 ఫైల్ చదువుతున్నాను… (కొన్ని సెకన్లు)", "hi": "📝 फ़ाइल पढ़ रहा हूँ… (कुछ सेकंड)"},
    "send_all": {"en": "📥 Send all ({n})", "ta": "📥 அனைத்தையும் அனுப்பு ({n})", "te": "📥 అన్నీ పంపు ({n})",
                 "hi": "📥 सब भेजें ({n})"},
    "send_first": {"en": "📥 Send first {n}", "ta": "📥 முதல் {n} அனுப்பு", "te": "📥 మొదటి {n} పంపు", "hi": "📥 पहली {n} भेजें"},
    "popular_head": {"en": "🔥 <b>Popular this week</b> (by how many students opened each file)",
                     "ta": "🔥 <b>இந்த வாரம் அதிகம் பார்த்தவை</b> (எத்தனை மாணவர்கள் திறந்தார்கள்)",
                     "te": "🔥 <b>ఈ వారం ఎక్కువగా చూసినవి</b> (ఎంతమంది విద్యార్థులు తెరిచారు)",
                     "hi": "🔥 <b>इस हफ़्ते सबसे ज़्यादा देखी गई</b> (कितने छात्रों ने खोली)"},
    "popular_none": {"en": "🔥 Nothing popular yet this week. Search a file and be the first!",
                     "ta": "🔥 இந்த வாரம் இன்னும் எதுவும் இல்லை. ஒரு கோப்பைத் தேடி முதலில் நீங்கள் இருங்கள்!",
                     "te": "🔥 ఈ వారం ఇంకా ఏమీ లేదు. ఫైల్ వెతికి మొదటివారు మీరే అవ్వండి!",
                     "hi": "🔥 इस हफ़्ते अभी कुछ नहीं। कोई फ़ाइल खोजें और पहले बनें!"},
    "older": {"en": "📦 Older file(s), more than {days} days old:", "ta": "📦 {days} நாட்களுக்கு மேல் பழைய கோப்புகள்:",
              "te": "📦 {days} రోజుల కంటే పాత ఫైళ్లు:", "hi": "📦 {days} दिन से पुरानी फ़ाइलें:"},
}


# ---- v3.6: Tenglish / Tanglish / Hinglish (English letters) and voice
T.update({
    "ask_head": {**T["ask_head"], "tel": "🤖 <b>Mee college files nundi:</b>", "tal": "🤖 <b>Unga college files la irundhu:</b>", "hil": "🤖 <b>Aapki college files se:</b>"},
    "ask_note": {**T["ask_note"], "tel": "<i>Kinda unna files lo unnadi matrame AI cheppindi. Okasari check cheyandi.</i>", "tal": "<i>Keela irukura files la irukuradha vechu mattum AI sonnadhu. Oru thadava check pannunga.</i>", "hil": "<i>Sirf neeche wali files ke basis pe AI ka answer. Ek baar check kar lena.</i>"},
    "ask_none": {**T["ask_none"], "tel": "🤖 Upload chesina files lo answer dorakaledu. File kosam search cheyandi, leda teacher ni adagandi.", "tal": "🤖 Upload panna files la answer kidaikala. File ah search pannunga, illa teacher kitta kelunga.", "hil": "🤖 Upload ki hui files mein answer nahi mila. File search karo, ya teacher se pucho."},
    "ask_now": {**T["ask_now"], "tel": "🤖 Mee question ippudu type cheyandi, e.g. <code>IR ante enti?</code>\nAapadaniki <code>cancel</code> pampandi.", "tal": "🤖 Unga question ah ippo type pannunga, e.g. <code>IR na enna?</code>\nNiruththa <code>cancel</code> anupunga.", "hil": "🤖 Apna question abhi type karo, e.g. <code>IR kya hai?</code>\nRokne ke liye <code>cancel</code> bhejo."},
    "ask_maybe": {**T["ask_maybe"], "tel": "📎 Ee files lo undochu:", "tal": "📎 Indha files la irukalam:", "hil": "📎 In files mein ho sakta hai:"},
    "ask_busy": {**T["ask_busy"], "tel": "🤖 AI ippudu busy ga undi. Oka nimisham tarvata try cheyandi.", "tal": "🤖 AI ippo busy ah iruku. Oru nimisham kalichu try pannunga.", "hil": "🤖 AI abhi busy hai. Ek minute baad try karo."},
    "ask_file": {**T["ask_file"], "tel": "🤖 <b>{title}</b> gurinchi emaina adagandi. Question ippudu type cheyandi (leda <code>cancel</code>).", "tal": "🤖 <b>{title}</b> pathi edhu venaalum kelunga. Question ah ippo type pannunga (illa <code>cancel</code>).", "hil": "🤖 <b>{title}</b> ke baare mein kuch bhi pucho. Question abhi type karo (ya <code>cancel</code>)."},
    "kp_head": {**T["kp_head"], "tel": "📝 <b>Mukhyamaina points: {title}</b>", "tal": "📝 <b>Mukkiyamana points: {title}</b>", "hil": "📝 <b>Main points: {title}</b>"},
    "kp_qs": {**T["kp_qs"], "tel": "❓ <b>Exam lo raavachina questions</b>", "tal": "❓ <b>Exam la varakoodiya questions</b>", "hil": "❓ <b>Exam mein aa sakne wale questions</b>"},
    "kp_note": {**T["kp_note"], "tel": "<i>Ee file nundi matrame AI tayaru chesindi. Full details kosam file chudandi.</i>", "tal": "<i>Indha file la irundhu mattum AI ready pannadhu. Full details ku file ah paarunga.</i>", "hil": "<i>Sirf is file se AI ne banaya. Full details ke liye file dekho.</i>"},
    "results": {**T["results"], "tel": "🔎 “{q}” kosam <b>{n}</b> file(s)", "tal": "🔎 “{q}” ku <b>{n}</b> file(s)", "hil": "🔎 “{q}” ke liye <b>{n}</b> file(s)"},
    "tap_file": {**T["tap_file"], "tel": "File kosam tap cheyandi:", "tal": "File venumna tap pannunga:", "hil": "File lene ke liye tap karo:"},
    "not_found": {**T["not_found"], "tel": "😕 “{q}” inka upload cheyaledu.\n\nAdmins ki cheppanu. Chinna word try cheyandi (e.g. <code>dbms</code>) leda category chudandi.", "tal": "😕 “{q}” innum upload aagala.\n\nAdmins ku solliten. Chinna word try pannunga (e.g. <code>dbms</code>) illa category paarunga.", "hil": "😕 “{q}” abhi upload nahi hua.\n\nAdmins ko bata diya. Chhota word try karo (e.g. <code>dbms</code>) ya category dekho."},
    "did_you_mean": {**T["did_you_mean"], "tel": "🤔 <b>Meeru adigindi idena…</b>", "tal": "🤔 <b>Neenga kettadhu idhuva…</b>", "hil": "🤔 <b>Kya aapka matlab yeh tha…</b>"},
    "cancelled": {**T["cancelled"], "tel": "Sare, cancel chesanu.", "tal": "Seri, cancel panniten.", "hil": "Theek hai, cancel kar diya."},
    "heard": {"en": "🎤 I heard: <i>{text}</i>", "tel": "🎤 Vinnadi: <i>{text}</i>", "tal": "🎤 Ketadhu: <i>{text}</i>", "hil": "🎤 Suna: <i>{text}</i>"},
    "voice_fail": {"en": "🎤 I couldn't understand that voice note. Please try again, or type it.", "tel": "🎤 Aa voice note ardham kaaledu. Malli try cheyandi, leda type cheyandi.", "tal": "🎤 Andha voice note puriyala. Thirumba try pannunga, illa type pannunga.", "hil": "🎤 Voice note samajh nahi aaya. Phir se try karo, ya type karo."},
    "voice_off": {"en": "🎤 Voice questions aren't switched on yet. Please type your question.", "tel": "🎤 Voice questions inka on cheyaledu. Mee question type cheyandi.", "tal": "🎤 Voice questions innum on aagala. Unga question ah type pannunga.", "hil": "🎤 Voice questions abhi on nahi hain. Apna question type karo."},
    "btn_more": {"en": "💬 Explain more", "tel": "💬 Inka vivaramga cheppu", "tal": "💬 Innum vilakkama sollu", "hil": "💬 Aur detail mein batao"},
    "lang_head": {"en": "🌐 <b>Reply language</b> (now: {now})\nPick how the bot should reply. <b>Auto</b> follows how you type.", "tel": "🌐 <b>Reply language</b> (ippudu: {now})\nBot ela reply ivvalo select cheyandi. <b>Auto</b> = meeru type chesinattu.", "tal": "🌐 <b>Reply language</b> (ippo: {now})\nBot epdi reply pannanum nu select pannunga. <b>Auto</b> = neenga type pannra maadhiri.", "hil": "🌐 <b>Reply language</b> (abhi: {now})\nBot kaise reply kare, select karo. <b>Auto</b> = jaise aap type karte ho."},
    "lang_saved": {"en": "✅ Replies will now come in <b>{name}</b>.", "tel": "✅ Ikanunchi replies <b>{name}</b> lo vastayi.", "tal": "✅ Ini replies <b>{name}</b> la varum.", "hil": "✅ Ab replies <b>{name}</b> mein aayenge."},
})


# ---- v3.7: saved files, repeated questions, requests, personal timetable
T.update({
    "btn_save": {"en": "⭐ Save", "tel": "⭐ Save", "tal": "⭐ Save", "hil": "⭐ Save"},
    "saved_on": {"en": "⭐ Saved to My files", "tel": "⭐ My files lo save ayindi", "tal": "⭐ My files la save aagiduchu", "hil": "⭐ My files mein save ho gaya"},
    "saved_off": {"en": "Removed from My files", "tel": "My files nundi teesesanu", "tal": "My files la irundhu eduthuten", "hil": "My files se hata diya"},
    "myfiles_head": {"en": "⭐ <b>My files</b> (tap to open)", "tel": "⭐ <b>My files</b> (open cheyadaniki tap cheyandi)", "tal": "⭐ <b>My files</b> (open panna tap pannunga)", "hil": "⭐ <b>My files</b> (kholne ke liye tap karo)"},
    "myfiles_none": {"en": "⭐ No saved files yet. Open any file and tap ⭐ Save.", "tel": "⭐ Inka emi save cheyaledu. Edaina file open chesi ⭐ Save tap cheyandi.", "tal": "⭐ Innum edhuvum save pannala. Edhavadhu file ah open panni ⭐ Save tap pannunga.", "hil": "⭐ Abhi kuch save nahi kiya. Koi bhi file kholo aur ⭐ Save tap karo."},
    "btn_repeated": {"en": "🔁 Repeated questions", "tel": "🔁 Repeated questions", "tal": "🔁 Repeated questions", "hil": "🔁 Repeated questions"},
    "rep_head": {"en": "🔁 <b>Repeated questions: {subject}</b>\nFrom {n} previous papers, most repeated first:", "tel": "🔁 <b>Repeated questions: {subject}</b>\n{n} previous papers nundi, ekkuva sarlu vachinavi mundu:", "tal": "🔁 <b>Repeated questions: {subject}</b>\n{n} previous papers la irundhu, adhigama vandhadhu modhalla:", "hil": "🔁 <b>Repeated questions: {subject}</b>\n{n} previous papers se, sabse zyada aane wale pehle:"},
    "rep_none": {"en": "🔁 No question came twice in the {n} paper(s) I have for {subject}.", "tel": "🔁 {subject} ki unna {n} paper(s) lo ye question rendu sarlu raaledu.", "tal": "🔁 {subject} ku irukura {n} paper(s) la endha question um rendu thadava varala.", "hil": "🔁 {subject} ke {n} paper(s) mein koi question do baar nahi aaya."},
    "rep_few": {"en": "🔁 I need at least 2 previous papers for <b>{subject}</b> (I have {n}). Ask your CR to upload more!", "tel": "🔁 <b>{subject}</b> ki kanisam 2 previous papers kavali (naa daggara {n} unnayi). Mee CR ni upload cheyyamani adagandi!", "tal": "🔁 <b>{subject}</b> ku kuraindhadhu 2 previous papers venum (ennanda {n} iruku). Unga CR kitta upload panna sollunga!", "hil": "🔁 <b>{subject}</b> ke kam se kam 2 previous papers chahiye (mere paas {n} hai). Apne CR se upload karwao!"},
    "btn_request": {"en": "📩 Request this file", "tel": "📩 Ee file request cheyyi", "tal": "📩 Indha file request pannu", "hil": "📩 Yeh file request karo"},
    "req_done": {"en": "📩 Requested! {who} will be told, and you'll get the file here as soon as it's uploaded.", "tel": "📩 Request pampanu! {who} ki teliyajestanu, upload avvagane file ikkade vastundi.", "tal": "📩 Request anupiten! {who} ku solren, upload aana udane file inga varum.", "hil": "📩 Request bhej diya! {who} ko bataya, upload hote hi file yahin aa jayegi."},
    "req_again": {"en": "📩 You already asked for this. You'll get it here as soon as it's uploaded.", "tel": "📩 Meeru idi already adigaru. Upload avvagane ikkade vastundi.", "tal": "📩 Neenga idha already kettinga. Upload aana udane inga varum.", "hil": "📩 Aap yeh pehle hi maang chuke ho. Upload hote hi yahin aa jayegi."},
    "req_found": {"en": "📬 The file you asked for (“{q}”) is here!", "tel": "📬 Meeru adigina file (“{q}”) vachindi!", "tal": "📬 Neenga ketta file (“{q}”) vandhiduchu!", "hil": "📬 Aapki maangi hui file (“{q}”) aa gayi!"},
    "tt_alert": {"en": "📅 <b>{title}</b>\nYour exams:\n{lines}\n\nAny time: /myexams", "tel": "📅 <b>{title}</b>\nMee exams:\n{lines}\n\nEppudaina: /myexams", "tal": "📅 <b>{title}</b>\nUnga exams:\n{lines}\n\nEppo venaalum: /myexams", "hil": "📅 <b>{title}</b>\nAapke exams:\n{lines}\n\nKabhi bhi: /myexams"},
    "btn_files": {"en": "📄 Show the files", "tel": "📄 Files chupinchu", "tal": "📄 Files kaattu", "hil": "📄 Files dikhao"},
})


def t(key: str, lang: str = "en", **kw) -> str:
    table = T.get(key, {})
    text = table.get(lang) or table.get("en") or key  # Tenglish/Tanglish/Hinglish fall back to English, not script
    try:
        return text.format(**kw)
    except (KeyError, IndexError):
        return text


T.update({  # ---- v4: many colleges
    "join_first": {
        "en": "👋 Welcome to <b>CampusBot</b>!\n\nTo start, join your college: tap the join link your college "
              "shared, scan its QR poster, or type the join code (e.g. <code>join ABCD2345</code>).\n\n"
              "No code yet? Ask your CR or class teacher.",
        "tel": "👋 <b>CampusBot</b> ki welcome!\n\nStart cheyyadaniki mee college lo join avvandi: mee college pampina "
               "join link tap cheyandi, QR poster scan cheyandi, leda join code type cheyandi (e.g. <code>join ABCD2345</code>)."
               "\n\nCode ledha? Mee CR ni leda class teacher ni adagandi.",
        "tal": "👋 <b>CampusBot</b> ku welcome!\n\nStart panna unga college la join pannunga: unga college anupuna join "
               "link ah tap pannunga, QR poster ah scan pannunga, illana join code type pannunga (e.g. <code>join ABCD2345</code>)."
               "\n\nCode illaya? Unga CR kitta illana class teacher kitta kelunga.",
        "hil": "👋 <b>CampusBot</b> mein welcome!\n\nShuru karne ke liye apne college mein join karo: college ka bheja join "
               "link tap karo, QR poster scan karo, ya join code type karo (e.g. <code>join ABCD2345</code>).\n\n"
               "Code nahi hai? Apne CR ya class teacher se pucho.",
    },
    "ai_limit": {
        "en": "🧠 Today's AI limit for your college is used up. Search still works. Try tomorrow.",
        "tel": "🧠 Ee roju mee college AI limit aipoyindi. Search inka work avutundi. Repu try cheyandi.",
        "tal": "🧠 Inniku unga college oda AI limit mudinjiduchu. Search innum work aagum. Naalaiku try pannunga.",
        "hil": "🧠 Aaj aapke college ki AI limit khatam ho gayi. Search abhi bhi chalega. Kal try karo.",
    },
})


T.update({  # ---- v4.1: fee reminders
    "fee_btn_paid": {"en": "✅ I paid", "tel": "✅ Kattesanu", "tal": "✅ Kattiten", "hil": "✅ Bhar diya"},
    "fee_btn_pending": {"en": "⏳ Pending", "tel": "⏳ Inka kattaledu", "tal": "⏳ Innum kattala", "hil": "⏳ Abhi baaki hai"},
    "fee_ask": {"en": "💰 <b>{fee}</b>: due <b>{due}</b>.\nHave you paid it?",
                "tel": "💰 <b>{fee}</b>: last date <b>{due}</b>.\nMeeru kattesara?",
                "tal": "💰 <b>{fee}</b>: last date <b>{due}</b>.\nNeenga kattiteengala?",
                "hil": "💰 <b>{fee}</b>: last date <b>{due}</b>.\nKya aapne bhar diya?"},
    "fee_remind": {"en": "💰 Your <b>{fee}</b> is pending. Due <b>{due}</b>.",
                   "tel": "💰 Mee <b>{fee}</b> inka pending undi. Last date <b>{due}</b>.",
                   "tal": "💰 Unga <b>{fee}</b> innum pending la iruku. Last date <b>{due}</b>.",
                   "hil": "💰 Aapki <b>{fee}</b> abhi pending hai. Last date <b>{due}</b>."},
    "fee_last": {"en": "⚠️ Today is the last day to pay <b>{fee}</b>.",
                 "tel": "⚠️ <b>{fee}</b> kattadaniki ivale last day.",
                 "tal": "⚠️ <b>{fee}</b> katta indha naal dhaan last day.",
                 "hil": "⚠️ <b>{fee}</b> bharne ka aaj last day hai."},
    "fee_late": {"en": "💰 Your <b>{fee}</b> is still pending (the deadline was {due}). Please pay soon.",
                 "tel": "💰 Mee <b>{fee}</b> inka pending undi (last date {due} ayipoyindi). Twaraga kattandi.",
                 "tal": "💰 Unga <b>{fee}</b> innum pending (last date {due} mudinjiduchu). Seekiram kattunga.",
                 "hil": "💰 Aapki <b>{fee}</b> abhi bhi pending hai (last date {due} nikal gayi). Jaldi bhariye."},
    "fee_pending_ok": {"en": "⏳ OK. I'll remind you every day at 6 PM until you've paid (due {due}). Tap ✅ once you pay.",
                       "tel": "⏳ Sare. Meeru kattevaraku roju 6 PM ki gurthu chestanu (last date {due}). Kattaka ✅ tap cheyandi.",
                       "tal": "⏳ Sari. Neenga kattura varaikum dhinamum 6 PM ku nyabagam paduthuren (last date {due}). Kattina apram ✅ tap pannunga.",
                       "hil": "⏳ Theek hai. Jab tak aap nahi bharte, roz 6 PM ko yaad dilaunga (last date {due}). Bharne ke baad ✅ tap karo."},
    "fee_claimed": {"en": "🧾 Thanks! No more reminders. Your class teacher will check it (on Wednesday or Saturday).\n\nIf you like, send the receipt photo or type the transaction ID now: it helps your teacher check faster.",
                    "tel": "🧾 Thanks! Ika reminders raavu. Mee class teacher check chestaru (Wednesday leda Saturday).\n\nKavalante receipt photo pampandi leda transaction ID type cheyandi: teacher ki twaraga check avutundi.",
                    "tal": "🧾 Thanks! Ini reminders varaadhu. Unga class teacher check pannuvaanga (Wednesday illa Saturday).\n\nVenumna receipt photo anuppunga illa transaction ID type pannunga: teacher ku seekiram check aagum.",
                    "hil": "🧾 Thanks! Ab reminders nahi aayenge. Aapke class teacher check karenge (Wednesday ya Saturday).\n\nChaho to receipt photo bhejo ya transaction ID type karo: teacher jaldi check kar payenge."},
    "fee_proof_ok": {"en": "🧾 Got it, your class teacher will see it.", "tel": "🧾 Vachindi, mee class teacher chustaru.",
                     "tal": "🧾 Kidaichiduchu, unga class teacher paapaanga.", "hil": "🧾 Mil gaya, aapke class teacher dekhenge."},
    "fee_already_paid": {"en": "✅ Your class teacher already confirmed this fee. Nothing to do.",
                         "tel": "✅ Mee class teacher already confirm chesaru. Emi cheyakkarledu.",
                         "tal": "✅ Unga class teacher already confirm pannitaanga. Onnum panna vendaam.",
                         "hil": "✅ Aapke class teacher ne pehle hi confirm kar diya. Kuch karne ki zarurat nahi."},
    "fee_confirmed": {"en": "✅ Your class teacher confirmed your <b>{fee}</b> payment. Thank you!",
                      "tel": "✅ Mee <b>{fee}</b> payment ni class teacher confirm chesaru. Thank you!",
                      "tal": "✅ Unga <b>{fee}</b> payment ah class teacher confirm pannitaanga. Thank you!",
                      "hil": "✅ Aapke class teacher ne <b>{fee}</b> payment confirm kar diya. Thank you!"},
    "fee_rejected": {"en": "❌ Your class teacher couldn't find your <b>{fee}</b> payment. Please pay, or talk to them. I'll remind you every day from tomorrow.",
                     "tel": "❌ Mee <b>{fee}</b> payment class teacher ki dorakaledu. Dayachesi kattandi leda vallatho matladandi. Repatinunchi roju gurthu chestanu.",
                     "tal": "❌ Unga <b>{fee}</b> payment ah class teacher ku kandupidikka mudiyala. Kattunga illa avangakitta pesunga. Naalaila irundhu dhinamum nyabagam paduthuren.",
                     "hil": "❌ Aapke class teacher ko <b>{fee}</b> payment nahi mili. Bhar do, ya unse baat karo. Kal se roz yaad dilaunga."},
    "fee_none": {"en": "💰 No fee is due right now.", "tel": "💰 Ippudu emi fee due ledu.", "tal": "💰 Ippo endha fee um due illa.",
                 "hil": "💰 Abhi koi fee due nahi hai."},
})
