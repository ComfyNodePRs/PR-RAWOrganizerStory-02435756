"""Image loading, resizing, batching, and thumbnail utilities (CON-01).

Designed to work cleanly both inside ComfyUI (with torch, numpy, Pillow)
and in lightweight unit test environments where torch may not be installed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

try:
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover
    np = None  # type: ignore

try:
    import torch  # type: ignore
except ImportError:  # pragma: no cover
    torch = None  # type: ignore

try:
    from PIL import Image, ImageOps  # type: ignore
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore


def _require_pil() -> None:
    if Image is None:
        raise RuntimeError("Pillow (PIL) is required for image operations. Install Pillow.")


def _require_torch_numpy() -> None:
    if torch is None or np is None:
        raise RuntimeError("torch and numpy are required to build ComfyUI IMAGE tensors.")


def round_to_multiple(value: int, multiple: int) -> int:
    """Round a positive dimension to the nearest positive multiple."""
    if multiple <= 1:
        return max(1, int(round(value)))
    rounded = int(round(value / multiple)) * multiple
    return max(multiple, rounded)


def load_image_pil(path: str | Path) -> "Image.Image":
    """Load an image from disk as RGB with EXIF orientation applied."""
    _require_pil()
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        return img.convert("RGB")


def resize_for_slot(
    img: "Image.Image",
    strategy: str = "match_max_edge",
    max_edge: int = 1344,
    multiple_of: int = 32,
    target_width: int = 1024,
    target_height: int = 1024,
) -> "Image.Image":
    """Resize a PIL image according to a profile's image_treatment strategy.

    Strategies:
      - 'native': keep original size (optionally snap to multiple_of if > 1).
      - 'match_max_edge': downscale so max(w, h) <= max_edge preserving aspect ratio,
        then snap dimensions to multiple_of.
      - 'pad_uniform': letterbox centered on black canvas of (target_width, target_height).
      - 'crop_uniform': center-crop fit to exact (target_width, target_height).
    """
    _require_pil()
    w, h = img.size
    strat = (strategy or "native").strip().lower()

    if strat == "native":
        if multiple_of and multiple_of > 1:
            nw = round_to_multiple(w, multiple_of)
            nh = round_to_multiple(h, multiple_of)
            if (nw, nh) != (w, h):
                return img.resize((nw, nh), Image.Resampling.LANCZOS)
        return img

    if strat == "match_max_edge":
        scale = 1.0
        if max_edge and max_edge > 0 and max(w, h) > max_edge:
            scale = max_edge / float(max(w, h))
        nw = round_to_multiple(int(round(w * scale)), multiple_of)
        nh = round_to_multiple(int(round(h * scale)), multiple_of)
        if (nw, nh) != (w, h):
            return img.resize((nw, nh), Image.Resampling.LANCZOS)
        return img

    if strat == "pad_uniform":
        tw = round_to_multiple(target_width, multiple_of) if multiple_of > 1 else max(1, target_width)
        th = round_to_multiple(target_height, multiple_of) if multiple_of > 1 else max(1, target_height)
        return ImageOps.pad(img, (tw, th), method=Image.Resampling.LANCZOS, color=(0, 0, 0))

    if strat == "crop_uniform":
        tw = round_to_multiple(target_width, multiple_of) if multiple_of > 1 else max(1, target_width)
        th = round_to_multiple(target_height, multiple_of) if multiple_of > 1 else max(1, target_height)
        return ImageOps.fit(img, (tw, th), method=Image.Resampling.LANCZOS)

    return img


def pil_to_comfy_tensor(img: "Image.Image"):
    """Convert a single RGB PIL image into a ComfyUI IMAGE tensor [1, H, W, 3]."""
    _require_torch_numpy()
    arr = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(arr).unsqueeze(0)


def comfy_tensor_to_pil_list(tensor) -> List["Image.Image"]:
    """Convert a ComfyUI IMAGE tensor [B, H, W, C] into a list of RGB PIL images."""
    _require_pil()
    _require_torch_numpy()
    if tensor is None:
        return []
    t = tensor.detach().cpu()
    if t.ndim == 3:
        t = t.unsqueeze(0)
    images: List["Image.Image"] = []
    for i in range(t.shape[0]):
        arr = (t[i].clamp(0.0, 1.0).numpy() * 255.0).round().astype(np.uint8)
        if arr.shape[-1] == 4:
            arr = arr[:, :, :3]
        images.append(Image.fromarray(arr, mode="RGB"))
    return images


def build_normalized_batch(
    pil_images: Sequence["Image.Image"],
    strategy: str = "pad_uniform",
    width: int = 1024,
    height: int = 1024,
    multiple_of: int = 8,
):
    """Build a uniform ComfyUI IMAGE batch tensor [N, H, W, 3] from mixed-resolution images."""
    _require_torch_numpy()
    if not pil_images:
        return None
    strat = "crop_uniform" if strategy == "crop_uniform" else "pad_uniform"
    tensors = [
        pil_to_comfy_tensor(
            resize_for_slot(
                img,
                strategy=strat,
                multiple_of=multiple_of,
                target_width=width,
                target_height=height,
            )
        )
        for img in pil_images
    ]
    return torch.cat(tensors, dim=0)


def make_black_placeholder(width: int = 64, height: int = 64):
    """Return a black [1, H, W, 3] float32 placeholder tensor."""
    _require_torch_numpy()
    return torch.zeros((1, height, width, 3), dtype=torch.float32)


def generate_thumbnail(src_path: str | Path, thumb_path: str | Path, max_size: int = 256) -> Optional[Path]:
    """Generate a lightweight thumbnail image on disk if Pillow is available."""
    if Image is None:
        return None
    src = Path(src_path)
    dst = Path(thumb_path)
    if not src.exists():
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    img = load_image_pil(src)
    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    try:
        img.save(dst, format="WEBP", quality=82)
    except Exception:
        dst = dst.with_suffix(".png")
        img.save(dst, format="PNG")
    return dst


def compute_slot_dimensions(
    width: int,
    height: int,
    strategy: str = "match_max_edge",
    max_edge: int = 1344,
    multiple_of: int = 32,
    target_width: int = 1024,
    target_height: int = 1024,
) -> Tuple[int, int]:
    """Pure-Python dimension calculation mirroring resize_for_slot (useful for tests/previews)."""
    strat = (strategy or "native").strip().lower()
    if strat == "native":
        if multiple_of and multiple_of > 1:
            return round_to_multiple(width, multiple_of), round_to_multiple(height, multiple_of)
        return width, height
    if strat == "match_max_edge":
        scale = 1.0
        if max_edge and max_edge > 0 and max(width, height) > max_edge:
            scale = max_edge / float(max(width, height))
        return (
            round_to_multiple(int(round(width * scale)), multiple_of),
            round_to_multiple(int(round(height * scale)), multiple_of),
        )
    if strat in ("pad_uniform", "crop_uniform"):
        tw = round_to_multiple(target_width, multiple_of) if multiple_of > 1 else max(1, target_width)
        th = round_to_multiple(target_height, multiple_of) if multiple_of > 1 else max(1, target_height)
        return tw, th
    return width, height
