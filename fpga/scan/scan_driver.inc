// SPDX-License-Identifier: GPL-2.0-only
/* RX-only acceptance run. Hold SPI0 from the final PS ID/profile check
 * through the last physical CS release. No userspace SPI writes per hop. */
#define SC_CTL 0x204
#define SC_DWELL 0x208
#define SC_PROFILE 0x20c
#define SC_MASK 0x210
#define SC_TRIM 0x214
#define SC_HOPS 0x220
#define SC_RSSI 0x228
#define SC_CLEAR 0x22c
#define SC_ACTIVE BIT(3)
#define SC_OWNER BIT(2)
#define SC_CLOSED BIT(5)
#define SC_ERROR GENMASK(19, 16)

struct scan_result {
    u32 status, hops, good[3], rssi, last_epoch, last_seq;
    u32 gaps, wrong_epoch, records, time_back;
    u64 ticks;
};

static int scan_drain(struct ble_rx *rx, struct scan_result *r)
{
    void __iomem *head = rx->regs + BTLE_REG_HEAD_WORD0;
    u32 count = readl(rx->regs + BTLE_REG_QUEUE_LEVEL);

    if (count > BTLE_SLOT_COUNT)
        return -EIO;
    while (count--) {
        u32 seq = readl(head);
        u32 meta = readl(head + 4);
        u32 ch = meta & 255;
        u64 ticks = readl(head + 8) | ((u64)readl(head + 12) << 32);
        u32 epoch = readl(head + 16);

        if (seq != readl(head) || ch < 37 || ch > 39)
            return -EIO;
        if (r->records) {
            if (seq != r->last_seq + 1)
                r->gaps++;
            if (ticks < r->ticks)
                r->time_back++;
            if ((epoch - r->last_epoch) % 3 !=
                (ch + 3 - rx->scan_last_ch) % 3)
                r->wrong_epoch++;
        }
        rx->scan_last_ch = ch;
        r->last_seq = seq;
        r->last_epoch = epoch;
        r->ticks = ticks;
        r->records++;
        if (((meta >> 8) & 255) == 3)
            r->good[ch - 37]++;
        writel(seq, rx->regs + BTLE_REG_POP_SEQ);
    }
    return 0;
}

static int scan_once(struct ble_rx *rx, struct scan_result *r,
                     u32 orig, u32 written, int *trim)
{
    unsigned long expiry;
    u32 status;
    int k, ret, stop;

    ret = ble_run(rx, false);
    if (ret)
        return ret;
    writel(0, rx->regs + BTLE_REG_IRQ_ENABLE);
    writel(37, rx->regs + BTLE_REG_CHANNEL_SHADOW);
    ret = ble_command(rx, BTLE_CMD_CLEAR_QUEUE) ?: ble_command(rx, BTLE_CMD_APPLY_CFG);
    if (ret)
        return ret;
    writel(1, rx->regs + SC_CLEAR);
    for (k = 0; k < 3; k++) {
        writel((k << 16) | ((orig >> (8*k)) & 255) |
               (((written >> (8*k)) & 255) << 8), rx->regs + SC_PROFILE);
        writel(trim[k] & 0xffffff, rx->regs + SC_TRIM + 4*k);
    }
    writel(BIT(18) | (2 << 16), rx->regs + SC_PROFILE);
    writel(7, rx->regs + SC_MASK);
    writel(1000000, rx->regs + SC_DWELL);
    writel(1, rx->regs + SC_CTL);
    ret = readl_poll_timeout(rx->regs + SC_CTL, status,
                             status & SC_CLOSED, 10, BLE_TIMEOUT_US);
    if (ret || (status & 0x3c0) != 0x3c0) {
        writel(0, rx->regs + SC_CTL);
        return ret ?: -EIO;
    }
    /* Fixed mode writes IQ even when RUN is low. Only reset and begin
     * accounting after the ADC gate has closed and the FIFO has drained. */
    ret = ble_command(rx, BTLE_CMD_RESET_RX) ?: ble_command(rx, BTLE_CMD_CLEAR_STATS);
    if (ret) {
        writel(0, rx->regs + SC_CTL);
        return ret;
    }
    ret = ble_run(rx, true);
    if (!ret) {
        writel(3, rx->regs + SC_CTL);
        expiry = jiffies + msecs_to_jiffies(1800);
        do {
            status = readl(rx->regs + SC_CTL);
            if (status & SC_ERROR) {
                ret = -EIO;
                break;
            }
            ret = scan_drain(rx, r);
            if (ret || readl(rx->regs + SC_HOPS) >= 90)
                break;
            usleep_range(500, 1000);
        } while (time_before(jiffies, expiry));
    }
    /* Clear GO, but retain the grant until the scheduler acknowledges. */
    writel(1, rx->regs + SC_CTL);
    stop = readl_poll_timeout(rx->regs + SC_CTL, status,
                 !(status & (SC_ACTIVE | SC_OWNER)), 10, BLE_TIMEOUT_US);
    r->status = status;
    r->hops = readl(rx->regs + SC_HOPS);
    r->rssi = readl(rx->regs + SC_RSSI);
    stop = ble_run(rx, false) ?: stop;
    if (stop)
        return stop;
    /* Capture sticky faults and counters before fixed mode resumes writes.
     * Release the gate even when the final snapshot fails. */
    ret = ret ?: scan_drain(rx, r) ?: ble_snapshot(rx);
    writel(0, rx->regs + SC_CTL);
    return ret ?: (r->hops < 90 || (status & SC_ERROR) ? -EIO : 0);
}

static ssize_t scan_test_show(struct device *dev, struct device_attribute *attr,
                              char *buf)
{
    struct iio_dev *indio = dev_to_iio_dev(dev);
    struct ble_rx *rx = iio_priv(indio);
    struct scan_result *r = &rx->scan;
    int ret = iio_device_claim_direct_mode(indio);

    if (ret)
        return ret;
    ret = sysfs_emit(buf, "%u %u %u %u %u %u %u %u %u %u\n",
                     r->status, r->hops, r->good[0], r->good[1], r->good[2],
                     r->rssi, r->records, r->gaps, r->wrong_epoch, r->time_back);
    iio_device_release_direct_mode(indio);
    return ret;
}

static ssize_t scan_test_store(struct device *dev, struct device_attribute *attr,
                               const char *buf, size_t len)
{
    struct iio_dev *indio = dev_to_iio_dev(dev);
    struct ble_rx *rx = iio_priv(indio);
    struct device *target;
    struct spi_device *spi;
    struct spi_message msg;
    struct spi_transfer xfer = { .len = 3 };
    u32 orig, written;
    int trim[3], ret, k;
    u8 *data;

    if (sscanf(buf, "%u %u %d %d %d", &orig, &written,
               &trim[0], &trim[1], &trim[2]) != 5 || orig > 0xffffff || written > 0xffffff)
        return -EINVAL;
    for (k = 0; k < 3; k++)
        if (trim[k] < -524288 || trim[k] > 524288)
            return -ERANGE;
    ret = iio_device_claim_direct_mode(indio);
    if (ret)
        return ret;
    memset(&rx->scan, 0, sizeof(rx->scan));
    ret = -ENODEV;
    target = bus_find_device_by_name(&spi_bus_type, NULL, "spi0.0");
    if (!target)
        goto release;
    spi = to_spi_device(target);
    if (strcmp(spi->modalias, "ad9363a"))
        goto put;
    data = kzalloc(8, GFP_KERNEL);
    if (!data) {
        ret = -ENOMEM;
        goto put;
    }
    xfer.tx_buf = data;
    xfer.rx_buf = data + 4;
    /* Only a matching image may execute the command. Read RX setup from
     * SPI with the lock held, draining outstanding host traffic first. */
    data[0] = 2;
    data[1] = 0x5a;
    spi_message_init_with_transfers(&msg, &xfer, 1);
    ret = spi_bus_lock(spi->controller);
    if (!ret) {
        ret = spi_sync_locked(spi, &msg);
        if (!ret && (data[6] != 0x41 || readl(rx->regs + BTLE_REG_ID) != BTLE_ID_VALUE ||
            (readl(rx->regs + SC_CTL) & 0xff00000f) != 0x54000000))
            ret = -EIO;
        if (!ret)
            ret = scan_once(rx, &rx->scan, orig, written, trim);
        spi_bus_unlock(spi->controller);
    }
    kfree(data);
put:
    put_device(target);
release:
    iio_device_release_direct_mode(indio);
    return ret ? ret : len;
}
static DEVICE_ATTR_RW(scan_test);
