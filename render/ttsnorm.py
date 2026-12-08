"""Make caption text speakable for a natural Bengali TTS voice (Roman numerals, brand name)."""
import re
RULES = [
    (r"Class XII-এর", "ক্লাস টুয়েলভের"), (r"Class XII-এ", "ক্লাস টুয়েলভে"), (r"Class XII", "ক্লাস টুয়েলভ"),
    (r"Class XI-এর", "ক্লাস ইলেভেনের"), (r"Class XI-এ", "ক্লাস ইলেভেনে"), (r"Class XI", "ক্লাস ইলেভেন"),
    (r"Class X-এর", "ক্লাস টেনের"), (r"Class X-এ", "ক্লাস টেনে"), (r"Class X\b", "ক্লাস টেন"),
    (r"Class IX-এর", "ক্লাস নাইনের"), (r"Class IX-এ", "ক্লাস নাইনে"), (r"Class IX", "ক্লাস নাইন"),
    (r"XI–XII", "ইলেভেন-টুয়েলভ"), (r"XII-এর", "টুয়েলভের"), (r"XII-এ", "টুয়েলভে"), (r"\bXII\b", "টুয়েলভ"),
    (r"XI-এর", "ইলেভেনের"), (r"XI-এ", "ইলেভেনে"), (r"\bXI\b", "ইলেভেন"),
    (r"AROHAN", "আরোহণ"), (r"\*", ""), (r"'", ""), (r"‘|’", ""),
]
def norm(s):
    for a, b in RULES:
        s = re.sub(a, b, s)
    return s
