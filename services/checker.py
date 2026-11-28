from .services.services import nlp


def run_check(text: str) -> dict:
    return nlp.check_text(text)