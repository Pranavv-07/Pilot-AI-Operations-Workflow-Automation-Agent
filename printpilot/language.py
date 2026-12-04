import re
import unicodedata

LANGUAGE_LABELS = {"en":"English","te":"Telugu","hi":"Hindi"}

# Common print terms for offline intake. Groq can interpret wider vocabulary when configured.
TELUGU = {
    "స్కూల్ డైరీలు":"school diaries", "స్కూల్ డైరీ":"school diary",
    "పాఠశాల డైరీలు":"school diaries", "పాఠశాల డైరీ":"school diary",
    "ఆన్సర్ బుక్‌లెట్లు":"answer booklets", "ఆన్సర్ బుక్లెట్లు":"answer booklets",
    "ఆన్సర్ బుక్లెట్":"answer booklet", "జవాబు పుస్తకాలు":"answer booklets",
    "నోట్‌బుక్స్":"notebooks", "నోట్‌బుక్‌లు":"notebooks", "నోట్ బుక్స్":"notebooks",
    "నోట్‌బుక్":"notebook", "నోట్ పుస్తకాలు":"notebooks", "నోట్‌బుక్లు":"notebooks",
    "బ్రోచర్లు":"brochures", "బ్రోచర్‌లు":"brochures", "బ్రోచర్":"brochure",
    "ప్రింటెడ్ ఫైల్స్":"printed files", "ప్రింట్ ఫైళ్లు":"printed files",
    "కాపీలు":"copies", "షీట్లు":"sheets", "పేజీలు":"pages", "పేజీల":"pages", "పేజీ":"page",
    "కాపిలు":"copies", "డైరీలు":"diaries", "డైరీ":"diary",
    "జీఎస్ఎం":"gsm", "జిఎస్ఎం":"gsm", "జీఎస్‌ఎం":"gsm", "జీ ఎస్ ఎం":"gsm",
    "ఎ ఫైవ్":"A5", "ఏ ఫైవ్":"A5", "ఎ5":"A5", "ఏ5":"A5", "ఎ4":"A4", "ఏ4":"A4",
    "కోటెడ్ పేపర్":"coated paper", "రైటింగ్ పేపర్":"writing paper", "గ్లాసీ పేపర్":"glossy paper",
    "డబుల్ సైడెడ్":"double-sided", "డబుల్ సైడ్":"double-sided", "రెండు వైపులా":"double-sided",
    "సింగిల్ సైడెడ్":"single-sided", "ఒక వైపు":"single-sided",
    "పూర్తి రంగు":"full colour", "కలర్ ప్రింట్":"full colour", "ఫుల్ కలర్":"full colour",
    "నలుపు తెలుపు":"black and white", "బ్లాక్ అండ్ వైట్":"black and white",
    "స్పైరల్ బైండింగ్":"spiral binding", "స్టేపుల్":"staple", "సాడిల్ స్టిచ్":"saddle stitch",
    "లామినేషన్":"lamination", "మడత":"fold", "ఫోల్డ్":"fold",
    "ఎల్లుండికి":"day after tomorrow", "ఎల్లుండి":"day after tomorrow", "రేపటికి":"tomorrow",
    "రేపు":"tomorrow", "ఈరోజు":"today", "ఈ రోజు":"today", "రోజుల్లో":"days",
    "సోమవారం":"monday", "మంగళవారం":"tuesday", "బుధవారం":"wednesday",
    "గురువారం":"thursday", "శుక్రవారం":"friday", "శనివారం":"saturday", "ఆదివారం":"sunday",
    "మళ్లీ ఆర్డర్":"repeat", "పునరావృతం":"repeat", "మునుపటి ఆర్డర్":"repeat the last order",
    "గత ఆర్డర్":"repeat the last order", "చివరి ఆర్డర్":"repeat the last order",
    "అదే ఆర్డర్":"repeat", "మరొక బ్యాచ్":"repeat", "స్టేటస్":"show status",
    "ఎన్ని ఆర్డర్లు":"show orders", "బకాయిలు":"unpaid balances",
    "పరిమాణం":"quantity", "నోట్స్":"notes", "మిల్లీమీటర్లు":"mm", "సెంటీమీటర్లు":"cm",
}

DEMO_ALIASES = {
    "Maple Grove School": ("మేపుల్ గ్రోవ్ స్కూల్","మాపుల్ గ్రోవ్ స్కూల్","మేపుల్ గ్రోవ్ పాఠశాల"),
    "Meadow Learning Centre": ("మెడో లెర్నింగ్ సెంటర్","మెడో లెర్నింగ్ సెంటరు"),
    "Blue Oak Stationery": ("బ్లూ ఓక్ స్టేషనరీ",),
}

TELUGU_NUMBERS = {"ఒకటి":1,"రెండు":2,"మూడు":3,"నాలుగు":4,"ఐదు":5,"ఆరు":6,"ఏడు":7,
                  "ఎనిమిది":8,"తొమ్మిది":9,"పది":10,"ఇరవై":20,"యాభై":50,"వంద":100,
                  "నూరు":100,"రెండు వందలు":200,"రెండు వందల":200,"మూడు వందలు":300,
                  "ఐదు వందలు":500,"వెయ్యి":1000}


def detect(text):
    if re.search(r"[\u0c00-\u0c7f]",text):
        return "te"
    if re.search(r"[\u0900-\u097f]",text):
        return "hi"
    return "en" if re.search(r"[a-z]",text,re.I) else None


def normalize(text):
    text = unicodedata.normalize("NFC",text).replace("\u200c","").replace("\u200d","")
    text = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)
    if detect(text)!="te":
        return text
    translations = {key.replace("\u200c",""):value for key,value in TELUGU.items()}
    for token,number in TELUGU_NUMBERS.items():
        translations[token] = str(number)
    pattern = "|".join(re.escape(term) for term in sorted(translations,key=len,reverse=True))
    text = re.sub(pattern,lambda match:" "+translations[match[0]]+" ",text)
    text = re.sub(r"\b(\d{1,3})\s+days\b",r"in \1 days",text)
    return re.sub(r"[^\S\n]+"," ",text).strip()
