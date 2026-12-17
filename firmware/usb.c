#include <libopencm3/usb/usbd.h>
#include <libopencm3/usb/cdc.h>
#include <libopencm3/stm32/gpio.h>
#include <string.h>

// USB CDC ACM for the local Discovery board. One bulk pair and one notification endpoint.
static const struct usb_device_descriptor device = {
    .bLength=18, .bDescriptorType=1, .bcdUSB=0x0200, .bDeviceClass=2,
    .bMaxPacketSize0=64, .idVendor=0x0483, .idProduct=0x5740,
    .bcdDevice=0x0201, .iManufacturer=1, .iProduct=2, .iSerialNumber=3,
    .bNumConfigurations=1
};
static const uint8_t cdc[] = {
    5,0x24,0,0x10,1,  // CDC 1.10
    5,0x24,1,0,1,     // Call management, data interface 1
    4,0x24,2,2,       // ACM line control
    5,0x24,6,0,1      // Union of interfaces 0 and 1
};
#define EP(addr,kind,size,interval) { .bLength=7,.bDescriptorType=5,.bEndpointAddress=addr,.bmAttributes=kind,.wMaxPacketSize=size,.bInterval=interval }
static const struct usb_endpoint_descriptor notification[] = { EP(0x82,3,16,16) };
static const struct usb_endpoint_descriptor bulk[] = { EP(1,2,64,0),EP(0x81,2,64,0) };
static const struct usb_interface_descriptor ctrl = {
    .bLength=9,.bDescriptorType=4,.bNumEndpoints=1,.bInterfaceClass=2,
    .bInterfaceSubClass=2,.bInterfaceProtocol=1,.endpoint=notification,
    .extra=cdc,.extralen=sizeof(cdc)
};
static const struct usb_interface_descriptor data = {
    .bLength=9,.bDescriptorType=4,.bInterfaceNumber=1,.bNumEndpoints=2,
    .bInterfaceClass=10,.endpoint=bulk
};
static const struct usb_interface interfaces[] = {
    {.num_altsetting=1,.altsetting=&ctrl},{.num_altsetting=1,.altsetting=&data}
};
static const struct usb_config_descriptor config = {
    .bLength=9,.bDescriptorType=2,.bNumInterfaces=2,.bConfigurationValue=1,
    .bmAttributes=0x80,.bMaxPower=100,.interface=interfaces
};
static struct usb_cdc_line_coding line = {115200,0,0,8};
static usbd_device *dev;
static bool ready;
static enum usbd_request_return_codes control(usbd_device *d,struct usb_setup_data *r,
        uint8_t **buf,uint16_t *len,usbd_control_complete_callback *cb) {
    (void)d; (void)cb;
    switch (r->bRequest) {
    case USB_CDC_REQ_SET_CONTROL_LINE_STATE:
        ready = r->wValue & 1;
        break;
    case USB_CDC_REQ_SET_LINE_CODING:
        if (*len != sizeof(line)) return USBD_REQ_NOTSUPP;
        memcpy(&line,*buf,sizeof(line));
        break;
    case USB_CDC_REQ_GET_LINE_CODING:
        *buf=(uint8_t *)&line;
        if (*len>sizeof(line)) *len=sizeof(line);
        break;
    default: return USBD_REQ_NOTSUPP;
    }
    return USBD_REQ_HANDLED;
}
static void consume(usbd_device *d,uint8_t ep) {
    uint8_t buf[64];
    usbd_ep_read_packet(d,ep,buf,sizeof(buf));
}
static void reset(void) { ready=false; }
static void configure(usbd_device *d,uint16_t value) {
    reset();
    if (!value) return;
    usbd_ep_setup(d,1,2,64,consume);
    usbd_ep_setup(d,0x81,2,64,NULL);
    usbd_ep_setup(d,0x82,3,16,NULL);
    usbd_register_control_callback(d,0x21,0x7f,control);
}
void usb_start(void) {
    static uint8_t buffer[128];
    static char id[13];
    static const char *strings[]={"sensAI","sensAI IMUstream",id};
    const volatile uint32_t *uid=(const volatile uint32_t *)0x1fff7a10;
    for (int i=0;i<12;i++)
        id[i]="0123456789ABCDEF"[((i<8?uid[0]+uid[2]:uid[1])>>(28-4*(i%8)))&15];
    gpio_mode_setup(GPIOA,GPIO_MODE_AF,GPIO_PUPD_NONE,GPIO11|GPIO12);
    gpio_set_af(GPIOA,GPIO_AF10,GPIO11|GPIO12);
    dev=usbd_init(&otgfs_usb_driver,&device,&config,strings,3,buffer,sizeof(buffer));
    usbd_register_set_config_callback(dev,configure);
    usbd_register_reset_callback(dev,reset);
}
void usb_service(void) { usbd_poll(dev); }
bool usb_send(uint8_t *packet,uint16_t n) {
    return ready && usbd_ep_write_packet(dev,0x81,packet,n)==n;
}
