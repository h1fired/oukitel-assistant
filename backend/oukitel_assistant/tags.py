"""Thing-model tags the dashboard reads, shared by the WonderFree Models.

Tag numbers and struct sub-tags come from the vendored thing models
(``oukitel_protocol/tsl/*.json``). Whether a Model actually has a tag is the Model catalog's
business (``models.py``); this module only names the numbers.
"""

BATTERY = 1  # battery_percentage, %
REMAINING_TIME = 2  # remain_time, min (p11uve firmware pins it to 5940 = unknown)
TOTAL_INPUT_POWER = 4  # total_input_power, W (charging + passthrough)
TOTAL_OUTPUT_POWER = 5  # total_output_power, W
AC_DATA = 6  # struct: 2 = AC1 W, 3 = AC1 V
USB_DATA = 7  # struct: 2 = USB-A1 W, 3 = USB-A2 W
TYPEC_DATA = 8  # struct: 2 = Type-C1 W, 5 = Type-C2 W (6, 7 = Type-C3/4 on other Models)
DC_DATA = 9  # struct: 2 = car W, 3 = car V, 4 = car A
LED_MODE = 10  # led_status, enum: 0 off, 1 high, 2 flash, 3 SOS
AC_CHARGING_INPUT = 11  # ac_input, W (charging share only)
DC_INPUT = 12  # dc_input, W
TEMPERATURE = 14  # temp, degC (cloud-only)
AC_CHARGE_LIMIT = 20  # ac_charging_limit, % (AC charge upper limit)
OUTPUT_FREQUENCY = 27  # Frequency_Switchover, enum: 0 = 50 Hz, 1 = 60 Hz
OUTPUT_VOLTAGE = 28  # ACvoltage_Switchover, AC output-voltage setting, V (raw == volts; read is cloud-only)
AC_SWITCH = 43  # bool
USB_SWITCH = 44  # bool (not on p11uve)
DC_SWITCH = 46  # bool

# Tags a Station reports only to the vendor cloud, never over the LAN.
CLOUD_ONLY = (TEMPERATURE, OUTPUT_VOLTAGE)
