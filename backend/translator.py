import torch
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
from IndicTransToolkit import IndicProcessor

LANG_MAP = {
    "en": "eng_Latn",
    "hi": "hin_Deva",
    "bn": "ben_Beng",
}

MODEL_IDS = {
    "en-indic": "ai4bharat/indictrans2-en-indic-dist-200M",
    "indic-en": "ai4bharat/indictrans2-indic-en-dist-200M",
    "indic-indic": "ai4bharat/indictrans2-indic-indic-dist-320M",
}

class IndicTranslator:
    def __init__(self):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.ip = IndicProcessor(inference=True)
        self.cache = {}

    def _get_model(self, direction: str):
        if direction not in self.cache:
            model_id = MODEL_IDS[direction]
            tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
            model = AutoModelForSeq2SeqLM.from_pretrained(
                model_id,
                trust_remote_code=True,
                torch_dtype=torch.float16 if self.device == "cuda" else torch.float32,
            ).to(self.device)
            self.cache[direction] = (tokenizer, model)
        return self.cache[direction]

    def translate(self, text: str, src: str, tgt: str) -> str:
        if not text or src == tgt or src not in LANG_MAP or tgt not in LANG_MAP:
            return text

        if src == "en":
            direction = "en-indic"
        elif tgt == "en":
            direction = "indic-en"
        else:
            direction = "indic-indic"

        tokenizer, model = self._get_model(direction)
        src_code, tgt_code = LANG_MAP[src], LANG_MAP[tgt]

        batch = self.ip.preprocess_batch([text], src_lang=src_code, tgt_lang=tgt_code)
        inputs = tokenizer(
            batch, truncation=True, padding="longest", return_tensors="pt"
        ).to(self.device)

        with torch.no_grad():
            tokens = model.generate(**inputs, max_new_tokens=128, num_beams=2)

        decoded = tokenizer.batch_decode(tokens, skip_special_tokens=True)
        return self.ip.postprocess_batch(decoded, lang=tgt_code)[0]
