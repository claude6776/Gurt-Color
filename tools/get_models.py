"""Fetches the two open models Gurt Color uses to find subjects. Checked by fingerprint and kept out of git (56 MB).

fcn-resnet50 int8: torchvision weights (BSD-3) from the ONNX model zoo. EfficientSAM-Ti int8: Apache-2.0, from OpenCV's model zoo.
"""
import hashlib
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "engine/gurt_engine/models"
MODELS = {
    "subjects.onnx": ("https://media.githubusercontent.com/media/onnx/models/main/validated/vision/object_detection_segmentation/fcn/model/fcn-resnet50-12-int8.onnx", "67fcba8ebd435c2fb6b297d2e7c084f3c3b9ae6bc7ae41453b748ae4ed8c0331"),
    "outline.onnx": ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/image_segmentation_efficientsam/image_segmentation_efficientsam_ti_2025april_int8.onnx", "5ecc8d59a2802c32246e68553e1cf8ce74cf74ba707b84f206eb9181ff774b4e"),
}
HERE.mkdir(exist_ok=True)
for name, (url, sha) in MODELS.items():
    f = HERE / name
    if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != sha:
        tmp = f.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        got = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if got != sha:
            raise SystemExit(f"{name} isn't the file that was tested ({got})")
        tmp.replace(f)
    print(name, f.stat().st_size // 1_000_000, "MB")
