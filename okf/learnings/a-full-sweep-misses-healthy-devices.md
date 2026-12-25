---
type: Learning
title: A full sweep misses healthy devices
description: Why did a device that was plainly working go 20 minutes without answering a check, and why does the scanner ask missed devices a second time?
tags: [monitor, arp-scan, production]
generated: { by: claude-code/claude-opus-5-6, at: '2026-12-24T21:20:00Z' }
status: draft
---

# What happened

A WiFi Sonos Connect was playing music, answered ping with no loss, and had not answered a
check for about 20 minutes. From the monitor's container, `arp-scan --retry=2` on the whole
/24 found it in 1 of 5 runs. The same command on its IP alone found it in 10 of 10. In every
check, about 8 to 10 of 55 devices on that network were missing and came back later.

# Why

Not established. The results show only that the device answers when asked alone and usually
does not when asked during a whole-range sweep.

# How to apply

`ArpScanner` runs the sweep, then a second `arp-scan` on the last known IPs of devices seen
in the last day that did not answer. Test a "device is down" report by scanning its IP alone
before suspecting the device.
