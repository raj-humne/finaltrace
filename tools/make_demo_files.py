"""Regenerate the 10 synthetic demo files in data/demo_files/ and print the SHA-256
of the 3 secret ones (paste them into config/protection.yaml if you change the text).
All content is fake; nothing here is a real client record or key."""
from __future__ import annotations

import hashlib
import pathlib

DEST = pathlib.Path(__file__).resolve().parents[1] / "data" / "demo_files"
SECRET = ("client_database_export.csv", "product_roadmap_2027.txt", "signing_keys_backup.txt")
FILES = {
    "client_database_export.csv": "client_id,company,contact,annual_value\n" + "".join(
        f"C{i:04d},Example Client {i},contact{i}@example.test,{10000 + i * 137}\n" for i in range(40)),
    "product_roadmap_2027.txt": "PRODUCT ROADMAP 2027 (synthetic demo content)\nQ1: project Alder\nQ2: project Birch\nQ3: project Cedar\nQ4: project Dogwood\n",
    "signing_keys_backup.txt": "SYNTHETIC DEMO KEY MATERIAL - not a real key\nKEY-ID: demo-signing-0001\nFAKE-PRIVATE-BLOB: " + "A1b2C3d4" * 24 + "\n",
    "team_lunch_menu.txt": "Friday lunch menu\n- veg thali\n- paneer wrap\n- fruit bowl\n",
    "holiday_calendar_2026.txt": "Office holidays 2026\n26 Jan Republic Day\n15 Aug Independence Day\n2 Oct Gandhi Jayanti\n",
    "office_wifi_guide.txt": "Guest wifi guide\nNetwork: Guest\nAsk reception for the daily code.\n",
    "onboarding_checklist.md": "# Onboarding checklist\n- [ ] laptop\n- [ ] badge\n- [ ] intro call\n",
    "meeting_notes_standup.txt": "Standup notes\n- demo on Friday\n- fix the login page copy\n",
    "brand_guidelines_public.txt": "Brand guidelines (public)\nUse the logo on a white background.\n",
    "press_release_draft.txt": "Press release draft (already approved for release)\nWe are glad to announce our new office.\n",
}

if __name__ == "__main__":
    DEST.mkdir(parents=True, exist_ok=True)
    for name, text in FILES.items():
        (DEST / name).write_bytes(text.encode("utf-8"))
    for name in SECRET:
        print(f"{name.rsplit('.', 1)[0]}: {hashlib.sha256((DEST / name).read_bytes()).hexdigest()}")
