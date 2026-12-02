"""Static catalog data: voices and KYC locations."""

SARVAM_SPEAKERS = {'P01': 'aditya', 'P02': 'priya', 'P03': 'rahul', 'P04': 'kavya', 'P05': 'mani', 'P06': 'neha', 'P07': 'ritu', 'P08': 'rohan', 'P09': 'ishita', 'P10': 'varun'}

_ALL = ["hindi", "telugu", "tamil", "kannada", "malayalam", "marathi", "english"]

VOICES = [
    # id, name, gender, native language code, languages, tier
    ("P01", "Aarav", "male", "hi", ["hindi", "english", "marathi"], "standard"),
    ("P02", "Ananya", "female", "hi", ["hindi", "english"], "standard"),
    ("P03", "Karthik", "male", "te", ["telugu", "english", "tamil"], "standard"),
    ("P04", "Lakshmi", "female", "te", ["telugu", "kannada", "english"], "standard"),
    ("P05", "Murugan", "male", "ta", ["tamil", "malayalam", "english"], "standard"),
    ("P06", "Divya", "female", "kn", ["kannada", "telugu", "english"], "standard"),
    ("P07", "Meera", "female", "ml", ["malayalam", "tamil", "english"], "premium"),
    ("P08", "Rohan", "male", "mr", ["marathi", "hindi", "english"], "premium"),
    ("P09", "Isha", "female", "en", _ALL, "premium"),
    ("P10", "Vikram", "male", "en", _ALL, "premium"),
]


def voice_dict(v) -> dict:
    vid, name, gender, native, langs, tier = v
    return {
        "id": vid, "voice_id": vid, "name": name, "gender": gender,
        "native_language": native, "languages": langs, "spoken_languages": [native],
        "tier": tier,
        # field names the original UI keys pricing off (cartesia = premium, smallest = standard)
        "provider": "cartesia" if tier == "premium" else "smallest",
        "credit_category": "cartesia" if tier == "premium" else "smallest",
        "featured": vid in ("P01", "P03", "P09"), "source": "outpero",
        "accent": "indian", "use_cases": ["sales", "support"],
        "preview_url": None,
        "sarvam_speaker": SARVAM_SPEAKERS[vid],  # bulbul:v3 speaker used when TTS goes to Sarvam
    }


VOICES_BY_ID = {v[0]: voice_dict(v) for v in VOICES}

KYC_LOCATIONS = {
    "Andhra Pradesh": ["Visakhapatnam", "Vijayawada", "Guntur"],
    "Karnataka": ["Bengaluru", "Mysuru", "Mangaluru"],
    "Kerala": ["Kochi", "Thiruvananthapuram", "Kozhikode"],
    "Maharashtra": ["Mumbai", "Pune", "Nagpur"],
    "Tamil Nadu": ["Chennai", "Coimbatore", "Madurai"],
    "Telangana": ["Hyderabad", "Warangal"],
    "Delhi": ["New Delhi"],
}
