from __future__ import annotations

import re
from dataclasses import dataclass

from core.models import SUPPORTED_LANGUAGES

LANGUAGE_LABELS: dict[str, str] = {
    "pt": "Português",
    "fr": "Français",
    "en": "English",
    "kea": "Kriolu de Santiago",
}

_KEA_MARKERS = {
    "nha", "bu", "ka", "sta", "ba", "kuzé", "kuze", "kantu", "unde",
    "obrigadu", "bon", "dia", "tardi", "noti", "ami", "abo", "el", "nos",
    "nhos", "es", "na", "pa", "ku", "di", "kin", "modu", "ki",
}

_PT_MARKERS = {
    "você", "voce", "não", "nao", "para", "com", "uma", "fazer", "quero",
    "preciso", "arquivo", "imagem", "áudio", "audio", "vídeo", "video", "código", "codigo",
}

_FR_MARKERS = {
    "bonjour", "merci", "avec", "pour", "dans", "faire", "je", "tu", "vous",
    "fichier", "image", "audio", "vidéo", "video", "code", "besoin", "créer", "creer",
}

_EN_MARKERS = {
    "hello", "hi", "please", "with", "for", "from", "create", "file",
    "image", "audio", "video", "code", "need", "want", "check", "run",
}


@dataclass
class LanguageDetection:
    language: str
    label: str
    confidence: float
    matched_markers: list[str]


def normalize_language(language: str | None) -> str | None:
    if not language:
        return None
    cleaned = language.strip().lower()
    aliases = {
        "pt": "pt",
        "pt-pt": "pt",
        "pt-br": "pt",
        "portugues": "pt",
        "português": "pt",
        "fr": "fr",
        "fr-fr": "fr",
        "francais": "fr",
        "français": "fr",
        "en": "en",
        "en-us": "en",
        "en-gb": "en",
        "english": "en",
        "kea": "kea",
        "kea-cv": "kea",
        "kriolu": "kea",
        "crioulo": "kea",
        "kabuverdianu": "kea",
    }
    resolved = aliases.get(cleaned, cleaned)
    return resolved if resolved in SUPPORTED_LANGUAGES else None


def detect_language(text: str, preferred_language: str | None = None) -> LanguageDetection:
    tokens = re.findall(r"[a-zà-ÿ0-9']+", (text or "").lower())
    token_set = set(tokens)

    scores: dict[str, list[str]] = {
        "kea": sorted(token_set & _KEA_MARKERS),
        "pt": sorted(token_set & _PT_MARKERS),
        "fr": sorted(token_set & _FR_MARKERS),
        "en": sorted(token_set & _EN_MARKERS),
    }

    # Reforço para expressões frequentes do Kriolu de Santiago
    lowered = (text or "").lower()
    if "nha " in lowered or "sta " in lowered or "ka " in lowered:
        if "kea" not in scores or len(scores["kea"]) == 0:
            scores["kea"].append("sintaxe_kea")

    best_lang = max(scores.keys(), key=lambda k: len(scores[k]))
    best_matches = scores[best_lang]

    if best_matches:
        conf = min(0.99, 0.55 + 0.12 * len(best_matches))
        return LanguageDetection(
            language=best_lang,
            label=LANGUAGE_LABELS[best_lang],
            confidence=round(conf, 2),
            matched_markers=best_matches,
        )

    fallback = normalize_language(preferred_language) or "pt"
    return LanguageDetection(
        language=fallback,
        label=LANGUAGE_LABELS[fallback],
        confidence=0.35,
        matched_markers=[],
    )
