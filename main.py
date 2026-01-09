from Pico_ePaper import Eink
from DS3231 import ds3231
import framebuf2 as framebuf
import network
import socket
import json
import time
import struct
import sys
import math
import ntptime
import zlib
#from tides import Tide
import requests

from utime import ticks_ms, ticks_diff, sleep, mktime, localtime
from machine import Pin, Timer, I2C, deepsleep, RTC
led = Pin("LED", Pin.OUT)
timer = Timer()
led.off()
led.on()

I2C_PORT = const(0)
I2C_SDA = const(20)
I2C_SCL = const(21)

ALARM_PIN = const(3)
rtc = ds3231(I2C_PORT,I2C_SCL,I2C_SDA)
NTP_DELTA = const(2208988800)

MOON_WIDTH = const(280)
MOON_HEIGHT = const(280)

networks = [
    {"ssid": "your_wifi_name_yes_this_isnt_secure",
     "password": "your wifi password in plain text"},
    
    {"ssid": "another network if you want this to work in another place",
     "password": "that networks password in plain text"},
    
]

epd = Eink(rotation=0)

def phase(pos, no_images=24): 
    index = (pos * no_images) + 0.5
    index = math.floor(index)
    return index

def is_british_summer_time(day, month, year):
    # Helper function to find the last Sunday of a given month
    def last_sunday(year, month):
        # Get the last day of the month
        last_day = mktime((year, month + 1, 1, 0, 0, 0, 0, 0, 0))
        last_day -= 24 * 3600  # Subtract one day to get to the last day of the month
        #print(f"last day: {last_day} type:{type(last_day)} \n year {year} month {month}")
        last_date = localtime(last_day)
        # Find the last Sunday
        while last_date[6] != 6:  # 6 is Sunday
            last_day -= 24 * 3600
            last_date = localtime(last_day)
        return localtime(last_day)

    # Calculate the start and end dates for BST
    start_of_bst = last_sunday(year, 3)  # Last Sunday of March
    end_of_bst = last_sunday(year, 10)  # Last Sunday of October

    # Create a utime tuple for the input date
    input_date = (year, month, day, 0, 0, 0, 0, 0, 0)

    # Check if the input date is within the BST range
    return start_of_bst <= input_date <= end_of_bst
def position(now=None):
    # if now is None:
    #    # Get the current time in seconds since January 1, 2001
    #    now = time.time()

    # Get the current time in seconds since the epoch (January 1st, 1970)
    current_time_seconds = int(time.time())

    # Calculate the time difference between January 1st, 2001, and today
    jan_1_2001_seconds = 978307200  # Seconds between January 1st, 1970, and January 1st, 2001
    seconds_since_jan_1_2001 = current_time_seconds - jan_1_2001_seconds

    days_since_jan_1st = seconds_since_jan_1_2001 / 86400
    # Calculate the fractional part of the current lunation phase
    lunations = 0.20439731 + (days_since_jan_1st * 0.03386319269)

    return lunations % 1
#def get_lunar_image(phase:int) -> Tuple[bytearray, bytearray]:
def get_lunar_image(phase:int):
    with open(f"img/phase{phase}.txt", "r") as file:
        bw = file.readline().strip()  # Read the first line
        red = file.readline().strip()  # Read the second line
        
        bw = eval(bw)
        red = eval(red)
        bw = bytearray(zlib.decompress(bw))
        red = bytearray(zlib.decompress(red))
        return (bw, red)

def extract_time(date_time_str:str) -> str:
    time_str = date_time_str[11:]  # Extract from the 11th character onwards
    time_str = time_str[:5] # take the first 5 characters of the time component.
    return time_str

def extract_height(height_str:float) -> str:
    height_m = str(height_str)[:4]
    return f"{height_m}M"

def get_tide_data(time_str:str):
    url = "https://easytide.admiralty.co.uk/Home/GetPredictionData?stationId=0105"
    headers = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "en-GB,en;q=0.9,en-US;q=0.8",
        "Connection": "keep-alive",
        "Content-Type": "application/json; charset=utf-8",
        "Referer": "https://easytide.admiralty.co.uk/?PortID=0105",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0",
        "X-Requested-With": "XMLHttpRequest",
        "sec-ch-ua": '"Not A(Brand";v="99", "Microsoft Edge";v="121", "Chromium";v="121"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": "Windows",
    }

    response = requests.get(url, headers=headers)

    # Check if the request was successful
    if response.status_code == 200:
        # Print the raw HTML content
        json_response = response.content
    else:
        print(f"Error fetching content from {url}. Status code: {response.status_code}")
        return None, None
        
        
    # Parse the JSON data
    parsed_data = json.loads(json_response)

    # Extract tidal events for the current day (February 24, 2024)
    current_day_events = [event for event in parsed_data["tidalEventList"] if event["date"] == f"{time_str}T00:00:00"]

    # Separate high and low tides
    high_tides = [event for event in current_day_events if event["eventType"] == 0]
    low_tides = [event for event in current_day_events if event["eventType"] == 1]
    return high_tides, low_tides

def set_time(host = "pool.ntp.org"):
    try:
        NTP_QUERY = bytearray(48)
        NTP_QUERY[0] = 0x1B
        addr = socket.getaddrinfo(host, 123)[0][-1]
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(10)
            res = s.sendto(NTP_QUERY, addr)
            msg = s.recv(48)
        finally:
            s.close()
        #val = struct.unpack("!I", msg[40:44])[0]
        val = struct.unpack("!12I", msg)[10]
        t = val - NTP_DELTA    
        tm = time.gmtime(t)
        RTC().datetime((tm[0], tm[1], tm[2], tm[6] + 1, tm[3], tm[4], tm[5], 0))
    except Exception as e:
        sys.print_exception(e)
        return False
    
    return True

def milliseconds_until_1am():
    # Get the current time
    current_time = time.localtime()

    # Extract the current hour and minute
    current_hour, current_minute = current_time[3], current_time[4]

    # Calculate the time remaining until 1 am the next day
    hours_remaining = 24 - current_hour
    minutes_remaining = 60 - current_minute
    total_minutes_remaining = hours_remaining * 60 + minutes_remaining
    milliseconds_remaining = total_minutes_remaining * 60 * 1000

    return milliseconds_remaining
    
def pre_calculated_get_tide(day, month, year):
    print(f"getting pre calculated tide data for {day}/{month}/{year}")
    is_bst = is_british_summer_time(day, month, year)
    print(f"bst : {is_bst}")
    with open("sheerness_tides_local.csv", "r") as tides_csv:
        for line in tides_csv:
            tide_item = line.split(";")
            if tide_item[0] == f"{year}-{month:02}-{day:02}":
                high_str = tide_item[1].replace("'", '"')
                low_str = tide_item[2].replace("'", '"')
                highs = json.loads(high_str)
                lows = json.loads(low_str)
                break
    epd.large_text(f"{highs[0]['Ti']}     {lows[0]['Ti']}", text_height, table_start_y + row_advance *1,2)
    epd.large_text(f"{highs[0]['Lv']}       {lows[0]['Lv']}", text_height, table_start_y + row_advance * 2,2)
    if len(highs) > 1 and len(lows) > 1:
        epd.large_text(f"{highs[1]['Ti']}     {lows[1]['Ti']}", text_height, table_start_y + row_advance *4,2)
        epd.large_text(f"{highs[1]['Lv']}       {lows[1]['Lv']}", text_height, table_start_y + row_advance * 5,2)
    elif len(high_tide) > 1:
        epd.large_text(f"{highs[1]['Ti']}     ", text_height, table_start_y + row_advance *4,2)
        epd.large_text(f"{highs[1]['Lv']}     ", text_height, table_start_y + row_advance * 5,2)
    else:
        epd.large_text(f"          {lows[1]['Ti']}", text_height, table_start_y + row_advance *4,2)
        epd.large_text(f"            {lows[1]['Lv']}", text_height, table_start_y + row_advance * 5,2)
    
    
def connect_to_wifi():
    print("connecting to wifi")
    Pin("WL_GPIO1").high()
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    sleep(3) # wait for the chip to power on and intialise
    wlan.config(pm = 0xa11140)
    for wifi in networks:
        try:
            ssid = wifi["ssid"]
            print(f"connecting to {ssid}")
            password = wifi["password"]
            wlan.connect(ssid, password)

            max_wait = 20
            while max_wait > 0:
                if wlan.status() < 0 or wlan.status() >= 3:
                #if wlan.isconnected():
                    break
                max_wait -= 1
                print('waiting for connection...')
                time.sleep(2)
                
            if not wlan.isconnected():
                # Try another network in the list
                continue
            else:
                print(f'connected to {ssid}')
                status = wlan.ifconfig()
                print( 'ip = ' + status[0] )
                return True
        except:
            print(f"connection failed due to error")
            
    if wlan.status() != 3:
            return False
# uncomment code if you want to try and generate your own tide data. this is not recomended.
# def calculate_tide_times_with_model(day, month, year):
#     model = Tide()
#     tides = model.get_tides(day,month,year)
#     epd.large_text(f"{tides['High'][0]}     {tides['Low'][0]}", text_height, table_start_y + row_advance *1,2)
#     #epd.large_text(f"{extract_height(high_tide[0]['height'])}     {extract_height(low_tide[0]['height'])}", text_height, table_start_y + row_advance * 2,2)
#     if len(tides["High"]) > 1 and len(tides["Low"]) > 1:
#         epd.large_text(f"{tides['High'][1]}     {tides['Low'][1]}", text_height, table_start_y + row_advance *4,2)
#         #epd.large_text(f"{extract_height(high_tide[1]['height'])}     {extract_height(low_tide[1]['height'])}", text_height, table_start_y + row_advance * 5,2)
#     elif len(high_tide) > 1:
#         epd.large_text(f"{tides['High'][1]}     ", text_height, table_start_y + row_advance *4,2)
#         #epd.large_text(f"{extract_height(high_tide[1]['height'])}     ", text_height, table_start_y + row_advance * 5,2)
#     else:
#         epd.large_text(f"          {tides['Low'][1]}", text_height, table_start_y + row_advance *4,2)
#         #epd.large_text(f"          {extract_height(low_tide[1]['height'])}", text_height, table_start_y + row_advance * 5,2)
def my_set_time():
    print("setting time....")
    ntp_hosts = ["pool.ntp.org", "time.nist.gov", "0.europe.pool.ntp.org", "1.europe.pool.ntp.org", "2.europe.pool.ntp.org", "3.europe.pool.ntp.org"]
    for host in ntp_hosts:
        print(f"trying host f{host}")    
        success = set_time()
        if success:
            break
    local_time = time.localtime()
    local_time_str = f"{local_time[3]}:{local_time[4]}:{local_time[5]},NA,{local_time[0]}-{local_time[1]:02}-{local_time[2]:02}"
    #print(f" local time str {local_time_str}")
    rtc.set_time(local_time_str)
    print(f"localtime {local_time}")
    print(f"set time is {rtc.get_time()}")
while True:
    try:
        epd.reinit()
        epd.show()
        ####################### Calculate Lunar Phase from RTC Time #########################
        local_time = rtc.get_time()
        print(f"RTC stored time {local_time}")
        # set internal RTC time to match external RTC
        RTC().datetime((local_time[0], local_time[1], local_time[2], local_time[6] + 1, local_time[3], local_time[4], local_time[5], 0))
        #RTC().datetime(local_time)
        day = local_time[2]
        month = local_time[1]
        year = local_time[0]
        lunar_position = position()
        lunar_phase_number = phase(lunar_position)
        img_bw, image_red = get_lunar_image(lunar_phase_number)
        img_tmp = framebuf.FrameBuffer(img_bw, MOON_WIDTH, MOON_HEIGHT, framebuf.MONO_HLSB)
        epd.blit(img_tmp, 0, 0, ram=epd.RAM_BW)
        img_tmp = framebuf.FrameBuffer(image_red, MOON_WIDTH, MOON_HEIGHT, framebuf.MONO_HLSB)
        epd.blit(img_tmp, 0, 0, ram=epd.RAM_RED)
        epd.large_text(f"{day:02d}/{month:02d}/{year}",55, 300, 2)
        

        del img_bw
        del img_tmp
        del image_red
        
        ####################### Calculate Tide Times ################################
        table_start_y = 350
        text_height = 15
        text_gap = 5
        row_advance = text_height + text_gap
        epd.large_text("High      Low", text_height, table_start_y, 2)
        try:
            pre_calculated_get_tide(day, month, year)
        #calculate_tide_times_with_model(day, month, year)
        except:
            print("Error pre calculating the tide time \n continuing to try and reset RTC")
        epd.show()
        try:
            connected = connect_to_wifi()
            if connected:
                my_set_time()
                try:
                    print("INTERNET CONNECTED CALCULATING TIDE TIMES FROM INTERNET")
                    ###################################### calculate tide hight and times from internet #########################################
                    high_tide, low_tide = get_tide_data(f"{year}-{month:02d}-{day:02d}")
                    del epd
                    epd = Eink(rotation=0)
                    epd.reinit()
                    epd.show()
                    print("RESET THE DISPLAY")
                    row_advance = text_height + text_gap
                    epd.large_text("High      Low", text_height, table_start_y, 2)
                    epd.large_text(f"{extract_time(high_tide[0]['dateTime'])}     {extract_time(low_tide[0]['dateTime'])}", text_height, table_start_y + row_advance *1,2)
                    epd.large_text(f"{extract_height(high_tide[0]['height'])}     {extract_height(low_tide[0]['height'])}", text_height, table_start_y + row_advance * 2,2)

                    if len(high_tide) > 1 and len(low_tide) > 1:
                        epd.large_text(f"{extract_time(high_tide[1]['dateTime'])}     {extract_time(low_tide[1]['dateTime'])}", text_height, table_start_y + row_advance *4,2)
                        epd.large_text(f"{extract_height(high_tide[1]['height'])}     {extract_height(low_tide[1]['height'])}", text_height, table_start_y + row_advance * 5,2)
                    elif len(high_tide) > 1:
                        epd.large_text(f"{extract_time(high_tide[1]['dateTime'])}     ", text_height, table_start_y + row_advance *4,2)
                        epd.large_text(f"{extract_height(high_tide[1]['height'])}     ", text_height, table_start_y + row_advance * 5,2)
                    else:
                        epd.large_text(f"          {extract_time(low_tide[1]['dateTime'])}", text_height, table_start_y + row_advance *4,2)
                        epd.large_text(f"          {extract_height(low_tide[1]['height'])}", text_height, table_start_y + row_advance * 5,2)
                    
                except Exception as e:
                    sys.print_exception(e)
                    print('error getting data from internet keep')
                ####################### Calculate Lunar Phase from RTC Time #########################
                local_time = rtc.get_time()
                day = local_time[2]
                month = local_time[1]
                year = local_time[0]
                lunar_position = position()
                lunar_phase_number = phase(lunar_position)
                img_bw, image_red = get_lunar_image(lunar_phase_number)
                img_tmp = framebuf.FrameBuffer(img_bw, MOON_WIDTH, MOON_HEIGHT, framebuf.MONO_HLSB)
                epd.blit(img_tmp, 0, 0, ram=epd.RAM_BW)
                img_tmp = framebuf.FrameBuffer(image_red, MOON_WIDTH, MOON_HEIGHT, framebuf.MONO_HLSB)
                epd.blit(img_tmp, 0, 0, ram=epd.RAM_RED)
                epd.large_text(f"{day:02d}/{month:02d}/{year}",55, 300, 2)
                
                
                epd.show()
        except Exception as e:
            sys.print_exception(e)
            print('error connecting to or using wifi to set time')
            
        epd.sleep()

        #def blink(timer):
        #    led.toggle()

        Pin("WL_GPIO1").low()

        wlan = network.WLAN(network.STA_IF)
        wlan.config(pm=1)
        wlan.disconnect()
        wlan.active(False)
        wlan.deinit()


        # Calculate the difference in milliseconds
        # milliseconds_until_1_am_next_day = milliseconds_until_1am()
        # pico is shit can only sleep for 70 mins max
        #print(f"deepsleeping until 1 am tomrrow which is {milliseconds_until_1_am_next_day} milliseconds away")
        print("NIGHT NIGHT GOING TO SLEEP, Bye Bye USB connection")
        deepsleep(4200000)
        #timer.init(freq=2.5, mode=Timer.PERIODIC, callback=blink)
    except Exception as e:
        print('error looping')
        sys.print_exception(e)
        print('Processing will continue...')
