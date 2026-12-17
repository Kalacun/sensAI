#include <libopencm3/stm32/gpio.h>
#include <stdbool.h>

// MB1115. Software buses keep the short transfers bounded even if a sensor is absent.
static void wait_bus(void) {
    for (volatile unsigned i=0;i<38;i++) __asm__("nop");
}
static void scl(bool high) {
    if (high) gpio_set(GPIOB,GPIO6); else gpio_clear(GPIOB,GPIO6);
    wait_bus();
}
static void sda(bool high) {
    if (high) gpio_set(GPIOB,GPIO9); else gpio_clear(GPIOB,GPIO9);
    wait_bus();
}
static void start(void) { sda(true); scl(true); sda(false); scl(false); }
static void stop(void) { sda(false); scl(true); sda(true); }
static bool bit(bool value) {
    sda(value);
    scl(true);
    bool read=gpio_get(GPIOB,GPIO9);
    scl(false);
    return read;
}
static bool write_byte(uint8_t v) {
    for (int i=7;i>=0;i--) bit((v>>i)&1);
    return !bit(true);
}
static uint8_t address;
static bool accel_read(uint8_t reg,uint8_t *buf,int n) {
    start();
    bool ok=write_byte(address) && write_byte(reg);
    start();
    ok=ok && write_byte(address|1);
    for (int i=0;ok && i<n;i++) {
        uint8_t v=0;
        for (int j=0;j<8;j++) v=(v<<1)|bit(true);
        buf[i]=v;
        bit(i==n-1);
    }
    stop();
    return ok;
}
static bool accel_write(uint8_t reg,uint8_t v) {
    start();
    bool ok=write_byte(address) && write_byte(reg) && write_byte(v);
    stop();
    return ok;
}
// SPI mode 3, PE3 selects the gyroscope.
static uint8_t spi(uint8_t v) {
    uint8_t out=0;
    for (int i=7;i>=0;i--) {
        gpio_clear(GPIOA,GPIO5);
        if ((v>>i)&1) gpio_set(GPIOA,GPIO7); else gpio_clear(GPIOA,GPIO7);
        gpio_set(GPIOA,GPIO5);
        out=(out<<1)|!!gpio_get(GPIOA,GPIO6);
    }
    return out;
}
static uint8_t gyro_reg(uint8_t cmd,uint8_t v) {
    gpio_clear(GPIOE,GPIO3);
    spi(cmd);
    uint8_t result=spi(v);
    gpio_set(GPIOE,GPIO3);
    return result;
}
bool sensors_start(void) {
    gpio_set(GPIOE,GPIO3);
    gpio_mode_setup(GPIOE,GPIO_MODE_OUTPUT,GPIO_PUPD_NONE,GPIO3);
    gpio_set(GPIOA,GPIO5);
    gpio_mode_setup(GPIOA,GPIO_MODE_OUTPUT,GPIO_PUPD_NONE,GPIO5|GPIO7);
    gpio_mode_setup(GPIOA,GPIO_MODE_INPUT,GPIO_PUPD_NONE,GPIO6);
    gpio_set(GPIOB,GPIO6|GPIO9);
    gpio_set_output_options(GPIOB,GPIO_OTYPE_OD,GPIO_OSPEED_25MHZ,GPIO6|GPIO9);
    gpio_mode_setup(GPIOB,GPIO_MODE_OUTPUT,GPIO_PUPD_PULLUP,GPIO6|GPIO9);
    for (int i=0;i<9;i++) bit(true);
    stop();
    uint8_t gyro=gyro_reg(0x8f,0),acc=0;
    if (gyro!=0xd3 && gyro!=0xd4 && gyro!=0xd7) return false;
    address=0x32;
    if (!accel_read(0x0f,&acc,1)) {
        address=0x30;
        if (!accel_read(0x0f,&acc,1)) return false;
    }
    if (acc!=0x33) return false;
    gyro_reg(0x23,0x80); // BDU, lowest range, 8.75 mdps/count
    gyro_reg(0x20,0x0f); // XYZ enabled, nominal 100 Hz
    return accel_write(0x23,0x88) && accel_write(0x20,0x37); // BDU, HR, 2g, 25 Hz
}
bool sample(uint8_t gyro[6],uint8_t *acc) {
    gpio_clear(GPIOE,GPIO3);
    spi(0xe8);
    for(int i=0;i<6;i++) gyro[i]=spi(0);
    gpio_set(GPIOE,GPIO3);
    return !acc || accel_read(0xa8,acc,6);
}
