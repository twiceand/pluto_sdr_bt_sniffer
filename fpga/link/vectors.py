# SPDX-License-Identifier: Apache-2.0
"""Independent reference using the same event numbering as the nRF lab receiver."""
import random
from pathlib import Path

def select(aa, event, enabled, hop, previous, csa2):
    if csa2:
        ident = (aa ^ (aa >> 16)) & 65535
        prn = event ^ ident
        for _ in range(3):
            bits = f"{prn:016b}"
            prn = (17 * int(bits[7::-1] + bits[:7:-1], 2) + ident) & 65535
        prn ^= ident
        raw = prn % 37
        index = (prn * len(enabled)) >> 16
    else:
        raw = (previous + hop) % 37
        index = raw % len(enabled)
    return raw, raw if raw in enabled else enabled[index]


if __name__ == "__main__":
    rng = random.Random(37)
    with Path("csa.txt").open("w") as out:
        for algorithm in (0, 1):
            for count in (2, 3, 9, 20, 36, 37):
                for event in [0, 1, 2, 65534, 65535] + [rng.randrange(65536) for _ in range(128)]:
                    enabled = sorted(rng.sample(range(37), count))
                    aa = rng.getrandbits(32)
                    hop, prev = rng.randrange(5,17), rng.randrange(37)
                    raw, channel = select(aa, event, enabled, hop, prev, algorithm)
                    print(algorithm, f"{aa:x}", event, f"{sum(1<<i for i in enabled):x}",
                          hop, prev, raw, channel, file=out)
