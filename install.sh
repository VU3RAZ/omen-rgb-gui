#!/bin/sh
# Install OMEN Keyboard Lighting for the current user, plus the boot-time
# service that lets the 'input' group write the driver's sysfs files.
set -e
cd "$(dirname "$0")"

install -Dm755 omen-rgb-gui.py "$HOME/.local/bin/omen-rgb-gui"
mkdir -p "$HOME/.local/share/applications"
sed "s|^Exec=.*|Exec=$HOME/.local/bin/omen-rgb-gui|" io.github.vu3raz.OmenRgbGui.desktop \
  > "$HOME/.local/share/applications/io.github.vu3raz.OmenRgbGui.desktop"
echo "Installed the app to ~/.local/bin/omen-rgb-gui"

echo "Installing the permissions service (needs sudo)..."
sudo install -m755 omen-rgb-perms.sh /usr/local/sbin/omen-rgb-perms
sudo install -m644 omen-rgb-perms.service /etc/systemd/system/omen-rgb-perms.service
sudo systemctl daemon-reload
sudo systemctl enable --now omen-rgb-perms.service

if ! id -nG | grep -qw input; then
  sudo usermod -aG input "$USER"
  echo "Added $USER to the input group: log out and back in once."
fi
echo "Done."
