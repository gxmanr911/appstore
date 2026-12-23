"""Shared BLE runtime for esp-OS launcher and apps.

All app copies of hardware.py use this module to find the same BLE object
and to pass BLEManager control events to the active app.
"""

bt = None
events = []
open_request = None
hw = None


def set_bt(obj):
    global bt
    bt = obj


def set_hw(ns):
    global hw
    hw = ns


def get_hw():
    return hw


def get_bt():
    return bt


def clear_bt():
    global bt
    bt = None


def queue_event(key, value):
    global events
    events.append((str(key), bytes(value)))
    if len(events) > 32:
        del events[0]


def poll_event():
    global events
    if events:
        return events.pop(0)
    return None


def request_open(name):
    global open_request
    open_request = str(name).strip()


def take_open():
    global open_request
    name = open_request
    open_request = None
    return name
