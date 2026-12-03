Name:           b-for-brahmin-bot
Version:        2.7
Release:        1%{?dist}
Summary:        Fallout 76 event bot for Linux
License:        MIT
URL:            https://github.com/o1crimsor1o/b_for_brahmin_bot
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  make
BuildRequires:  sed
Requires:       bash
Requires:       gcc
Requires:       libX11
Requires:       libXtst
Requires:       python3 >= 3.9
Requires:       python3-devel
Requires:       python3-tkinter
Requires:       tesseract
Requires:       tesseract-langpack-eng
# The app files are run by the bot's own Python environment, not byte-compiled for the system one.
%global __brp_python_bytecompile %{nil}
%global __requires_exclude_from ^%{_datadir}/%{name}/.*$

%description
B for Brahmin Bot joins public events, follows a friend between worlds, keeps
the team and S.C.O.R.E. boost going, greets friends with emotes and scraps
junk, all by reading the screen. The game must run as an X11 or XWayland
window.

On first run, b-for-brahmin-bot downloads the bot's pinned Python packages
into ~/.local/share/brahmin/runtime, so it needs an internet connection then.
gcc and the Python headers build one of them (evdev).

%prep
%autosetup

%build

%install
make install DESTDIR="%{buildroot}" PREFIX=%{_prefix} BINDIR=%{_bindir} DATADIR=%{_datadir} MANDIR=%{_mandir}

%files
%license LICENSE
%doc README.md CHANGELOG.md docs/guide.md
%{_bindir}/%{name}
%{_datadir}/%{name}
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/256x256/apps/%{name}.png
%{_mandir}/man1/%{name}.1*

%changelog
* Thu Dec 03 2026 o1CRiMSON1o <166033026+o1crimsor1o@users.noreply.github.com> - 2.7-1
- Package the bot with a b-for-brahmin-bot command and an app-menu entry.
