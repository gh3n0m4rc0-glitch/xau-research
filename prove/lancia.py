import subprocess, sys
subprocess.run([sys.executable, "prove/giro.py"], stdout=open("prove/giro.txt", "w"), stderr=subprocess.STDOUT)
