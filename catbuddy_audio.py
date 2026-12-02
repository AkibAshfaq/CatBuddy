"""
Listens to what your PC is playing (the default speakers' peak meter) and decides
whether the music is LOUD (cat gets annoyed) or SOOTHING (cat feels good).

Uses only Windows Core Audio through comtypes - no recording, nothing is saved.
"""
import math
import time
from collections import deque
from ctypes import POINTER, c_float, c_uint, c_void_p
from ctypes.wintypes import BOOL, DWORD

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
CLSCTX_ALL = 23


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate",
                  (["in"], POINTER(GUID), "iid"),
                  (["in"], DWORD, "dwClsCtx"),
                  (["in"], c_void_p, "pActivationParams"),
                  (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints",
                  (["in"], DWORD, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                  (["out"], POINTER(c_void_p), "ppDevices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint",
                  (["in"], DWORD, "dataFlow"), (["in"], DWORD, "role"),
                  (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
    ]


class IAudioMeterInformation(IUnknown):
    _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "pfPeak")),
    ]


class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "n")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "f"), (["in"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "f"), (["in"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "f")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "f")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint, "c"), (["in"], c_float, "f"), (["in"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint, "c"), (["in"], c_float, "f"), (["in"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint, "c"), (["out"], POINTER(c_float), "f")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint, "c"), (["out"], POINTER(c_float), "f")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "b"), (["in"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "b")),
    ]


SENSITIVITY = {"Low": 1.35, "Normal": 1.0, "High": 0.7}   # multiplies the "loud" threshold


class MusicListener:
    """Call sample() often (each frame). Read .mood: 'quiet', 'soothing', 'normal' or 'loud'."""

    def __init__(self):
        self.meter = None
        self.volume = None
        self.next_try = 0.0
        self.hist = deque()           # (time, loudness)
        self.mood = "quiet"
        self.candidate, self.cand_since = "quiet", 0.0
        self.level = 0.0              # smoothed loudness 0..1
        self.punch = 0.0              # how "beaty"/spiky it is
        self.beat = 0.0               # 0..1 pulse for head bobbing
        self.enabled = True
        self.sensitivity = "Normal"
        self.ok = False
        self._prev = 0.0
        self.force = None             # test hook: force a mood

    def _connect(self):
        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        enum = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)
        dev = enum.GetDefaultAudioEndpoint(0, 1)      # eRender, eMultimedia
        self.meter = dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(IAudioMeterInformation)
        self.volume = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
        self.ok = True

    def _read(self, now):
        if self.meter is None:
            if now < self.next_try:
                return 0.0
            self.next_try = now + 5
            try:
                self._connect()
            except Exception:
                self.meter = self.volume = None
                self.ok = False
                return 0.0
        try:
            peak = self.meter.GetPeakValue()
            if self.volume.GetMute():
                return 0.0
            # periodically re-attach so a changed default device (headphones) is followed
            if now > self.next_try + 25:
                self.meter = None
                self.next_try = 0
            return float(peak)          # the endpoint meter already includes the volume knob
        except Exception:
            self.meter = self.volume = None
            self.ok = False
            return 0.0

    def sample(self, now):
        if not self.enabled:
            self.mood, self.level, self.beat = "quiet", 0.0, 0.0
            return self.mood
        if self.force:
            self.mood, self.level = self.force, 0.3
            return self.mood
        v = self._read(now)
        self.hist.append((now, v))
        while self.hist and now - self.hist[0][0] > 3.0:
            self.hist.popleft()
        vals = [x for _, x in self.hist]
        n = len(vals)
        if n < 10:
            return self.mood
        mean = sum(vals) / n
        top = sorted(vals)[int(n * 0.9)]
        # spikiness: average upward jump relative to the level
        jumps = sum(max(0.0, vals[i] - vals[i - 1]) for i in range(1, n)) / n
        self.punch = jumps / (mean + 0.02)
        self.level += (mean - self.level) * 0.1
        # beat pulse for bobbing
        rise = v - self._prev
        self._prev = v
        if rise > max(0.04, mean * 0.25):
            self.beat = 1.0
        else:
            self.beat *= 0.85

        loud_at = 0.42 * SENSITIVITY.get(self.sensitivity, 1.0)
        if mean < 0.008:
            want = "quiet"
        elif top > loud_at or (mean > loud_at * 0.7 and self.punch > 0.25):
            want = "loud"
        elif mean < loud_at * 0.6 and self.punch < 0.2:
            want = "soothing"
        else:
            want = "normal"
        if want != self.candidate:
            self.candidate, self.cand_since = want, now
        hold = {"loud": 1.5, "soothing": 4.0, "normal": 2.5, "quiet": 3.0}[want]
        if want != self.mood and now - self.cand_since > hold:
            self.mood = want
        return self.mood


if __name__ == "__main__":
    m = MusicListener()
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 8:
        now = time.perf_counter()
        m.sample(now)
        if int((now - t0) * 4) % 4 == 0:
            print(f"ok={m.ok} level={m.level:.3f} punch={m.punch:.3f} mood={m.mood}")
        time.sleep(0.25)
