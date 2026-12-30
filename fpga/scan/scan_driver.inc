// SPDX-License-Identifier: GPL-2.0-only
/* RX-only bounded or streaming run. Hold SPI0 from the final PS ID/profile check
 * through the last physical CS release. No userspace SPI writes per hop. */
#include <linux/completion.h>

struct scan_stream {
    struct completion started;
    u32 original, programmed, mask, cycles, session;
    int trim[3];
    int result;
};

static int scan_stream_enable(struct iio_dev *indio);
static int scan_stream_disable(struct iio_dev *indio);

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

/* The worker owns the SPI mutex across the entire stream. Do not access
 * the PHY from this loop. Heartbeats unblock userspace even on quiet RF. */
static int stream_slots(struct iio_dev *indio)
{
    struct ble_rx *rx = iio_priv(indio);
    unsigned long next = jiffies + BLE_HEARTBEAT;
    unsigned long last_read = jiffies;
    unsigned long idle = next;
    u8 beat[BTLE_SLOT_WORDS * 4] = {};

    beat[BTLE_SLOT_OFF_CH] = 37 + __ffs(rx->live.mask);
    WRITE_ONCE(rx->host_drops, 0);
    WRITE_ONCE(rx->io_errors, 0);
    if (ble_snapshot(rx))
        return -EIO;
    /* Publish the session boundary before the first hardware record.
     * Size zero is the existing heartbeat ABI. Magic and generation are
     * outside the PDU, and the marker consumes no FPGA sequence number. */
    {
        __le32 marker[BTLE_SLOT_WORDS] = {};
        u32 id = rx->live.session + 1;

        if (!id)
            id = 1;
        WRITE_ONCE(rx->live.session, id);
        marker[0] = cpu_to_le32(id);
        marker[1] = cpu_to_le32(beat[BTLE_SLOT_OFF_CH]);
        memcpy(&marker[5], "S5RX", 4);
        if (iio_push_to_buffers(indio, marker))
            return -ENOBUFS;
    }
    rx->live.result = 0;
    complete(&rx->live.started);
    while (!kthread_should_stop()) {
        u32 before = READ_ONCE(rx->host_drops);
        int n = ble_drain(indio);

        /* Do not keep hopping for the full USB timeout after an abrupt
         * client exit. A stalled FIFO is an error, not silent packet loss. */
        if (n > 0 && READ_ONCE(rx->host_drops) - before < n)
            last_read = jiffies;
        if (READ_ONCE(rx->host_drops) != before &&
            time_after(jiffies, last_read + msecs_to_jiffies(100)))
            return -ENOBUFS;
        if (n < 0 || (readl(rx->regs + SC_CTL) & SC_ERROR))
            return -EIO;
        if (time_after_eq(jiffies, next)) {
            if (ble_snapshot(rx) || rx->fault || rx->iq_overflows)
                return -EIO;
            next = jiffies + BLE_HEARTBEAT;
        }
        if (n > 0) {
            idle = jiffies + BLE_HEARTBEAT;
        } else if (time_after_eq(jiffies, idle)) {
            iio_push_to_buffers(indio, beat);
            idle = jiffies + BLE_HEARTBEAT;
        }
        usleep_range(500, 1000);
    }
    return 0;
}

static int scan_once(struct ble_rx *rx, struct scan_result *r, struct iio_dev *stream,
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
    writel(stream ? rx->live.mask : 7, rx->regs + SC_MASK);
    writel(stream ? rx->live.cycles : 1000000, rx->regs + SC_DWELL);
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
        if (stream) {
            ret = stream_slots(stream);
            goto finish;
        }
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
finish:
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
    if (!stream && !ret)
        ret = scan_drain(rx, r);
    stop = ble_snapshot(rx);
    ret = ret ?: stop;
    writel(0, rx->regs + SC_CTL);
    return ret ?: ((!stream && r->hops < 90) || (status & SC_ERROR) ? -EIO : 0);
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

static int scan_locked(struct ble_rx *rx, struct iio_dev *stream, u32 orig,
                       u32 written, int *trim)
{
    struct device *target;
    struct spi_device *spi;
    struct spi_message msg;
    struct spi_transfer xfer = { .len = 3 };
    int ret;
    u8 *data;

    memset(&rx->scan, 0, sizeof(rx->scan));
    ret = -ENODEV;
    target = bus_find_device_by_name(&spi_bus_type, NULL, "spi0.0");
    if (!target)
        return -ENODEV;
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
            ret = scan_once(rx, &rx->scan, stream, orig, written, trim);
        spi_bus_unlock(spi->controller);
    }
    kfree(data);
put:
    put_device(target);
    return ret;
}

static ssize_t scan_test_store(struct device *dev, struct device_attribute *attr,
                               const char *buf, size_t len)
{
    struct iio_dev *indio = dev_to_iio_dev(dev);
    struct ble_rx *rx = iio_priv(indio);
    u32 orig, written;
    int trim[3], ret, k;

    if (sscanf(buf, "%u %u %d %d %d", &orig, &written,
               &trim[0], &trim[1], &trim[2]) != 5 || orig > 0xffffff || written > 0xffffff)
        return -EINVAL;
    for (k = 0; k < 3; k++)
        if (trim[k] < -524288 || trim[k] > 524288)
            return -ERANGE;
    ret = iio_device_claim_direct_mode(indio);
    if (ret)
        return ret;
    ret = scan_locked(rx, NULL, orig, written, trim);
    iio_device_release_direct_mode(indio);
    return ret ? ret : len;
}
static DEVICE_ATTR_RW(scan_test);

/* Fixed RX shares the board-side lifetime, but never issues a recall.
 * Gate ADC writes until the receiver reset and accounting baseline are
 * complete. The scan scheduler stays idle (GO=0) for this entire path. */
static int fixed_stream(struct iio_dev *indio)
{
    struct ble_rx *rx = iio_priv(indio);
    u32 status;
    int ret, stop;

    if ((readl(rx->regs + SC_CTL) & 0xff00000f) != 0x54000000)
        return -ENODEV;
    ret = ble_run(rx, false);
    if (ret)
        return ret;
    writel(0, rx->regs + BTLE_REG_IRQ_ENABLE);
    writel(37 + __ffs(rx->live.mask), rx->regs + BTLE_REG_CHANNEL_SHADOW);
    ret = ble_command(rx, BTLE_CMD_CLEAR_QUEUE) ?: ble_command(rx, BTLE_CMD_APPLY_CFG);
    if (ret)
        return ret;
    writel(1, rx->regs + SC_CTL);
    ret = readl_poll_timeout(rx->regs + SC_CTL, status,
                             status & SC_CLOSED, 10, BLE_TIMEOUT_US);
    ret = ret ?: ble_command(rx, BTLE_CMD_RESET_RX) ?: ble_command(rx, BTLE_CMD_CLEAR_STATS);
    writel(0, rx->regs + SC_CTL);
    if (ret)
        return ret;
    ret = ble_run(rx, true);
    if (!ret)
        ret = stream_slots(indio);
    /* Capture counters before fixed-mode idle samples can overflow.
     * The PL only accepts a new gate request once RUN has stopped. */
    stop = ble_snapshot(rx);
    stop = ble_run(rx, false) ?: stop;
    return ret ?: stop;
}

/* RADIO_SESSION */
static int scan_worker(void *arg)
{
    struct iio_dev *indio = arg;
    struct ble_rx *rx = iio_priv(indio);
    struct scan_stream *live = &rx->live;
    int ret = radio_run(indio);

    if (ret) {
        WRITE_ONCE(rx->io_errors, rx->io_errors + 1);
        if (live->result == -EINPROGRESS) {
            live->result = ret;
            complete(&live->started);
        }
    }
    /* Retain the task until the IIO disable callback calls kthread_stop.
     * On runtime failure wake any reader waiting for a complete block. */
    while (!kthread_should_stop()) {
        u8 beat[BTLE_SLOT_WORDS * 4] = {};

        if (!live->result) {
            beat[BTLE_SLOT_OFF_CH] = 37 + __ffs(live->mask);
            iio_push_to_buffers(indio, beat);
        }
        msleep_interruptible(20);
    }
    return ret;
}

static int scan_stream_disable(struct iio_dev *indio)
{
    struct ble_rx *rx = iio_priv(indio);
    int ret = kthread_stop(rx->thread);

    rx->thread = NULL;
    WRITE_ONCE(rx->live.mask, 0);
    return ret;
}

static int scan_stream_enable(struct iio_dev *indio)
{
    struct ble_rx *rx = iio_priv(indio);
    int ret;

    init_completion(&rx->live.started);
    rx->live.result = -EINPROGRESS;
    rx->thread = kthread_run(scan_worker, indio, "ble-scan-rx");
    if (IS_ERR(rx->thread)) {
        ret = PTR_ERR(rx->thread);
        rx->thread = NULL;
        WRITE_ONCE(rx->live.mask, 0);
        return ret;
    }
    ret = wait_for_completion_timeout(&rx->live.started, msecs_to_jiffies(1500)) ?
        rx->live.result : -ETIMEDOUT;
    if (ret)
        scan_stream_disable(indio);
    return ret;
}

/* One-shot setup for the next buffer. Writing a fixed channel cancels
 * stale configuration if the previous client died before opening it. */
static ssize_t scan_stream_v2_store(struct device *dev, struct device_attribute *attr,
                                 const char *buf, size_t len)
{
    struct iio_dev *indio = dev_to_iio_dev(dev);
    struct ble_rx *rx = iio_priv(indio);
    u32 mask, ms;
    int ret;

    if (sysfs_streq(buf, "0")) {
        mask = ms = 0;
    } else if (sscanf(buf, "%u %u", &mask, &ms) != 2 ||
               !mask || mask > 7 || (!ms && !is_power_of_2(mask)) || ms > 1000) {
        return -EINVAL;
    }
    ret = iio_device_claim_direct_mode(indio);
    if (ret)
        return ret;
    rx->live.cycles = ms * 100000;
    WRITE_ONCE(rx->live.mask, mask);
    iio_device_release_direct_mode(indio);
    return len;
}

static ssize_t scan_stream_v2_show(struct device *dev, struct device_attribute *attr,
                                char *buf)
{
    struct ble_rx *rx = iio_priv(dev_to_iio_dev(dev));

    return sysfs_emit(buf, "%u\n", READ_ONCE(rx->live.mask));
}
static DEVICE_ATTR_RW(scan_stream_v2);

static ssize_t fixed_stream_v2_show(struct device *dev, struct device_attribute *attr,
                                    char *buf)
{
    return sysfs_emit(buf, "1\n");
}
static DEVICE_ATTR_RO(fixed_stream_v2);

static ssize_t scan_stream_id_show(struct device *dev, struct device_attribute *attr,
                                   char *buf)
{
    struct ble_rx *rx = iio_priv(dev_to_iio_dev(dev));

    return sysfs_emit(buf, "%u\n", READ_ONCE(rx->live.session));
}
static DEVICE_ATTR_RO(scan_stream_id);
