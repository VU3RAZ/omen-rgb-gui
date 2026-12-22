# OMEN Keyboard Lighting

A small GTK4 / libadwaita app for the four-zone RGB keyboard on HP OMEN and
Victus laptops under Linux. It is a front end for the
[omen-rgb-keyboard](https://github.com/OmenLinux/omen-rgb-keyboard) driver
and talks only to its sysfs files in
`/sys/devices/platform/omen-rgb-keyboard/rgb_zones`.

Tested on an OMEN Laptop 15-ek1xxx with Ubuntu (kernel 7.0) and driver 1.5.

## Features

- Live keyboard preview; click a key to flash its zone on the real keyboard
- Colour per zone, or one colour for all zones
- Brightness, on/off, effect and effect speed, gradient configuration
- Stop the desktop dimming the keyboard when idle (`brightness_lock`)
- Built-in and saved presets
- **White balance**: per-channel gains (20–100 %) applied to every colour
  before it is sent, with a "Show white" test. The keyboard's blue LEDs are
  brighter than its red ones, so uncorrected `ffffff` looks cold.

The colours you pick are kept in `~/.config/omen-rgb-gui/colours.json`, so the
app keeps showing them rather than the corrected values written to the driver.
Effects that make their own colours (rainbow, candle, aurora, disco,
spectrum) are not corrected.

## Requirements

- The omen-rgb-keyboard driver, loaded
- Python 3, PyGObject, GTK 4.10+ and libadwaita 1.5+
  (Ubuntu/Debian: `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1`)
- Your user in the `input` group

## Install

```sh
./install.sh
```

This copies the app to `~/.local/bin/omen-rgb-gui`, adds a launcher
("OMEN Keyboard Lighting"), installs the `omen-rgb-perms` service and adds you
to the `input` group if needed (log out and back in once after that).

## Why the permissions service

The driver's udev rule can run before the sysfs files exist. Also, with the
driver option `mute_led=1`, the driver finds the audio codec a few seconds after
boot and calls `sysfs_update_group()`. That re-creates every `rgb_zones` file
as `root:root` and undoes any earlier `chgrp`, and the app then shows
"Read-only". `omen-rgb-perms` waits for the driver to finish (including
`mute_state` when `mute_led=1` is set in
`/etc/modprobe.d/omen_rgb_keyboard.conf`) and only then gives the `input` group
write access.

## Licence

MIT. The driver itself is a separate project under its own licence.
