"""Says which processor Photo Curator's image model will run on.

Exit code 0: a GPU works (NVIDIA through CUDA, or Apple Silicon through MPS).
Exit code 1: only the CPU (still works, just slower).
"""
import sys

try:
    import torch
except Exception as e:  # noqa: BLE001
    print(f"  PyTorch is not installed ({e}).")
    sys.exit(1)

mps = getattr(torch.backends, "mps", None)
if mps is not None and mps.is_available():
    try:
        a = torch.randn(256, 256, device="mps")
        (a @ a).sum().item()
        print(f"  GPU ready: Apple Silicon (MPS), PyTorch {torch.__version__}")
        sys.exit(0)
    except Exception as e:  # noqa: BLE001
        print(f"  Apple GPU test failed: {e}")
        sys.exit(1)

if not torch.cuda.is_available():
    print(f"  PyTorch {torch.__version__}: no GPU found, so the CPU will be used (slower, but it works).")
    sys.exit(1)
name = torch.cuda.get_device_name(0)
major, minor = torch.cuda.get_device_capability(0)
arch = f"sm_{major}{minor}"
if arch not in torch.cuda.get_arch_list():
    print(f"  PyTorch {torch.__version__} has no kernels for {name} ({arch}).")
    sys.exit(1)
try:
    a = torch.randn(256, 256, device="cuda", dtype=torch.float16)
    (a @ a).sum().item()
except Exception as e:  # noqa: BLE001
    print(f"  GPU test failed on {name}: {e}")
    sys.exit(1)
print(f"  GPU ready: {name} ({arch}), PyTorch {torch.__version__}")
sys.exit(0)
