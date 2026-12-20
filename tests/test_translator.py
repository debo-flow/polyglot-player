import pytest

from backend.translator import IndicTranslator


def test_direction_selection():
    assert IndicTranslator.select_direction("en", "bn") == "en-indic"
    assert IndicTranslator.select_direction("hi", "en") == "indic-en"
    assert IndicTranslator.select_direction("hi", "bn") == "indic-indic"


def test_translate_empty_and_same_language():
    tr = IndicTranslator()
    assert tr.translate("", "en", "bn") == ""
    assert tr.translate("  ", "en", "hi") == ""
    assert tr.translate("hello", "en", "en") == "hello"


def test_translate_invalid_target_raises():
    tr = IndicTranslator()
    with pytest.raises(ValueError, match="Unsupported target language"):
        tr.translate("hello", "en", "fr")


def test_translate_unsupported_source_passes_through():
    tr = IndicTranslator()
    assert tr.translate("bonjour", "fr", "en") == "bonjour"


def test_translate_with_mocked_model():
    tr = IndicTranslator()
    tr.device = "cpu"

    class FakeProcessor:
        def preprocess_batch(self, texts, src_lang, tgt_lang):
            assert src_lang == "eng_Latn"
            assert tgt_lang == "ben_Beng"
            return texts

        def postprocess_batch(self, texts, lang):
            assert lang == "ben_Beng"
            return ["হ্যালো"]

    class FakeTokenizer:
        def __call__(self, batch, **kwargs):
            return {"input_ids": [[1, 2]]}

        def batch_decode(self, tokens, skip_special_tokens=True):
            return ["raw-bn"]

    class FakeModel:
        def generate(self, **kwargs):
            return [[3, 4]]

    tr._ip = FakeProcessor()
    tr._cache["en-indic"] = (FakeTokenizer(), FakeModel())
    assert tr.translate("hello", "en", "bn") == "হ্যালো"
