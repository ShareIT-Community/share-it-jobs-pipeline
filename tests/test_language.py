from pipeline.language import detect_language


def test_real_offers_keep_their_language():
    assert detect_language("Buscamos un desarrollador con experiencia en Python") == "es"
    assert detect_language("We are looking for a developer with experience in Python") == "en"
    assert detect_language("Python Django AWS Docker") == "en"  # ties still go to English
