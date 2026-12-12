# B for Brahmin Bot
#
#   make install            install the bot under PREFIX, with the b-for-brahmin-bot command and an app-menu entry
#   make uninstall          remove it again
#   make deb / rpm / aur    build a Debian, Fedora or Arch package of the committed HEAD into dist/
#
# Running from a checkout or an unpacked archive needs none of this: run ./brahmin.sh.

PREFIX  ?= /usr/local
BINDIR  ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share
MANDIR  ?= $(DATADIR)/man
DESTDIR ?=
INSTALL ?= install

APP     := b-for-brahmin-bot
APPDIR  := $(DATADIR)/$(APP)
VERSION := $(shell sed -n 's/^VERSION = "\(.*\)"/\1/p' src/version.py)
# What the bot needs at run time: its launcher, the app itself and the Python packages it installs on first run.
FILES   := $(shell find src launcher -type f ! -path '*/__pycache__/*' ! -name '*.pyc') requirements-linux.txt "START HERE.txt"

.PHONY: all install uninstall deb rpm aur help

all: help

install:
	$(INSTALL) -D -m 0755 brahmin.sh "$(DESTDIR)$(APPDIR)/brahmin.sh"
	for file in $(FILES); do $(INSTALL) -D -m 0644 "$$file" "$(DESTDIR)$(APPDIR)/$$file" || exit 1; done
	$(INSTALL) -d "$(DESTDIR)$(BINDIR)"
	sed 's|@APPDIR@|$(APPDIR)|' packaging/$(APP).in > "$(DESTDIR)$(BINDIR)/$(APP)"
	chmod 0755 "$(DESTDIR)$(BINDIR)/$(APP)"
	$(INSTALL) -D -m 0644 packaging/$(APP).desktop "$(DESTDIR)$(DATADIR)/applications/$(APP).desktop"
	$(INSTALL) -D -m 0644 src/brand/icon.png "$(DESTDIR)$(DATADIR)/icons/hicolor/256x256/apps/$(APP).png"
	$(INSTALL) -D -m 0644 docs/$(APP).1 "$(DESTDIR)$(MANDIR)/man1/$(APP).1"

uninstall:
	rm -rf "$(DESTDIR)$(APPDIR)"
	rm -f "$(DESTDIR)$(BINDIR)/$(APP)" "$(DESTDIR)$(DATADIR)/applications/$(APP).desktop" \
		"$(DESTDIR)$(DATADIR)/icons/hicolor/256x256/apps/$(APP).png" "$(DESTDIR)$(MANDIR)/man1/$(APP).1"

deb rpm aur:
	PACKAGE=$(APP) VERSION="$(VERSION)" RPM_SPEC=packaging/rpm/$(APP).spec PKGBUILD=packaging/arch/PKGBUILD \
		FETCH=true sh packaging/build-package.sh $@

help:
	@sed -n '3,7p' Makefile | sed 's/^# *//'
