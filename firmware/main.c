#include <libopencm3/stm32/rcc.h>
#include <libopencm3/stm32/gpio.h>
#include <libopencm3/cm3/systick.h>
#include <stdbool.h>
#include <string.h>

void usb_start(void);
void usb_service(void);
bool usb_send(uint8_t *,uint16_t);
bool sensors_start(void);
bool sample(uint8_t gyro[6],uint8_t *acc);

static volatile uint32_t ms;
void sys_tick_handler(void) { ms++; }

static unsigned encode(uint8_t out[64],uint32_t t,bool accel) {
    // STM32 logger v0. Lengths are byte counts minus one. Sensor XYZ is int16 LE.
    uint8_t raw[28]={0,0,0,0,9,0,1,5,0,0};
    memcpy(raw,&t,4);
    if (accel) {
        raw[4]=19;
        raw[16]=2;
        raw[17]=5;
    }
    if (!sample(raw+10,accel ? raw+20 : NULL)) return 0;
    unsigned n=accel ? 26 : 16;
    uint16_t crc=0xffff;
    for (unsigned i=0;i<n;i++) {
        crc^=raw[i];
        for (unsigned j=0;j<8;j++) crc=(crc>>1)^((crc&1)?0xa001:0);
    }
    memcpy(raw+n,&crc,2);
    out[0]=out[1]=0xff;
    out[2]=0;
    unsigned len=3;
    for (unsigned i=0;i<n+2;i++) {
        if (raw[i]>=0xfe) {
            out[len++]=0xfe;
            out[len++]=raw[i]^0xfe;
        } else out[len++]=raw[i];
    }
    return len;
}
int main(void) {
    rcc_clock_setup_pll(&rcc_hse_8mhz_3v3[RCC_CLOCK_3V3_84MHZ]);
    rcc_periph_clock_enable(RCC_GPIOA);
    rcc_periph_clock_enable(RCC_GPIOB);
    rcc_periph_clock_enable(RCC_GPIOD);
    rcc_periph_clock_enable(RCC_GPIOE);
    gpio_mode_setup(GPIOD,GPIO_MODE_OUTPUT,GPIO_PUPD_NONE,GPIO12|GPIO14|GPIO15);
    systick_set_clocksource(STK_CSR_CLKSOURCE_AHB);
    systick_set_reload(83999);
    systick_interrupt_enable();
    systick_counter_enable();
    usb_start();
    while(ms<100) usb_service();
    while(!sensors_start()) {
        gpio_set(GPIOD,GPIO14);
        uint32_t since=ms;
        while(ms-since<1000) usb_service();
    }
    gpio_clear(GPIOD,GPIO14);
    gpio_set(GPIOD,GPIO12);
    uint32_t next=ms+350;
    unsigned count=0;
    while (true) {
        usb_service();
        uint32_t now=ms;
        if ((int32_t)(now-next)<0) continue;
        next+=10;
        uint8_t packet[64]={0};
        unsigned n=encode(packet,now,count++%4==0);
        if (!n) gpio_set(GPIOD,GPIO14);
        else if (usb_send(packet,n)) gpio_set(GPIOD,GPIO15);
        else gpio_clear(GPIOD,GPIO15);
    }
}
