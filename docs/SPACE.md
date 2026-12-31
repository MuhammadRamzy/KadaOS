# Space on KadaOS

Open **Super+Space → Space** on Hyprland or **Space** from the GNOME app grid. The terminal entry point is `kada-space`. The optional system package installation is `./kada --items space`. The workspace runs independently of the robotics tools.

## Track & Observe

Open the settings button and enter the coordinates of the receiving station. The initial Greenwich station is a demo location. Space and the Gpredict Space module share the saved station. In Gpredict select the **HEX20** tab. Its public KOYO beacon is prefilled at **435.400 MHz · FSK 9k6** in the satellite transponder settings.

Pick a mission such as **KOYO**, open the public mission dashboard, or enter another NORAD ID. **Use pass in radio** moves the selected pass and catalog ID to the radio tab. Use **Remind me 5 min before** for a fresh upcoming pass. Reminders use the user systemd session and the desktop notification service.

Orbital data comes from the CelesTrak OMM feed, with cached SatNOGS TLE fallback for a matching orbit. The app labels the source and epoch, and marks passes more than seven days from the element epoch as stale. **Historical demo** runs offline with a fixed historical date. Refresh the Gpredict module using `kada-space gpredict`. Use `--enable-tab` with Gpredict closed to add it to the startup tabs.

- **KOYO 69916** is verified against HEX20's public telemetry dashboard and the corresponding SatNOGS object. [HEX20 mission telemetry](https://koyo.hex20.space/full) · [SatNOGS KOYO](https://db.satnogs.org/satellite/YZNT-7399-1272-5956-2962/)
- **NILA** is linked as a reference. Its SatNOGS entry uses the temporary number 98737 and follows object 63236, which the current feed names ORBASTRO-TR5. Other public listings assign NILA a different object. Supply the company-confirmed orbit before using it for pass planning. [SatNOGS NILA](https://db.satnogs.org/satellite/LNSX-3317-6241-3552-3606/)

## Receive & Decode

1. For a hardware-free check, choose **Decode AO-73 sample**. The expected result is two frames. For your own capture, switch from a pass or enter a catalog ID, then choose a recording.
2. Use **Find downlinks** to see public SatNOGS frequencies. **Tune** fills the center frequency field. **Check decoder** queries the local gr-satellites catalog. KOYO has no bundled decoder in the tested release. **Use local SatYAML** accepts a mission-approved definition from disk. The selected definition applies to that target for the current workspace session.
3. With an RTL-SDR connected, choose a receiver index, frequency, and duration, then **Start capture**. Space writes 2.048 MS/s, fixed-center-frequency complex unsigned 8-bit I/Q and SigMF metadata. The pass, timestamp, frequency, recording settings, and result are available in the session folder. Use GNU Radio or SatDump for hands-on DSP and image pipelines.
4. **Choose recording** accepts mono WAV, stereo I/Q WAV, and SigMF metadata for an accompanying dataset. **Decode captured I/Q** reuses the last capture's ID and pass. Open the output folder for the decoder log and KISS frames. Space sets gr-satellites to local-only decoding.

A 60-second recording is about 246 MB. Use **Recording folder** to choose a larger volume before doing longer sessions. Direct capture uses a fixed center frequency. Automatic Doppler and live reception require hardware verification.

The bundled AO-73 sample is from Daniel Estévez's satellite-recordings repository at commit `952ddfe53f62a150c53559249c83370630254cab`, with its Unlicense text beside the WAV. SHA-256 `d8758c1a860309185dc2b863a431b2266e050fb0e7c8e8d6d1f67a5b206ace9c`. [Source recording](https://github.com/daniestevez/satellite-recordings/blob/952ddfe53f62a150c53559249c83370630254cab/ao73.wav)

## CLI

```sh
kada-space doctor
kada-space passes 69916
kada-space passes --offline
kada-space gpredict
kada-space sample
kada-space decode 69916 recording.sigmf-meta --satyaml /path/to/approved-decoder.yml
```

The first deployment on this laptop uses user-owned copies of Ubuntu's packages. The system install uses Ubuntu package updates and takes precedence when present. Station and capture-folder settings live under the user's XDG config directory. The Gpredict changes are confined to the new module, station, KOYO elements and beacon definition, plus the startup-tab preference backed up as `gpredict.cfg.pre-space`.
