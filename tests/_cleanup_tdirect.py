import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parent.parent / "data" / "mesh_bus.db"
c = sqlite3.connect(db)
n = c.execute("DELETE FROM messages WHERE from_agent=?",
              ("TDIRECT",)).rowcount
c.execute("DELETE FROM agents WHERE name='TDIRECT'")
c.execute("DELETE FROM agents WHERE name='TESTSINK'")
c.commit()
print("cleaned", n, "message(s)")
