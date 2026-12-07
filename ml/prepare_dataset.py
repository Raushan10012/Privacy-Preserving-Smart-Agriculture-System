"""
Split a class-folder leaf dataset (e.g. PlantVillage) into train/ and val/ folders.

Your downloaded dataset usually looks like this (one folder per class):
    raw_data/
        Tomato___Late_blight/   img1.jpg img2.jpg ...
        Tomato___healthy/       ...
        Potato___Early_blight/  ...

Run:
    python -m ml.prepare_dataset --src raw_data --dst data/plantvillage --val-split 0.2

Result (this is what ml/train_leaf_cnn.py expects):
    data/plantvillage/train/<Class>/*.jpg
    data/plantvillage/val/<Class>/*.jpg
"""

import argparse
import os
import random
import shutil

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def find_class_root(src: str) -> str:
    """Some zips nest everything one level deep (raw_data/PlantVillage/<classes>)."""
    entries = [e for e in os.listdir(src) if os.path.isdir(os.path.join(src, e))]
    has_images = any(
        os.path.splitext(f)[1].lower() in IMG_EXT for f in os.listdir(src) if os.path.isfile(os.path.join(src, f))
    )
    if len(entries) == 1 and not has_images:
        return find_class_root(os.path.join(src, entries[0]))
    return src


def main():
    p = argparse.ArgumentParser(description="Split a class-folder image dataset into train/val")
    p.add_argument("--src", required=True, help="Folder containing one sub-folder per class")
    p.add_argument("--dst", default="data/plantvillage", help="Output folder (train/ and val/ are created inside)")
    p.add_argument("--val-split", type=float, default=0.2, help="Fraction of images used for validation")
    p.add_argument("--max-per-class", type=int, default=0, help="Optional cap per class (0 = no cap; use ~300 for a fast CPU run)")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    if not os.path.isdir(args.src):
        raise SystemExit(f"Source folder not found: {args.src}")
    if not 0.0 < args.val_split < 1.0:
        raise SystemExit("--val-split must be between 0 and 1")

    root = find_class_root(args.src)
    classes = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    if len(classes) < 2:
        raise SystemExit(f"Need at least 2 class folders inside {root}, found {len(classes)}")

    rng = random.Random(args.seed)
    total_train = total_val = 0
    for cls in classes:
        cls_dir = os.path.join(root, cls)
        files = [f for f in os.listdir(cls_dir) if os.path.splitext(f)[1].lower() in IMG_EXT]
        rng.shuffle(files)
        if args.max_per_class > 0:
            files = files[: args.max_per_class]
        if len(files) < 2:
            print(f"  skip {cls}: fewer than 2 images")
            continue
        n_val = max(1, int(round(len(files) * args.val_split)))
        parts = {"val": files[:n_val], "train": files[n_val:]}
        for split, items in parts.items():
            out = os.path.join(args.dst, split, cls)
            os.makedirs(out, exist_ok=True)
            for f in items:
                shutil.copy2(os.path.join(cls_dir, f), os.path.join(out, f))
        total_train += len(parts["train"])
        total_val += len(parts["val"])
        print(f"  {cls}: {len(parts['train'])} train / {len(parts['val'])} val")

    print(f"\nDone. {len(classes)} classes, {total_train} train images, {total_val} val images -> {args.dst}")
    print(f"Next: python -m ml.train_leaf_cnn --data-dir {args.dst} --epochs 5")


if __name__ == "__main__":
    main()
