"""
Guided voice interview: after the family's first free story, the app asks one question at a time,
aloud, until the claim is complete: what happened, when, where, what was damaged (with the details
relief rules need), which papers survive, name, phone, and family situation.

The server decides the next question from what is still missing, so the order is the same whatever
the family said first, and nothing needed for the relief amount is forgotten. Questions are written
here in all 6 languages (not generated), so they are always clear, even when the AI is off.
Each topic is asked at most twice; then it is left for the officer ("not known"), never asked forever.
"""
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

HOUSE_ITEMS = {"fully_damaged_plain", "fully_damaged_hilly", "partially_damaged_pucca", "partially_damaged_kutcha",
               "hut_damaged", "cattle_shed"}
CROP_ITEMS = {"rainfed", "irrigated", "perennial"}
ANIMAL_ITEMS = {"milch_large", "milch_small", "draught_large", "draught_small", "poultry"}
MAX_ASKS = 2

# order matters: the story first, then what relief rules need, then who to pay and how to reach them
TOPICS = ["what", "when", "where", "damage", "house_detail", "crop_detail", "animal_detail", "documents",
          "name", "phone", "family"]
ASK_ONCE = {"documents", "family"}  # any answer completes them (there may be nothing to report)

Q: Dict[str, Dict[str, str]] = {
    "what": {
        "en": "What happened? Which disaster was it, and how did it damage your home or fields?",
        "hi": "क्या हुआ था? कौन-सी आपदा थी, और उससे आपके घर या खेत को कैसे नुकसान हुआ?",
        "bn": "কী হয়েছিল? কোন দুর্যোগ, আর তাতে আপনার বাড়ি বা জমির কীভাবে ক্ষতি হল?",
        "mr": "काय घडले? कोणती आपत्ती होती, आणि त्यामुळे तुमच्या घराचे किंवा शेताचे कसे नुकसान झाले?",
        "ta": "என்ன நடந்தது? எந்தப் பேரிடர், அது உங்கள் வீட்டையோ வயலையோ எப்படி சேதப்படுத்தியது?",
        "te": "ఏమి జరిగింది? ఏ విపత్తు, అది మీ ఇంటిని లేదా పొలాన్ని ఎలా దెబ్బతీసింది?",
    },
    "when": {
        "en": "When did it happen? Tell us the date, or how many days ago.",
        "hi": "यह कब हुआ? तारीख बताइए, या कितने दिन पहले।",
        "bn": "এটা কবে হয়েছিল? তারিখ বলুন, বা কত দিন আগে।",
        "mr": "हे कधी घडले? तारीख सांगा, किंवा किती दिवसांपूर्वी.",
        "ta": "இது எப்போது நடந்தது? தேதி அல்லது எத்தனை நாட்களுக்கு முன் என்று சொல்லுங்கள்.",
        "te": "ఇది ఎప్పుడు జరిగింది? తేదీ చెప్పండి, లేదా ఎన్ని రోజుల క్రితం.",
    },
    "where": {
        "en": "Where is your home? Tell us your village, block and district.",
        "hi": "आपका घर कहाँ है? अपना गाँव, ब्लॉक और ज़िला बताइए।",
        "bn": "আপনার বাড়ি কোথায়? আপনার গ্রাম, ব্লক আর জেলা বলুন।",
        "mr": "तुमचे घर कुठे आहे? तुमचे गाव, तालुका आणि जिल्हा सांगा.",
        "ta": "உங்கள் வீடு எங்கே? உங்கள் கிராமம், வட்டாரம், மாவட்டம் சொல்லுங்கள்.",
        "te": "మీ ఇల్లు ఎక్కడ? మీ గ్రామం, మండలం, జిల్లా చెప్పండి.",
    },
    "damage": {
        "en": "What was damaged or lost? Your house, crops, animals, or things at home?",
        "hi": "क्या टूटा या खो गया? आपका घर, फ़सल, पशु, या घर का सामान?",
        "bn": "কী ভেঙেছে বা হারিয়েছে? আপনার বাড়ি, ফসল, পশু, নাকি ঘরের জিনিস?",
        "mr": "काय तुटले किंवा गमावले? तुमचे घर, पीक, जनावरे, की घरातील सामान?",
        "ta": "என்ன சேதமானது அல்லது இழந்தீர்கள்? வீடு, பயிர், கால்நடைகள், அல்லது வீட்டுப் பொருட்கள்?",
        "te": "ఏమి దెబ్బతింది లేదా పోయింది? మీ ఇల్లు, పంట, పశువులు, లేదా ఇంట్లో వస్తువులు?",
    },
    "house_detail": {
        "en": "About your house: is it pucca or kutcha, and was it fully broken or partly damaged?",
        "hi": "आपके घर के बारे में: घर पक्का है या कच्चा, और पूरा टूटा या थोड़ा नुकसान हुआ?",
        "bn": "আপনার বাড়ির কথা: বাড়ি পাকা না কাঁচা, আর পুরো ভেঙেছে না আংশিক ক্ষতি হয়েছে?",
        "mr": "तुमच्या घराबद्दल: घर पक्के आहे की कच्चे, आणि पूर्ण पडले की अंशतः नुकसान झाले?",
        "ta": "உங்கள் வீடு பற்றி: கான்கிரீட் வீடா மண் வீடா, முழுவதும் இடிந்ததா அல்லது பகுதியாக சேதமா?",
        "te": "మీ ఇల్లు గురించి: పక్కా ఇల్లా కచ్చా ఇల్లా, పూర్తిగా కూలిందా లేక కొంత దెబ్బతిందా?",
    },
    "crop_detail": {
        "en": "About your crops: how much land was damaged, in bigha or acres, and was it irrigated or rain-fed?",
        "hi": "आपकी फ़सल के बारे में: कितनी ज़मीन पर नुकसान हुआ, बीघा या एकड़ में, और सिंचित थी या बारिश पर?",
        "bn": "আপনার ফসলের কথা: কত জমির ক্ষতি হয়েছে, বিঘা বা একরে, আর সেচের জমি না বৃষ্টির উপর নির্ভর?",
        "mr": "तुमच्या पिकाबद्दल: किती जमिनीचे नुकसान झाले, एकर किंवा गुंठ्यात, आणि बागायती होती की कोरडवाहू?",
        "ta": "உங்கள் பயிர் பற்றி: எவ்வளவு நிலம் சேதமானது, ஏக்கரில், அது பாசன நிலமா மானாவாரியா?",
        "te": "మీ పంట గురించి: ఎంత భూమి దెబ్బతింది, ఎకరాల్లో, అది సాగునీటి భూమా వర్షాధారమా?",
    },
    "animal_detail": {
        "en": "About your animals: which animals died, and how many of each?",
        "hi": "आपके पशुओं के बारे में: कौन-से पशु मरे, और हर तरह के कितने?",
        "bn": "আপনার পশুদের কথা: কোন পশু মারা গেছে, আর প্রতিটা কতগুলো?",
        "mr": "तुमच्या जनावरांबद्दल: कोणती जनावरे मेली, आणि प्रत्येकी किती?",
        "ta": "உங்கள் கால்நடைகள் பற்றி: எந்த விலங்குகள் இறந்தன, ஒவ்வொன்றும் எத்தனை?",
        "te": "మీ పశువుల గురించి: ఏ పశువులు చనిపోయాయి, ఒక్కొక్కటి ఎన్ని?",
    },
    "documents": {
        "en": "Which of your papers were lost or damaged: Aadhaar, ration card, land record, bank passbook? And which are safe?",
        "hi": "आपके कौन-से कागज़ खो गए या खराब हो गए: आधार, राशन कार्ड, ज़मीन के कागज़, बैंक पासबुक? और कौन-से सुरक्षित हैं?",
        "bn": "আপনার কোন কাগজ হারিয়েছে বা নষ্ট হয়েছে: আধার, রেশন কার্ড, জমির কাগজ, ব্যাংকের পাসবই? আর কোনগুলো ঠিক আছে?",
        "mr": "तुमची कोणती कागदपत्रे हरवली किंवा खराब झाली: आधार, रेशन कार्ड, सातबारा, बँक पासबुक? आणि कोणती सुरक्षित आहेत?",
        "ta": "உங்கள் எந்த ஆவணங்கள் தொலைந்தன அல்லது சேதமடைந்தன: ஆதார், ரேஷன் கார்டு, நில ஆவணம், வங்கிப் புத்தகம்? எவை பத்திரமாக உள்ளன?",
        "te": "మీ ఏ పత్రాలు పోయాయి లేదా పాడయ్యాయి: ఆధార్, రేషన్ కార్డు, భూమి పత్రాలు, బ్యాంకు పాస్‌బుక్? ఏవి భద్రంగా ఉన్నాయి?",
    },
    "name": {
        "en": "What is your full name?",
        "hi": "आपका पूरा नाम क्या है?",
        "bn": "আপনার পুরো নাম কী?",
        "mr": "तुमचे पूर्ण नाव काय आहे?",
        "ta": "உங்கள் முழுப் பெயர் என்ன?",
        "te": "మీ పూర్తి పేరు ఏమిటి?",
    },
    "phone": {
        "en": "What is your mobile number? Say the 10 digits slowly.",
        "hi": "आपका मोबाइल नंबर क्या है? 10 अंक धीरे-धीरे बोलिए।",
        "bn": "আপনার মোবাইল নম্বর কত? ১০টা সংখ্যা আস্তে আস্তে বলুন।",
        "mr": "तुमचा मोबाईल नंबर काय आहे? 10 अंक हळूहळू सांगा.",
        "ta": "உங்கள் கைபேசி எண் என்ன? 10 இலக்கங்களை மெதுவாகச் சொல்லுங்கள்.",
        "te": "మీ మొబైల్ నంబర్ ఏమిటి? 10 అంకెలు నెమ్మదిగా చెప్పండి.",
    },
    "family": {
        "en": "Is anyone in your family elderly, disabled, a widow, or a small farmer? This can get extra help. Say no if not.",
        "hi": "क्या आपके परिवार में कोई बुज़ुर्ग, दिव्यांग, विधवा, या छोटा किसान है? इससे अतिरिक्त मदद मिल सकती है। नहीं तो 'नहीं' कहिए।",
        "bn": "আপনার পরিবারে কি কোনো বয়স্ক, প্রতিবন্ধী, বিধবা বা ছোট চাষি আছেন? এতে বাড়তি সাহায্য পাওয়া যেতে পারে। না থাকলে 'না' বলুন।",
        "mr": "तुमच्या कुटुंबात कोणी वृद्ध, दिव्यांग, विधवा किंवा अल्पभूधारक शेतकरी आहे का? यामुळे जास्त मदत मिळू शकते. नसल्यास 'नाही' सांगा.",
        "ta": "உங்கள் குடும்பத்தில் முதியவர், மாற்றுத்திறனாளி, விதவை, அல்லது சிறு விவசாயி யாராவது உள்ளார்களா? கூடுதல் உதவி கிடைக்கலாம். இல்லையென்றால் 'இல்லை' என்று சொல்லுங்கள்.",
        "te": "మీ కుటుంబంలో వృద్ధులు, దివ్యాంగులు, వితంతువు, లేదా చిన్న రైతు ఎవరైనా ఉన్నారా? అదనపు సహాయం రావచ్చు. లేకపోతే 'లేదు' అనండి.",
    },
}

DONE_MSG = {
    "en": "Thank you. Everything needed is filled. Now please take photos of the damage.",
    "hi": "धन्यवाद। ज़रूरी सब कुछ भर गया है। अब कृपया नुकसान की फ़ोटो लीजिए।",
    "bn": "ধন্যবাদ। দরকারি সব কিছু পূরণ হয়েছে। এবার ক্ষতির ছবি তুলুন।",
    "mr": "धन्यवाद. आवश्यक सर्व माहिती भरली आहे. आता कृपया नुकसानीचे फोटो काढा.",
    "ta": "நன்றி. தேவையான அனைத்தும் நிரப்பப்பட்டது. இப்போது சேதத்தின் புகைப்படங்களை எடுங்கள்.",
    "te": "ధన్యవాదాలు. కావలసినవన్నీ నింపబడ్డాయి. ఇప్పుడు నష్టం ఫోటోలు తీయండి.",
}


def _empty(v: Any) -> bool:
    return v in (None, "", [], {})


def _losses(fields: Dict[str, Any], cat: str) -> List[Dict[str, Any]]:
    return [l for l in (fields.get("losses") or []) if isinstance(l, dict) and l.get("category") == cat]


def needed(topic: str, fields: Dict[str, Any]) -> bool:
    """Is this topic relevant for this family at all? (detail questions only when that loss exists)"""
    if topic == "house_detail":
        return bool(_losses(fields, "house"))
    if topic == "crop_detail":
        return bool(_losses(fields, "crop"))
    if topic == "animal_detail":
        return bool(_losses(fields, "livestock"))
    return True


def complete(topic: str, fields: Dict[str, Any], answered: List[str]) -> bool:
    if topic == "what":
        return not _empty(fields.get("disaster_type")) and not _empty(fields.get("incident_description"))
    if topic == "when":
        return not _empty(fields.get("date_of_incident"))
    if topic == "where":
        return all(not _empty(fields.get(k)) for k in ("village", "district", "state"))
    if topic == "damage":
        return bool(fields.get("losses"))
    if topic == "house_detail":
        return all(l.get("item") in HOUSE_ITEMS for l in _losses(fields, "house"))
    if topic == "crop_detail":
        return all(l.get("item") in CROP_ITEMS and (l.get("quantity") or 0) > 0 for l in _losses(fields, "crop"))
    if topic == "animal_detail":
        return all(l.get("item") in ANIMAL_ITEMS and (l.get("quantity") or 0) > 0 for l in _losses(fields, "livestock"))
    if topic == "documents":
        return topic in answered or bool(fields.get("documents_lost")) or bool(fields.get("documents_safe"))
    if topic == "name":
        return not _empty(fields.get("name"))
    if topic == "phone":
        return bool(re.fullmatch(r"[6-9]\d{9}", re.sub(r"\D", "", str(fields.get("phone") or ""))[-10:] or ""))
    if topic == "family":
        return topic in answered or bool(fields.get("vulnerability"))
    return True


def question(topic: Optional[str], language: str) -> Optional[str]:
    if not topic:
        return None
    q = Q.get(topic, {})
    return q.get(language) or q.get("en")


def _state(claim: Dict[str, Any]) -> Dict[str, Any]:
    iv = claim.get("interview") or {}
    iv.setdefault("asked", {})
    iv.setdefault("answered", [])
    iv.setdefault("skipped", [])
    return iv


def advance(claim: Dict[str, Any], event: str = "answer") -> Dict[str, Any]:
    """Called after every answer ("answer": voice or typed), a "skip", or a form "edit".
    Records the answer to the question that was asked, then picks the next question. Updates
    claim['interview'] and makes the question claim['follow_up_questions'][0] (older screens show it too).
    A question counts as asked again only after a real answer or skip, so form edits never use up asks."""
    fields = claim.get("fields") or {}
    lang = claim.get("language", "en")
    iv = _state(claim)
    prev = iv.get("current")
    if prev and event == "skip" and prev not in iv["skipped"]:
        iv["skipped"].append(prev)
    if prev and event == "answer" and prev in ASK_ONCE and prev not in iv["answered"]:
        iv["answered"].append(prev)

    progress, nxt = [], None
    for t in TOPICS:
        if not needed(t, fields):
            continue
        if complete(t, fields, iv["answered"]):
            st = "done"
        elif t in iv["skipped"] or iv["asked"].get(t, 0) >= MAX_ASKS:
            st = "skipped"
        else:
            st = "todo"
            nxt = nxt or t
        progress.append({"topic": t, "status": st})

    if nxt and (nxt != prev or event in ("answer", "skip")):
        iv["asked"][nxt] = iv["asked"].get(nxt, 0) + 1
        # asked the maximum number of times already? the next answer decides; after that it is skipped
    iv.update(current=nxt, question=question(nxt, lang), done=nxt is None, progress=progress,
              done_message=DONE_MSG.get(lang, DONE_MSG["en"]) if nxt is None else None,
              updated_at=datetime.now(timezone.utc).isoformat())
    claim["interview"] = iv
    claim["follow_up_questions"] = [iv["question"]] if iv["question"] else []
    return iv


# ------------------------------------------------------------------ simple understanding without AI
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def fallback_fill(fields: Dict[str, Any], topic: Optional[str], text: str) -> Dict[str, Any]:
    """When the AI is unavailable, a typed answer is still used for simple questions, so the
    interview does not get stuck. Voice answers need the AI and are kept for the officer."""
    t = (text or "").strip()
    if not t or not topic:
        return fields
    low = t.lower()
    if topic == "name" and len(t) <= 60 and not re.search(r"\d", t):
        fields["name"] = t
    elif topic == "phone":
        digits = re.sub(r"\D", "", t)
        if re.fullmatch(r"(91)?[6-9]\d{9}", digits):
            fields["phone"] = digits[-10:]
    elif topic == "when":
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t) or None
        d = None
        if m:
            try:
                d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                d = None
        else:
            m2 = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b", t)
            if m2:
                y = int(m2.group(3)) + (2000 if len(m2.group(3)) == 2 else 0)
                try:
                    d = date(y, int(m2.group(2)), int(m2.group(1)))  # Indian order: day/month/year
                except ValueError:
                    d = None
            else:
                m3 = re.search(r"\b(\d{1,2}|" + "|".join(_NUM_WORDS) + r")\s+days?\s+ago\b", low)
                if m3:
                    n = int(m3.group(1)) if m3.group(1).isdigit() else _NUM_WORDS[m3.group(1)]
                    d = datetime.now(timezone.utc).date() - timedelta(days=n)
                elif "yesterday" in low:
                    d = datetime.now(timezone.utc).date() - timedelta(days=1)
                elif "today" in low:
                    d = datetime.now(timezone.utc).date()
        if d and d <= datetime.now(timezone.utc).date():
            fields["date_of_incident"] = d.isoformat()
    elif topic == "where" and len(t) <= 120:
        parts = [p.strip() for p in re.split(r",|\n", t) if p.strip()]
        for k, v in zip(("village", "district", "state"), parts):
            if _empty(fields.get(k)):
                fields[k] = v[:60]
    return fields
