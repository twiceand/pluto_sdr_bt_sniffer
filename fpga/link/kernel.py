# SPDX-License-Identifier: Apache-2.0
"""Extend the existing scan driver only for the matched ACL-capable PL."""
from pathlib import Path
import sys
import shutil
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build/nano-link-v2/driver"
sys.path.insert(0,str(HERE.parent / "scan"))
import stage_driver


def generate():
    text=stage_driver.generate()
    for old,new in [
        ("struct scan_stream {", """struct scan_stream {
    bool follow;
    u8 profiles[37 * 16];"""),
        ("    char saved[3][96];","    char saved[5][96];"),
        ("static int prepare_rx(", (HERE / "calibrate.inc").read_text()+"\nstatic int prepare_rx("),
        ("    live->original = 0;", """    if (live->follow) {
        ret = calibrate_channels(s, live);
        if (ret)
            return ret;
    }
    live->original = 0;"""),
        ("        s->changed = k + 1;", "        if (!live->follow) s->changed = k + 1;"),
        ("    writel(1, rx->regs + SC_CLEAR);", """    writel(1, rx->regs + SC_CLEAR);
    if (stream && rx->live.follow) {
        if ((readl(rx->regs + 0x234) >> 8) != 0x4c4e4b)
            return -ENODEV;
        writel(0, rx->regs + 0x234);
        for (k = 0; k < 37 * 16; k++)
            writel((k << 8) | rx->live.profiles[k], rx->regs + 0x230);
        if (readl(rx->regs + 0x230) != 592)
            return -EIO;
        writel(1, rx->regs + 0x234);
        if (readl(rx->regs + 0x234) != 0x4c4e4b01)
            return -EIO;
    }"""),
        ("    u32 mask, ms;", "    u32 mask, ms, follow = 0;"),
        ('sscanf(buf, "%u %u", &mask, &ms) != 2 ||', '''sscanf(buf, "%u %u %u", &mask, &ms, &follow) < 2 ||
               follow > 1 || (follow && !ms) ||'''),
        ("    rx->live.cycles = ms * 100000;", """    rx->live.follow = !!follow;
    rx->live.cycles = ms * 100000;"""),
        ("msecs_to_jiffies(1500)", "msecs_to_jiffies(6000)"),
        ("static DEVICE_ATTR_RO(scan_stream_id);", """static DEVICE_ATTR_RO(scan_stream_id);

static ssize_t hr_follow_show(struct device *dev, struct device_attribute *attr, char *buf)
{
    return sysfs_emit(buf, "1\\n");
}
static DEVICE_ATTR_RO(hr_follow);"""),
        ("&dev_attr_scan_stream_id.attr,", "&dev_attr_scan_stream_id.attr,\n    &dev_attr_hr_follow.attr,"),
        ("resource_size(res) < SC_CLEAR + 4", "resource_size(res) < 0x238"),
    ]:
        if text.count(old)!=1:
            raise ValueError(old)
        text=text.replace(old,new)
    return text


if __name__=="__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(stage_driver.SRC / "Makefile", OUT / "Makefile")
    (OUT/"ble_adv_rx.c").write_bytes(generate().encode())
