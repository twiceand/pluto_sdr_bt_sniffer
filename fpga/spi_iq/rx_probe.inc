// SPDX-License-Identifier: GPL-2.0-only
/* Included only in the matching Nano SPI/IQ test module. */
#include <linux/spi/spi.h>
#define PROBE_REG 0x200

static ssize_t rx_probe_show(struct device *dev, struct device_attribute *attr,
                             char *buf)
{
    struct ble_rx *rx = iio_priv(dev_to_iio_dev(dev));

    return sysfs_emit(buf, "%u\n", READ_ONCE(rx->probe_result));
}

static ssize_t rx_probe_store(struct device *dev, struct device_attribute *attr,
                              const char *buf, size_t len)
{
    struct iio_dev *indio = dev_to_iio_dev(dev);
    struct ble_rx *rx = iio_priv(indio);
    struct device *target;
    struct spi_device *spi;
    struct spi_message msg;
    struct spi_transfer xfer = { .len = 3 };
    u32 cmd, prev, val;
    int ret;
    u8 *data;

    if (kstrtou32(buf, 0, &cmd))
        return -EINVAL;
    switch (cmd) {
    case 0x003700: case 0x024700: case 0x03f400: case 0x03f600:
    case 0x83f41b: case 0x83f400:
        break;
    default:
        return -EINVAL;
    }
    ret = iio_device_claim_direct_mode(indio);
    if (ret)
        return ret;
    ret = -ENODEV;
    target = bus_find_device_by_name(&spi_bus_type, NULL, "spi0.0");
    if (!target)
        goto release;
    spi = to_spi_device(target);
    if (strcmp(spi->modalias, "ad9363a"))
        goto put;
    data = kzalloc(6, GFP_KERNEL);
    if (!data) {
        ret = -ENOMEM;
        goto put;
    }
    /* Drain any already queued PS transfers with an ID read under the lock. */
    data[1] = 0x37;
    xfer.tx_buf = data;
    xfer.rx_buf = data + 3;
    spi_message_init_with_transfers(&msg, &xfer, 1);
    ret = spi_bus_lock(spi->controller);
    if (ret)
        goto free_data;
    ret = spi_sync_locked(spi, &msg);
    if (ret)
        goto unlock;
    ret = -EIO;
    if (data[5] != 0x0a || !(readl(rx->regs + BTLE_REG_STATUS) & BTLE_STA_QUIESCED))
        goto unlock;
    prev = readl(rx->regs + PROBE_REG);
    if ((prev >> 24) != 0x53 || (prev & BIT(8)))
        goto unlock;
    writel(cmd, rx->regs + PROBE_REG);
    ret = readl_poll_timeout(rx->regs + PROBE_REG, val,
                  ((val ^ prev) & 0xff0000) && !(val & BIT(8)), 1, 1000);
    if (!ret && ((val >> 24) != 0x53 || (val & BIT(9))))
        ret = -EIO;
    if (!ret)
        WRITE_ONCE(rx->probe_result, val);
unlock:
    spi_bus_unlock(spi->controller);
free_data:
    kfree(data);
put:
    put_device(target);
release:
    iio_device_release_direct_mode(indio);
    return ret ? ret : len;
}
static DEVICE_ATTR_RW(rx_probe);
