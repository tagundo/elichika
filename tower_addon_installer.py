import os
import platform
import random
import sys
import shutil
import hashlib
from addon_store import alone, commit, database, digest, resumed, store_pack
from addon_zip import (BAD_LIST, AddonError, check_known, check_new_packs, checked, entries, load_addon, number, text)
from sukusta_paths import installer_scan_path

def clear_terminal():
    system = platform.system()
    if system == 'Windows':
        os.system('cls')
    elif system == 'Linux' or system == 'Darwin':
        os.system('clear')

clear_terminal()
print("This script sucks.")
print("If you could make it suck less, that would be awesome.")
print("Specifically: outdated code, method creating dlp is copy paste not custom beatmap")
print("")
confirm_script_card = input("Press Enter to Continue")

modding_elichika_path = installer_scan_path("tower", "assets/data/")

if not os.path.exists(modding_elichika_path):
    os.makedirs(modding_elichika_path)

def create_backup(source_files, backup_files):
    for source_file, backup_file in zip(source_files, backup_files):
        if os.path.exists(backup_file):
            print(f"Backup file '{backup_file}' already exists. Skipping.")
        else:
            try:
                shutil.copy2(source_file, backup_file)
                print(f"Backup created successfully: {backup_file}")
            except Exception as e:
                print(f"Error creating backup for '{source_file}': {e}")

source_files = ['assets/db/gl/asset_a_en.db', 'assets/db/gl/asset_i_en.db', 'assets/db/gl/asset_a_ko.db', 'assets/db/gl/asset_i_ko.db', 'assets/db/gl/asset_a_zh.db', 'assets/db/gl/asset_i_zh.db', 'assets/db/gl/masterdata.db', 'assets/db/gl/dictionary_en_inline_image.db', 'assets/db/gl/dictionary_ko_inline_image.db', 'assets/db/gl/dictionary_zh_inline_image.db', 'assets/db/jp/asset_a_ja.db', 'assets/db/jp/asset_i_ja.db', 'assets/db/jp/dictionary_ja_inline_image.db', 'assets/db/jp/masterdata.db']
backup_files = ['assets/db/gl/backup/asset_a_en.db', 'assets/db/gl/backup/asset_i_en.db', 'assets/db/gl/backup/asset_a_ko.db', 'assets/db/gl/backup/asset_i_ko.db', 'assets/db/gl/backup/asset_a_zh.db', 'assets/db/gl/backup/asset_i_zh.db', 'assets/db/gl/backup/masterdata.db', 'assets/db/gl/backup/dictionary_en_inline_image.db', 'assets/db/gl/backup/dictionary_ko_inline_image.db', 'assets/db/gl/backup/dictionary_zh_inline_image.db', 'assets/db/jp/backup/asset_a_ja.db', 'assets/db/jp/backup/asset_i_ja.db', 'assets/db/jp/backup/dictionary_ja_inline_image.db', 'assets/db/jp/backup/masterdata.db']

def create_backup_elichika_new(source_file_elichika_new, backup_file_elichika_new):
    if os.path.exists(backup_file_elichika_new):
        print("Backup file already exists. Stopping.")
        return
    
    try:
        shutil.copy2(source_file_elichika_new, backup_file_elichika_new)
        print(f"Backup created successfully: {backup_file_elichika_new}")
        print("do not transfer account with added item, this may don't work on JP client")
    except Exception as e:
        print(f"Error creating backup: {e}")

# Example usage:
source_file_elichika_new = "userdata.db"
backup_file_elichika_new = "backup_new/userdata.db"

def create_backup_elichika_new1(source_file_elichika_new1, backup_file_elichika_new1):
    if os.path.exists(backup_file_elichika_new1):
        print("Backup file already exists. Stopping.")
        return
    
    try:
        shutil.copy2(source_file_elichika_new1, backup_file_elichika_new1)
        print(f"Backup created successfully: {backup_file_elichika_new1}")
    except Exception as e:
        print(f"Error creating backup: {e}")

# Example usage:
source_file_elichika_new1 = "serverdata.db"
backup_file_elichika_new1 = "backup_new/serverdata.db"

def create_backup_elichika_old(source_file_elichika_old, backup_file_elichika_old):
    if os.path.exists(backup_file_elichika_old):
        print("Backup file already exists. Stopping.")
        return
    
    try:
        shutil.copy2(source_file_elichika_old, backup_file_elichika_old)
        print(f"Backup created successfully: {backup_file_elichika_old}")
    except Exception as e:
        print(f"Error creating backup: {e}")

# Example usage:
source_file_elichika_old = "assets/db/serverdata.db"
backup_file_elichika_old = "assets/db/backup_old/serverdata.db"

def manipulate_file(data, keys_0, keys_1, keys_2):
    # Standalone copies retain the scalar below when the companion is absent.
    try:
        from sifas_asset_crypto import crypt_section
    except ModuleNotFoundError as exc:
        if exc.name != "sifas_asset_crypto":
            raise
    else:
        crypt_section(data, keys_0, keys_1, keys_2)
        return
    for i in range(len(data)):
        data[i] = data[i] ^ ((keys_1 ^ keys_0 ^ keys_2) >> 24 & 0xFF)
        keys_0 = (0x343fd * keys_0 + 0x269ec3) & 0xFFFFFFFF
        keys_1 = (0x343fd * keys_1 + 0x269ec3) & 0xFFFFFFFF
        keys_2 = (0x343fd * keys_2 + 0x269ec3) & 0xFFFFFFFF

# Function to generate a unique costume_id_masterdata            
def generate_unique_tower_id(cursor):
    while True:
        new_id333 = random.randint(0, 999999)
        cursor.execute("SELECT COUNT(*) FROM main.m_tower WHERE tower_id = ?;", (new_id333,))
        count = cursor.fetchone()[0]
        if count == 0:
            return new_id333
            
def generate_unique_towerperiod_id(cursor):
    while True:
        new_id3334 = random.randint(0, 999999999)
        cursor.execute("SELECT COUNT(*) FROM main.m_tower_period WHERE id = ?;", (new_id3334,))
        count = cursor.fetchone()[0]
        if count == 0:
            return new_id3334
                        
def thumbnail_path_randomhash(cursor):
    while True:
        new_hash2 = format(random.randint(0, 0xFFFFFFFF), 'x')
        cursor.execute("SELECT COUNT(*) FROM main.texture WHERE asset_path = ?;", (new_hash2,))
        count = cursor.fetchone()[0]
        if count == 0:
            return new_hash2
            
# explorer code
clear_terminal()
temp_directory = "assets/data/temp/"
directory_path_sifas = "assets/data/"

# List all files in the directory with a ".zip" extension
zip_files = [file for file in os.listdir(directory_path_sifas) if file.endswith(".zip")]

# Display the available zip files with corresponding numbers
print("Available .zip files:")
for i, zip_file in enumerate(zip_files, start=1):
    print(f"{i}. {zip_file}")

# User input to choose a zip file by entering a number
try:
    chosen_number = int(input("Enter the number corresponding to the .zip file you want to choose: "))
    
    # Check if the chosen number is valid
    if 1 <= chosen_number <= len(zip_files):
        chosen_zip_file = zip_files[chosen_number - 1]
        zip_file_path = os.path.join(directory_path_sifas, chosen_zip_file)
        print(f"You chose: {zip_file_path}")
        # Now you can work with the chosen zip file as needed
    else:
        print("Invalid number. Please enter a valid number.")
        sys.exit(1)
except ValueError:
    print("Invalid input. Please enter a number.")
    sys.exit(1)
    
# Read the settings of the .txt (nothing in it is run) and unpack the ZIP to the temp directory
tower_name = ""
tower_description = ""
tower_thumbnail_file = ""
tower_composition_preset = None  # [(live_difficulty_id, target_voltage, tower_cell_type), ...]
alone()
try:
    if resumed(zip_file_path):
        print("FINISHED")
        sys.exit(0)
    globals().update(load_addon(
        zip_file_path, temp_directory,
        {name: globals()[name] for name in ("tower_name", "tower_description", "tower_thumbnail_file",
                                            "tower_composition_preset")},
        ("tower_thumbnail_file", "tower_composition_preset"), ("tower_thumbnail_file",),
        {"temp_directory": temp_directory}))
    globals().update(checked({name: globals()[name] for name in ("tower_name", "tower_description", "tower_composition_preset")}, {
        "tower_name": text, "tower_description": text, "tower_composition_preset": entries({
            "live_difficulty_id": number(), "target_voltage": number(), "tower_cell_type": number(0, 9)}, optional=False)}))
    if not tower_composition_preset:
        raise AddonError(BAD_LIST, field="tower_composition_preset",
                         names="live_difficulty_id, target_voltage, tower_cell_type")
    for preset in tower_composition_preset:  # a song can be missing in one of the two games
        check_known("tower_composition_preset", preset["live_difficulty_id"],
                    ("assets/db/jp/masterdata.db", "assets/db/gl/masterdata.db"), "m_live_difficulty", "live_difficulty_id")
except AddonError as error:
    shutil.rmtree(temp_directory, ignore_errors=True)
    sys.exit(error)
tower_thumbnail_file = temp_directory + tower_thumbnail_file

# Get user inputs
clear_terminal()
print(f'Name: {tower_name}')
print(f'Description: {tower_description}')
do_you_think_want_add_this = input("do you want add this? (y/n): ")

if do_you_think_want_add_this == "y" :
    clear_terminal()
else :
    clear_terminal()
    shutil.rmtree(temp_directory, ignore_errors=True)
    sys.exit(1)


# Extract filename and filesize from tower_thumbnail_file
tower_thumbnail_filename = "0_" + os.path.splitext(tower_thumbnail_file.split("/")[-1])[0]
# Replace with actual method to get filesize
tower_thumbnail_size = os.path.getsize(tower_thumbnail_file)

try:
    check_new_packs([tower_thumbnail_filename])  # before anything is written
except AddonError as error:
    shutil.rmtree(temp_directory, ignore_errors=True)
    sys.exit(error)

# encrypting asset first
bekupfolder_folder = "assets/db/gl/backup/"

if not os.path.exists(bekupfolder_folder):
    os.makedirs(bekupfolder_folder)
    
bekupfolder_folder_japan = "assets/db/jp/backup/"

if not os.path.exists(bekupfolder_folder_japan):
    os.makedirs(bekupfolder_folder_japan)

create_backup(source_files, backup_files)
    
with open(tower_thumbnail_file, "rb") as file:
    data = bytearray(file.read())

    key_0 = 12345
    key_1 = 0
    key_2 = 0
    print("encrypting tower thumbnail")
    manipulate_file(data, key_0, key_1, key_2)
    store_pack(tower_thumbnail_filename, data)  # where the server looks, like every other installer

print("assets encrypted")
with database('assets/db/jp/asset_a_ja.db') as conn:
    cursor = conn.cursor()
    
    tower_thumbnail_path = thumbnail_path_randomhash(cursor)
    
    # (light download auto delete fix)
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))                                 

# REST CODE TO GL CLIENT & IOS PLATFORM

with database('assets/db/jp/asset_i_ja.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_a_en.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_i_en.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_a_ko.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_i_ko.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_a_zh.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

with database('assets/db/gl/asset_i_zh.db') as conn:
    cursor = conn.cursor()
    
    cursor.execute("INSERT INTO main.m_asset_pack (pack_name, auto_delete) VALUES (?, '0');", (tower_thumbnail_filename,))
    cursor.execute("INSERT INTO main.texture (asset_path, pack_name, head, size, key1, key2) VALUES (?, ?, '0', ?, '0', '0');",
                   (tower_thumbnail_path, tower_thumbnail_filename, tower_thumbnail_size))

# Connect to masterdata.db and perform INSERT
with database('assets/db/jp/masterdata.db') as conn:
    cursor = conn.cursor()

    # Generate a unique costume_id_masterdata
    tower_id_masterdata = generate_unique_tower_id(cursor)
    tower_period_masterdata = generate_unique_towerperiod_id(cursor)
    tower_dictionary = "event_tower_title_" + str(tower_id_masterdata)
    tower_dictionary_masterdata = "inline_image." + tower_dictionary
    donot_insert = None 
    
    # Find the minimum display_order for the given chara_id
    cursor.execute("SELECT MAX(display_order) FROM main.m_tower;", ())
    result = cursor.fetchone()
    min_display_order_ja = result[0] if result[0] is not None else 0

    # Calculate the new display_order (decrease by 1)
    display_order_new_ja = min_display_order_ja + 1
    floor_no_start = 1
    default_consume_perfomance = 1
    # cannot get free recovery
    # cannot get reward
    # card limit by default is 1
    cursor.execute("INSERT INTO main.m_tower (tower_id, title, thumbnail_asset_path, display_order, tower_composition_id, trade_master_id, entry_restriction_type, entry_restriction_condition, card_use_limit, card_recovery_limit, free_recover_point_recovery_at, free_recover_point_max_count, recover_cost_by_sns_coin, background_asset_path) VALUES (?, ?, ?, ?, ?, '33000', '99', ?, '1', '3', '0', '5', '5', '0l?');",
                   (tower_id_masterdata, tower_dictionary_masterdata, tower_thumbnail_path, display_order_new_ja, tower_id_masterdata, donot_insert))
    for i, preset in enumerate(tower_composition_preset, start=floor_no_start):
        cursor.execute("""
            INSERT INTO main.m_tower_composition (
                tower_id, floor_no, name, thumbnail_asset_path,
                popup_thumbnail_asset_path, consume_performance, tower_cell_type,
                scenario_script_asset_path, live_difficulty_id, target_voltage,
                super_stage_asset_path, still_asset_path, music_id,
                tower_clear_reward_id, tower_progress_reward_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            tower_id_masterdata,  # tower_id
            str(i),  # floor_no (convert to string)
            tower_dictionary_masterdata,  # name
            donot_insert,  # thumbnail_asset_path
            donot_insert,  # popup_thumbnail_asset_path
            default_consume_perfomance,  # consume_performance
            preset["tower_cell_type"],  # tower_cell_type
            donot_insert,  # scenario_script_asset_path
            preset["live_difficulty_id"],  # live_difficulty_id
            preset["target_voltage"],  # target_voltage
            donot_insert,  # super_stage_asset_path
            donot_insert,  # still_asset_path
            donot_insert,  # music_id
            donot_insert,  # tower_clear_reward_id
            donot_insert,  # tower_progress_reward_id
        ))
    # Insert the new record with the updated display_order
   # cursor.execute("INSERT INTO main.m_tower_composition (tower_id, floor_no, name, thumbnail_asset_path, , popup_thumbnail_asset_path, consume_performance, tower_cell_type, scenario_script_asset_path, live_difficulty_id, target_voltage, super_stage_asset_path, still_asset_path,music_id, tower_clear_reward_id, tower_progress_reward_id) VALUES (?, '0');", (tower_composition_id_masterdata, floor_no_increasement, tower_name, donot_insert, donot_insert, tower_composition_preset[3], donot_insert, tower_composition_preset["target_voltage"], tower_composition_preset["tower_cell_type"], donot_insert, donot_insert, donot_insert, donot_insert, donot_insert,))
    cursor.execute("INSERT INTO main.m_tower_period (id, tower_id, start_at, opened_at, closed_at, result_at, end_at) VALUES (?, ?, '1616047200', '1616047200', '2147483647', '2147483647', '2147483647');", (tower_period_masterdata, tower_id_masterdata,))
   
with database('assets/db/gl/masterdata.db') as conn:
    cursor = conn.cursor()

    cursor.execute("SELECT MAX(display_order) FROM main.m_tower;", ())
    result = cursor.fetchone()
    min_display_order_en = result[0] if result[0] is not None else 0

    # Calculate the new display_order (decrease by 1)
    display_order_new_ja = min_display_order_en + 1
    floor_no_start_en = 1
    cursor.execute("INSERT INTO main.m_tower (tower_id, title, thumbnail_asset_path, display_order, tower_composition_id, trade_master_id, entry_restriction_type, entry_restriction_condition, card_use_limit, card_recovery_limit, free_recover_point_recovery_at, free_recover_point_max_count, recover_cost_by_sns_coin, background_asset_path) VALUES (?, ?, ?, ?, ?, '33000', '99', ?, '1', '3', '0', '5', '5', '0l?');",
                   (tower_id_masterdata, tower_dictionary_masterdata, tower_thumbnail_path, display_order_new_ja, tower_id_masterdata, donot_insert))
    for i, preset in enumerate(tower_composition_preset, start=floor_no_start_en):
        cursor.execute("""
            INSERT INTO main.m_tower_composition (
                tower_id, floor_no, name, thumbnail_asset_path,
                popup_thumbnail_asset_path, consume_performance, tower_cell_type,
                scenario_script_asset_path, live_difficulty_id, target_voltage,
                super_stage_asset_path, still_asset_path, music_id,
                tower_clear_reward_id, tower_progress_reward_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            tower_id_masterdata,  # tower_id
            str(i),  # floor_no (convert to string)
            tower_dictionary_masterdata,  # name
            donot_insert,  # thumbnail_asset_path
            donot_insert,  # popup_thumbnail_asset_path
            default_consume_perfomance,  # consume_performance
            preset["tower_cell_type"],  # tower_cell_type
            donot_insert,  # scenario_script_asset_path
            preset["live_difficulty_id"],  # live_difficulty_id
            preset["target_voltage"],  # target_voltage
            donot_insert,  # super_stage_asset_path
            donot_insert,  # still_asset_path
            donot_insert,  # music_id
            donot_insert,  # tower_clear_reward_id
            donot_insert,  # tower_progress_reward_id
        ))
    cursor.execute("INSERT INTO main.m_tower_period (id, tower_id, start_at, opened_at, closed_at, result_at, end_at) VALUES (?, ?, '1616047200', '1616047200', '2147483647', '2147483647', '2147483647');", (tower_period_masterdata, tower_id_masterdata,))

with database('assets/db/jp/dictionary_ja_inline_image.db') as conn:
    cursor = conn.cursor()
    cursor.execute("INSERT INTO main.m_dictionary (id, message) VALUES (?, ?);", (tower_dictionary, tower_name))

with database('assets/db/gl/dictionary_en_inline_image.db') as conn:
    cursor = conn.cursor()
    cursor.execute("INSERT INTO main.m_dictionary (id, message) VALUES (?, ?);", (tower_dictionary, tower_name))
    
with database('assets/db/gl/dictionary_ko_inline_image.db') as conn:
    cursor = conn.cursor()
    cursor.execute("INSERT INTO main.m_dictionary (id, message) VALUES (?, ?);", (tower_dictionary, tower_name))
    
with database('assets/db/gl/dictionary_zh_inline_image.db') as conn:
    cursor = conn.cursor()
    cursor.execute("INSERT INTO main.m_dictionary (id, message) VALUES (?, ?);", (tower_dictionary, tower_name))

commit(digest(zip_file_path))  # without it nothing is changed
print("deleting temp folder")
shutil.rmtree(temp_directory, ignore_errors=True)
print("FINISHED")
print("Added files are served automatically by Elichika; the source CDN setting is unchanged.")
print("THIS DLP CREATION IS WORK IN PROGRESS")
