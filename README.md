# Power Control for Omarchy

Power Control puts auto-cpufreq governor and turbo controls and live CPU readings in a theme-aware popup on your Omarchy bar. Click the lightning icon to open it.

![Power Control popup with governor and turbo overrides and live CPU readings](preview.png)

## Prerequisites

- Omarchy 4.6 or newer with the Quickshell shell
- Python 3, systemd, and the desktop Polkit agent
- A native auto-cpufreq 3.2 or newer installation with its system service running. The plugin looks for the executable in `/usr/bin` and `/usr/local/bin`.

On Omarchy, install auto-cpufreq from the AUR. Review the package build when prompted.

```sh
yay -S auto-cpufreq
sudo systemctl enable --now auto-cpufreq.service
systemctl is-active auto-cpufreq.service
```

If a competing power-management service such as power-profiles-daemon or tuned is already active, resolve the conflict before starting auto-cpufreq. See [auto-cpufreq's installation and compatibility notes](https://github.com/AdnanHodzic/auto-cpufreq).

## Install Power Control

```sh
omarchy plugin add https://github.com/0xBinayak/omarchy-power-control.git --enable
```

The widget goes in the right section of the bar. Click the lightning icon to open the popup.

## Controls and readings

Use **Open auto-cpufreq** to launch the native GTK app when its desktop entry is installed.

| Control | Effect |
| --- | --- |
| Governor override | Selects Default, Powersave, or Performance. Default clears the override and returns to auto-cpufreq policy. |
| CPU turbo override | Selects `auto`, `never`, or `always` independently of the governor. |

Changing a setting requests administrator authorization through Polkit. The plugin invokes the installed auto-cpufreq CLI with a fixed set of arguments. The daemon may need a cycle to apply the change, so the live governor and turbo readings can briefly lag the selected override. Check the live **CPU power state** to see what the daemon has applied. If the GTK app was already open, reopen it to refresh its override radio buttons. Hardware and driver support determine which controls and readings are available.

The popup shows governor, EPP, EPB, turbo state, CPU usage, system load, 1/5/15-minute load averages, and average CPU temperature where sensors are available. Minimum and peak core speed are the slowest and fastest reported frequencies in the current sample. Readings refresh every two seconds while the popup is open. The plugin uses local Linux interfaces and does not contact a network service.

## Remove Power Control

```sh
omarchy plugin remove io.github.0xbinayak.power-control
```

Removal leaves auto-cpufreq and its selected overrides in place. To clear an override from the popup before removing the plugin, choose **Default** for the governor and **Auto** for turbo.

## License

[MIT](LICENSE)
