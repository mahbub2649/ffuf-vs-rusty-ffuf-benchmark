"""Generate the deterministic benchmark wordlists in wl/ (seed 1337)."""
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
WL = os.path.join(HERE, "wl")
os.makedirs(WL, exist_ok=True)
random.seed(1337)
al = "abcdefghijklmnopqrstuvwxyz0123456789-_"
s = set()
while len(s) < 1000000:
    s.add("".join(random.choice(al) for _ in range(random.randint(3, 14))))
w = sorted(s)
random.shuffle(w)
for name, n in [("1m", 1000000), ("100k", 100000), ("50k", 50000), ("20k", 20000), ("10k", 10000), ("2k", 2000), ("1k", 1000), ("100", 100), ("one", 1)]:
    with open(os.path.join(WL, f"{name}.txt"), "w") as f:
        f.write("\n".join(w[:n]) + "\n")
print("wordlists written to", WL)
