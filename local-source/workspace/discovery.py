from pathlib import Path

data_folder = Path("raw")

print(data_folder.exists())

for folder in data_folder.iterdir():
    files = list(folder.iterdir())
    print(folder.name, len(files))