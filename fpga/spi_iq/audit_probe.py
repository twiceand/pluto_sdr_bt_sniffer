# SPDX-License-Identifier: Apache-2.0
"""Review the precise DMA difference introduced by removing the TDD trigger."""
from collections import Counter
import json
import os
import subprocess
import sys
from pathlib import Path


def audit_probe(out, pluto, here):
    from nano_verify import require, sha, read_meta
    folder = out / "platform_cdc"
    folder.mkdir(exist_ok=True)
    manifest = folder / "review.json"
    manifest.unlink(missing_ok=True)
    base = out.parent / "nano-hdl"
    now = out / "b3"
    compare = folder / "comparison.json"
    subprocess.run([sys.executable, "-B", str(pluto / "compare_cdc_reports.py"),
                    "--baseline", str(base / "b3/cdc.rpt"), "--current", str(now / "cdc.rpt"),
                    "--output", str(compare)], check=True)
    from compare_cdc_reports import critical_rows
    diff = read_meta(compare)
    old = critical_rows(base / "b3/cdc.rpt")
    new = diff["current_rows"]
    arb = "system_i/axi_ad9361_adc_dma/inst/i_transfer/i_request_arb/"
    removed = arb + "i_src_dma_fifo/i_data_mover/needs_sync_reg/D"
    eot = arb + "i_src_dma_fifo/i_data_mover/last_eot_reg/D"
    require(len(old) == 67 and len(new) == 66 and
            diff["current_instances"] == {"axi_ad9361_adc_dma": 63, "axi_ad9361_dac_dma": 3},
            "expected only removal of the ADC sync gate; inspect comparison.json")
    def identity(row):
        return tuple(row[k] for k in ("id", "source_clock", "destination_clock", "destination", "exception"))
    previous = Counter(identity(r) for r in old if r["destination"] != removed)
    require(previous == Counter(map(identity, new)), "unexpected CDC endpoint")
    require(all(r["destination"] == eot for r in diff["added"]), "unreviewed representative change")
    vivado = os.getenv("VIVADO_BAT", "C:/AMDDesignTools/2026.1/Vivado/bin/vivado.bat")
    log = folder / "audit.log"
    with log.open("wb") as stream:
        subprocess.run([vivado, "-mode", "batch", "-notrace", "-nojournal",
                        "-source", str(here / "audit.tcl")], cwd=folder,
                       env=dict(os.environ, BTLE_SCAN_AUDIT="1" if out.name in ("nano-scan", "nano-link-v2") else "0"),
                       stdout=stream, stderr=subprocess.STDOUT, check=True)
    require("BTLE_PLATFORM_NETLIST_AUDIT_PASSED" in log.read_text(errors="replace"), "Tcl audit failed")
    def lines(name):
        return (folder / name).read_text().splitlines()
    before = (base / "platform_cdc/current_fanin.tsv").read_text().splitlines()
    expected = {s.split("\t")[1] for s in before if s.startswith("last_eot\t")}
    require(len(expected) == 22, "wrong baseline launch cone")
    expected.remove("i_system_wrapper/" + removed.replace("/D", "/C"))
    require(set(lines("fanin.tsv")) == expected, "unexpected ADC EOT fan-in")
    require(all("i_system_wrapper/" + r["source"] in expected for r in diff["added"]),
            "EOT source not in baseline cone")
    handshake = lines("handshake.txt")
    require(len(handshake) == 3 and handshake[-1] == "descriptors=30" and
            all("ASYNC_REG=1" in s for s in handshake[:2]), "unexpected DMA descriptor or synchronizer")
    paths = lines("critical_bounds.tsv")
    require(len(paths) == 66 and ["\t".join(row.split("\t")[:3]) for row in paths] ==
            lines("critical_targets.tsv"), "incomplete timing checks")
    report = dict(state="adc_sync_high_verified", dma_handshake_unchanged=True,
                  critical_paths=len(new), new_fanin_startpoints=[],
                  critical_min_slack_ns=min(float(row.split("\t")[-1]) for row in paths),
                  current_checkpoint_sha256=sha((now / "system_top_constrained_routed.dcp").read_bytes()),
                  evidence={p.name: sha(p.read_bytes()) for p in folder.iterdir()
                            if p.suffix in (".tsv", ".txt") or p == compare})
    manifest.write_text(json.dumps(report, indent=2) + "\n")
    print("DMA paths checked:", len(paths), "minimum slack:", report["critical_min_slack_ns"])
