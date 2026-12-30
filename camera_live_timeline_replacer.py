"""Install old live camera timeline ZIPs and MV timeline packs, from the menu of Termux or with a window on a PC.

This tool used to register the one file of a ZIP for both games and both regions, whatever it was, and only a
database backup could undo it. Now it does what "Install MV timeline pack" of the page does (mv_timeline_pack):
the timeline is checked against the original of its MV, the version for the other game is made, and "Restore MV
timeline" puts the original back. A whole dance live is the work of live_dance_installer.py.
"""
import hashlib
import os
import sys

from sukusta_paths import installer_scan_path, termux_storage_missing, use_cli_picker

FOLDERS = ("livetimeline", "mvtimeline")
REGIONS = {"1": ("gl",), "2": ("jp",), "3": ("gl", "jp"), "": ("gl", "jp")}


class Terminal:
    """What the page's jobs offer, for a terminal."""

    def log(self, line):
        print(line)

    def progress(self, *_):
        pass


def choose_from_list():
    folders = [installer_scan_path(name, f"assets/package/{name}/") for name in FOLDERS]
    os.makedirs(folders[0], exist_ok=True)
    files = sorted(os.path.join(root, file) for folder in folders for root, _, names in os.walk(folder)
                   for file in names if file.lower().endswith((".zip", ".sifasmv")))
    print("Available files:")
    for number, file in enumerate(files, start=1):
        print(f"{number}. {os.path.basename(file)}")
    answer = input("Enter the number corresponding to the file you want to choose: ").strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(files):
        sys.exit("Invalid number. Please enter a valid number.")
    return [files[int(answer) - 1]]


def choose_in_window():
    import tkinter as tk
    from tkinter import filedialog
    window = tk.Tk()
    window.withdraw()
    return filedialog.askopenfilenames(title="Locate Zip File", filetypes=[("Timelines", "*.zip *.sifasmv"), ("All", "*.*")])


def install(path, regions, backup, language):
    from adminui.tools import mv_timeline
    with open(path, "rb") as source:
        data = source.read()
    digest = hashlib.sha256(data).hexdigest()
    params = {"backup": backup, "stop_server": False, "lang": language}
    try:
        print(mv_timeline.install_data(Terminal(), params, data, digest, regions))
    except mv_timeline._ConsentNeeded as question:
        print("\n".join([question.consent["title"], *question.consent["items"]]))
        if input("(y/n): ").strip().lower() not in ("y", "yes"):
            return
        print(mv_timeline.install_data(Terminal(), params, data, digest, regions, True))


def main():
    if not os.path.exists("config.json"):
        sys.exit("Config file is missing, Exiting...")
    if termux_storage_missing():
        sys.exit("Path is missing, please execute termux-setup-storage command and allow it")
    import costume_prepare
    from adminui import i18n
    language = costume_prepare.language()
    files = choose_from_list() if use_cli_picker() else choose_in_window()
    if not files:
        sys.exit("No file selected")
    regions = REGIONS.get(input("1. GL  2. JP  3. GL + JP (Enter): ").strip())
    if regions is None:
        sys.exit("Invalid number. Please enter a valid number.")
    backup = input("would you like backup database? (y/n): ").strip().lower() == "y"
    problems = 0
    for path in files:
        try:
            install(path, regions, backup, language)
        except (ValueError, OSError) as error:
            problems += 1
            print(f"{os.path.basename(path)}: {i18n.tr(str(error), language)}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
