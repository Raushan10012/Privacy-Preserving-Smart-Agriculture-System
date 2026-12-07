"""
Free Open-Source PyTorch MobileNetV2 CNN Trainer for Crop Disease Classification.

Usage (requires optional free packages: `pip install torch torchvision`):
    1. Download a public folder-organized leaf dataset (e.g., PlantVillage) into:
         data/plantvillage/train/<Class_Name>/*.jpg
         data/plantvillage/val/<Class_Name>/*.jpg
    2. Train and export TorchScript CNN for SmartAgri backend:
         python -m ml.train_leaf_cnn --data-dir data/plantvillage --epochs 10

When exported to `ml/models/plant_cnn.pt` and `ml/models/plant_cnn_labels.json`,
`backend/ml/leaf_classifier.py` loads it automatically for offline inference.
"""

import argparse
import json
import os


def main():
    p = argparse.ArgumentParser(description="Train a free PyTorch MobileNetV2 leaf disease CNN")
    p.add_argument("--data-dir", required=True, help="Root folder containing train/ and val/ subdirectories")
    p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--batch-size", type=int, default=32)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--out-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"))
    args = p.parse_args()

    try:
        import torch
        import torch.nn as nn
        from torch.utils.data import DataLoader
        from torchvision import datasets, models, transforms
    except ImportError as exc:
        raise SystemExit(
            "PyTorch / torchvision not installed. Install free CPU packages via:\n"
            "  pip install torch torchvision"
        ) from exc

    train_dir = os.path.join(args.data_dir, "train")
    val_dir = os.path.join(args.data_dir, "val")
    if not os.path.isdir(train_dir):
        raise SystemExit(f"Training folder not found: {train_dir}")

    tf_train = transforms.Compose([
        transforms.RandomResizedCrop(224),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(brightness=0.15, contrast=0.15),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    tf_val = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    train_ds = datasets.ImageFolder(train_dir, transform=tf_train)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=0)
    val_loader = None
    if os.path.isdir(val_dir):
        val_ds = datasets.ImageFolder(val_dir, transform=tf_val)
        val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=0)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.DEFAULT)
    model.classifier[1] = nn.Linear(model.last_channel, len(train_ds.classes))
    model = model.to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)
    criterion = nn.CrossEntropyLoss()

    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            loss = criterion(model(x), y)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(y)
        avg_loss = total_loss / max(1, len(train_ds))

        val_msg = ""
        if val_loader is not None:
            model.eval()
            correct = 0
            total = 0
            with torch.no_grad():
                for x, y in val_loader:
                    preds = model(x.to(device)).argmax(dim=1).cpu()
                    correct += int((preds == y).sum())
                    total += len(y)
            val_msg = f"  val_acc={100.0 * correct / max(1, total):.2f}%"
        print(f"Epoch {epoch}/{args.epochs}  train_loss={avg_loss:.4f}{val_msg}")

    os.makedirs(args.out_dir, exist_ok=True)
    model_cpu = model.cpu().eval()
    traced = torch.jit.trace(model_cpu, torch.randn(1, 3, 224, 224))
    out_pt = os.path.join(args.out_dir, "plant_cnn.pt")
    out_labels = os.path.join(args.out_dir, "plant_cnn_labels.json")
    traced.save(out_pt)
    with open(out_labels, "w", encoding="utf-8") as f:
        json.dump(train_ds.classes, f, indent=2)
    print(f"Saved CNN model -> {out_pt}")
    print(f"Saved {len(train_ds.classes)} classes -> {out_labels}")


if __name__ == "__main__":
    main()
