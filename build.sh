#!/usr/bin/env bash
set -euo pipefail

NAME=PyForge
PACKAGE_NAME=pyforge
VERSION=0.1.0
ARCH="$(dpkg --print-architecture)"

if ! command -v dpkg-deb >/dev/null 2>&1; then
  echo "This packaging script requires dpkg and dpkg-deb (Debian/Ubuntu)." >&2
  exit 1
fi

sudo apt-get update
sudo apt-get install -y python3-venv python3-dev build-essential binutils \
  libgl1 libegl1 libgles2 libmtdev1 libx11-6 libxext6 libxrender1 \
  libxrandr2 libxi6 libxcursor1 libxinerama1 libxkbcommon0

python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

rm -rf build dist pkg
python -m PyInstaller --noconfirm --clean --windowed --onedir \
  --name "$NAME" \
  --collect-all kivy \
  --collect-all pygments \
  --collect-all pyte \
  --add-data "Assets:Assets" \
  PyForge.py

PKG="pkg/${PACKAGE_NAME}_${VERSION}_${ARCH}"
mkdir -p "$PKG/DEBIAN" "$PKG/opt/$PACKAGE_NAME" "$PKG/usr/bin" \
  "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"

cp -r "dist/$NAME/." "$PKG/opt/$PACKAGE_NAME/"
ln -s "/opt/$PACKAGE_NAME/$NAME" "$PKG/usr/bin/$PACKAGE_NAME"
cp Assets/LOGOS/PyForge_logo.png \
  "$PKG/usr/share/icons/hicolor/256x256/apps/$PACKAGE_NAME.png"

cat > "$PKG/usr/share/applications/$PACKAGE_NAME.desktop" << EOF
[Desktop Entry]
Type=Application
Name=PyForge
Comment=Cross-platform Python IDE
Exec=/opt/$PACKAGE_NAME/$NAME
Icon=$PACKAGE_NAME
Categories=Development;IDE;
Terminal=false
EOF

cat > "$PKG/DEBIAN/control" << EOF
Package: $PACKAGE_NAME
Version: $VERSION
Architecture: $ARCH
Maintainer: PyForge contributors
Depends: libgl1, libegl1, libgles2, libmtdev1, libx11-6, libxext6, libxrender1, libxrandr2, libxi6, libxcursor1, libxinerama1, libxkbcommon0
Section: devel
Priority: optional
Description: PyForge cross-platform Python IDE
EOF

dpkg-deb --build --root-owner-group "$PKG"
echo "Built: ${PKG}.deb"
