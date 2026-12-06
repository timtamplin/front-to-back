"""Write a consistent copy of the live database for the nightly restic run (03:00) to pick up.
sqlite's online backup API copies a coherent snapshot even if the app is mid-write."""
import sqlite3
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
src = sqlite3.connect(DATA / "ftb.db")
tmp = DATA / "ftb-snapshot.db.tmp"
dst = sqlite3.connect(tmp)
with dst:
    src.backup(dst)
dst.close()
src.close()
tmp.replace(DATA / "ftb-snapshot.db")
