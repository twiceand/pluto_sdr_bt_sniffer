// SPDX-License-Identifier: GPL-2.0-only
/* The host may disappear without running any finally blocks. Prepare and
 * restore the RX profile bank on the board, on the same IIO worker. Use
 * the pinned ADI driver's LO callbacks (including its ALC workarounds);
 * never touch the TX synthesizer. SPI must NOT be locked over callbacks. */
struct radio_session {
    struct iio_dev *phy;
    const struct iio_chan_spec *lo;
    char saved[3][96];
    char freq[32];
    char *buf;
    unsigned int selector;
    unsigned int changed;
    bool fixed;
};

static int match_phy(struct device *dev, void *unused)
{
    struct iio_dev *indio;

    if (dev->bus != &iio_bus_type || strncmp(dev_name(dev), "iio:device", 10))
        return 0;
    indio = dev_to_iio_dev(dev);
    return indio->name && !strcmp(indio->name, "ad9361-phy");
}

static int radio_attr(struct radio_session *s, const char *name, const char *value)
{
    const struct iio_chan_spec_ext_info *e;
    ssize_t ret;

    for (e = s->lo->ext_info; e && e->name; e++) {
        if (strcmp(e->name, name))
            continue;
        if (value && e->write) {
            /* The ADI fastlock_load parser modifies its argument. */
            if (strscpy(s->buf, value, PAGE_SIZE) < 0)
                return -EINVAL;
            ret = e->write(s->phy, e->private, s->lo, s->buf, strlen(s->buf));
        } else if (!value && e->read) {
            ret = e->read(s->phy, e->private, s->lo, s->buf);
            /* Keep negative errno signed: the idle recall read returns
             * -EINVAL and PAGE_SIZE is unsigned on this ARM kernel. */
            if (ret < 0)
                return ret;
            if (ret >= PAGE_SIZE)
                return -EOVERFLOW;
            s->buf[ret] = 0;
        } else {
            return -EINVAL;
        }
        return ret < 0 ? ret : 0;
    }
    return -ENOENT;
}

static int profile_read(struct radio_session *s, int slot, u32 *packed)
{
    char selector[2] = { '0' + slot, 0 };
    char *last;
    u8 word;
    int ret;

    ret = radio_attr(s, "fastlock_save", selector) ?: radio_attr(s, "fastlock_save", NULL);
    if (ret)
        return ret;
    last = strrchr(s->buf, ',');
    if (!last || s->buf[0] != selector[0] || s->buf[1] != ' ' ||
        kstrtou8(last + 1, 10, &word))
        return -EIO;
    if (packed)
        *packed |= (u32)word << (8 * slot);
    return 0;
}

static int prepare_rx(struct radio_session *s, struct scan_stream *live)
{
    static const char * const lo[] = {"2402000000", "2426000000", "2480000000"};
    int k, ret;

    for (k = 0; k < s->phy->num_channels; k++) {
        const struct iio_chan_spec *ch = &s->phy->channels[k];

        if (ch->type == IIO_ALTVOLTAGE && ch->output && !ch->channel)
            s->lo = ch;
    }
    if (!s->lo)
        return -ENODEV;
    ret = radio_attr(s, "fastlock_recall", NULL);
    if (ret != -EINVAL) /* -EINVAL = no active RX Fast Lock profile */
        return ret ?: -EBUSY;
    ret = radio_attr(s, "frequency", NULL);
    if (ret || strscpy(s->freq, strim(s->buf), sizeof(s->freq)) < 0)
        return ret ?: -EINVAL;
    if (!live->cycles) {
        s->fixed = true;
        ret = radio_attr(s, "frequency", lo[__ffs(live->mask)]);
        msleep(10);
        return ret;
    }
    ret = radio_attr(s, "fastlock_save", NULL);
    if (ret || sscanf(s->buf, "%u", &s->selector) != 1 || s->selector > 7)
        return ret ?: -EIO;
    for (k = 0; k < 3; k++) {
        ret = profile_read(s, k, NULL);
        if (ret || strscpy(s->saved[k], strim(s->buf), sizeof(s->saved[k])) < 0)
            return ret ?: -EINVAL;
    }
    live->original = 0;
    live->programmed = 0;
    for (k = 0; k < 3; k++) {
        char slot[2] = { '0' + k, 0 };

        s->changed = k + 1;
        ret = radio_attr(s, "frequency", lo[k]);
        if (ret)
            return ret;
        msleep(10);
        ret = radio_attr(s, "fastlock_store", slot) ?: profile_read(s, k, &live->original);
        if (ret)
            return ret;
    }
    ret = radio_attr(s, "fastlock_recall", "2");
    if (ret)
        return ret;
    msleep(10);
    for (k = 0; k < 3; k++) {
        ret = profile_read(s, k, &live->programmed);
        if (ret)
            return ret;
    }
    return 0;
}

static int restore_rx(struct radio_session *s)
{
    char selector[2] = { '0' + s->selector, 0 };
    int k, ret = 0;

    if (s->fixed)
        return radio_attr(s, "frequency", s->freq);
    if (s->changed) {
        /* Force unprepare even if the saved rate equals the cached rate. */
        ret = radio_attr(s, "frequency", "2426000000");
        ret = radio_attr(s, "frequency", "2402000000") ?: ret;
        ret = radio_attr(s, "frequency", s->freq) ?: ret;
        for (k = 0; k < s->changed; k++)
            ret = radio_attr(s, "fastlock_load", s->saved[k]) ?: ret;
    }
    if (s->selector <= 7)
        ret = radio_attr(s, "fastlock_save", selector) ?: ret;
    return ret;
}

static int radio_run(struct iio_dev *indio)
{
    struct ble_rx *rx = iio_priv(indio);
    struct radio_session s = { .selector = 8 };
    struct device *spi, *child;
    int ret = -ENODEV, cleanup;

    spi = bus_find_device_by_name(&spi_bus_type, NULL, "spi0.0");
    if (!spi)
        return ret;
    device_lock(spi);
    child = device_find_child(spi, NULL, match_phy);
    if (!child)
        goto out;
    s.phy = dev_to_iio_dev(child);
    s.buf = kzalloc(PAGE_SIZE, GFP_KERNEL);
    if (!s.buf) {
        ret = -ENOMEM;
        goto put;
    }
    ret = prepare_rx(&s, &rx->live);
    if (!ret && !kthread_should_stop()) {
        if (s.fixed)
            ret = fixed_stream(indio);
        else
            ret = scan_locked(rx, indio, rx->live.original, rx->live.programmed, rx->live.trim);
    }
    cleanup = restore_rx(&s);
    ret = ret ?: cleanup;
    kfree(s.buf);
put:
    put_device(child);
out:
    device_unlock(spi);
    put_device(spi);
    return ret;
}
