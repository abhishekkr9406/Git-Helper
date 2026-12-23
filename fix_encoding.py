import os
from pathlib import Path

src_dir = Path(__file__).resolve().parent / "src" / "githelper"
for root, _, files in os.walk(src_dir):
    for f in files:
        if f.endswith(".py"):
            path = os.path.join(root, f)
            with open(path, encoding="cp1252") as file:
                content = file.read()
            content = content.replace("—", "-")
            with open(path, "w", encoding="utf-8") as file:
                file.write(content)
print("Encoding fixed.")
