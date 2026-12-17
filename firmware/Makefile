LIB := ../.run/board/libopencm3
REV := a3977e14519e4cff8d1feb96445655465797908b
CC := arm-none-eabi-gcc
CFLAGS := -mcpu=cortex-m4 -mthumb -mfloat-abi=hard -mfpu=fpv4-sp-d16 -DSTM32F4 -std=c11 -Os -g -Wall -Wextra -Werror -ffunction-sections -fdata-sections -I$(LIB)/include
all: build/sensai.bin
$(LIB)/lib/libopencm3_stm32f4.a:
	mkdir -p ../.run/board
	test -d $(LIB)/.git || git clone https://github.com/libopencm3/libopencm3.git $(LIB)
	git -C $(LIB) checkout --detach $(REV)
	$(MAKE) -C $(LIB) TARGETS=stm32/f4
build/sensai.elf: main.c sensors.c usb.c f411.ld $(LIB)/lib/libopencm3_stm32f4.a
	mkdir -p build
	$(CC) $(CFLAGS) main.c sensors.c usb.c -nostartfiles -L$(LIB)/lib -Tf411.ld -Wl,--gc-sections -lopencm3_stm32f4 --specs=nosys.specs -o $@
	arm-none-eabi-size $@
build/sensai.bin: build/sensai.elf
	arm-none-eabi-objcopy -O binary $< $@
