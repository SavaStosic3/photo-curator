"""The GPU part: one CLIP ViT-L/14 pass per photo gives
   * an embedding (used to find near-duplicates and repeated scenes),
   * a LAION aesthetic score 1-10 (small model on top of the embedding),
   * zero-shot probabilities for the categories below (receipt, landscape, friends ...).
Runs on an NVIDIA GPU (CUDA), an Apple Silicon GPU (MPS), or the CPU.
"""
from __future__ import annotations

import hashlib
import os
import urllib.request

import numpy as np

from . import config

SETUP_SCRIPT = "setup.bat" if config.IS_WIN else "setup.command"

MODEL_NAME = "ViT-L-14"
PRETRAINED = "openai"
AES_FILE = "aesthetic_l14.pth"
# One fixed version of the file, checked after the download.
AES_URL = ("https://raw.githubusercontent.com/christophschuhmann/improved-aesthetic-predictor/"
           "61f2f07a2b16be5ffb40a10ba5adae4a74c9d0d9/sac%2Blogos%2Bava1-l14-linearMSE.pth")
AES_SHA256 = "21dd590f3ccdc646f0d53120778b296013b096a035a2718c9cb0d511bff0f1e0"

CATEGORIES: dict[str, list[str]] = {
    # --- things you usually don't keep -------------------------------------------------
    "receipt": ["a photo of a receipt", "a photo of a paper receipt from a store",
                "a photo of an invoice or a bill"],
    "document": ["a photo of a document", "a photo of a printed page of text",
                 "a photo of a form or a letter", "a photo of official paperwork"],
    "screenshot": ["a screenshot of a phone screen", "a screenshot of an app",
                   "a screenshot of a website", "a screenshot of a text message conversation"],
    "screen_photo": ["a photo of a computer monitor", "a photo of a TV screen",
                     "a photo of a laptop screen"],
    "notes": ["a photo of a whiteboard", "a photo of handwritten notes",
              "a photo of a presentation slide"],
    "info": ["a photo of a parking sign", "a photo of a price tag in a store",
             "a photo of a product label or nutrition label", "a photo of a barcode or QR code",
             "a photo of a business card", "a photo of a restaurant menu",
             "a photo of a printed ticket or boarding pass", "a photo of a bus or train schedule",
             "a photo of a serial number sticker", "a photo of a warning light on a car dashboard"],
    "accidental": ["an accidental photo of the floor", "a photo taken by accident inside a pocket",
                   "a completely black photo", "a blurry accidental photo of nothing",
                   "a photo of a ceiling"],
    "meme": ["a meme with text", "a cartoon or comic", "a graphic with text on a plain background"],
    # --- wall-art subjects ---------------------------------------------------------------
    "landscape": ["a beautiful landscape photograph", "a photo of mountains", "a photo of a valley",
                  "a photo of a forest", "a photo of a desert", "a photo of a snowy landscape",
                  "a photo of fields and countryside"],
    "water": ["a photo of the ocean", "a photo of a beach", "a photo of a lake", "a photo of a river",
              "a photo of a waterfall"],
    "sky": ["a photo of a sunset", "a photo of a sunrise", "a photo of dramatic clouds",
            "a photo of the night sky with stars"],
    "city": ["a photo of a city skyline", "a photo of a city street", "a photo of a city at night",
             "a photo of a famous landmark"],
    "architecture": ["a photo of beautiful architecture", "a photo of a temple",
                     "a photo of a church or cathedral", "a photo of a historic building",
                     "a photo of a bridge"],
    "nature": ["a close-up photo of flowers", "a photo of a wild animal", "a photo of a bird",
               "a photo of trees in autumn"],
    "object": ["an artistic still life photograph", "a detailed close-up photo of an object",
               "a black and white fine art photograph", "a minimalist artistic photo"],
    # --- people --------------------------------------------------------------------------
    "friends": ["a photo of a group of friends", "a group photo of people smiling",
                "a photo of people at a party"],
    "portrait": ["a portrait photo of a person", "a selfie", "a photo of two people together"],
    # --- everything else -------------------------------------------------------------------
    "food": ["a photo of food", "a photo of a meal at a restaurant", "a photo of a drink"],
    "pet": ["a photo of a cat", "a photo of a dog", "a photo of a pet"],
    "indoor": ["a photo of a room interior", "a photo of furniture", "a photo of a messy room"],
    "vehicle": ["a photo of a car", "a photo of an airplane", "a photo of a car interior"],
    "event": ["a photo of a concert", "a photo of a sports game", "a photo of a gym workout"],
    "product": ["a photo of a product in a store", "a photo of clothes", "a photo of an item for sale"],
}
JUNK = ["receipt", "document", "screenshot", "screen_photo", "notes", "info", "accidental", "meme"]
SCENIC = ["landscape", "water", "sky", "city", "architecture", "nature", "object"]
PEOPLE = ["friends", "portrait"]
CAT_NAMES = list(CATEGORIES)

LABELS = {
    "receipt": "Receipt or bill", "document": "Document or paperwork", "screenshot": "Screenshot",
    "screen_photo": "Photo of a screen", "notes": "Notes, whiteboard or slide",
    "info": "Info shot (sign, label, ticket or code)", "accidental": "Accidental shot",
    "meme": "Meme or saved graphic", "landscape": "Landscape", "water": "Water / coast",
    "sky": "Sky / sunset", "city": "City", "architecture": "Architecture", "nature": "Nature close-up",
    "object": "Object / still life", "friends": "Friends / group", "portrait": "Portrait / selfie",
    "food": "Food", "pet": "Pet", "indoor": "Indoors", "vehicle": "Vehicle", "event": "Event",
    "product": "Product / shopping",
}


# Graphics cards that are not real GPUs (remote desktop, virtual and fallback adapters).
_NOT_A_GPU = ("basic display", "basic render", "remote display", "virtual", "parsec", "citrix",
              "vmware", "virtualbox", "hyper-v", "spacedesk", "displaylink", "idd ")

CPU_WARNING = ("No usable graphics card, so the photos are analysed on the processor (CPU). "
               "This works, but it is much slower: about 1 to 5 photos a second instead of 20 or more, "
               "so a year of 5,000 photos takes 20 minutes to over an hour instead of a few minutes.")


def gpu_hardware() -> list[str]:
    """Names of the graphics cards the operating system reports. Best effort, for messages only:
    this works even when PyTorch can't use the card."""
    import subprocess
    if config.IS_WIN:
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-CimInstance Win32_VideoController).Name"]
    elif config.IS_MAC:
        cmd = ["system_profiler", "SPDisplaysDataType"]
    else:
        cmd = ["lspci"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or ""
    except Exception:  # noqa: BLE001
        out = ""
    names: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if config.IS_MAC:
            if not line.startswith("Chipset Model:"):
                continue
            line = line.split(":", 1)[1].strip()
        elif not config.IS_WIN:
            if not any(k in line for k in ("VGA compatible controller", "3D controller", "Display controller")):
                continue
            line = line.split(": ", 1)[-1].strip()
        if line and not any(k in line.lower() for k in _NOT_A_GPU) and line not in names:
            names.append(line)
    if not names and not config.IS_MAC:
        import shutil
        if shutil.which("nvidia-smi"):
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                                     capture_output=True, text=True, timeout=10,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                names = [n.strip() for n in out.splitlines() if n.strip()]
            except Exception:  # noqa: BLE001
                pass
    return names


def _apple_silicon() -> bool:
    """True on an Apple Silicon Mac, even when this Python runs as Intel code under Rosetta."""
    import subprocess
    try:
        out = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() == "1"
    except Exception:  # noqa: BLE001
        return False


def _cpu_reason(torch) -> str:
    """Why the CPU is used: names the graphics card found, if any, and what to do about it."""
    import platform
    if config.IS_MAC:
        if _apple_silicon():
            if platform.machine() == "x86_64":
                return ("this Python is the Intel version running under Rosetta, so the Apple GPU can't be used. "
                        f"Install Python from python.org, delete the .venv folder and run {SETUP_SCRIPT} again")
            return f"the Apple GPU isn't available to PyTorch; run {SETUP_SCRIPT} again"
        cards = gpu_hardware()
        return (f"Intel Macs can't use their graphics card ({cards[0]}) for this" if cards
                else "Intel Macs can't use their graphics card for this")
    cards = gpu_hardware()
    nvidia = [c for c in cards if "nvidia" in c.lower()]
    if nvidia:
        if getattr(torch.version, "cuda", None) is None:
            return (f"found {nvidia[0]}, but the installed PyTorch has no GPU support; "
                    f"run {SETUP_SCRIPT} again")
        return (f"found {nvidia[0]}, but PyTorch can't use it; update the NVIDIA driver "
                f"(nvidia.com/drivers) and run {SETUP_SCRIPT} again")
    if cards:
        return (f"found {cards[0]}, which isn't supported: only NVIDIA graphics cards "
                "and Apple Silicon Macs can speed this up")
    return "no graphics card found"


def _aesthetic_mlp(torch):
    nn = torch.nn
    return nn.Sequential(
        nn.Linear(768, 1024), nn.Dropout(0.2), nn.Linear(1024, 128), nn.Dropout(0.2),
        nn.Linear(128, 64), nn.Dropout(0.1), nn.Linear(64, 16), nn.Linear(16, 1))


def _aesthetic_weights() -> str:
    p = config.MODELS_DIR / AES_FILE
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(p) + ".part"
        with urllib.request.urlopen(AES_URL, timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != AES_SHA256:
            raise RuntimeError("The aesthetic model didn't download correctly. Try again.")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    return str(p)


class Brain:
    """Loads once, then scores batches of preprocessed images."""

    def __init__(self, log=print):
        import torch
        import open_clip

        self.torch = torch
        self.device, self.device_name, self.note = self._pick_device(torch)
        log(f"Using {self.device_name}" + (f" ({self.note})" if self.note else ""))
        if self.device == "cpu":
            log("Heads up: " + CPU_WARNING)
        half = self.device == "cuda"   # fp16 on NVIDIA; Apple's MPS and the CPU stay in fp32
        log("Loading CLIP ViT-L/14 (first run downloads ~1.7 GB)…")
        model, _, preprocess = open_clip.create_model_and_transforms(
            MODEL_NAME, pretrained=PRETRAINED, device=self.device,
            precision="fp16" if half else "fp32", force_quick_gelu=True)
        model.eval()
        self.model, self.preprocess, self.half = model, preprocess, half
        tok = open_clip.get_tokenizer(MODEL_NAME)
        self.tokenizer = tok
        prompts, owner = [], []
        for ci, (cat, ps) in enumerate(CATEGORIES.items()):
            prompts += ps
            owner += [ci] * len(ps)
        with torch.inference_mode():
            t = model.encode_text(tok(prompts).to(self.device)).float()
            t = t / t.norm(dim=-1, keepdim=True)
        self.text = t                                   # (P, 768)
        onehot = torch.zeros(len(prompts), len(CAT_NAMES), device=self.device)
        onehot[torch.arange(len(prompts)), torch.tensor(owner)] = 1
        self.onehot = onehot                            # (P, C)
        self.scale = float(model.logit_scale.exp().item())
        mlp = _aesthetic_mlp(torch)
        sd = torch.load(_aesthetic_weights(), map_location="cpu", weights_only=True)
        mlp.load_state_dict({k.removeprefix("layers."): v for k, v in sd.items()})
        self.mlp = mlp.to(self.device).eval()
        if self.device == "cpu":
            torch.set_num_threads(max(1, os.cpu_count() or 1))
        log("Models ready.")

    @staticmethod
    def _pick_device(torch):
        """(device, name shown in the app, note about why not the GPU)."""
        if os.environ.get("PHOTOCURATOR_DEVICE") == "cpu":
            return "cpu", "CPU", "the graphics card is turned off by PHOTOCURATOR_DEVICE=cpu"
        mps = getattr(torch.backends, "mps", None)
        if mps is not None and mps.is_available():
            try:
                a = torch.randn(64, 64, device="mps")
                (a @ a).sum().item()
                return "mps", "Apple GPU", ""
            except Exception as e:  # noqa: BLE001
                return "cpu", "CPU", f"the Apple GPU test failed ({e.__class__.__name__})"
        if not torch.cuda.is_available():
            return "cpu", "CPU", _cpu_reason(torch)
        name = torch.cuda.get_device_name(0)
        try:
            major, minor = torch.cuda.get_device_capability(0)
            arch = f"sm_{major}{minor}"
            if arch not in torch.cuda.get_arch_list():
                return "cpu", "CPU", (f"found {name}, but the installed PyTorch doesn't support it ({arch}); "
                                      f"run {SETUP_SCRIPT} again")
            a = torch.randn(64, 64, device="cuda", dtype=torch.float16)
            (a @ a).sum().item()
        except Exception as e:  # noqa: BLE001
            return "cpu", "CPU", (f"found {name}, but its test failed ({e.__class__.__name__}); update the "
                                  f"NVIDIA driver and run {SETUP_SCRIPT} again")
        return "cuda", name, ""

    def encode_text(self, text: str) -> np.ndarray:
        """Words → a unit vector comparable with the photo embeddings (for search)."""
        torch = self.torch
        text = " ".join(text.split())[:200]
        prompts = [f"a photo of {text}", text]
        with torch.inference_mode():
            t = self.model.encode_text(self.tokenizer(prompts).to(self.device)).float()
            t = t / t.norm(dim=-1, keepdim=True)
            v = t.mean(dim=0)
            v = v / v.norm()
        return v.cpu().numpy().astype(np.float32)

    def run(self, batch) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """batch: list of preprocessed tensors. Returns (emb float16 N×768, aes N, probs N×C)."""
        torch = self.torch
        x = torch.stack(batch).to(self.device)
        if self.half:
            x = x.half()
        with torch.inference_mode():
            e = self.model.encode_image(x).float()
            e = e / e.norm(dim=-1, keepdim=True)
            aes = self.mlp(e).squeeze(-1)
            probs = (self.scale * e @ self.text.T).softmax(dim=-1) @ self.onehot
        return (e.cpu().numpy().astype(np.float16), aes.cpu().numpy().astype(np.float32),
                probs.cpu().numpy().astype(np.float32))
