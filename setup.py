import json
import os
import urllib.request
import zipfile
from pathlib import Path
from configparser import ConfigParser

config = ConfigParser()
config.read("config.ini")
NICKNAME = config.get("NAMES", "nickname", fallback="Player")
VERSION = config.get("VERSION", "minecraft", fallback="1.21.11")

MC_DIR = Path(".")
META_FILE = MC_DIR / f"{VERSION}.json"
CLIENT_JAR_PATH = MC_DIR / "client.jar"

if not CLIENT_JAR_PATH.exists():
    print(f"client.jar не найден. Ищем URL для версии {VERSION}...")

    gist_url = "https://gist.githubusercontent.com/cliffano/77a982a7503669c3e1acb0a0cf6127e9/raw"
    with urllib.request.urlopen(gist_url) as resp:
        lines = resp.read().decode("utf-8").splitlines()

    client_url = None
    for line in lines:
        if line.strip().startswith("|") and VERSION in line:
            parts = [part.strip() for part in line.split("|")]
            if len(parts) >= 4 and parts[1] == VERSION:
                raw_url = parts[3]
                client_url = raw_url.strip()
                break

    if not client_url:
        raise ValueError(f"Не найдена ссылка на client.jar для версии {VERSION} в Gist.")

    print(f"Скачиваем client.jar: {client_url}")
    urllib.request.urlretrieve(client_url, CLIENT_JAR_PATH)
else:
    pass

if not META_FILE.exists():
    print(f"Получаем метаданные для версии {VERSION}...")
    manifest_url = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
    with urllib.request.urlopen(manifest_url) as resp:
        manifest = json.load(resp)

    target = next((v for v in manifest["versions"] if v["id"] == VERSION), None)
    if not target:
        raise ValueError(f"Версия {VERSION} не найдена в манифесте!")

    urllib.request.urlretrieve(target["url"], META_FILE)

with open(META_FILE) as f:
    meta = json.load(f)

asset_index_meta = meta["assetIndex"]
asset_index_id = asset_index_meta["id"]
index_path = MC_DIR / "assets" / "indexes" / f"{asset_index_id}.json"
index_path.parent.mkdir(parents=True, exist_ok=True)

if not index_path.exists():
    print(f"Скачиваем asset index: {asset_index_meta['url']}")
    urllib.request.urlretrieve(asset_index_meta["url"].strip(), index_path)

print("Скачиваем assets...")
with open(index_path) as f:
    asset_index = json.load(f)

objects = asset_index.get("objects", {})
total = len(objects)
for i, (name, obj_meta) in enumerate(objects.items(), 1):
    hash_val = obj_meta["hash"]
    prefix = hash_val[:2]
    target_file = MC_DIR / "assets" / "objects" / prefix / hash_val
    target_file.parent.mkdir(parents=True, exist_ok=True)
    if not target_file.exists():
        url = f"https://resources.download.minecraft.net/{prefix}/{hash_val}"
        print(f"[{i}/{total}] {name}")
        try:
            urllib.request.urlretrieve(url, target_file)
        except Exception as e:
            print(f"⚠️ Ошибка: {e}")


def matches_rules(rules):
    if not rules:
        return True
    for rule in rules:
        action = rule.get("action")
        applies = False
        if "os" in rule:
            os_rule = rule["os"]
            applies = os_rule.get("name") == "linux"
        elif "features" in rule:
            applies = True
        else:
            applies = True

        if (action == "allow" and not applies) or (action == "disallow" and applies):
            return False
    return True


natives_dir = MC_DIR / "natives"
lib_dir = MC_DIR / "libraries"
natives_dir.mkdir(exist_ok=True)
lib_dir.mkdir(exist_ok=True)

for lib in meta["libraries"]:
    if not matches_rules(lib.get("rules", [])):
        continue

    if "downloads" in lib and "artifact" in lib["downloads"]:
        art = lib["downloads"]["artifact"]
        path = lib_dir / art["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            print(f"Библиотека: {art['path']}")
            urllib.request.urlretrieve(art["url"].strip(), path)

    if "natives" in lib:
        native_key = lib["natives"].get("linux")
        if native_key and "classifiers" in lib["downloads"]:
            native_art = lib["downloads"]["classifiers"].get(native_key)
            if native_art:
                native_path = lib_dir / native_art["path"]
                native_path.parent.mkdir(parents=True, exist_ok=True)
                if not native_path.exists():
                    print(f"Native: {native_art['path']}")
                    urllib.request.urlretrieve(native_art["url"].strip(), native_path)
                with zipfile.ZipFile(native_path) as zf:
                    for member in zf.namelist():
                        if member.endswith(".so") and not member.startswith("META-INF"):
                            zf.extract(member, natives_dir)

classpath = []
for lib in meta["libraries"]:
    if not matches_rules(lib.get("rules", [])):
        continue
    if "downloads" in lib and "artifact" in lib["downloads"]:
        art = lib["downloads"]["artifact"]
        classpath.append(str(lib_dir / art["path"]))

classpath.append(str(MC_DIR / "client.jar"))
cp_str = ":".join(classpath)

launch_cmd = [
    "java",
    "-Djava.library.path=natives",
    "-Djna.tmpdir=natives",
    "-Dorg.lwjgl.system.SharedLibraryExtractPath=natives",
    "-Dio.netty.native.workdir=natives",
    "-cp", cp_str,
    meta["mainClass"],
    "--username", NICKNAME,
    "--version", VERSION,
    "--gameDir", str(MC_DIR),
    "--assetsDir", str(MC_DIR / "assets"),
    "--assetIndex", asset_index_id,
    "--accessToken", "0",
    "--userProperties", "{}"
]

with open("launch.sh", "w") as f:
    f.write("#!/bin/bash\n")
    f.write(" ".join(f'"{x}"' if " " in x else x for x in launch_cmd) + "\n")

os.chmod("launch.sh", 0o755)
print("Запуск: ./launch.sh")