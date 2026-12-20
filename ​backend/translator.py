import contextlib
import logging
import os
import threading
from collections import OrderedDict

logger = logging.getLogger("polyglot.translator")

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
    """Thread-safe, lazily loaded AI4Bharat IndicTrans2 translator."""

    def __init__(
        self,
        device: str | None = None,
        hf_token: str | None = None,
        max_cached_models: int = 2,
    ):
        self.requested_device = (device or os.getenv("TRANSLATOR_DEVICE", "auto")).strip()
        self.hf_token = (
            hf_token
            or os.getenv("HF_TOKEN")
            or os.getenv("HUGGINGFACE_HUB_TOKEN")
            or None
        )
        self.max_cached_models = max(1, int(max_cached_models))
        self.device: str | None = None
        self._torch = None
        self._ip = None
        self._cache: OrderedDict[str, tuple] = OrderedDict()
        self._lock = threading.Lock()
        self.load_error: str | None = None

    @property
    def is_loaded(self) -> bool:
        return len(self._cache) > 0

    @staticmethod
    def select_direction(src: str, tgt: str) -> str:
        if src == "en":
            return "en-indic"
        if tgt == "en":
            return "indic-en"
        return "indic-indic"

    def _get_torch(self):
        if self._torch is None:
            try:
                import torch
            except ImportError as exc:
                msg = (
                    "PyTorch is not installed. Run "
                    "`pip install -r backend/requirements.txt`."
                )
                self.load_error = msg
                raise RuntimeError(msg) from exc
            self._torch = torch
        return self._torch

    def _resolve_device(self) -> str:
        if self.device is not None:
            return self.device
        torch_mod = self._get_torch()
        req = self.requested_device.lower()
        if req == "auto":
            self.device = "cuda" if torch_mod.cuda.is_available() else "cpu"
        else:
            self.device = req
        return self.device

    def _ensure_processor(self):
        if self._ip is not None:
            return self._ip
        try:
            from IndicTransToolkit import IndicProcessor
        except ImportError:
            try:
                from IndicTransToolkit.processor import IndicProcessor
            except ImportError as exc:
                msg = (
                    "IndicTransToolkit is not installed. On Linux, WSL2, or Docker run: "
                    "`pip install git+https://github.com/VarunGumma/IndicTransToolkit.git`"
                )
                self.load_error = msg
                raise RuntimeError(msg) from exc
        self._ip = IndicProcessor(inference=True)
        return self._ip

    def _get_model(self, direction: str):
        with self._lock:
            if direction in self._cache:
                self._cache.move_to_end(direction)
                return self._cache[direction]

            model_id = MODEL_IDS[direction]
            torch_mod = self._get_torch()
            device = self._resolve_device()

            try:
                from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
            except ImportError as exc:
                msg = (
                    "transformers is not installed. Run "
                    "`pip install -r backend/requirements.txt`."
                )
                self.load_error = msg
                raise RuntimeError(msg) from exc

            logger.info("Loading IndicTrans2 '%s' on %s...", model_id, device)
            try:
                tokenizer = AutoTokenizer.from_pretrained(
                    model_id,
                    trust_remote_code=True,
                    token=self.hf_token,
                )
                dtype = torch_mod.float16 if device == "cuda" else torch_mod.float32
                model = AutoModelForSeq2SeqLM.from_pretrained(
                    model_id,
                    trust_remote_code=True,
                    token=self.hf_token,
                    torch_dtype=dtype,
                ).to(device)
                model.eval()
            except Exception as exc:
                err_text = str(exc).lower()
                if (
                    "gated" in err_text
                    or "401" in err_text
                    or "403" in err_text
                    or "unauthorized" in err_text
                    or "token" in err_text
                ):
                    msg = (
                        f"Access denied for gated model '{model_id}'. Accept its license "
                        "on Hugging Face and set HF_TOKEN in your environment."
                    )
                else:
                    msg = f"Failed to load translation model '{model_id}': {exc}"
                self.load_error = msg
                raise RuntimeError(msg) from exc

            # Evict least-recently-used direction model to cap RAM/VRAM
            while len(self._cache) >= self.max_cached_models:
                evicted_key, _ = self._cache.popitem(last=False)
                logger.info("Evicted cached translation model '%s'.", evicted_key)

            self._cache[direction] = (tokenizer, model)
            self.load_error = None
            logger.info("Loaded IndicTrans2 '%s'.", model_id)
            return self._cache[direction]

    def unload(self) -> None:
        with self._lock:
            self._cache.clear()
            if self._torch is not None and self._torch.cuda.is_available():
                self._torch.cuda.empty_cache()

    def translate(self, text: str, src: str, tgt: str) -> str:
        cleaned = (text or "").strip()
        if not cleaned:
            return ""
        if tgt not in LANG_MAP:
            raise ValueError(f"Unsupported target language: {tgt!r}")
        if src == tgt:
            return cleaned
        if src not in LANG_MAP:
            logger.warning(
                "Detected source language %r is not supported by IndicTrans2 config; "
                "passing text through unchanged.",
                src,
            )
            return cleaned

        direction = self.select_direction(src, tgt)
        tokenizer, model = self._get_model(direction)
        processor = self._ensure_processor()
        device = self._resolve_device()
        src_code, tgt_code = LANG_MAP[src], LANG_MAP[tgt]

        batch = processor.preprocess_batch([cleaned], src_lang=src_code, tgt_lang=tgt_code)
        inputs = tokenizer(
            batch,
            truncation=True,
            padding="longest",
            return_tensors="pt",
        )
        if hasattr(inputs, "to"):
            inputs = inputs.to(device)

        grad_ctx = (
            self._torch.no_grad()
            if self._torch is not None and hasattr(self._torch, "no_grad")
            else contextlib.nullcontext()
        )
        with grad_ctx:
            tokens = model.generate(**inputs, max_new_tokens=256, num_beams=2)

        decoded = tokenizer.batch_decode(tokens, skip_special_tokens=True)
        postprocessed = processor.postprocess_batch(decoded, lang=tgt_code)
        return postprocessed[0].strip() if postprocessed else ""
