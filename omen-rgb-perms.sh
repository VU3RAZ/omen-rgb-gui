#!/bin/sh
# Give the input group write access to the omen-rgb-keyboard sysfs controls.
# udev runs its rule before the driver has created rgb_zones/ and fan/ at boot,
# so do it here once the files exist.
D=/sys/devices/platform/omen-rgb-keyboard
i=0
while [ ! -e "$D/rgb_zones/zone00" ] && [ $i -lt 30 ]; do sleep 1; i=$((i+1)); done
[ -e "$D/rgb_zones/zone00" ] || { echo "omen-rgb-keyboard sysfs not found" >&2; exit 1; }
# With mute_led=1 the driver finds the audio codec a few seconds later (it
# retries every 5 s, up to 20 times) and then calls sysfs_update_group(), which
# re-creates every rgb_zones file as root:root and undoes the chgrp below.
# So wait for mute_state to appear first; carry on anyway after 110 s.
if grep -qsE '^[[:space:]]*options.*mute_led=1' /etc/modprobe.d/omen_rgb_keyboard.conf; then
  i=0
  while [ ! -e "$D/rgb_zones/mute_state" ] && [ $i -lt 110 ]; do sleep 1; i=$((i+1)); done
  sleep 1
fi
for f in "$D"/rgb_zones/* "$D"/fan/*; do
  [ -f "$f" ] || continue
  chgrp input "$f" && chmod g+w "$f"
done
# the mute monitor writes mute_state from the user session
[ -e "$D/rgb_zones/mute_state" ] && chmod 0666 "$D/rgb_zones/mute_state"
exit 0
