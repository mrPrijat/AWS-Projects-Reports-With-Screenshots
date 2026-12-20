
import os
import glob

folder = os.path.dirname(os.path.abspath(__file__))

files = glob.glob(os.path.join(folder, "*.png"))

files.sort(key=os.path.getctime)

temp_files = []

for i, file in enumerate(files, start=1):
    temp_name = os.path.join(folder, f"temp_{i}.png")
    os.rename(file, temp_name)
    temp_files.append(temp_name)

for i, file in enumerate(temp_files, start=1):
    os.rename(file, os.path.join(folder, f"{i}.png"))

print(f"Successfully renamed {len(files)} PNG files!")
