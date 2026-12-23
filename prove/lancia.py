import subprocess, sys
p = [subprocess.Popen(x, stdout=open(f"prove/{n}.txt", "w"), stderr=subprocess.STDOUT) for n, x in {
 "storici2": [sys.executable, "prove/storici2.py"],
 "interni": [sys.executable, "prove/interni.py", "xp", "25", "2006-01", "2026-12", "interni_acquisti"]}.items()]
[x.wait() for x in p]
