// SPDX-License-Identifier: GPL-2.0-only
/* Must run on the worker before acquiring SPI0. Preserve the two scratch
 * profiles as well as the advertising slots. Never retune from host USB. */
static int calibrate_channels(struct radio_session *s, struct scan_stream *live)
{
    int ch, k, ret;

    for (k = 3; k <= 4; ++k) {
        ret = profile_read(s, k, NULL);
        if (ret || strscpy(s->saved[k], strim(s->buf), sizeof(s->saved[k])) < 0)
            return ret ?: -EINVAL;
    }
    s->changed = 5;
    for (ch = 0; ch < 37; ++ch) {
        char hz[16], *ptr;
        /* Data CH11 skips advertising channel 38 at 2426 MHz. */
        unsigned int mhz = (ch < 11 ? 2404 : 2406) + 2 * ch;

        if (kthread_should_stop())
            return -ECANCELED;
        snprintf(hz, sizeof(hz), "%u000000", mhz);
        ret = radio_attr(s, "frequency", hz);
        if (ret)
            return ret;
        usleep_range(10000, 11000);
        ret = radio_attr(s, "fastlock_store", "3") ?: profile_read(s, 3, NULL);
        if (ret)
            return ret;
        ptr = s->buf + 2;
        for (k = 0; k < 16; ++k) {
            char *field = strsep(&ptr, ",");

            if (!field || kstrtou8(field, 10, &live->profiles[ch * 16 + k]))
                return -EIO;
        }
        if (ptr || (ch && !memcmp(live->profiles + ch * 16,
                                  live->profiles + (ch - 1) * 16, 5)))
            return -EIO;
    }
    return 0;
}
