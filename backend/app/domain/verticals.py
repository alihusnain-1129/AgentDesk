"""Vertical templates: the only place industry-specific wording lives (GEN-02, GEN-04)."""

TEMPLATES = {
    "hotel": {
        "booking_mode": "date_range",
        "labels": {"offering_singular": "room type", "offering_plural": "room types",
                   "party_singular": "guest", "party_plural": "guests",
                   "unit_singular": "night", "unit_plural": "nights"},
        "labels_ar": {"offering_singular": "نوع الغرفة", "offering_plural": "أنواع الغرف",
                      "party_singular": "ضيف", "party_plural": "ضيوف",
                      "unit_singular": "ليلة", "unit_plural": "ليالٍ"},
        "noun": "Hotel", "noun_ar": "فندق",
        "schema_org": {"business": "Hotel", "offering": ["HotelRoom", "Product"]},
        "policy_keys": ["check_in", "check_out", "cancellation", "payment", "parking", "children"],
        "offering_keywords": ["room", "suite", "king", "queen", "twin", "double", "studio", "villa"],
    },
    "clinic": {
        "booking_mode": "time_slot",
        "labels": {"offering_singular": "service", "offering_plural": "services",
                   "party_singular": "patient", "party_plural": "patients",
                   "unit_singular": "appointment", "unit_plural": "appointments"},
        "labels_ar": {"offering_singular": "خدمة", "offering_plural": "خدمات",
                      "party_singular": "مريض", "party_plural": "مرضى",
                      "unit_singular": "موعد", "unit_plural": "مواعيد"},
        "noun": "Clinic", "noun_ar": "عيادة",
        "schema_org": {"business": "Dentist", "offering": "Service"},
        "policy_keys": ["cancellation", "payment", "arrival", "insurance"],
        "offering_keywords": ["cleaning", "consultation", "whitening", "treatment"],
    },
    "salon": {
        "booking_mode": "time_slot",
        "labels": {"offering_singular": "treatment", "offering_plural": "treatments",
                   "party_singular": "client", "party_plural": "clients",
                   "unit_singular": "appointment", "unit_plural": "appointments"},
        "labels_ar": {"offering_singular": "خدمة", "offering_plural": "خدمات",
                      "party_singular": "عميل", "party_plural": "عملاء",
                      "unit_singular": "موعد", "unit_plural": "مواعيد"},
        "noun": "Salon", "noun_ar": "صالون",
        "schema_org": {"business": "HairSalon", "offering": "Service"},
        "policy_keys": ["cancellation", "payment"],
        "offering_keywords": ["cut", "colour", "treatment", "styling"],
    },
}

# Tool names never vary by vertical (GEN-03).
TOOL_NAMES = ["get_business_information", "search_availability", "create_booking", "get_booking"]


def get_template(vertical: str) -> dict:
    return TEMPLATES[vertical]


def labels(vertical: str, language: str = "en") -> dict:
    tpl = get_template(vertical)
    return tpl["labels_ar"] if language == "ar" else tpl["labels"]


def capacity_text(vertical: str, capacity: int, language: str = "en") -> str:
    """Numbers are never translated (BR-21)."""
    lab = labels(vertical, language)
    if language == "ar":
        return f"حتى {capacity} {lab['party_plural']}"
    return f"Up to {capacity} {lab['party_singular'] if capacity == 1 else lab['party_plural']}"
