import subprocess, sys
subprocess.run([sys.executable, "prove/sonda3.py"], stdout=open("prove/sonda3.txt", "w"), stderr=subprocess.STDOUT)
